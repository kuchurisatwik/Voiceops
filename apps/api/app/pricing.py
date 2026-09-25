"""Provider pricing as configuration (ADR-0005).

Prices change, so they are **never** hard-coded as permanent business
assumptions. They live here as configurable defaults and, in production, in the
``provider_configs`` table (per tenant, with rate history). All money is INR.

The published Sarvam rates below are treated as *illustrative configuration
values*, not constants baked into business logic. A `ProviderCostCalculator`
(see ``app.cost``) reads a ``PricingConfig`` and converts measured usage to INR.

Units, chosen to match how providers publish rates:
- STT:            INR per hour of audio
- TTS:            INR per 10,000 characters
- LLM input:      INR per 1,000,000 input tokens
- LLM output:     INR per 1,000,000 output tokens
- Telephony:      INR per connected minute
- Tool:           INR per invocation
- Infra:          INR per connected minute (allocated)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace

# --- Unit divisors (usage → billable unit) ---------------------------------
SECONDS_PER_HOUR = 3600
TTS_CHAR_BLOCK = 10_000
TOKENS_PER_MILLION = 1_000_000


@dataclass(frozen=True)
class PricingConfig:
    """A complete set of INR rates for one pricing context.

    Frozen so a rate set is an immutable value: a call references the rates that
    applied at the time, and rate changes create a new config rather than
    mutating a shared one (supports historical accuracy per ADR-0005).
    """

    # Verified against Sarvam's published pricing page on 2026-09-13.
    # Speech-to-text: INR 30/hour, billed per second and rounded up per request.
    stt_inr_per_hour: float = 30.0
    # Text-to-speech, bulbul:v3: INR 30 per 10,000 characters, rounded up per request.
    # (bulbul:v2 is half that, but v3 is what the worker runs.)
    tts_inr_per_10k_chars: float = 30.0
    # Sarvam 105B / 105B Chat: INR 29.28 in, INR 73.2 out per 1M tokens. These were previously
    # 4.0 and 16.0, which understated the model by 7.3x and 4.6x - the figures predated Sarvam's
    # current published rates. The worker runs sarvam-105b-conversations, billed at the 105B rate.
    # Sarvam also publishes a 25-65% discount for cached input that is deliberately NOT modelled:
    # counting a discount we have not confirmed we receive would understate cost again.
    llm_inr_per_million_input_tokens: float = 29.28
    llm_inr_per_million_output_tokens: float = 73.2
    # Telephony and infra are provider/region dependent. Defaults (2026-09): an Indian inbound
    # SIP trunk minute ~INR 1.0; "infra" = LiveKit Cloud agent-session minute (~$0.01) plus the
    # worker's own compute, ~INR 0.85 (USD 0.01 at 85 INR). Override per deployment with APP_PRICING_* or per tenant.
    telephony_inr_per_minute: float = 1.0
    infra_inr_per_minute: float = 0.85
    # Zero by default, because the built-in tools cost us nothing per call: booking, lookup and
    # record write to our own database, and a webhook calls the tenant's own endpoint. The 0.2
    # that stood here was an unfounded placeholder that put ~INR 0.06/min of imaginary cost on
    # every dashboard. A tenant whose tool calls a metered third-party API should set a real rate
    # per tenant (provider_configs) or per deployment (APP_PRICING_TOOL_INR_PER_INVOCATION).
    tool_inr_per_invocation: float = 0.0

    def with_overrides(self, **overrides: float) -> PricingConfig:
        """Return a new config with some rates overridden (per-tenant rates)."""
        return replace(self, **overrides)

    def to_dict(self) -> dict[str, float]:
        """Serialize to a plain dict (for storage in provider_configs)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> PricingConfig:
        """Build from a stored dict, ignoring unknown keys and keeping defaults
        for any missing keys (forward/backward compatible rate sets)."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: float(v) for k, v in data.items() if k in known})


# The platform-default rate set. Per-tenant configs override this at runtime by
# loading from ``provider_configs``; this is only the fallback default.
DEFAULT_PRICING = PricingConfig()
