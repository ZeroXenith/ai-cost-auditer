"""Zero-dependency SQLite WAL-mode permanent ledger for multi-year token archiving."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .models import UsageEvent

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    session_id TEXT NOT NULL,
    project TEXT NOT NULL,
    model TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    uncached_input_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL,
    source_file TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_agent ON events(agent);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);

CREATE TABLE IF NOT EXISTS ingested_files (
    file_path TEXT PRIMARY KEY,
    mtime_ns INTEGER NOT NULL,
    file_size INTEGER NOT NULL,
    ingested_at TEXT NOT NULL
);
"""


class UsageLedger:
    """Thread-safe / WAL-backed append-only local SQLite ledger."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def get_ingested_map(self) -> dict[str, tuple[int, int]]:
        """Return ``{file_path: (mtime_ns, file_size)}`` for incremental scanning."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, mtime_ns, file_size FROM ingested_files"
            ).fetchall()
        return {
            str(row["file_path"]): (int(row["mtime_ns"]), int(row["file_size"]))
            for row in rows
        }

    def mark_files_ingested(self, entries: Sequence[tuple[str, int, int]]) -> None:
        """Record file metadata checkpoints after ingestion (never purges old events)."""
        if not entries:
            return
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = [(path, int(mtime_ns), int(size), now_utc) for path, mtime_ns, size in entries]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO ingested_files (
                    file_path, mtime_ns, file_size, ingested_at
                ) VALUES (?, ?, ?, ?)
                """,
                rows,
            )

    def get_archive_stats(self) -> dict[str, Any]:
        """Return full multi-year permanent archive statistics regardless of UI filter."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_events,
                    MIN(timestamp) AS earliest_ts,
                    MAX(timestamp) AS latest_ts,
                    COUNT(DISTINCT substr(timestamp, 1, 10)) AS archived_days
                FROM events
                """
            ).fetchone()
        return {
            "total_events": int(row["total_events"] or 0),
            "earliest_timestamp": row["earliest_ts"],
            "latest_timestamp": row["latest_ts"],
            "archived_days": int(row["archived_days"] or 0),
            "db_path": str(self.db_path),
        }

    def upsert_events(self, events: Sequence[UsageEvent]) -> int:
        """Idempotently insert or update events keyed by ``event_id`` (never deletes)."""
        if not events:
            return 0
        rows = [
            (
                ev.event_id,
                ev.agent,
                ev.session_id,
                ev.project,
                ev.model,
                ev.timestamp,
                int(ev.uncached_input_tokens),
                int(ev.cache_read_tokens),
                int(ev.cache_write_tokens),
                int(ev.output_tokens),
                int(ev.reasoning_tokens),
                ev.latency_ms,
                ev.source_file,
            )
            for ev in events
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO events (
                    event_id, agent, session_id, project, model, timestamp,
                    uncached_input_tokens, cache_read_tokens, cache_write_tokens,
                    output_tokens, reasoning_tokens, latency_ms, source_file
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def query_events(
        self,
        days: int | None = None,
        agent: str | None = None,
        model: str | None = None,
    ) -> list[UsageEvent]:
        """Query events ordered chronologically by timestamp."""
        clauses: list[str] = []
        params: list[object] = []

        if days is not None and days > 0:
            cutoff_date = (datetime.now(UTC) - timedelta(days=days - 1)).date().isoformat()
            clauses.append("timestamp >= ?")
            params.append(f"{cutoff_date}T00:00:00Z")
        if agent and agent != "all":
            clauses.append("agent = ?")
            params.append(agent)
        if model and model != "all":
            clauses.append("model = ?")
            params.append(model)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT event_id, agent, session_id, project, model, timestamp, "
            "uncached_input_tokens, cache_read_tokens, cache_write_tokens, "
            "output_tokens, reasoning_tokens, latency_ms, source_file "
            f"FROM events {where} ORDER BY timestamp ASC"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            UsageEvent(
                event_id=row["event_id"],
                agent=row["agent"],
                session_id=row["session_id"],
                project=row["project"],
                model=row["model"],
                timestamp=row["timestamp"],
                uncached_input_tokens=int(row["uncached_input_tokens"]),
                cache_read_tokens=int(row["cache_read_tokens"]),
                cache_write_tokens=int(row["cache_write_tokens"]),
                output_tokens=int(row["output_tokens"]),
                reasoning_tokens=int(row["reasoning_tokens"]),
                latency_ms=float(row["latency_ms"]) if row["latency_ms"] is not None else None,
                source_file=str(row["source_file"]),
            )
            for row in rows
        ]

    def clear(self) -> None:
        """Delete all stored events and ingestion checkpoints from the ledger."""
        with self._connect() as conn:
            conn.execute("DELETE FROM events")
            conn.execute("DELETE FROM ingested_files")
