"""Isolated synthetic multi-assistant sandbox generator for ``--demo`` exploration."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(json.dumps(r) for r in rows) + "\n"
    path.write_text(content, encoding="utf-8")


def _iso_at(now: datetime, days_ago: int, hour: int, minute: int = 10) -> str:
    dt = (now - timedelta(days=days_ago)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def create_demo_home(base_dir: str | Path) -> Path:
    """Create realistic Claude Code, Codex, and Antigravity logs inside an isolated folder."""
    home = (Path(base_dir).resolve() / "demo_home")
    now = datetime.now(UTC)

    # 1. Claude Code sessions across multiple projects & models (with cache hits & heavy Opus debug)
    claude_proj_1 = home / ".claude" / "projects" / "ecommerce-api"
    rows_cc_1: list[dict[str, object]] = []
    for i in range(6):
        ts = _iso_at(now, days_ago=12 - i * 2, hour=9 + (i % 4), minute=15)
        rows_cc_1.append(
            {
                "type": "assistant",
                "sessionId": "cc-sess-ecom-01",
                "requestId": f"req-ecom-{i}",
                "cwd": "/workspace/ecommerce-api",
                "timestamp": ts,
                "message": {
                    "id": f"msg-ecom-{i}",
                    "model": "claude-sonnet-4-6",
                    "usage": {
                        "input_tokens": 1800 + i * 200,
                        "cache_read_input_tokens": 24000 + i * 5000,
                        "cache_creation_input_tokens": 1200 if i == 0 else 0,
                        "output_tokens": 650 + i * 90,
                    },
                },
            }
        )
    # Also simulate streaming duplicate with same requestId -> only final higher output kept!
    rows_cc_1.append(
        {
            "type": "assistant",
            "sessionId": "cc-sess-ecom-01",
            "requestId": "req-ecom-0",
            "cwd": "/workspace/ecommerce-api",
            "timestamp": _iso_at(now, days_ago=12, hour=9, minute=14),
            "message": {
                "id": "msg-ecom-0",
                "model": "claude-sonnet-4-6",
                "usage": {
                    "input_tokens": 1800,
                    "cache_read_input_tokens": 24000,
                    "output_tokens": 12,
                },
            },
        }
    )
    _write_jsonl(claude_proj_1 / "cc-sess-ecom-01.jsonl", rows_cc_1)

    # High-burn Opus debugging session today + yesterday
    claude_proj_2 = home / ".claude" / "projects" / "rag-pipeline"
    rows_cc_2: list[dict[str, object]] = []
    for i in range(10):
        ts = _iso_at(now, days_ago=0 if i >= 5 else 1, hour=14 + (i % 5), minute=5 + i)
        rows_cc_2.append(
            {
                "type": "assistant",
                "sessionId": "cc-sess-opus-debug",
                "requestId": f"req-opus-{i}",
                "cwd": "/workspace/rag-pipeline",
                "timestamp": ts,
                "message": {
                    "id": f"msg-opus-{i}",
                    "model": "claude-opus-4-6",
                    "usage": {
                        "input_tokens": 4200 + i * 350,
                        "cache_read_input_tokens": 68000 + i * 8000,
                        "cache_creation_input_tokens": 4500 if i == 0 else 0,
                        "output_tokens": 1600 + i * 180,
                    },
                },
            }
        )
    _write_jsonl(claude_proj_2 / "cc-sess-opus-debug.jsonl", rows_cc_2)

    # 2. OpenAI Codex sessions (TOML era JSONL with token_usage_record + turn_context)
    codex_dir = home / ".codex" / "sessions" / "2026" / "12"
    rows_cx_1: list[dict[str, object]] = [
        {
            "timestamp": _iso_at(now, days_ago=3, hour=11),
            "type": "session_meta",
            "payload": {"session_id": "cx-sess-infra-01", "cwd": "D:\\AI\\infra-ops"},
        },
        {
            "timestamp": _iso_at(now, days_ago=3, hour=11),
            "type": "turn_context",
            "payload": {"model": "gpt-5.4", "cwd": "D:\\AI\\infra-ops"},
        },
    ]
    for i in range(8):
        ts = _iso_at(now, days_ago=3 if i < 4 else 0, hour=11 + (i % 4), minute=10 + i)
        rows_cx_1.append(
            {
                "timestamp": ts,
                "type": "token_usage_record",
                "payload": {
                    "session_id": "cx-sess-infra-01",
                    "response_id": f"resp_cx_{i}",
                    "usage": {
                        "input_tokens": 38000 + i * 6000,
                        "cached_input_tokens": 31000 + i * 5000,
                        "cache_write_input_tokens": 0,
                        "output_tokens": 950 + i * 140,
                        "reasoning_output_tokens": 220,
                    },
                },
            }
        )
    _write_jsonl(codex_dir / "rollout-infra-01.jsonl", rows_cx_1)

    rows_cx_2: list[dict[str, object]] = [
        {
            "timestamp": _iso_at(now, days_ago=7, hour=16),
            "type": "turn_context",
            "payload": {"model": "gpt-5-mini", "cwd": "D:\\AI\\mobile-client"},
        }
    ]
    for i in range(6):
        ts = _iso_at(now, days_ago=7 - i, hour=16, minute=20)
        rows_cx_2.append(
            {
                "timestamp": ts,
                "type": "token_usage_record",
                "payload": {
                    "session_id": "cx-sess-mobile-02",
                    "response_id": f"resp_mob_{i}",
                    "usage": {
                        "input_tokens": 16000 + i * 2200,
                        "cached_input_tokens": 11000 + i * 1500,
                        "cache_write_input_tokens": 0,
                        "output_tokens": 580 + i * 60,
                    },
                },
            }
        )
    _write_jsonl(codex_dir / "rollout-mobile-02.jsonl", rows_cx_2)

    # 3. Antigravity transcripts under brain/<uuid>/.system_generated/logs/transcript.jsonl
    ag_1 = (
        home
        / ".gemini"
        / "antigravity"
        / "brain"
        / "ag-11111111-2222-3333-4444-555555555555"
        / ".system_generated"
        / "logs"
        / "transcript.jsonl"
    )
    rows_ag_1: list[dict[str, object]] = []
    for i in range(7):
        rows_ag_1.append(
            {
                "type": "PLANNER_RESPONSE",
                "step_index": i + 1,
                "model": "gemini-2.5-pro",
                "cwd": "E:\\workspace\\rag-pipeline",
                "created_at": _iso_at(now, days_ago=5 - min(5, i // 2), hour=10 + i, minute=5),
                "input_tokens": 8500 - i * 400,
                "cache_read_tokens": 42000 + i * 11000,
                "output_tokens": 1400 + i * 260,
            }
        )
    _write_jsonl(ag_1, rows_ag_1)

    ag_2 = (
        home
        / ".gemini"
        / "antigravity"
        / "brain"
        / "ag-99999999-aaaa-bbbb-cccc-dddddddddddd"
        / ".system_generated"
        / "logs"
        / "transcript.jsonl"
    )
    rows_ag_2: list[dict[str, object]] = []
    for i in range(8):
        rows_ag_2.append(
            {
                "type": "PLANNER_RESPONSE",
                "step_index": i + 1,
                "model": "gemini-2.5-flash",
                "cwd": "E:\\workspace\\ecommerce-api",
                "created_at": _iso_at(
                    now,
                    days_ago=1 if i < 4 else 0,
                    hour=18 + (i % 3),
                    minute=12,
                ),
                "input_tokens": 2600 + i * 200,
                "cache_read_tokens": 18000 + i * 3500,
                "output_tokens": 750 + i * 110,
            }
        )
    _write_jsonl(ag_2, rows_ag_2)

    return home
