"""Pricing-as-config persistence and resolution (ADR-0005).

Verifies the resolution order: per-tenant override → platform default → code
default. Runs on SQLite (RLS is a Postgres-only backstop; the resolution logic
is application-level and DB-agnostic).
"""
from datetime import UTC, datetime, timedelta

from app.pricing import DEFAULT_PRICING, PricingConfig
from app.pricing_repo import load_pricing, save_pricing


def test_falls_back_to_code_default_when_empty(db_session):
    pricing = load_pricing(db_session, organization_id="org-1")
    assert pricing == DEFAULT_PRICING


def test_platform_default_used_when_no_tenant_override(db_session):
    save_pricing(db_session, PricingConfig(stt_inr_per_hour=25.0), organization_id=None)
    pricing = load_pricing(db_session, organization_id="org-1")
    assert pricing.stt_inr_per_hour == 25.0


def test_tenant_override_beats_platform_default(db_session):
    save_pricing(db_session, PricingConfig(stt_inr_per_hour=25.0), organization_id=None)
    save_pricing(db_session, PricingConfig(stt_inr_per_hour=18.0), organization_id="org-1")

    assert load_pricing(db_session, "org-1").stt_inr_per_hour == 18.0
    # A different tenant still gets the platform default.
    assert load_pricing(db_session, "org-2").stt_inr_per_hour == 25.0


def test_expired_rate_is_ignored(db_session):
    row = save_pricing(db_session, PricingConfig(stt_inr_per_hour=99.0), organization_id="org-1")
    row.effective_to = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()

    # Expired override is skipped → falls back to code default.
    assert load_pricing(db_session, "org-1") == DEFAULT_PRICING


def test_round_trip_serialization_preserves_rates(db_session):
    original = PricingConfig(
        stt_inr_per_hour=12.5,
        tts_inr_per_10k_chars=22.0,
        llm_inr_per_million_input_tokens=15.0,
        llm_inr_per_million_output_tokens=40.0,
        telephony_inr_per_minute=0.75,
        infra_inr_per_minute=0.25,
        tool_inr_per_invocation=0.1,
    )
    save_pricing(db_session, original, organization_id="org-9")
    assert load_pricing(db_session, "org-9") == original


def test_from_dict_ignores_unknown_and_keeps_defaults():
    cfg = PricingConfig.from_dict({"stt_inr_per_hour": 7.0, "unknown_rate": 123.0})
    assert cfg.stt_inr_per_hour == 7.0
    # Missing keys keep the code default.
    assert cfg.tts_inr_per_10k_chars == DEFAULT_PRICING.tts_inr_per_10k_chars
