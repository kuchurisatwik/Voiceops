"""Cost simulator (R4, ADR-0003)."""
from app.cost_sim import CallScenario, run_matrix, scenario_matrix, simulate
from app.pricing import DEFAULT_PRICING


def test_breakdown_sums_to_total_and_shares_to_100():
    s = CallScenario(name="t", minutes=3, stt_seconds=180, tts_characters=1500,
                     llm_input_tokens=3200, llm_output_tokens=240, tool_invocations=1)
    r = simulate(s)
    b = r["breakdown_inr"]
    parts = sum(v for k, v in b.items() if k != "total_estimated_cost")
    assert abs(parts - b["total_estimated_cost"]) < 1e-6
    assert abs(sum(r["component_share_pct"].values()) - 100.0) < 0.5  # rounding tolerance


def test_matrix_covers_required_scenarios():
    names = {s.name for s in scenario_matrix()}
    for minutes in (1, 3, 5, 10):
        for lang in ("te", "hi", "en-IN", "mixed"):
            assert f"{minutes}min-{lang}" in names
    assert len(names) == 16  # 4 durations × 4 languages


def test_well_routed_calls_stay_within_target_band():
    # Every scenario in the matrix models a well-routed call; cost/min must sit
    # within the ADR-0003 target band (<= ~4/min, comfortably under the 5 ceiling).
    for r in run_matrix():
        assert r["cost_per_minute_inr"] <= 4.0, f"{r['name']} = {r['cost_per_minute_inr']}/min"


def test_llm_heavy_scenario_costs_more_than_frugal():
    frugal = simulate(CallScenario("frugal", 3, 180, 1500, 3000, 200, 1))
    heavy = simulate(CallScenario("heavy", 3, 180, 6000, 300000, 30000, 1))
    assert heavy["breakdown_inr"]["total_estimated_cost"] > frugal["breakdown_inr"]["total_estimated_cost"]


def test_simulator_uses_configured_rates():
    # A per-tenant rate change flows through the simulator (ADR-0005).
    cheap = DEFAULT_PRICING.with_overrides(tts_inr_per_10k_chars=0.0)
    s = CallScenario("t", 1, 60, 10000, 0, 0, 0)
    assert simulate(s, cheap)["breakdown_inr"]["tts_cost"] == 0.0
    assert simulate(s)["breakdown_inr"]["tts_cost"] > 0.0
