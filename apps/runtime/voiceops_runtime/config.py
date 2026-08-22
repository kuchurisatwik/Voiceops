"""Runtime configuration + provider selection (ADR-0002, ADR-0005).

Providers are chosen by configuration, never hard-coded. Defaults to the mock
providers so the runtime works with no credentials; set the provider fields to
"sarvam" (and supply an API key) to use the real adapters.

Read from environment variables:
  VOICEOPS_STT_PROVIDER / _TTS_PROVIDER / _LLM_PROVIDER / _TELEPHONY_PROVIDER
      -> "mock" (default) | "sarvam" | ...
  SARVAM_API_KEY            -> Sarvam API subscription key
  SARVAM_BASE_URL           -> default https://api.sarvam.ai
  SARVAM_STT_MODEL          -> default "saarika:v2.5"
  SARVAM_TTS_MODEL          -> default "bulbul:v3"
  SARVAM_LLM_MODEL          -> default "sarvam-105b-conversations" (fast, direct)
  SARVAM_LLM_FALLBACK_MODEL -> default "sarvam-105b" (policy-gated reasoning)

Model names and defaults are configuration; confirm against current Sarvam docs
when wiring credentials and override via env as needed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from voiceops_runtime.providers import Language

# Map our internal language tags (ADR-0001) to Sarvam BCP-47 language codes.
BCP47_BY_LANGUAGE = {
    Language.TELUGU.value: "te-IN",
    Language.HINDI.value: "hi-IN",
    Language.INDIAN_ENGLISH.value: "en-IN",
}

# A safe default Bulbul v3 speaker per language (all valid bulbul:v3 speakers).
# Overridable per agent via the voice mapping (ADR-0001).
DEFAULT_SPEAKER_BY_LANGUAGE = {
    Language.TELUGU.value: "shubh",
    Language.HINDI.value: "shubh",
    Language.INDIAN_ENGLISH.value: "shubh",
}


@dataclass
class RuntimeConfig:
    stt_provider: str = "mock"
    tts_provider: str = "mock"
    llm_provider: str = "mock"
    telephony_provider: str = "mock"

    sarvam_api_key: str | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saarika:v2.5"
    sarvam_tts_model: str = "bulbul:v3"
    # Fast default: the conversational variant (direct, low-latency replies — no
    # heavy "reasoning" token burn). The full reasoning model sarvam-105b is used
    # only as a policy-gated fallback (ADR-0004).
    sarvam_llm_model: str = "sarvam-105b-conversations"
    sarvam_llm_fallback_model: str = "sarvam-105b"

    # Illustrative default provider rates are configured control-plane side
    # (provider_configs, ADR-0005); the runtime only reports usage.
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: dict | None = None) -> RuntimeConfig:
        e = env if env is not None else os.environ
        return cls(
            stt_provider=e.get("VOICEOPS_STT_PROVIDER", "mock"),
            tts_provider=e.get("VOICEOPS_TTS_PROVIDER", "mock"),
            llm_provider=e.get("VOICEOPS_LLM_PROVIDER", "mock"),
            telephony_provider=e.get("VOICEOPS_TELEPHONY_PROVIDER", "mock"),
            sarvam_api_key=e.get("SARVAM_API_KEY"),
            sarvam_base_url=e.get("SARVAM_BASE_URL", "https://api.sarvam.ai"),
            sarvam_stt_model=e.get("SARVAM_STT_MODEL", "saarika:v2.5"),
            sarvam_tts_model=e.get("SARVAM_TTS_MODEL", "bulbul:v3"),
            sarvam_llm_model=e.get("SARVAM_LLM_MODEL", "sarvam-105b-conversations"),
            sarvam_llm_fallback_model=e.get("SARVAM_LLM_FALLBACK_MODEL", "sarvam-105b"),
        )


class ProviderNotConfigured(RuntimeError):
    """Raised when a real provider is selected but its credentials are missing."""
