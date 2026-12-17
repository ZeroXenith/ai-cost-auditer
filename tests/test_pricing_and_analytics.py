"""Tests for pricing resolution, cache savings math, SQLite WAL ledger & reporting."""

from __future__ import annotations

from pathlib import Path

from ai_cost_auditer.analytics import build_audit_report, export_daily_csv, format_markdown_report
from ai_cost_auditer.models import ModelPricing, UsageEvent
from ai_cost_auditer.pricing import calculate_cost, resolve_pricing
from ai_cost_auditer.storage import UsageLedger


def test_pricing_tier_specificity_and_cache_savings() -> None:
    mini = resolve_pricing("gpt-5-mini")
    flagship = resolve_pricing("gpt-5.4")
    flash = resolve_pricing("gemini-2.5-flash")
    gem_pro = resolve_pricing("gemini-4-hydrogen-tiered-high")
    haiku = resolve_pricing("claude-3-5-haiku")
    opus = resolve_pricing("claude-opus-4-6")

    assert mini.input_per_m < flagship.input_per_m
    assert flash.input_per_m < gem_pro.input_per_m
    assert haiku.output_per_m < opus.output_per_m

    custom = resolve_pricing(
        "my-local-model",
        overrides={"my-local-model": ModelPricing(0.5, 0.1, 0.5, 1.0)},
    )
    assert custom.input_per_m == 0.5

    ev = UsageEvent(
        event_id="e1",
        agent="claude-code",
        session_id="s1",
        project="demo-proj",
        model="claude-sonnet-4-6",
        timestamp="2026-12-17T10:00:00Z",
        uncached_input_tokens=100_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    cost = calculate_cost(ev)
    # 0.1M * $3 + 1M * $0.3 + 0.01M * $15 = 0.30 + 0.30 + 0.15 = 0.75
    assert round(cost.total_cost, 6) == 0.75
    # Cache savings = 1M * ($3.0 - $0.3) = $2.70
    assert round(cost.cache_savings, 6) == 2.70


def test_wal_ledger_idempotent_upsert_budget_and_markdown_privacy(tmp_path: Path) -> None:
    ledger = UsageLedger(tmp_path / "ledger.db")
    events = [
        UsageEvent(
            event_id="ev-1",
            agent="claude-code",
            session_id="s-heavy",
            project="billing-svc",
            model="claude-opus-4-6",
            timestamp="2026-12-17T09:00:00Z",
            uncached_input_tokens=200_000,
            cache_read_tokens=500_000,
            cache_write_tokens=0,
            output_tokens=20_000,
        ),
        UsageEvent(
            event_id="ev-2",
            agent="codex",
            session_id="s-light",
            project="cli-tool",
            model="gpt-5-mini",
            timestamp="2026-12-17T11:00:00Z",
            uncached_input_tokens=50_000,
            cache_read_tokens=100_000,
            cache_write_tokens=0,
            output_tokens=5_000,
        ),
    ]
    ledger.upsert_events(events)
    ledger.upsert_events(events)  # idempotent overwrite

    rows = ledger.query_events()
    assert len(rows) == 2

    rep = build_audit_report(rows, daily_budget=4.0, reference_date="2026-12-17")
    assert rep["summary"]["budget_status"] == "exceeded"
    assert rep["summary"]["today_cost_usd"] > 4.0
    assert rep["top_sessions"][0]["session_id"] == "s-heavy"

    md = format_markdown_report(rep)
    assert "# AI Cost Auditer Report" in md
    assert "billing-svc" in md
    assert "claude-opus-4-6" in md
    assert rep["by_model"][0]["pricing"]["input_per_m"] == 15.0


def test_2026_pricing_tiers_and_long_context_cliffs() -> None:
    assert resolve_pricing("claude-opus-5-5-medium").input_per_m == 4.0
    assert resolve_pricing("claude-sonnet-5-5-high").output_per_m == 10.0
    assert resolve_pricing("gpt-6.2-sol").cache_read_per_m == 0.125
    assert resolve_pricing("gemini-4-neon-high").cache_read_per_m == 0.125

    # Gemini Pro <=200K vs >200K tier cliff
    gem_short = UsageEvent(
        event_id="g1",
        agent="antigravity",
        session_id="s",
        project="p",
        model="gemini-4-neon-high",
        timestamp="2026-12-17T10:00:00Z",
        uncached_input_tokens=50_000,
        cache_read_tokens=100_000,
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    gem_long = UsageEvent(
        event_id="g2",
        agent="antigravity",
        session_id="s",
        project="p",
        model="gemini-4-neon-high",
        timestamp="2026-12-17T10:01:00Z",
        uncached_input_tokens=50_000,
        cache_read_tokens=200_000,  # total_input = 250K > 200K
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    c_short = calculate_cost(gem_short)
    c_long = calculate_cost(gem_long)
    # Short: 0.05*1.25 + 0.1*0.125 + 0.01*10 = 0.0625 + 0.0125 + 0.10 = 0.175
    assert round(c_short.total_cost, 6) == 0.175
    # Long: 0.05*2.50 + 0.2*0.25 + 0.01*15 = 0.125 + 0.05 + 0.15 = 0.325
    assert round(c_long.total_cost, 6) == 0.325

    # GPT-5/6 <=272K vs >272K tier cliff
    gpt_long = UsageEvent(
        event_id="o1",
        agent="codex",
        session_id="s",
        project="p",
        model="gpt-6.2-sol",
        timestamp="2026-12-17T10:02:00Z",
        uncached_input_tokens=100_000,
        cache_read_tokens=200_000,  # total_input = 300K > 272K
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    # Long: 0.1*2.50 + 0.2*0.25 + 0.01*10 = 0.25 + 0.05 + 0.10 = 0.40
    assert round(calculate_cost(gpt_long).total_cost, 6) == 0.40

    # Haiku 5.5 <=100K vs >100K tier cliff
    h_short = UsageEvent(
        event_id="h1",
        agent="claude-code",
        session_id="s",
        project="p",
        model="claude-haiku-5-5",
        timestamp="2026-12-17T10:03:00Z",
        uncached_input_tokens=50_000,
        cache_read_tokens=0,
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    h_long = UsageEvent(
        event_id="h2",
        agent="claude-code",
        session_id="s",
        project="p",
        model="claude-haiku-5-5",
        timestamp="2026-12-17T10:04:00Z",
        uncached_input_tokens=20_000,
        cache_read_tokens=100_000,  # total_input = 120K > 100K
        cache_write_tokens=0,
        output_tokens=10_000,
    )
    assert round(calculate_cost(h_short).total_cost, 6) == 0.01
    assert round(calculate_cost(h_long).total_cost, 6) == 0.0355


def test_multi_year_monthly_recent_and_csv_export() -> None:
    events = [
        UsageEvent(
            event_id="m1",
            agent="codex",
            session_id="s-old",
            project="proj-a",
            model="gpt-5.4",
            timestamp="2025-11-15T10:00:00Z",
            uncached_input_tokens=10_000,
            cache_read_tokens=20_000,
            cache_write_tokens=0,
            output_tokens=1_000,
        ),
        UsageEvent(
            event_id="m2",
            agent="antigravity",
            session_id="s-new",
            project="proj-b",
            model="gemini-4-neon-high",
            timestamp="2026-12-17T14:00:00Z",
            uncached_input_tokens=10_000,
            cache_read_tokens=50_000,
            cache_write_tokens=0,
            output_tokens=2_000,
        ),
    ]
    rep = build_audit_report(events)
    assert [m["month"] for m in rep["by_month"]] == ["2025-11", "2026-12"]
    assert rep["recent_events"][0]["timestamp"] == "2026-12-17T14:00:00Z"
    assert rep["recent_sessions"][0]["session_id"] == "s-new"
    csv_text = export_daily_csv(rep)
    assert "date,events,tokens,cost_usd,cache_savings_usd" in csv_text
    assert "2025-11-15" in csv_text
    assert "2026-12-17" in csv_text
