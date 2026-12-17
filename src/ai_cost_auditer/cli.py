"""Command-line interface for AI Cost Auditer."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from ._version import __version__
from .analytics import (
    build_audit_report,
    export_daily_csv,
    format_markdown_report,
    format_table_report,
)
from .collectors import sync_ledger
from .demo import create_demo_home
from .pricing import load_pricing_overrides
from .proxy import create_metering_proxy
from .storage import UsageLedger


def resolve_environment(
    demo: bool = False,
    home_dir: str | None = None,
    db_path: str | None = None,
    demo_dir: str | None = None,
) -> tuple[Path, Path, bool]:
    """Resolve home directory and SQLite ledger path (never touches real home in demo)."""
    if demo:
        default_base = Path(tempfile.gettempdir()) / "ai_cost_auditer_demo"
        base = Path(demo_dir) if demo_dir else default_base
        d_home = create_demo_home(base)
        ledger_path = Path(db_path) if db_path else (base / "ledger.db")
        return d_home, ledger_path, True

    resolved_home = Path(home_dir).resolve() if home_dir else Path.home().resolve()
    env_db = os.environ.get("AI_COST_AUDITER_DB", "").strip()
    if db_path:
        ledger_path = Path(db_path).resolve()
    elif env_db:
        ledger_path = Path(env_db).resolve()
    else:
        ledger_path = resolved_home / ".ai-cost-auditer" / "ledger.db"
    return resolved_home, ledger_path, False


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level ``ai-audit`` parser."""
    parser = argparse.ArgumentParser(
        prog="ai-audit",
        description=(
            "Zero-ban-risk local token & cost auditor for Claude Code, Codex & Antigravity."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def _add_common(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument("--demo", action="store_true", help="Run inside an isolated demo sandbox.")
        cmd.add_argument("--demo-dir", default=None, help="Override demo sandbox directory.")
        cmd.add_argument("--home", default=None, help="Override home directory to scan.")
        cmd.add_argument("--db", default=None, help="Override SQLite WAL ledger path.")

    scan_p = sub.add_parser("scan", help="Scan local agent logs and report token/cost usage.")
    _add_common(scan_p)
    scan_p.add_argument("--days", type=int, default=30, help="Window in days (0 = all time).")
    scan_p.add_argument("--agent", default="all", help="Filter by assistant id.")
    scan_p.add_argument("--budget", type=float, default=None, help="Daily USD budget threshold.")
    scan_p.add_argument("--format", choices=("table", "json", "markdown"), default="table")
    scan_p.add_argument("-o", "--output", default=None, help="Write report to file.")

    arch_p = sub.add_parser(
        "archive",
        help="Archive all history into permanent WAL ledger & optional export directory.",
    )
    _add_common(arch_p)
    arch_p.add_argument("--days", type=int, default=0, help="Summary window (0 = all time).")
    arch_p.add_argument("--export-dir", default=None, help="Write CSV/JSON/Markdown archive.")

    sess_p = sub.add_parser("sessions", help="List most expensive audited sessions.")
    _add_common(sess_p)
    sess_p.add_argument("--days", type=int, default=30, help="Window in days (0 = all time).")
    sess_p.add_argument("--limit", type=int, default=15, help="Maximum rows to print.")

    ui_p = sub.add_parser("ui", help="Launch the local offline telemetry Web Dashboard.")
    _add_common(ui_p)
    ui_p.add_argument("--host", default="127.0.0.1")
    ui_p.add_argument("--port", type=int, default=8777)
    ui_p.add_argument("--budget", type=float, default=None, help="Initial daily budget (USD).")
    ui_p.add_argument("--no-browser", action="store_true")

    prx_p = sub.add_parser(
        "proxy",
        help="Run optional local transparent metering proxy for custom BYOK API keys.",
    )
    _add_common(prx_p)
    prx_p.add_argument("--host", default="127.0.0.1")
    prx_p.add_argument("--port", type=int, default=8787)
    prx_p.add_argument("--upstream", default="https://api.openai.com")
    prx_p.add_argument("--project", default="byok-api")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning an OS exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        home, db_path, is_demo = resolve_environment(
            demo=args.demo,
            home_dir=args.home,
            db_path=args.db,
            demo_dir=args.demo_dir,
        )

        if args.command == "ui":
            from .server import serve_ui

            serve_ui(
                host=args.host,
                port=args.port,
                home_dir=home,
                db_path=db_path,
                demo_mode=is_demo,
                daily_budget=args.budget,
                open_browser=not args.no_browser,
            )
            return 0

        if args.command == "proxy":
            ledger = UsageLedger(db_path)
            srv = create_metering_proxy(
                host=args.host,
                port=args.port,
                upstream_url=args.upstream,
                ledger=ledger,
                project_name=args.project,
            )
            ah, ap = srv.server_address
            print(
                f"BYOK Metering Proxy v{__version__} listening at http://{ah}:{ap} "
                f"-> {args.upstream} (ledger={db_path})",
                flush=True,
            )
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                print("\nStopped metering proxy.")
            finally:
                srv.server_close()
            return 0

        ledger = UsageLedger(db_path)
        new_or_updated = sync_ledger(ledger, home_dir=home, demo_mode=is_demo)

        days = None if args.days <= 0 else args.days
        agent_filter = None if getattr(args, "agent", "all") == "all" else args.agent
        queried = ledger.query_events(days=days, agent=agent_filter)
        overrides = load_pricing_overrides() if not is_demo else {}
        report = build_audit_report(
            queried,
            daily_budget=getattr(args, "budget", None),
            pricing_overrides=overrides,
        )

        if args.command == "archive":
            stats = ledger.get_archive_stats()
            report["archive"] = stats
            earliest = (stats["earliest_timestamp"] or "-")[:10]
            latest = (stats["latest_timestamp"] or "-")[:10]
            s = report["summary"]
            print(
                f"Archived: {stats['total_events']} events across {stats['archived_days']} days "
                f"({earliest} -> {latest}) | newly ingested={new_or_updated} | "
                f"tokens={s['total_tokens']:,} | equiv=${s['total_cost_usd']:.4f} | "
                f"db={stats['db_path']}"
            )
            if args.export_dir:
                out_dir = Path(args.export_dir).resolve()
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "daily-history.csv").write_text(
                    export_daily_csv(report), encoding="utf-8"
                )
                (out_dir / "archive-summary.json").write_text(
                    json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                (out_dir / "archive-summary.md").write_text(
                    format_markdown_report(report) + "\n",
                    encoding="utf-8",
                )
                print(f"Exported CSV/JSON/Markdown archive to {out_dir}")
            return 0

        if args.command == "scan":
            if args.format == "json":
                out_text = json.dumps(report, indent=2, ensure_ascii=False)
            elif args.format == "markdown":
                out_text = format_markdown_report(report)
            else:
                out_text = format_table_report(report)

            if args.output:
                Path(args.output).write_text(out_text + "\n", encoding="utf-8")
                print(f"Wrote {args.format} audit report to {args.output}")
            else:
                print(out_text)
            return 0

        if args.command == "sessions":
            rows = report["top_sessions"][: max(1, args.limit)]
            if not rows:
                print("No audited sessions found in selected window.")
                return 0
            header = (
                f"{'ASSISTANT':<14} {'PROJECT':<18} {'MODEL':<20} "
                f"{'CALLS':>5} {'TOKENS':>11} {'COST($)':>9}"
            )
            print(header)
            for ss in rows:
                print(
                    f"{ss['agent_label']:<14} {ss['project'][:18]:<18} "
                    f"{ss['primary_model'][:20]:<20} {ss['events']:>5} "
                    f"{ss['total_tokens']:>11,} {ss['cost_usd']:>9.4f}"
                )
            return 0

        return 0
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
