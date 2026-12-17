"""Model pricing catalog, override loader, and prompt-cache savings calculator."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path

from .models import CostBreakdown, ModelPricing, UsageEvent

# Ordered from most specific tier qualifiers to general family prefixes so cheaper
# variants (mini / flash / haiku) never match their flagship parent tier.
_CURATED_PRICING_RULES: tuple[tuple[str, ModelPricing], ...] = (
    ("claude-opus-4", ModelPricing(15.0, 1.5, 18.75, 75.0)),
    ("claude-3-opus", ModelPricing(15.0, 1.5, 18.75, 75.0)),
    ("opus", ModelPricing(15.0, 1.5, 18.75, 75.0)),
    ("claude-sonnet-4", ModelPricing(3.0, 0.3, 3.75, 15.0)),
    ("claude-3-7-sonnet", ModelPricing(3.0, 0.3, 3.75, 15.0)),
    ("claude-3-5-sonnet", ModelPricing(3.0, 0.3, 3.75, 15.0)),
    ("sonnet", ModelPricing(3.0, 0.3, 3.75, 15.0)),
    ("claude-haiku-4", ModelPricing(0.8, 0.08, 1.0, 4.0)),
    ("claude-3-5-haiku", ModelPricing(0.8, 0.08, 1.0, 4.0)),
    ("haiku", ModelPricing(0.8, 0.08, 1.0, 4.0)),
    ("gpt-5-nano", ModelPricing(0.1, 0.025, 0.1, 0.4)),
    ("gpt-4.1-nano", ModelPricing(0.1, 0.025, 0.1, 0.4)),
    ("nano", ModelPricing(0.1, 0.025, 0.1, 0.4)),
    ("gpt-5-mini", ModelPricing(0.4, 0.1, 0.4, 1.6)),
    ("gpt-4.1-mini", ModelPricing(0.4, 0.1, 0.4, 1.6)),
    ("gpt-4o-mini", ModelPricing(0.4, 0.1, 0.4, 1.6)),
    ("o4-mini", ModelPricing(1.1, 0.275, 1.1, 4.4)),
    ("o3-mini", ModelPricing(1.1, 0.275, 1.1, 4.4)),
    ("mini", ModelPricing(0.4, 0.1, 0.4, 1.6)),
    ("gpt-6", ModelPricing(2.5, 0.25, 2.5, 10.0)),
    ("gpt-5", ModelPricing(2.5, 0.25, 2.5, 10.0)),
    ("gpt-4o", ModelPricing(2.5, 0.25, 2.5, 10.0)),
    ("gpt-4.1", ModelPricing(2.0, 0.5, 2.0, 8.0)),
    ("o3", ModelPricing(2.0, 0.5, 2.0, 8.0)),
    ("o1", ModelPricing(15.0, 7.5, 15.0, 60.0)),
    ("gemini-2.5-flash", ModelPricing(0.15, 0.0375, 0.15, 0.6)),
    ("gemini-2.0-flash", ModelPricing(0.10, 0.025, 0.10, 0.4)),
    ("flash", ModelPricing(0.15, 0.0375, 0.15, 0.6)),
    ("gemini-4", ModelPricing(1.25, 0.31, 1.25, 10.0)),
    ("gemini-3", ModelPricing(1.25, 0.31, 1.25, 10.0)),
    ("gemini-2.5-pro", ModelPricing(1.25, 0.31, 1.25, 10.0)),
    ("gemini-pro", ModelPricing(1.25, 0.31, 1.25, 10.0)),
    ("gemini", ModelPricing(1.25, 0.31, 1.25, 10.0)),
)

DEFAULT_PRICING = ModelPricing(2.0, 0.25, 2.0, 8.0)


def load_pricing_overrides(config_dir: Path | None = None) -> dict[str, ModelPricing]:
    """Load optional per-model pricing overrides from ``pricing.json``."""
    base = config_dir if config_dir is not None else (Path.home() / ".ai-cost-auditer")
    path = base / "pricing.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    overrides: dict[str, ModelPricing] = {}
    for model_key, vals in raw.items():
        if not isinstance(vals, dict):
            continue
        try:
            overrides[str(model_key).strip().lower()] = ModelPricing(
                input_per_m=float(vals["input_per_m"]),
                cache_read_per_m=float(vals.get("cache_read_per_m", vals["input_per_m"])),
                cache_write_per_m=float(vals.get("cache_write_per_m", vals["input_per_m"])),
                output_per_m=float(vals["output_per_m"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
    return overrides


def _matches_model(normalized: str, pattern: str) -> bool:
    if normalized == pattern or normalized.startswith(pattern):
        return True
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(pattern)}(?![a-z0-9])", normalized))


def resolve_pricing(
    model_name: str,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> ModelPricing:
    """Resolve USD-per-1M pricing for ``model_name``."""
    normalized = model_name.strip().lower()
    if not normalized:
        return DEFAULT_PRICING

    if overrides:
        norm_overrides = {k.strip().lower(): v for k, v in overrides.items()}
        if normalized in norm_overrides:
            return norm_overrides[normalized]
        matches = [
            (key, val)
            for key, val in norm_overrides.items()
            if key and _matches_model(normalized, key)
        ]
        if matches:
            return max(matches, key=lambda item: len(item[0]))[1]

    for pattern, pricing in _CURATED_PRICING_RULES:
        if _matches_model(normalized, pattern):
            return pricing

    return DEFAULT_PRICING


def calculate_cost(
    event: UsageEvent,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> CostBreakdown:
    """Compute itemized API cost and cache savings (in USD) for one ``UsageEvent``."""
    p = resolve_pricing(event.model, overrides=overrides)
    in_cost = (event.uncached_input_tokens * p.input_per_m) / 1_000_000.0
    cache_read_cost = (event.cache_read_tokens * p.cache_read_per_m) / 1_000_000.0
    cache_write_cost = (event.cache_write_tokens * p.cache_write_per_m) / 1_000_000.0
    out_cost = (event.output_tokens * p.output_per_m) / 1_000_000.0
    total = in_cost + cache_read_cost + cache_write_cost + out_cost
    savings = max(0.0, event.cache_read_tokens * (p.input_per_m - p.cache_read_per_m) / 1_000_000.0)
    return CostBreakdown(
        input_cost=in_cost,
        cache_read_cost=cache_read_cost,
        cache_write_cost=cache_write_cost,
        output_cost=out_cost,
        total_cost=total,
        cache_savings=savings,
    )
