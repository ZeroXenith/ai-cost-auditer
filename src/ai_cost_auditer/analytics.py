"""Cost analytics, daily burn aggregation, session leaderboards, and export formatters."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from .models import ModelPricing, UsageEvent
from .pricing import calculate_cost, resolve_pricing

AGENT_LABELS: dict[str, str] = {
    "claude-code": "Claude Code",
    "codex": "OpenAI Codex",
    "antigravity": "Antigravity",
    "byok-proxy": "BYOK Proxy",
}


def _round_usd(value: float) -> float:
    return round(value, 4)


def _pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 1)


def build_audit_report(
    events: Sequence[UsageEvent],
    daily_budget: float | None = None,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
    reference_date: str | None = None,
) -> dict[str, Any]:
    """Aggregate usage events into summary KPIs, breakdowns, daily curves, and top sessions."""
    total_uncached = 0
    total_cache_read = 0
    total_cache_write = 0
    total_output = 0
    total_cost = 0.0
    total_savings = 0.0
    sessions_seen: set[tuple[str, str]] = set()

    agent_acc: dict[str, dict[str, Any]] = {}
    model_acc: dict[str, dict[str, Any]] = {}
    day_acc: dict[str, dict[str, Any]] = {}
    month_acc: dict[str, dict[str, Any]] = {}
    proj_acc: dict[str, dict[str, Any]] = {}
    sess_acc: dict[tuple[str, str], dict[str, Any]] = {}
    sess_models: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    event_rows: list[dict[str, Any]] = []

    for ev in events:
        cost = calculate_cost(ev, overrides=pricing_overrides)
        total_in = ev.total_input_tokens
        ev_tokens = ev.total_tokens
        day_key = ev.timestamp[:10] if len(ev.timestamp) >= 10 else "1970-01-01"
        month_key = day_key[:7]

        event_rows.append(
            {
                "agent": ev.agent,
                "agent_label": AGENT_LABELS.get(ev.agent, ev.agent),
                "session_id": ev.session_id,
                "project": ev.project,
                "model": ev.model,
                "timestamp": ev.timestamp,
                "uncached_input_tokens": ev.uncached_input_tokens,
                "cache_read_tokens": ev.cache_read_tokens,
                "cache_write_tokens": ev.cache_write_tokens,
                "output_tokens": ev.output_tokens,
                "total_tokens": ev_tokens,
                "cost_usd": _round_usd(cost.total_cost),
            }
        )

        total_uncached += ev.uncached_input_tokens
        total_cache_read += ev.cache_read_tokens
        total_cache_write += ev.cache_write_tokens
        total_output += ev.output_tokens
        total_cost += cost.total_cost
        total_savings += cost.cache_savings
        sessions_seen.add((ev.agent, ev.session_id))

        # By agent
        ag = agent_acc.setdefault(
            ev.agent,
            {
                "agent": ev.agent,
                "label": AGENT_LABELS.get(ev.agent, ev.agent),
                "events": 0,
                "sessions_set": set(),
                "uncached_input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "cache_savings_usd": 0.0,
            },
        )
        ag["events"] += 1
        ag["sessions_set"].add(ev.session_id)
        ag["uncached_input_tokens"] += ev.uncached_input_tokens
        ag["cache_read_tokens"] += ev.cache_read_tokens
        ag["output_tokens"] += ev.output_tokens
        ag["total_tokens"] += ev_tokens
        ag["cost_usd"] += cost.total_cost
        ag["cache_savings_usd"] += cost.cache_savings

        # By model
        md = model_acc.setdefault(
            ev.model,
            {
                "model": ev.model,
                "events": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "cache_savings_usd": 0.0,
            },
        )
        md["events"] += 1
        md["input_tokens"] += total_in
        md["cache_read_tokens"] += ev.cache_read_tokens
        md["output_tokens"] += ev.output_tokens
        md["total_tokens"] += ev_tokens
        md["cost_usd"] += cost.total_cost
        md["cache_savings_usd"] += cost.cache_savings

        # By day
        dy = day_acc.setdefault(
            day_key,
            {
                "date": day_key,
                "events": 0,
                "tokens": 0,
                "cache_read_tokens": 0,
                "cost_usd": 0.0,
                "cache_savings_usd": 0.0,
            },
        )
        dy["events"] += 1
        dy["tokens"] += ev_tokens
        dy["cache_read_tokens"] += ev.cache_read_tokens
        dy["cost_usd"] += cost.total_cost
        dy["cache_savings_usd"] += cost.cache_savings

        # By month
        mo = month_acc.setdefault(
            month_key,
            {
                "month": month_key,
                "events": 0,
                "tokens": 0,
                "cache_read_tokens": 0,
                "cost_usd": 0.0,
                "cache_savings_usd": 0.0,
            },
        )
        mo["events"] += 1
        mo["tokens"] += ev_tokens
        mo["cache_read_tokens"] += ev.cache_read_tokens
        mo["cost_usd"] += cost.total_cost
        mo["cache_savings_usd"] += cost.cache_savings

        # By project
        pr = proj_acc.setdefault(
            ev.project,
            {
                "project": ev.project,
                "events": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
            },
        )
        pr["events"] += 1
        pr["total_tokens"] += ev_tokens
        pr["cost_usd"] += cost.total_cost

        # By session
        skey = (ev.agent, ev.session_id)
        ss = sess_acc.setdefault(
            skey,
            {
                "agent": ev.agent,
                "agent_label": AGENT_LABELS.get(ev.agent, ev.agent),
                "session_id": ev.session_id,
                "project": ev.project,
                "events": 0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
                "cache_savings_usd": 0.0,
                "last_seen": ev.timestamp,
            },
        )
        ss["events"] += 1
        ss["input_tokens"] += total_in
        ss["cache_read_tokens"] += ev.cache_read_tokens
        ss["output_tokens"] += ev.output_tokens
        ss["total_tokens"] += ev_tokens
        ss["cost_usd"] += cost.total_cost
        ss["cache_savings_usd"] += cost.cache_savings
        if ev.timestamp > ss["last_seen"]:
            ss["last_seen"] = ev.timestamp
        sess_models[skey][ev.model] += cost.total_cost

    by_agent: list[dict[str, Any]] = []
    for ag in agent_acc.values():
        in_sum = ag["uncached_input_tokens"] + ag["cache_read_tokens"]
        by_agent.append(
            {
                "agent": ag["agent"],
                "label": ag["label"],
                "events": ag["events"],
                "sessions": len(ag["sessions_set"]),
                "total_tokens": ag["total_tokens"],
                "cache_read_tokens": ag["cache_read_tokens"],
                "cache_hit_rate_pct": _pct(ag["cache_read_tokens"], in_sum),
                "cost_usd": _round_usd(ag["cost_usd"]),
                "cache_savings_usd": _round_usd(ag["cache_savings_usd"]),
                "share_pct": round((ag["cost_usd"] / total_cost) * 100.0, 1) if total_cost else 0.0,
            }
        )
    by_agent.sort(key=lambda item: item["cost_usd"], reverse=True)

    by_model: list[dict[str, Any]] = []
    for md in model_acc.values():
        mp = resolve_pricing(md["model"], overrides=pricing_overrides)
        by_model.append(
            {
                "model": md["model"],
                "events": md["events"],
                "total_tokens": md["total_tokens"],
                "avg_tokens_per_call": (
                    round(md["total_tokens"] / md["events"]) if md["events"] else 0
                ),
                "cache_hit_rate_pct": _pct(md["cache_read_tokens"], md["input_tokens"]),
                "cost_usd": _round_usd(md["cost_usd"]),
                "cache_savings_usd": _round_usd(md["cache_savings_usd"]),
                "share_pct": round((md["cost_usd"] / total_cost) * 100.0, 1) if total_cost else 0.0,
                "pricing": {
                    "input_per_m": mp.input_per_m,
                    "cache_read_per_m": mp.cache_read_per_m,
                    "output_per_m": mp.output_per_m,
                    "long_context_threshold": mp.long_context_threshold,
                },
            }
        )
    by_model.sort(key=lambda item: item["cost_usd"], reverse=True)

    by_day = [
        {
            "date": dy["date"],
            "events": dy["events"],
            "tokens": dy["tokens"],
            "cost_usd": _round_usd(dy["cost_usd"]),
            "cache_savings_usd": _round_usd(dy["cache_savings_usd"]),
        }
        for dy in sorted(day_acc.values(), key=lambda d: d["date"])
    ]

    by_month = [
        {
            "month": mo["month"],
            "events": mo["events"],
            "tokens": mo["tokens"],
            "cost_usd": _round_usd(mo["cost_usd"]),
            "cache_savings_usd": _round_usd(mo["cache_savings_usd"]),
        }
        for mo in sorted(month_acc.values(), key=lambda m: m["month"])
    ]

    by_project = sorted(
        (
            {
                "project": pr["project"],
                "events": pr["events"],
                "total_tokens": pr["total_tokens"],
                "cost_usd": _round_usd(pr["cost_usd"]),
            }
            for pr in proj_acc.values()
        ),
        key=lambda item: item["cost_usd"],
        reverse=True,
    )

    def _format_session(skey: tuple[str, str], ss: dict[str, Any]) -> dict[str, Any]:
        primary_model = max(sess_models[skey].items(), key=lambda kv: kv[1])[0]
        return {
            "agent": ss["agent"],
            "agent_label": ss["agent_label"],
            "session_id": ss["session_id"],
            "project": ss["project"],
            "primary_model": primary_model,
            "events": ss["events"],
            "total_tokens": ss["total_tokens"],
            "cache_hit_rate_pct": _pct(ss["cache_read_tokens"], ss["input_tokens"]),
            "cost_usd": _round_usd(ss["cost_usd"]),
            "cache_savings_usd": _round_usd(ss["cache_savings_usd"]),
            "last_seen": ss["last_seen"],
        }

    top_sessions = [
        _format_session(skey, ss)
        for skey, ss in sorted(
            sess_acc.items(), key=lambda kv: kv[1]["cost_usd"], reverse=True
        )[:15]
    ]
    recent_sessions = [
        _format_session(skey, ss)
        for skey, ss in sorted(
            sess_acc.items(), key=lambda kv: kv[1]["last_seen"], reverse=True
        )[:20]
    ]
    recent_events = sorted(event_rows, key=lambda item: item["timestamp"], reverse=True)[:30]

    total_tokens = total_uncached + total_cache_read + total_cache_write + total_output
    total_input = total_uncached + total_cache_read + total_cache_write

    ref_day = reference_date or datetime.now(UTC).date().isoformat()
    today_cost = _round_usd(day_acc.get(ref_day, {}).get("cost_usd", 0.0))
    peak_day_cost = max((d["cost_usd"] for d in by_day), default=0.0)

    budget_status = "unset"
    if daily_budget is not None and daily_budget > 0:
        if today_cost >= daily_budget:
            budget_status = "exceeded"
        elif today_cost >= 0.8 * daily_budget:
            budget_status = "warning"
        else:
            budget_status = "ok"

    return {
        "summary": {
            "total_events": len(events),
            "total_sessions": len(sessions_seen),
            "total_tokens": total_tokens,
            "uncached_input_tokens": total_uncached,
            "cache_read_tokens": total_cache_read,
            "cache_write_tokens": total_cache_write,
            "output_tokens": total_output,
            "total_cost_usd": _round_usd(total_cost),
            "cache_savings_usd": _round_usd(total_savings),
            "cache_hit_rate_pct": _pct(total_cache_read, total_input),
            "today_cost_usd": today_cost,
            "peak_day_cost_usd": peak_day_cost,
            "daily_budget_usd": daily_budget,
            "budget_status": budget_status,
        },
        "by_agent": by_agent,
        "by_model": by_model,
        "by_day": by_day,
        "by_month": by_month,
        "by_project": by_project,
        "top_sessions": top_sessions,
        "recent_sessions": recent_sessions,
        "recent_events": recent_events,
    }


def export_daily_csv(report: dict[str, Any]) -> str:
    """Export chronological daily burn & cache savings as RFC-4180 CSV."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["date", "events", "tokens", "cost_usd", "cache_savings_usd"])
    for row in report.get("by_day", []):
        writer.writerow(
            [
                row["date"],
                row["events"],
                row["tokens"],
                f"{row['cost_usd']:.4f}",
                f"{row['cache_savings_usd']:.4f}",
            ]
        )
    return buf.getvalue()


