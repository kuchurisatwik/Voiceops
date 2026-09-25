"""Application configuration.

All settings are read from environment variables (prefixed ``APP_``). In staging
and production these are injected from AWS Secrets Manager; the code is identical
across environments. Secrets never live in source control.
"""
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The placeholder key that must never be used outside local development.
_INSECURE_DEFAULT_KEY = "insecure-dev-key-change-me"
_INSECURE_EVENT_SECRET = "insecure-dev-event-secret-change-me"
_INSECURE_RECORDING_SECRET = "insecure-dev-recording-secret-change-me"
# Minimum key length for HMAC-SHA256 (RFC 7518 §3.2 recommends >= 32 bytes).
_MIN_SECRET_BYTES = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    secret_key: str = _INSECURE_DEFAULT_KEY
    access_token_ttl_minutes: int = 60
    # Runtime connection: the NON-SUPERUSER app role, so RLS policies are enforced.
    database_url: str = "postgresql+psycopg2://voiceops_app:voiceops_app_local_dev@localhost:5432/voiceops"
    # Migration connection: the admin/owner role that creates schema (RLS is not
    # enforced for the owner during DDL). Falls back to database_url if unset.
    migration_database_url: str | None = None
    environment: str = "local"

    @property
    def effective_migration_url(self) -> str:
        return self.migration_database_url or self.database_url

    # JWT algorithm is fixed; not configurable via env to avoid downgrade risks.
    jwt_algorithm: str = "HS256"

    # Shared secret the realtime runtime uses to HMAC-sign durable call events
    # posted to /internal/events. In prod, from Secrets Manager.
    internal_event_secret: str = _INSECURE_EVENT_SECRET
    # Secret used to sign short-TTL recording download URLs (local provider).
    recording_url_secret: str = _INSECURE_RECORDING_SECRET
    # Addresses of the load balancers / proxies whose X-Forwarded-For is believed, as a comma list
    # of IPs or CIDRs ("10.0.0.0/8, 172.16.0.5"). Empty in a deployment means the header is
    # ignored and the connecting address is the client - anyone can write the header.
    trusted_proxies: str = ""
    # Ceilings on the public demo across ALL callers per day, so rotating addresses cannot drain
    # the paid speech credits (the per-address limits above cannot see that).
    demo_daily_create_cap: int = 200
    demo_daily_call_cap: int = 500
    # Default recording retention (decision Q-007).
    recording_retention_days: int = 90
    # Public base URL used when minting signed recording URLs.
    public_base_url: str = "http://localhost:8000"
    # Local directory recordings are written to + served from (dev/test). The
    # storage_key is resolved under this dir. Production uses object storage.
    recordings_dir: str = "recordings"
    # Optional Redis/Valkey URL for shared state (rate limits, replay cache,
    # toll-fraud counters). When unset, in-process backends are used — correct
    # for a single instance and tests; production sets this for multi-instance.
    redis_url: str | None = None

    # --- Provider rate card (INR) used when no tenant/platform pricing row exists ------------
    # Set these from the actual invoices (Sarvam usage page, LiveKit Cloud, telephony provider);
    # the cost shown per call and per minute is only as accurate as these numbers.
    pricing_stt_inr_per_hour: float | None = None
    pricing_tts_inr_per_10k_chars: float | None = None
    pricing_llm_inr_per_million_input_tokens: float | None = None
    pricing_llm_inr_per_million_output_tokens: float | None = None
    pricing_telephony_inr_per_minute: float | None = None
    pricing_infra_inr_per_minute: float | None = None
    pricing_tool_inr_per_invocation: float | None = None

    def pricing_overrides(self) -> dict[str, float]:
        """The APP_PRICING_* values that are set, keyed like PricingConfig fields."""
        prefix = "pricing_"
        return {name[len(prefix):]: float(value) for name, value in self.model_dump().items()
                if name.startswith(prefix) and value is not None}

    # --- Instant demo (public, unauthenticated) -----------------------------
    # Master switch for the self-serve demo endpoints + #/demo page.
    demo_enabled: bool = True
    demo_max_per_ip_per_hour: int = 5      # Req 7.1
    demo_ttl_hours: int = 24               # Req 9.1
    demo_max_call_seconds: int = 300       # Req 9.2
    demo_token_ttl_seconds: int = 300      # LiveKit access-token lifetime
    demo_agent_name: str = "voiceops-inbound"  # must match WorkerOptions(agent_name=...)
    demo_room_empty_timeout_seconds: int = 90
    # LiveKit server credentials. The control plane needs them ONLY to mint
    # room-scoped browser tokens for demo calls; unset = console-mode fallback.
    livekit_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: str | None = None

    @property
    def is_production_like(self) -> bool:
        """True for any deployed environment (anything other than local dev/test)."""
        return self.environment.lower() not in {"local", "test"}

    @model_validator(mode="after")
    def _reject_weak_secret_outside_local(self) -> "Settings":
        """CR-2 / G-2: refuse to boot in a deployed environment with a weak or
        default signing secret. A forgeable token would allow full cross-tenant
        compromise, so this fails closed rather than starting insecurely."""
        if self.is_production_like:
            if self.secret_key == _INSECURE_DEFAULT_KEY:
                raise ValueError(
                    "APP_SECRET_KEY is still the insecure default in a non-local "
                    "environment. Set a strong key (python -c \"import secrets; "
                    'print(secrets.token_urlsafe(48))").'
                )
            if len(self.secret_key.encode("utf-8")) < _MIN_SECRET_BYTES:
                raise ValueError(
                    f"APP_SECRET_KEY must be at least {_MIN_SECRET_BYTES} bytes in a "
                    "non-local environment (RFC 7518 §3.2)."
                )
            # The internal secret authorises the worker's tool calls - bookings and callbacks for
            # every tenant - and the recording secret signs download links. Both defaulted to
            # published values that nothing checked (production-readiness audit, 2026-09-24).
            for env_name, value, default in (
                ("APP_INTERNAL_EVENT_SECRET", self.internal_event_secret, _INSECURE_EVENT_SECRET),
                ("APP_RECORDING_URL_SECRET", self.recording_url_secret, _INSECURE_RECORDING_SECRET),
            ):
                if value == default or len(value.encode("utf-8")) < _MIN_SECRET_BYTES:
                    raise ValueError(
                        f"{env_name} must be set to a strong value (at least {_MIN_SECRET_BYTES} "
                        "bytes) in a non-local environment; it is the default or too short."
                    )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
