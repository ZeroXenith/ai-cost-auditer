"""Embedded HTTP REST API and offline static telemetry dashboard for AI Cost Auditer."""

from __future__ import annotations

import json
import threading
import urllib.parse
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any

from ._version import __version__
from .analytics import build_audit_report, format_markdown_report
from .collectors import sync_ledger
from .pricing import load_pricing_overrides
from .storage import UsageLedger

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}


class AuditState:
    """Thread-safe log collection, SQLite ledger, and analytics coordinator."""

    def __init__(
        self,
        home_dir: Path,
        db_path: Path,
        demo_mode: bool = False,
        default_budget: float | None = None,
    ) -> None:
        self.home_dir = home_dir
        self.ledger = UsageLedger(db_path)
        self.demo_mode = demo_mode
        self.default_budget = default_budget
        self._lock = threading.Lock()
        self.rescan()

    def rescan(self) -> int:
        with self._lock:
            return sync_ledger(
                self.ledger,
                home_dir=self.home_dir,
                demo_mode=self.demo_mode,
            )

    def build_payload(
        self,
        days: int | None = 30,
        agent: str | None = None,
        daily_budget: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            sync_ledger(
                self.ledger,
                home_dir=self.home_dir,
                demo_mode=self.demo_mode,
            )
            events = self.ledger.query_events(days=days, agent=agent)
            archive_stats = self.ledger.get_archive_stats()
            overrides = load_pricing_overrides() if not self.demo_mode else {}
        effective_budget = daily_budget if daily_budget is not None else self.default_budget
        report = build_audit_report(
            events,
            daily_budget=effective_budget,
            pricing_overrides=overrides,
        )
        report["version"] = __version__
        report["demo_mode"] = self.demo_mode
        report["archive"] = archive_stats
        report["filters"] = {
            "days": days,
            "agent": agent or "all",
            "daily_budget": effective_budget,
        }
        return report


def _load_static_asset(filename: str) -> tuple[bytes, str] | None:
    clean = filename.lstrip("/") or "index.html"
    if ".." in clean or "/" in clean:
        return None
    asset = resources.files("ai_cost_auditer").joinpath("static", clean)
    if not asset.is_file():
        return None
    mime = _CONTENT_TYPES.get(Path(clean).suffix.lower(), "application/octet-stream")
    return asset.read_bytes(), mime


class _AuditHandler(BaseHTTPRequestHandler):
    def __init__(self, *args: Any, state: AuditState, **kwargs: Any) -> None:
        self.state = state
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, raw, "application/json; charset=utf-8")

    def _parse_query_filters(
        self,
        query: dict[str, list[str]],
    ) -> tuple[int | None, str | None, float | None]:
        days_raw = (query.get("days") or ["30"])[0].strip().lower()
        days: int | None
        if days_raw in {"all", "0", ""}:
            days = None
        else:
            days = max(1, int(days_raw))

        agent_raw = (query.get("agent") or ["all"])[0].strip()
        agent = None if agent_raw in {"", "all"} else agent_raw

        budget_raw = (query.get("budget") or [""])[0].strip()
        budget: float | None = float(budget_raw) if budget_raw else None
        return days, agent, budget

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/api/health":
                self._send_json(200, {"status": "ok", "version": __version__})
                return

            if path == "/api/audit":
                days, agent, budget = self._parse_query_filters(query)
                payload = self.state.build_payload(days=days, agent=agent, daily_budget=budget)
                self._send_json(200, payload)
                return

            if path == "/api/export":
                fmt = (query.get("format") or ["markdown"])[0].lower()
                days, agent, budget = self._parse_query_filters(query)
                report = self.state.build_payload(days=days, agent=agent, daily_budget=budget)
                if fmt == "json":
                    content = json.dumps(report, indent=2, ensure_ascii=False)
                else:
                    content = format_markdown_report(report)
                self._send_json(200, {"format": fmt, "content": content})
                return

            asset_name = "index.html" if path == "/" else path.lstrip("/")
            loaded = _load_static_asset(asset_name)
            if loaded is not None:
                body, mime = loaded
                self._send_bytes(200, body, mime)
                return

            self._send_json(404, {"error": f"Not found: {path}"})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/rescan":
            count = self.state.rescan()
            payload = self.state.build_payload()
            payload["rescanned_events"] = count
            self._send_json(200, payload)
            return
        self._send_json(404, {"error": f"Unknown endpoint: {path}"})


def create_http_server(
    host: str,
    port: int,
    home_dir: Path,
    db_path: Path,
    demo_mode: bool = False,
    daily_budget: float | None = None,
) -> ThreadingHTTPServer:
    """Instantiate an ephemeral or fixed-port dashboard server."""
    state = AuditState(
        home_dir=home_dir,
        db_path=db_path,
        demo_mode=demo_mode,
        default_budget=daily_budget,
    )
    handler = partial(_AuditHandler, state=state)
    return ThreadingHTTPServer((host, port), handler)


def serve_ui(
    host: str,
    port: int,
    home_dir: Path,
    db_path: Path,
    demo_mode: bool = False,
    daily_budget: float | None = None,
    open_browser: bool = True,
) -> None:
    """Start the local AI Cost Auditer Web UI server."""
    server = create_http_server(
        host=host,
        port=port,
        home_dir=home_dir,
        db_path=db_path,
        demo_mode=demo_mode,
        daily_budget=daily_budget,
    )
    actual_host, actual_port = server.server_address
    url = f"http://{actual_host}:{actual_port}"
    print(f"AI Cost Auditer v{__version__} listening at {url} (demo={demo_mode})", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down AI Cost Auditer.")
    finally:
        server.server_close()
