"""Cost estimates must reflect what the providers bill (connected STT audio, all model tokens)."""
from __future__ import annotations

from app.pricing import PricingConfig
from app.services.call_service import billable_usage, cost_breakdown

USAGE = {"stt_seconds": 8.4, "stt_connected_seconds": 84.3, "tts_characters": 270, "llm_input_tokens": 0,
         "llm_output_tokens": 0, "llm_prompt_chars": 2600, "llm_completion_chars": 80, "telephony_minutes": 1.405,
         "infra_minutes": 1.405, "tool_invocations": 1, "knowledge_lookups": 5}


def test_stt_is_billed_on_connected_audio_and_tokens_are_estimated_when_missing():
    acc = billable_usage(USAGE)
    assert acc.stt_seconds == 84.3
    assert acc.llm_input_tokens == 650 and acc.llm_output_tokens == 20
    assert acc.tool_invocations == 1
    # A reported token count wins over the estimate when it is larger.
    acc = billable_usage({**USAGE, "llm_input_tokens": 900})
    assert acc.llm_input_tokens == 900


def test_breakdown_totals_match_components_and_per_minute(db_session):
    out = cost_breakdown(db_session, "org-cost", USAGE)
    comps = out["components"]
    assert round(sum(v for k, v in comps.items() if k != "total_estimated_cost"), 2) == round(out["total_inr"], 2)
    assert out["per_minute_inr"] == round(out["total_inr"] / 1.405, 4) or abs(
        out["per_minute_inr"] - out["total_inr"] / 1.405) < 0.01
    rates = PricingConfig.from_dict(out["rates"])
    # STT priced on the full streamed audio, not the 8.4 s of transcribed segments.
    assert abs(comps["stt_cost"] - 84.3 / 3600 * rates.stt_inr_per_hour) < 0.001
    assert out["quantities"]["stt_seconds"] == 84.3


def test_env_rate_overrides_apply(db_session, monkeypatch):
    from app import config as app_config
    from app.pricing_repo import default_pricing

    monkeypatch.setenv("APP_PRICING_TELEPHONY_INR_PER_MINUTE", "1.5")
    monkeypatch.setenv("APP_PRICING_INFRA_INR_PER_MINUTE", "1.1")
    app_config.get_settings.cache_clear()
    try:
        pricing = default_pricing()
        assert pricing.telephony_inr_per_minute == 1.5 and pricing.infra_inr_per_minute == 1.1
        assert pricing.stt_inr_per_hour == PricingConfig().stt_inr_per_hour  # untouched rates keep defaults
    finally:
        app_config.get_settings.cache_clear()


def test_call_cost_endpoint_explains_the_estimate(client):
    from tests.conftest import auth_header, signup
    from tests.test_phase1_calls import _call_event, _post_event

    account = signup(client, "cost-owner@example.com", "Cost Clinic")
    org = account["organization_id"]
    call_id = "call-cost-1"
    assert _post_event(client, _call_event(org, call_id, "call.started")).status_code == 202
    assert _post_event(client, _call_event(org, call_id, "call.ended", status="completed", outcome="handled",
                                           duration_ms=84300, usage=USAGE)).status_code == 202
    resp = client.get(f"/v1/calls/{call_id}/cost", headers=auth_header(account["access_token"]))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["quantities"]["stt_seconds"] == 84.3 and body["components"]["telephony_cost"] > 0
    assert body["total_inr"] > 2.5  # a 1.4 minute call is not INR 1.42/min territory
    # The stored estimate on the call itself uses the same metering.
    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(account["access_token"])).json()
    assert abs(call["cost_estimate"] - body["total_inr"]) < 0.01


# --- the dashboard's per-minute chart ----------------------------------------
# Rates verified against Sarvam's published pricing on 2026-09-13. These tests exist so a future
# rate edit has to be deliberate: they encode the published figures, not whatever the code says.

def test_published_sarvam_rates_are_what_we_charge_ourselves():
    from app.pricing import DEFAULT_PRICING as P

    assert P.stt_inr_per_hour == 30.0                    # INR 30/hour, billed per second
    assert P.tts_inr_per_10k_chars == 30.0               # bulbul:v3, INR 30 per 10k characters
    assert P.llm_inr_per_million_input_tokens == 29.28   # Sarvam 105B in
    assert P.llm_inr_per_million_output_tokens == 73.2   # Sarvam 105B out


def test_built_in_tools_are_not_charged_for():
    """They write to our own database; a per-invocation fee here was imaginary cost on the chart."""
    from app.pricing import DEFAULT_PRICING

    assert DEFAULT_PRICING.tool_inr_per_invocation == 0.0


def test_the_chart_reports_each_service_separately(db_session):
    """Transcription and synthesis are bought separately and must not be merged into one row."""
    from app.business_metrics import spend_breakdown
    from app.models import Agent, Call, Organization

    org = Organization(name="Chart Co")
    db_session.add(org)
    db_session.flush()
    agent = Agent(organization_id=org.id, name="Desk", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    call = Call(id="chart-call-1", organization_id=org.id, agent_id=agent.id, direction="inbound",
                status="completed", outcome="handled", duration_ms=60_000)
    db_session.add(call)
    db_session.flush()

    usage = {"stt_connected_seconds": 60, "tts_characters": 1000, "llm_input_tokens": 1000,
             "llm_output_tokens": 100, "telephony_minutes": 1.0, "infra_minutes": 1.0,
             "tool_invocations": 2}
    out = spend_breakdown(db_session, org.id, [call], {call.id: usage})
    per_min = out["per_minute"]

    assert "speech" not in per_min, "transcription and synthesis must be reported apart"
    assert set(per_min) == {"telephony", "stt", "tts", "model", "tools", "platform"}
    # One minute of audio at INR 30/hour, 1000 characters at INR 30/10k.
    assert per_min["stt"] == 0.5 and per_min["tts"] == 3.0
    # 1000 in at 29.28/M + 100 out at 73.2/M = 0.0366 -> 0.04 at paise precision.
    assert per_min["model"] == 0.04
    assert per_min["tools"] == 0.0
    assert out["excluding_telephony_per_minute"] == round(0.5 + 3.0 + 0.0366 + 0.85, 2)
