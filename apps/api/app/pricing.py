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

    # Illustrative Sarvam defaults (configuration, not permanent assumptions).
    stt_inr_per_hour: float = 30.0
    tts_inr_per_10k_chars: float = 30.0
    # LLM defaults reflect current published Sarvam chat rates (105b family:
    # ~INR 4 input / ~INR 16 output per 1M). The fast default model is
    # sarvam-105b-conversations; sarvam-105b is the policy-gated reasoning
    # fallback. Per-tenant/model overrides apply (ADR-0005).
    llm_inr_per_million_input_tokens: float = 4.0
    llm_inr_per_million_output_tokens: float = 16.0
    # Telephony and infra are provider/region dependent. Defaults (2026-09): an Indian inbound
    # SIP trunk minute ~INR 1.0; "infra" = LiveKit Cloud agent-session minute (~$0.01) plus the
    # worker's own compute, ~INR 0.85 (USD 0.01 at 85 INR). Override per deployment with APP_PRICING_* or per tenant.
    telephony_inr_per_minute: float = 1.0
    infra_inr_per_minute: float = 0.85
    tool_inr_per_invocation: float = 0.2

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
