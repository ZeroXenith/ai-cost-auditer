"""Tests for read-only local session log collectors across Codex, Antigravity & Claude Code."""

from __future__ import annotations

import json
from pathlib import Path

from ai_cost_auditer.collectors import (
    collect_all,
    collect_antigravity,
    collect_claude_code,
    collect_codex,
)


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_codex_token_usage_record_dedup_and_uncached_math(tmp_path: Path) -> None:
    home = tmp_path / "home"
    sess_file = home / ".codex" / "sessions" / "2026" / "12" / "rollout-1.jsonl"
    _write_lines(
        sess_file,
        [
            json.dumps(
                {
                    "timestamp": "2026-12-16T10:00:00Z",
                    "type": "turn_context",
                    "payload": {"model": "gpt-5.4", "cwd": "E:\\Projects\\agent-hub"},
                }
            ),
            json.dumps(
                {
                    "timestamp": "2026-12-16T10:00:05Z",
                    "type": "token_usage_record",
                    "payload": {
                        "session_id": "cx-1",
                        "response_id": "resp-1",
                        "usage": {
                            "input_tokens": 21289,
                            "cached_input_tokens": 15232,
                            "cache_write_input_tokens": 0,
                            "output_tokens": 90,
                            "reasoning_output_tokens": 20,
                        },
                    },
                }
            ),
            # Duplicate response_id must not double-count
            json.dumps(
                {
                    "timestamp": "2026-12-16T10:00:05Z",
                    "type": "token_usage_record",
                    "payload": {
                        "session_id": "cx-1",
                        "response_id": "resp-1",
                        "usage": {
                            "input_tokens": 21289,
                            "cached_input_tokens": 15232,
                            "output_tokens": 90,
                        },
                    },
                }
            ),
            # event_msg cumulative mirror must be ignored when token_usage_record is present
            json.dumps(
                {
                    "timestamp": "2026-12-16T10:00:06Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"total_tokens": 21379},
                            "last_token_usage": {
                                "input_tokens": 21289,
                                "cached_input_tokens": 15232,
                                "output_tokens": 90,
                            },
                        },
                    },
                }
            ),
            "{broken-json-line-ignored",
        ],
    )

    events = collect_codex(home)
    assert len(events) == 1
    ev = events[0]
    assert ev.agent == "codex"
    assert ev.model == "gpt-5.4"
    assert ev.project == "agent-hub"
    assert ev.uncached_input_tokens == 21289 - 15232
    assert ev.cache_read_tokens == 15232
    assert ev.output_tokens == 90
    assert ev.reasoning_tokens == 20


def test_codex_legacy_token_count_fallback(tmp_path: Path) -> None:
    home = tmp_path / "home"
    sess_file = home / ".codex" / "sessions" / "rollout-old.jsonl"
    _write_lines(
        sess_file,
        [
            json.dumps(
                {
                    "timestamp": "2026-12-10T08:00:00Z",
                    "type": "turn_context",
                    "payload": {"model": "o3", "cwd": "/tmp/legacy-proj"},
                }
            ),
            json.dumps(
                {
                    "timestamp": "2026-12-10T08:01:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"total_tokens": 5000},
                            "last_token_usage": {
                                "input_tokens": 4500,
                                "cached_input_tokens": 3000,
                                "output_tokens": 500,
                            },
                        },
                    },
                }
            ),
            # Repeated cumulative snapshot with same total_tokens must dedup
            json.dumps(
                {
                    "timestamp": "2026-12-10T08:01:01Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"total_tokens": 5000},
                            "last_token_usage": {
                                "input_tokens": 4500,
                                "cached_input_tokens": 3000,
                                "output_tokens": 500,
                            },
                        },
                    },
                }
            ),
        ],
    )

    events = collect_codex(home)
    assert len(events) == 1
    assert events[0].uncached_input_tokens == 1500
    assert events[0].cache_read_tokens == 3000
    assert events[0].project == "legacy-proj"


def test_antigravity_disjoint_input_and_cache_tokens(tmp_path: Path) -> None:
    home = tmp_path / "home"
    transcript = (
        home
        / ".gemini"
        / "antigravity"
        / "brain"
        / "conv-abc-123"
        / ".system_generated"
        / "logs"
        / "transcript.jsonl"
    )
    _write_lines(
        transcript,
        [
            json.dumps({"type": "GENERIC", "content": "MUST NEVER BE COLLECTED"}),
            json.dumps(
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 4,
                    "model": "gemini-4-hydrogen-tiered-high",
                    "created_at": "2026-12-15T14:05:40Z",
                    "input_tokens": 17209,
                    "cache_read_tokens": 67240,
                    "output_tokens": 575,
                    "thinking": "SECRET CHAIN MUST NOT APPEAR",
                }
            ),
        ],
    )

    events = collect_antigravity(home)
    assert len(events) == 1
    ev = events[0]
    assert ev.agent == "antigravity"
    assert ev.session_id == "conv-abc-123"
    assert ev.uncached_input_tokens == 17209
    assert ev.cache_read_tokens == 67240
    assert ev.output_tokens == 575


def test_claude_code_streaming_dedup_wsl_and_isolation(tmp_path: Path) -> None:
    home = tmp_path / "home"
    distro_root = tmp_path / "Ubuntu-24.04"
    wsl_proj = distro_root / "home" / "venus" / ".claude" / "projects" / "my-app"
    _write_lines(
        wsl_proj / "sess-99.jsonl",
        [
            json.dumps(
                {
                    "type": "assistant",
                    "sessionId": "sess-99",
                    "requestId": "req-77",
                    "cwd": "/mnt/e/workspace/my-app",
                    "timestamp": "2026-12-16T12:00:00Z",
                    "message": {
                        "id": "msg-77",
                        "model": "claude-opus-4-6",
                        "usage": {
                            "input_tokens": 500,
                            "cache_read_input_tokens": 9000,
                            "output_tokens": 20,
                        },
                    },
                }
            ),
            # Final chunk with same requestId overrides partial chunk
            json.dumps(
                {
                    "type": "assistant",
                    "sessionId": "sess-99",
                    "requestId": "req-77",
                    "cwd": "/mnt/e/workspace/my-app",
                    "timestamp": "2026-12-16T12:00:02Z",
                    "message": {
                        "id": "msg-77",
                        "model": "claude-opus-4-6",
                        "usage": {
                            "input_tokens": 500,
                            "cache_read_input_tokens": 9000,
                            "cache_creation_input_tokens": 300,
                            "output_tokens": 820,
                        },
                    },
                }
            ),
        ],
    )

    events = collect_claude_code(home, distro_roots=[distro_root])
    assert len(events) == 1
    ev = events[0]
    assert ev.project == "my-app"
    assert ev.output_tokens == 820
    assert ev.cache_write_tokens == 300

    # collect_all with synthetic home_dir never leaks host machine's real logs
    empty_events = collect_all(home_dir=home, demo_mode=False)
    assert empty_events == []
