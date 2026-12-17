"""Integration tests for HTTP REST API, Web UI delivery, CLI, and BYOK metering proxy."""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ai_cost_auditer.cli import main
from ai_cost_auditer.demo import create_demo_home
from ai_cost_auditer.proxy import create_metering_proxy
from ai_cost_auditer.server import create_http_server
from ai_cost_auditer.storage import UsageLedger


@pytest.fixture()
def audit_http_url(tmp_path: Path) -> Iterator[str]:
    home = create_demo_home(tmp_path)
    db_path = tmp_path / "ledger.db"
    srv = create_http_server(
        host="127.0.0.1",
        port=0,
        home_dir=home,
        db_path=db_path,
        demo_mode=True,
    )
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    host, port = srv.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        srv.shutdown()
        srv.server_close()


def _get_json(url: str, method: str = "GET") -> dict[str, object]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, method=method)
    with opener.open(req, timeout=5.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_web_ui_and_rest_api(audit_http_url: str) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"{audit_http_url}/", timeout=5.0) as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "AI Cost Auditer" in html
        assert "daily-chart" in html

    health = _get_json(f"{audit_http_url}/api/health")
    assert health["status"] == "ok"

    audit = _get_json(f"{audit_http_url}/api/audit?days=30&budget=1.0")
    assert audit["demo_mode"] is True
    assert audit["summary"]["total_events"] >= 30
    assert audit["summary"]["total_cost_usd"] > 0
    assert audit["summary"]["budget_status"] == "exceeded"
    assert audit["archive"]["total_events"] == audit["summary"]["total_events"]
    assert len(audit["by_month"]) >= 1
    assert len(audit["recent_events"]) >= 1
    assert len(audit["recent_sessions"]) >= 1

    rescan = _get_json(f"{audit_http_url}/api/rescan", method="POST")
    assert rescan["rescanned_events"] == 0  # already incrementally checkpointed

    exp = _get_json(f"{audit_http_url}/api/export?format=markdown&days=30")
    assert "# AI Cost Auditer Report" in str(exp["content"])


def test_cli_scan_and_sessions_in_demo_mode(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    demo_dir = tmp_path / "cli_demo"
    out_md = tmp_path / "audit.md"

    rc1 = main(["scan", "--demo", "--demo-dir", str(demo_dir), "--format", "json"])
    assert rc1 == 0
    parsed = json.loads(capsys.readouterr().out)
    assert len(parsed["by_agent"]) == 3

    rc2 = main(
        ["scan", "--demo", "--demo-dir", str(demo_dir), "--format", "markdown", "-o", str(out_md)]
    )
    assert rc2 == 0
    capsys.readouterr()
    assert "# AI Cost Auditer Report" in out_md.read_text(encoding="utf-8")

    rc3 = main(["sessions", "--demo", "--demo-dir", str(demo_dir), "--limit", "5"])
    assert rc3 == 0
    sess_out = capsys.readouterr().out
    assert "ASSISTANT" in sess_out

    export_dir = tmp_path / "archive_out"
    rc4 = main(["archive", "--demo", "--demo-dir", str(demo_dir), "--export-dir", str(export_dir)])
    assert rc4 == 0
    arch_out = capsys.readouterr().out
    assert "Archived:" in arch_out
    assert (export_dir / "daily-history.csv").is_file()
    assert (export_dir / "archive-summary.json").is_file()
    assert (export_dir / "archive-summary.md").is_file()


def test_byok_metering_proxy_json_and_sse(tmp_path: Path) -> None:
    class MockUpstream(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            if "stream=1" in self.path:
                usage_evt = json.dumps(
                    {
                        "model": "gpt-5-mini",
                        "usage": {
                            "prompt_tokens": 1000,
                            "completion_tokens": 200,
                            "prompt_tokens_details": {"cached_tokens": 400},
                        },
                    }
                ).encode("utf-8")
                body = (
                    b'data: {"model":"gpt-5-mini","choices":[{"delta":{"content":"hi"}}]}\n\n'
                    + b"data: "
                    + usage_evt
                    + b"\n\n"
                    + b"data: [DONE]\n\n"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(body)
                return

            payload = json.dumps(
                {
                    "model": "gpt-5.4",
                    "usage": {
                        "prompt_tokens": 2500,
                        "completion_tokens": 350,
                        "prompt_tokens_details": {"cached_tokens": 1500},
                    },
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), MockUpstream)
    up_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    up_thread.start()
    uh, up = upstream.server_address

    ledger = UsageLedger(tmp_path / "proxy_ledger.db")
    proxy = create_metering_proxy(
        host="127.0.0.1",
        port=0,
        upstream_url=f"http://{uh}:{up}",
        ledger=ledger,
        project_name="custom-script",
    )
    prx_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    prx_thread.start()
    ph, pp = proxy.server_address

    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for path in ("/v1/chat/completions", "/v1/chat/completions?stream=1"):
            req = urllib.request.Request(
                f"http://{ph}:{pp}{path}",
                data=b'{"model":"gpt-5.4","messages":[{"role":"user","content":"SECRET_PROMPT"}]}',
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer sk-fake-secret",
                },
                method="POST",
            )
            with opener.open(req, timeout=5.0) as r:
                assert r.status == 200
                _ = r.read()

        recorded = ledger.query_events()
        assert len(recorded) == 2
        assert recorded[0].model == "gpt-5.4"
        assert recorded[0].uncached_input_tokens == 1000
        assert recorded[0].cache_read_tokens == 1500
        assert recorded[1].model == "gpt-5-mini"
        assert recorded[1].output_tokens == 200
        # Ensure zero prompt/secret text stored anywhere in SQLite db bytes
        raw_db = (tmp_path / "proxy_ledger.db").read_bytes()
        assert b"SECRET_PROMPT" not in raw_db
        assert b"sk-fake-secret" not in raw_db
    finally:
        proxy.shutdown()
        proxy.server_close()
        upstream.shutdown()
        upstream.server_close()
