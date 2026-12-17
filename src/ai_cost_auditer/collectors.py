"""Read-only, zero-ban-risk local session log collectors with incremental sync."""

from __future__ import annotations

import gzip
import io
import json
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .models import UsageEvent
from .storage import UsageLedger

_WSL_PROJECTS_CACHE: dict[str, list[Path]] = {}


def _normalize_timestamp(raw: Any, fallback_path: Path) -> str:
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        try:
            iso = text[:-1] + "+00:00" if text.endswith("Z") else text
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            else:
                dt = dt.astimezone(UTC)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass
    try:
        mtime = fallback_path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_project_name(raw_cwd: Any, fallback: str = "default") -> str:
    if not isinstance(raw_cwd, str) or not raw_cwd.strip():
        return fallback
    cleaned = raw_cwd.strip().rstrip("/\\")
    if not cleaned:
        return fallback
    if "\\" in cleaned or (len(cleaned) >= 2 and cleaned[1] == ":"):
        name = PureWindowsPath(cleaned).name
    else:
        name = PurePosixPath(cleaned).name
    return name or fallback


def _should_skip_file(
    path: Path,
    ingested_map: Mapping[str, tuple[int, int]] | None,
) -> tuple[bool, int, int]:
    try:
        st = path.stat()
    except OSError:
        return True, 0, 0
    if ingested_map is not None:
        prev = ingested_map.get(str(path))
        if prev is not None and prev == (st.st_mtime_ns, st.st_size):
            return True, st.st_mtime_ns, st.st_size
    return False, st.st_mtime_ns, st.st_size