def format_table_report(report: dict[str, Any]) -> str:
    """Render a crisp human-readable CLI audit table."""
    s = report["summary"]
    lines = [
        (
            f"AI Cost Auditer | Calls: {s['total_events']} | Sessions: {s['total_sessions']} | "
            f"Tokens: {s['total_tokens']:,} | Equiv Cost: ${s['total_cost_usd']:.4f} | "
            f"Cache Saved: ${s['cache_savings_usd']:.4f} ({s['cache_hit_rate_pct']}% hit)"
        ),
        "By Assistant:",
    ]
    for ag in report["by_agent"]:
        lines.append(
            f"  - {ag['label']:<15} calls={ag['events']:<4} sessions={ag['sessions']:<3} "
            f"tokens={ag['total_tokens']:>11,}  cost=${ag['cost_usd']:>8.4f}  "
            f"cache={ag['cache_hit_rate_pct']}%"
        )
    if not report["by_agent"]:
        lines.append("  (no usage events found)")
    return "\n".join(lines)


def format_markdown_report(report: dict[str, Any]) -> str:
    """Render a privacy-safe Markdown audit summary for sharing or archiving."""
    s = report["summary"]
    lines = [
        "# AI Cost Auditer Report",
        "",
        "## Summary",
        f"- **Equivalent API Cost**: `${s['total_cost_usd']:.4f}`",
        (
            f"- **Prompt Cache Savings**: `${s['cache_savings_usd']:.4f}` "
            f"({s['cache_hit_rate_pct']}% hit)"
        ),
        f"- **Total Tokens**: `{s['total_tokens']:,}` "
        f"(uncached={s['uncached_input_tokens']:,}, cache_read={s['cache_read_tokens']:,}, "
        f"output={s['output_tokens']:,})",
        (
            f"- **Audited Calls / Sessions**: `{s['total_events']}` calls across "
            f"`{s['total_sessions']}` sessions"
        ),
        "",
        "## By AI Assistant",
        "| Assistant | Sessions | Calls | Total Tokens | Cache Hit % | Equiv Cost (USD) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for ag in report["by_agent"]:
        lines.append(
            f"| {ag['label']} | {ag['sessions']} | {ag['events']} | "
            f"{ag['total_tokens']:,} | {ag['cache_hit_rate_pct']}% | ${ag['cost_usd']:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Top Expensive Sessions",
            "| Assistant | Project | Model | Calls | Total Tokens | Equiv Cost (USD) |",
            "| --- | --- | --- | ---: | ---: | ---: |",
        ]
    )
    for ss in report["top_sessions"][:10]:
        lines.append(
            f"| {ss['agent_label']} | {ss['project']} | {ss['primary_model']} | "
            f"{ss['events']} | {ss['total_tokens']:,} | ${ss['cost_usd']:.4f} |"
        )
    return "\n".join(lines)
