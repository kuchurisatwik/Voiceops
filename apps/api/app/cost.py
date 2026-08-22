"""Cost runtime — usage → INR, and live per-call cost state (ADR-0003, ADR-0005).

This module is deliberately **pure and side-effect free** so it is trivially
unit-testable and safe to run alongside the audio hot path (ADR-0006): it never
does I/O, never blocks, and never talks to a provider or database.

- ``ProviderCostCalculator`` converts measured usage into INR using a
  ``PricingConfig`` (configuration, never hard-coded — ADR-0005).
- ``CallCostState`` holds the live per-call breakdown by component and the
  running total the budget policy acts on (ADR-0003).

Component fields tracked (ADR-0003): telephony_cost, stt_cost, tts_cost,
llm_input_cost, llm_output_cost, tool_cost, infra_allocation, total_estimated_cost.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.pricing import (
    DEFAULT_PRICING,
    SECONDS_PER_HOUR,
    TOKENS_PER_MILLION,
    TTS_CHAR_BLOCK,
    PricingConfig,
)

# INR is tracked to 4 decimal places (fractional paise) to avoid rounding drift
# when many small usage increments accumulate over a call.
_ROUND = 4


def _round(amount: float) -> float:
    return round(amount, _ROUND)


class ProviderCostCalculator:
    """Pure converter from measured usage to INR at configured rates.

    A calculator is bound to one ``PricingConfig``. Historical accuracy (ADR-0005)
    is preserved by constructing a calculator with the rate set that applied at
    the time of the usage.
    """

    def __init__(self, pricing: PricingConfig | None = None) -> None:
        self.pricing = pricing or DEFAULT_PRICING

    def stt_cost(self, seconds: float) -> float:
        return _round(seconds / SECONDS_PER_HOUR * self.pricing.stt_inr_per_hour)

    def tts_cost(self, characters: int) -> float:
        return _round(characters / TTS_CHAR_BLOCK * self.pricing.tts_inr_per_10k_chars)

    def llm_input_cost(self, tokens: int) -> float:
        return _round(tokens / TOKENS_PER_MILLION * self.pricing.llm_inr_per_million_input_tokens)

    def llm_output_cost(self, tokens: int) -> float:
        return _round(tokens / TOKENS_PER_MILLION * self.pricing.llm_inr_per_million_output_tokens)

    def telephony_cost(self, minutes: float) -> float:
        return _round(minutes * self.pricing.telephony_inr_per_minute)

    def infra_cost(self, minutes: float) -> float:
        return _round(minutes * self.pricing.infra_inr_per_minute)

    def tool_cost(self, invocations: int) -> float:
        return _round(invocations * self.pricing.tool_inr_per_invocation)


@dataclass
class CallCostState:
    """Live per-call estimated cost, broken down by component (ADR-0003).

    Costs accumulate as usage accrues during a call. ``total_estimated_cost`` is
    the number the budget policy (added in a later increment) acts on.
    """

    telephony_cost: float = 0.0
    stt_cost: float = 0.0
    tts_cost: float = 0.0
    llm_input_cost: float = 0.0
    llm_output_cost: float = 0.0
    tool_cost: float = 0.0
    infra_allocation: float = 0.0

    @property
    def total_estimated_cost(self) -> float:
        return _round(
            self.telephony_cost
            + self.stt_cost
            + self.tts_cost
            + self.llm_input_cost
            + self.llm_output_cost
            + self.tool_cost
            + self.infra_allocation
        )

    def cost_per_minute(self, connected_minutes: float) -> float:
        """INR per connected minute — the unit the cost target is expressed in."""
        if connected_minutes <= 0:
            return 0.0
        return _round(self.total_estimated_cost / connected_minutes)

    def as_dict(self) -> dict[str, float]:
        return {
            "telephony_cost": self.telephony_cost,
            "stt_cost": self.stt_cost,
            "tts_cost": self.tts_cost,
            "llm_input_cost": self.llm_input_cost,
            "llm_output_cost": self.llm_output_cost,
            "tool_cost": self.tool_cost,
            "infra_allocation": self.infra_allocation,
            "total_estimated_cost": self.total_estimated_cost,
        }


@dataclass
class UsageAccumulator:
    """Accumulates raw measured usage for a call, independent of price.

    Kept separate from money so usage is a durable fact (recorded as
    ``usage_events``) and cost is derived from it at the configured rate
    (ADR-0005). Priced into a ``CallCostState`` via ``price``.
    """

    stt_seconds: float = 0.0
    tts_characters: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    telephony_minutes: float = 0.0
    infra_minutes: float = 0.0
    tool_invocations: int = 0

    def price(self, calc: ProviderCostCalculator) -> CallCostState:
        """Derive a priced cost state from accumulated usage."""
        return CallCostState(
            telephony_cost=calc.telephony_cost(self.telephony_minutes),
            stt_cost=calc.stt_cost(self.stt_seconds),
            tts_cost=calc.tts_cost(self.tts_characters),
            llm_input_cost=calc.llm_input_cost(self.llm_input_tokens),
            llm_output_cost=calc.llm_output_cost(self.llm_output_tokens),
            tool_cost=calc.tool_cost(self.tool_invocations),
            infra_allocation=calc.infra_cost(self.infra_minutes),
        )