def _read_zst_text(path: Path) -> str:
    # 1. Python 3.14+ stdlib compression.zstd
    try:
        from compression import zstd as std_zstd  # type: ignore[import-not-found]

        return std_zstd.decompress(path.read_bytes()).decode("utf-8", errors="replace")
    except Exception:
        pass

    # 2. Optional zstandard package (supports streaming frames cleanly)
    try:
        import zstandard  # type: ignore[import-not-found]

        dctx = zstandard.ZstdDecompressor()
        with path.open("rb") as fh, dctx.stream_reader(fh) as reader:
            raw = io.BufferedReader(reader).read()
        return raw.decode("utf-8", errors="replace")
    except Exception:
        pass

    # 3. CLI zstd fallback if present on PATH
    zstd_bin = shutil.which("zstd")
    if zstd_bin:
        try:
            proc = subprocess.run(
                [zstd_bin, "-dc", str(path)],
                capture_output=True,
                timeout=30.0,
                check=False,
            )
            if proc.returncode == 0:
                return proc.stdout.decode("utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError):
            pass

    return ""


def _read_jsonl_text(path: Path) -> str:
    name = path.name.lower()
    try:
        if name.endswith(".jsonl.gz"):
            with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                return fh.read()
        if name.endswith(".jsonl.zst"):
            return _read_zst_text(path)
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _iter_jsonl_objects(path: Path) -> tuple[bool, list[tuple[int, dict[str, Any]]]]:
    raw_text = _read_jsonl_text(path)
    if not raw_text and path.name.lower().endswith(".zst"):
        return False, []
    items: list[tuple[int, dict[str, Any]]] = []
    for idx, line in enumerate(raw_text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            items.append((idx, parsed))
    return True, items


def collect_codex(
    home_dir: Path,
    ingested_map: Mapping[str, tuple[int, int]] | None = None,
    processed_files: list[tuple[str, int, int]] | None = None,
) -> list[UsageEvent]:
    """Read OpenAI Codex session logs (``.jsonl``, ``.jsonl.zst``, ``.jsonl.gz``)."""
    sessions_root = home_dir / ".codex" / "sessions"
    if not sessions_root.is_dir():
        return []

    candidate_paths: list[Path] = []
    for pattern in ("*.jsonl", "*.jsonl.zst", "*.jsonl.gz"):
        candidate_paths.extend(sessions_root.rglob(pattern))

    events: list[UsageEvent] = []
    for path in sorted(set(candidate_paths)):
        skip, mtime_ns, size = _should_skip_file(path, ingested_map)
        if skip:
            continue
        readable, rows = _iter_jsonl_objects(path)
        if not readable:
            continue
        if processed_files is not None:
            processed_files.append((str(path), mtime_ns, size))
        if not rows:
            continue

        session_id = path.name.split(".")[0]
        current_model = "gpt-5"
        current_project = "codex-workspace"
        has_usage_records = False
        seen_response_ids: set[str] = set()
        file_events: list[UsageEvent] = []
        fallback_rows: list[tuple[int, dict[str, Any], str, str]] = []

        for idx, obj in rows:
            rec_type = obj.get("type")
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                continue

            if rec_type == "session_meta":
                if payload.get("session_id"):
                    session_id = str(payload["session_id"])
                elif payload.get("id"):
                    session_id = str(payload["id"])
                if payload.get("cwd"):
                    current_project = _extract_project_name(payload["cwd"], current_project)
                continue

            if rec_type == "turn_context":
                if payload.get("model"):
                    current_model = str(payload["model"])
                if payload.get("cwd"):
                    current_project = _extract_project_name(payload["cwd"], current_project)
                continue

            if rec_type == "token_usage_record":
                usage = payload.get("usage")
                if not isinstance(usage, dict):
                    continue
                has_usage_records = True
                resp_id = str(payload.get("response_id") or f"line:{idx}")
                if resp_id in seen_response_ids:
                    continue
                seen_response_ids.add(resp_id)

                raw_in = int(usage.get("input_tokens") or 0)
                cached = int(usage.get("cached_input_tokens") or 0)
                cache_write = int(usage.get("cache_write_input_tokens") or 0)
                uncached = max(0, raw_in - cached)
                output = int(usage.get("output_tokens") or 0)
                reasoning = int(usage.get("reasoning_output_tokens") or 0)
                if uncached + cached + cache_write + output <= 0:
                    continue

                sid = str(payload.get("thread_id") or payload.get("session_id") or session_id)
                file_events.append(
                    UsageEvent(
                        event_id=f"codex:{sid}:{resp_id}",
                        agent="codex",
                        session_id=sid,
                        project=current_project,
                        model=str(payload.get("model") or current_model),
                        timestamp=_normalize_timestamp(obj.get("timestamp"), path),
                        uncached_input_tokens=uncached,
                        cache_read_tokens=cached,
                        cache_write_tokens=cache_write,
                        output_tokens=output,
                        reasoning_tokens=reasoning,
                        source_file=path.name,
                    )
                )
            elif rec_type == "event_msg" and payload.get("type") == "token_count":
                fallback_rows.append((idx, obj, current_model, current_project))

        if has_usage_records:
            events.extend(file_events)
            continue

        # Fallback for older/compressed Codex logs that emit cumulative token_count events.
        last_total_seen: int | None = None
        for idx, obj, model_name, proj_name in fallback_rows:
            info = (obj.get("payload") or {}).get("info")
            if not isinstance(info, dict):
                continue
            total_u = info.get("total_token_usage")
            last_u = info.get("last_token_usage")
            if not isinstance(last_u, dict):
                continue
            total_cum = int((total_u or {}).get("total_tokens") or 0)
            if last_total_seen is not None and total_cum == last_total_seen:
                continue
            last_total_seen = total_cum

            raw_in = int(last_u.get("input_tokens") or 0)
            cached = int(last_u.get("cached_input_tokens") or 0)
            cache_write = int(last_u.get("cache_write_input_tokens") or 0)
            uncached = max(0, raw_in - cached)
            output = int(last_u.get("output_tokens") or 0)
            reasoning = int(last_u.get("reasoning_output_tokens") or 0)
            if uncached + cached + cache_write + output <= 0:
                continue

            events.append(
                UsageEvent(
                    event_id=f"codex:{session_id}:ev:{idx}",
                    agent="codex",
                    session_id=session_id,
                    project=proj_name,
                    model=model_name,
                    timestamp=_normalize_timestamp(obj.get("timestamp"), path),
                    uncached_input_tokens=uncached,
                    cache_read_tokens=cached,
                    cache_write_tokens=cache_write,
                    output_tokens=output,
                    reasoning_tokens=reasoning,
                    source_file=path.name,
                )
            )

    return events


def collect_antigravity(
    home_dir: Path,
    ingested_map: Mapping[str, tuple[int, int]] | None = None,
    processed_files: list[tuple[str, int, int]] | None = None,
) -> list[UsageEvent]:
    """Read Antigravity brain transcripts under ``~/.gemini/antigravity/brain``."""
    brain_root = home_dir / ".gemini" / "antigravity" / "brain"
    if not brain_root.is_dir():
        return []

    events: list[UsageEvent] = []
    for path in sorted(brain_root.glob("*/.system_generated/logs/transcript.jsonl")):
        skip, mtime_ns, size = _should_skip_file(path, ingested_map)
        if skip:
            continue
        readable, rows = _iter_jsonl_objects(path)
        if not readable:
            continue
        if processed_files is not None:
            processed_files.append((str(path), mtime_ns, size))

        session_id = path.parent.parent.parent.name
        for idx, obj in rows:
            if obj.get("type") != "PLANNER_RESPONSE":
                continue
            uncached = int(obj.get("input_tokens") or 0)
            cache_read = int(obj.get("cache_read_tokens") or 0)
            output = int(obj.get("output_tokens") or 0)
            if uncached + cache_read + output <= 0:
                continue

            step_key = obj.get("step_index", idx)
            proj = _extract_project_name(
                obj.get("cwd") or obj.get("workspace"),
                fallback="antigravity-workspace",
            )
            events.append(
                UsageEvent(
                    event_id=f"ag:{session_id}:{step_key}",
                    agent="antigravity",
                    session_id=session_id,
                    project=proj,
                    model=str(obj.get("model") or "gemini-2.5-pro"),
                    timestamp=_normalize_timestamp(obj.get("created_at"), path),
                    uncached_input_tokens=uncached,
                    cache_read_tokens=cache_read,
                    cache_write_tokens=0,
                    output_tokens=output,
                    source_file=f"{session_id[:8]}/transcript.jsonl",
                )
            )
    return events


def discover_wsl_claude_projects(distro_roots: Sequence[Path] | None = None) -> list[Path]:
    """Find ``.claude/projects`` folders inside WSL distros (or synthetic test roots)."""
    found: list[Path] = []
    if distro_roots is not None:
        for root in distro_roots:
            home_root = Path(root) / "home"
            if not home_root.is_dir():
                continue
            for user_dir in sorted(home_root.iterdir()):
                proj_dir = user_dir / ".claude" / "projects"
                if proj_dir.is_dir():
                    found.append(proj_dir)
        return found

    if sys.platform != "win32":
        return []
    if "roots" in _WSL_PROJECTS_CACHE:
        return _WSL_PROJECTS_CACHE["roots"]

    try:
        proc = subprocess.run(
            ["wsl.exe", "-l", "-q"],
            capture_output=True,
            timeout=2.0,
            check=False,
        )
        raw_out = proc.stdout.decode("utf-16-le", errors="replace").replace("\x00", "")
        distros = [line.strip() for line in raw_out.splitlines() if line.strip()]
        for distro in distros:
            home_root = Path(f"\\\\wsl.localhost\\{distro}\\home")
            if not home_root.is_dir():
                continue
            for user_dir in sorted(home_root.iterdir()):
                proj_dir = user_dir / ".claude" / "projects"
                if proj_dir.is_dir():
                    found.append(proj_dir)
    except (OSError, subprocess.SubprocessError):
        found = []

    _WSL_PROJECTS_CACHE["roots"] = found
    return found


def collect_claude_code(
    home_dir: Path,
    distro_roots: Sequence[Path] | None = None,
    allow_wsl_fallback: bool | None = None,
    ingested_map: Mapping[str, tuple[int, int]] | None = None,
    processed_files: list[tuple[str, int, int]] | None = None,
) -> list[UsageEvent]:
    """Read Claude Code session logs under ``~/.claude/projects/**/*.jsonl`` (+ WSL2)."""
    candidate_dirs: list[Path] = []
    native_projects = home_dir / ".claude" / "projects"
    if native_projects.is_dir():
        candidate_dirs.append(native_projects)

    if distro_roots is not None:
        candidate_dirs.extend(discover_wsl_claude_projects(distro_roots=distro_roots))
    else:
        should_check_wsl = (
            allow_wsl_fallback
            if allow_wsl_fallback is not None
            else (home_dir.resolve() == Path.home().resolve())
        )
        if should_check_wsl:
            candidate_dirs.extend(discover_wsl_claude_projects())

    if not candidate_dirs:
        return []

    events: list[UsageEvent] = []
    for base_dir in candidate_dirs:
        for path in sorted(base_dir.rglob("*.jsonl")):
            skip, mtime_ns, size = _should_skip_file(path, ingested_map)
            if skip:
                continue
            readable, rows = _iter_jsonl_objects(path)
            if not readable:
                continue
            if processed_files is not None:
                processed_files.append((str(path), mtime_ns, size))
            if not rows:
                continue

            deduped: dict[str, tuple[int, UsageEvent]] = {}
            for idx, obj in rows:
                if obj.get("type") != "assistant":
                    continue
                msg = obj.get("message")
                if not isinstance(msg, dict):
                    continue
                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue

                uncached = int(usage.get("input_tokens") or 0)
                cache_read = int(usage.get("cache_read_input_tokens") or 0)
                cache_write = int(usage.get("cache_creation_input_tokens") or 0)
                output = int(usage.get("output_tokens") or 0)
                total = uncached + cache_read + cache_write + output
                if total <= 0:
                    continue

                session_id = str(obj.get("sessionId") or path.stem)
                dedup_key = str(obj.get("requestId") or msg.get("id") or f"line:{idx}")
                project = _extract_project_name(obj.get("cwd"), fallback=path.parent.name)
                candidate = UsageEvent(
                    event_id=f"claude:{session_id}:{dedup_key}",
                    agent="claude-code",
                    session_id=session_id,
                    project=project,
                    model=str(msg.get("model") or "claude-sonnet-4-6"),
                    timestamp=_normalize_timestamp(obj.get("timestamp"), path),
                    uncached_input_tokens=uncached,
                    cache_read_tokens=cache_read,
                    cache_write_tokens=cache_write,
                    output_tokens=output,
                    source_file=path.name,
                )
                prev = deduped.get(dedup_key)
                if prev is None or output >= prev[0]:
                    deduped[dedup_key] = (output, candidate)

            events.extend(item[1] for item in deduped.values())

    return events


def collect_all(
    home_dir: str | Path | None = None,
    demo_mode: bool = False,
    ingested_map: Mapping[str, tuple[int, int]] | None = None,
    processed_files: list[tuple[str, int, int]] | None = None,
) -> list[UsageEvent]:
    """Run all read-only local log collectors without modifying any agent files."""
    resolved_home = Path(home_dir).resolve() if home_dir is not None else Path.home().resolve()
    allow_wsl = not demo_mode and resolved_home == Path.home().resolve()

    collected: list[UsageEvent] = []
    collected.extend(
        collect_codex(
            resolved_home,
            ingested_map=ingested_map,
            processed_files=processed_files,
        )
    )
    collected.extend(
        collect_antigravity(
            resolved_home,
            ingested_map=ingested_map,
            processed_files=processed_files,
        )
    )
    collected.extend(
        collect_claude_code(
            resolved_home,
            allow_wsl_fallback=allow_wsl,
            ingested_map=ingested_map,
            processed_files=processed_files,
        )
    )
    return collected


def sync_ledger(
    ledger: UsageLedger,
    home_dir: str | Path | None = None,
    demo_mode: bool = False,
) -> int:
    """Incrementally ingest new/updated log files into permanent SQLite WAL archive."""
    ingested_map = ledger.get_ingested_map()
    processed: list[tuple[str, int, int]] = []
    events = collect_all(
        home_dir=home_dir,
        demo_mode=demo_mode,
        ingested_map=ingested_map,
        processed_files=processed,
    )
    written = ledger.upsert_events(events)
    ledger.mark_files_ingested(processed)
    return written
