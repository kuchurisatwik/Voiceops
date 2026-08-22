"""Cost simulator (R4, ADR-0003).

Turns a call scenario (duration, speech ratio, STT seconds, TTS characters, LLM
tokens, telephony rate, tool calls, fallback usage) into an INR breakdown:
per-component cost, total, INR/minute, and each component's share. It reuses the
production ``ProviderCostCalculator`` + configured rates (ADR-0005), so simulated
numbers reconcile with real accounting.

Required validation scenarios (roadmap R4): 1/3/5/10-minute calls across Telugu,
Hindi, Indian English, and mixed-language. The per-language usage below is
*illustrative* input (tune per real telemetry); the simulator is the tool.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.cost import ProviderCostCalculator, UsageAccumulator
from app.pricing import DEFAULT_PRICING, PricingConfig


@dataclass(frozen=True)
class CallScenario:
    name: str
    minutes: float
    stt_seconds: float
    tts_characters: int
    llm_input_tokens: int
    llm_output_tokens: int
    tool_invocations: int = 0
    # Fallback (stronger model) usage is folded into llm tokens by the caller;
    # this flag is recorded for reporting only.
    used_fallback: bool = False


def simulate(scenario: CallScenario, pricing: PricingConfig | None = None) -> dict:
    """Return the INR breakdown + per-minute + component shares for a scenario."""
    calc = ProviderCostCalculator(pricing or DEFAULT_PRICING)
    state = UsageAccumulator(
        stt_seconds=scenario.stt_seconds,
        tts_characters=scenario.tts_characters,
        llm_input_tokens=scenario.llm_input_tokens,
        llm_output_tokens=scenario.llm_output_tokens,
        telephony_minutes=scenario.minutes,
        infra_minutes=scenario.minutes,
        tool_invocations=scenario.tool_invocations,
    ).price(calc)

    breakdown = state.as_dict()
    total = breakdown["total_estimated_cost"]
    per_minute = state.cost_per_minute(scenario.minutes)
    shares = {
        k: (round(v / total * 100, 1) if total else 0.0)
        for k, v in breakdown.items()
        if k != "total_estimated_cost"
    }
    return {
        "name": scenario.name,
        "minutes": scenario.minutes,
        "breakdown_inr": breakdown,
        "cost_per_minute_inr": per_minute,
        "component_share_pct": shares,
        "used_fallback": scenario.used_fallback,
    }


# --- Scenario matrix (illustrative per-minute usage; tune per telemetry) -----

# Per connected minute, for a well-routed call (LLM used sparingly, short replies).
_PER_MIN = {
    # language: (tts_chars, llm_in_tokens, llm_out_tokens)
    "te": (480, 1400, 110),
    "hi": (450, 1400, 110),
    "en-IN": (500, 1500, 120),
    "mixed": (520, 1600, 130),
}
_STT_SECONDS_PER_MIN = 60.0
_TOOLS_PER_MIN = 0.3


def scenario_matrix() -> list[CallScenario]:
    """The required 1/3/5/10-min × {te, hi, en-IN, mixed} scenarios."""
    scenarios: list[CallScenario] = []
    for minutes in (1, 3, 5, 10):
        for lang, (tts_pm, in_pm, out_pm) in _PER_MIN.items():
            scenarios.append(
                CallScenario(
                    name=f"{minutes}min-{lang}",
                    minutes=minutes,
                    stt_seconds=_STT_SECONDS_PER_MIN * minutes,
                    tts_characters=int(tts_pm * minutes),
                    llm_input_tokens=int(in_pm * minutes),
                    llm_output_tokens=int(out_pm * minutes),
                    tool_invocations=int(round(_TOOLS_PER_MIN * minutes)),
                )
            )
    return scenarios


def run_matrix(pricing: PricingConfig | None = None) -> list[dict]:
    return [simulate(s, pricing) for s in scenario_matrix()]
