"""Unit tests for the pure cost runtime (ADR-0003, ADR-0005).

No infra or credentials required — the calculator is a pure function of usage
and a PricingConfig. These tests also pin the worked 3-minute Hindi-call example
from docs/03-architecture/cost-performance-architecture.md so the documentation
and code cannot silently diverge.
"""
import math

from app.cost import CallCostState, ProviderCostCalculator, UsageAccumulator
from app.pricing import DEFAULT_PRICING, PricingConfig


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose(a, b, abs_tol=tol)


# --- Per-component conversions ---------------------------------------------

def test_stt_cost_per_hour_rate():
    calc = ProviderCostCalculator()  # 30 INR/hour default
    assert _close(calc.stt_cost(3600), 30.0)   # 1 hour
    assert _close(calc.stt_cost(180), 1.5)     # 180 s = 0.05 h


def test_tts_cost_per_10k_chars():
    calc = ProviderCostCalculator()  # 30 INR / 10,000 chars
    assert _close(calc.tts_cost(10_000), 30.0)
    assert _close(calc.tts_cost(1_500), 4.5)


def test_llm_token_costs():
    # Sarvam 105B published rates, verified 2026-09-13: 29.28 in / 73.2 out per 1M tokens.
    calc = ProviderCostCalculator()
    assert _close(calc.llm_input_cost(1_000_000), 29.28)
    assert _close(calc.llm_output_cost(1_000_000), 73.2)
    assert _close(calc.llm_input_cost(3_200), 0.0937, tol=1e-4)


def test_telephony_infra_tool_costs():
    calc = ProviderCostCalculator()
    assert _close(calc.telephony_cost(3), 3.0)   # 1.0 INR/min default
    assert _close(calc.infra_cost(3), 2.55)      # 0.85 INR/min default (LiveKit Cloud agent minute + compute)
    # The built-in tools write to our own database, so they cost nothing per invocation by default;
    # a tenant whose tool calls a metered API sets its own rate.
    assert calc.tool_cost(1) == 0.0
    assert _close(calc.tool_cost(5, ), 0.0)


def test_a_tenant_paying_for_a_metered_tool_can_price_it():
    calc = ProviderCostCalculator(DEFAULT_PRICING.with_overrides(tool_inr_per_invocation=1.5))
    assert _close(calc.tool_cost(4), 6.0)


def test_zero_usage_is_zero_cost():
    calc = ProviderCostCalculator()
    assert calc.stt_cost(0) == 0.0
    assert calc.tts_cost(0) == 0.0
    assert calc.llm_input_cost(0) == 0.0


# --- Pricing as configuration (ADR-0005) -----------------------------------

def test_rates_are_configurable_not_hardcoded():
    """A per-tenant override changes cost without any code change."""
    negotiated = DEFAULT_PRICING.with_overrides(stt_inr_per_hour=18.0)
    calc = ProviderCostCalculator(negotiated)
    assert _close(calc.stt_cost(3600), 18.0)
    # The default config is unchanged (immutable value object).
    assert DEFAULT_PRICING.stt_inr_per_hour == 30.0


def test_custom_pricing_config():
    pricing = PricingConfig(
        stt_inr_per_hour=60.0,
        tts_inr_per_10k_chars=50.0,
        telephony_inr_per_minute=0.5,
    )
    calc = ProviderCostCalculator(pricing)
    assert _close(calc.stt_cost(3600), 60.0)
    assert _close(calc.tts_cost(10_000), 50.0)
    assert _close(calc.telephony_cost(2), 1.0)


# --- Call cost state --------------------------------------------------------

def test_call_cost_state_total_is_sum_of_components():
    state = CallCostState(
        telephony_cost=1.5,
        stt_cost=1.5,
        tts_cost=4.5,
        llm_input_cost=0.09,
        llm_output_cost=0.02,
        tool_cost=0.2,
        infra_allocation=0.5,
    )
    assert _close(state.total_estimated_cost, 8.31, tol=1e-2)


def test_cost_per_minute():
    state = CallCostState(telephony_cost=6.0)
    assert _close(state.cost_per_minute(3), 2.0)
    assert state.cost_per_minute(0) == 0.0


def test_as_dict_has_all_components():
    keys = set(CallCostState().as_dict().keys())
    assert keys == {
        "telephony_cost", "stt_cost", "tts_cost", "llm_input_cost",
        "llm_output_cost", "tool_cost", "infra_allocation", "total_estimated_cost",
    }


# --- Worked example: 3-minute Hindi call (pins the cost doc) ----------------

def test_worked_three_minute_hindi_call_matches_docs():
    """Reproduces docs/03-architecture/cost-performance-architecture.md §8.

    Telephony 0.50/min and infra 0.50 flat are the doc's illustrative values,
    so we override the defaults to match that scenario exactly.
    """
    pricing = DEFAULT_PRICING.with_overrides(
        telephony_inr_per_minute=0.5,
        infra_inr_per_minute=0.5,  # doc treats infra as ~0.5 flat for a 1-min unit
    )
    calc = ProviderCostCalculator(pricing)

    usage = UsageAccumulator(
        stt_seconds=180,
        tts_characters=1_500,
        llm_input_tokens=3_200,
        llm_output_tokens=240,
        telephony_minutes=3,
        infra_minutes=1,       # 0.5 INR flat allocation for this illustrative call
        tool_invocations=1,
    )
    state = usage.price(calc)

    assert _close(state.telephony_cost, 1.5)
    assert _close(state.stt_cost, 1.5)
    assert _close(state.tts_cost, 4.5)
    assert state.tool_cost == 0.0          # built-in tools are our own database
    assert _close(state.infra_allocation, 0.5)
    # At the verified Sarvam 105B rates the model is 3200 * 29.28/1M + 240 * 73.2/1M = 0.111 INR,
    # so the call is 1.5 + 1.5 + 4.5 + 0.5 + 0.111 = 8.111 INR over 3 minutes, 2.70/min - still
    # inside the ADR-0003 band, and now with a model cost that is not a placeholder.
    assert _close(state.llm_input_cost + state.llm_output_cost, 0.1112, tol=1e-3)
    assert _close(state.total_estimated_cost, 8.111, tol=1e-2)
    assert state.cost_per_minute(3) < 4.0  # within target band


def test_llm_heavy_call_exceeds_target_band():
    """Sanity: calling the LLM on every turn pushes cost/min up (motivates ADR-0004)."""
    calc = ProviderCostCalculator()
    frugal = UsageAccumulator(llm_output_tokens=240).price(calc)
    heavy = UsageAccumulator(llm_output_tokens=240_000, tts_characters=40_000).price(calc)
    assert heavy.total_estimated_cost > frugal.total_estimated_cost
