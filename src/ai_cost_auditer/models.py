"""Domain models for token usage events, pricing rules, and cost breakdowns."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UsageEvent:
    """Normalized, privacy-safe token metering event (zero prompt/code content)."""

    event_id: str
    agent: str
    session_id: str
    project: str
    model: str
    timestamp: str
    uncached_input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    reasoning_tokens: int = 0
    latency_ms: float | None = None
    source_file: str = ""

    @property
    def total_input_tokens(self) -> int:
        return self.uncached_input_tokens + self.cache_read_tokens + self.cache_write_tokens

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.output_tokens


@dataclass(frozen=True)
class ModelPricing:
    """USD per 1M tokens pricing schedule for a model (with optional long-context tier)."""

    input_per_m: float
    cache_read_per_m: float
    cache_write_per_m: float
    output_per_m: float
    long_context_threshold: int | None = None
    long_input_per_m: float | None = None
    long_cache_read_per_m: float | None = None
    long_cache_write_per_m: float | None = None
    long_output_per_m: float | None = None


@dataclass(frozen=True)
class CostBreakdown:
    """Calculated equivalent API cost and prompt-cache savings in USD."""

    input_cost: float
    cache_read_cost: float
    cache_write_cost: float
    output_cost: float
    total_cost: float
    cache_savings: float
