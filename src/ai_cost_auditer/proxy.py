"""Optional zero-dependency HTTP metering proxy for BYOK API-key workflows.

Never required for official subscription clients (Claude Code, Codex, Antigravity),
which are audited 100% passively from local read-only logs. This proxy is strictly
for developers routing their own API keys via ``OPENAI_BASE_URL`` or
``ANTHROPIC_BASE_URL`` who want real-time latency and token telemetry without
recording prompts or credentials.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .models import UsageEvent
from .storage import UsageLedger

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "host",
}


def extract_usage_from_payload(payload: dict[str, Any]) -> tuple[str | None, dict[str, int]]:
    """Extract normalized model + token counters from OpenAI/Anthropic response JSON."""
    model: str | None = payload.get("model") if isinstance(payload.get("model"), str) else None
    msg = payload.get("message")
    if isinstance(msg, dict):
        if isinstance(msg.get("model"), str) and not model:
            model = msg["model"]
        usage = msg.get("usage")
    else:
        usage = payload.get("usage")

    if not isinstance(usage, dict):
        return model, {}

    # OpenAI Chat Completions / Responses OR Anthropic Messages
    if "prompt_tokens" in usage or "completion_tokens" in usage:
        raw_in = int(usage.get("prompt_tokens") or 0)
        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        uncached = max(0, raw_in - cached)
        output = int(usage.get("completion_tokens") or 0)
        reasoning = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        return model, {
            "uncached": uncached,
            "cache_read": cached,
            "cache_write": 0,
            "output": output,
            "reasoning": reasoning,
        }

    # Anthropic or OpenAI Responses format
    raw_in = int(usage.get("input_tokens") or 0)
    cached_oa = int((usage.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    cache_read_ant = int(usage.get("cache_read_input_tokens") or 0)
    cache_write_ant = int(usage.get("cache_creation_input_tokens") or 0)

    if cached_oa > 0:
        uncached = max(0, raw_in - cached_oa)
        cache_read = cached_oa
    else:
        uncached = raw_in
        cache_read = cache_read_ant

    output = int(usage.get("output_tokens") or 0)
    reasoning = int((usage.get("output_tokens_details") or {}).get("reasoning_tokens") or 0)
    return model, {
        "uncached": uncached,
        "cache_read": cache_read,
        "cache_write": cache_write_ant,
        "output": output,
        "reasoning": reasoning,
    }


class _MeteringProxyHandler(BaseHTTPRequestHandler):
    def __init__(
        self,
        *args: Any,
        upstream_url: str,
        ledger: UsageLedger,
        project_name: str,
        **kwargs: Any,
    ) -> None:
        self.upstream_url = upstream_url.rstrip("/")
        self.ledger = ledger
        self.project_name = project_name
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _record_usage(
        self,
        model: str,
        counters: dict[str, int],
        latency_ms: float,
    ) -> None:
        total = (
            counters.get("uncached", 0)
            + counters.get("cache_read", 0)
            + counters.get("cache_write", 0)
            + counters.get("output", 0)
        )
        if total <= 0:
            return
        event = UsageEvent(
            event_id=f"proxy:{uuid.uuid4().hex}",
            agent="byok-proxy",
            session_id=datetime.now(UTC).strftime("proxy-%Y-%m-%d"),
            project=self.project_name,
            model=model or "unknown",
            timestamp=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            uncached_input_tokens=counters.get("uncached", 0),
            cache_read_tokens=counters.get("cache_read", 0),
            cache_write_tokens=counters.get("cache_write", 0),
            output_tokens=counters.get("output", 0),
            reasoning_tokens=counters.get("reasoning", 0),
            latency_ms=round(latency_ms, 2),
            source_file="byok-proxy",
        )
        self.ledger.upsert_events([event])

    def _forward(self, method: str) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else None
        req_model_hint = "unknown"
        if body:
            try:
                parsed_req = json.loads(body.decode("utf-8", errors="replace"))
                if isinstance(parsed_req, dict) and isinstance(parsed_req.get("model"), str):
                    req_model_hint = parsed_req["model"]
            except json.JSONDecodeError:
                pass

        headers: dict[str, str] = {}
        for k, v in self.headers.items():
            if k.lower() in _HOP_BY_HOP or k.lower() == "accept-encoding":
                continue
            headers[k] = v
        headers["Accept-Encoding"] = "identity"

        target_url = f"{self.upstream_url}{self.path}"
        parsed_target = urllib.parse.urlparse(target_url)
        is_loopback = parsed_target.hostname in {"127.0.0.1", "localhost", "::1"}
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
            if is_loopback
            else urllib.request.build_opener()
        )
        req = urllib.request.Request(target_url, data=body, headers=headers, method=method)

        started = time.perf_counter()
        try:
            resp_ctx = opener.open(req, timeout=120.0)
        except urllib.error.HTTPError as exc:
            err_body = exc.read()
            self.send_response(exc.code)
            for k, v in exc.headers.items():
                if k.lower() not in _HOP_BY_HOP:
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(err_body)))
            self.end_headers()
            self.wfile.write(err_body)
            return
        except OSError as exc:
            msg = json.dumps({"error": f"Upstream proxy error: {exc}"}).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        with resp_ctx as resp:
            ctype = resp.headers.get("Content-Type", "")
            self.send_response(resp.status)
            for k, v in resp.headers.items():
                if k.lower() not in _HOP_BY_HOP:
                    self.send_header(k, v)

            if "text/event-stream" in ctype.lower():
                self.end_headers()
                agg_model = req_model_hint
                agg_counts: dict[str, int] = {}
                for raw_line in iter(resp.readline, b""):
                    self.wfile.write(raw_line)
                    self.wfile.flush()
                    text = raw_line.decode("utf-8", errors="replace").strip()
                    if not text.startswith("data:"):
                        continue
                    data_str = text[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict):
                        m, counts = extract_usage_from_payload(chunk)
                        if m:
                            agg_model = m
                        for ck, cv in counts.items():
                            if cv > 0:
                                agg_counts[ck] = cv
                elapsed = (time.perf_counter() - started) * 1000.0
                if agg_counts:
                    self._record_usage(agg_model, agg_counts, elapsed)
                return

            raw_bytes = resp.read()
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.end_headers()
            self.wfile.write(raw_bytes)
            elapsed = (time.perf_counter() - started) * 1000.0

            try:
                parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                m, counts = extract_usage_from_payload(parsed)
                if counts:
                    self._record_usage(m or req_model_hint, counts, elapsed)

    def do_GET(self) -> None:
        self._forward("GET")

    def do_POST(self) -> None:
        self._forward("POST")


def create_metering_proxy(
    host: str,
    port: int,
    upstream_url: str,
    ledger: UsageLedger,
    project_name: str = "byok-api",
) -> ThreadingHTTPServer:
    """Instantiate a local transparent BYOK metering proxy server."""
    handler = partial(
        _MeteringProxyHandler,
        upstream_url=upstream_url,
        ledger=ledger,
        project_name=project_name,
    )
    return ThreadingHTTPServer((host, port), handler)
