"""Provider factory — selects mock vs real adapters by configuration (ADR-0002).

Business logic depends only on the streaming Protocols; this factory is the one
place that maps a ``RuntimeConfig`` to concrete providers. Default is the mock
providers (no credentials needed); "sarvam" selects the real adapters.
"""
from __future__ import annotations

from voiceops_runtime.config import RuntimeConfig
from voiceops_runtime.providers import (
    LLMProvider,
    MockLLM,
    MockTelephony,
    MockTTS,
    STTProvider,
    TelephonyProvider,
    TTSProvider,
)

_UNKNOWN = "Unknown {kind} provider: {name!r} (expected 'mock' or 'sarvam')."


def make_stt(config: RuntimeConfig, *, scripted_turns=None) -> STTProvider:
    if config.stt_provider == "mock":
        from voiceops_runtime.providers import MockSTT

        return MockSTT(scripted_turns or [])
    if config.stt_provider == "sarvam":
        from voiceops_runtime.adapters.sarvam import SarvamSTT

        return SarvamSTT(
            api_key=config.sarvam_api_key,
            base_url=config.sarvam_base_url,
            model=config.sarvam_stt_model,
        )
    raise ValueError(_UNKNOWN.format(kind="STT", name=config.stt_provider))


def make_llm(config: RuntimeConfig) -> LLMProvider:
    if config.llm_provider == "mock":
        return MockLLM()
    if config.llm_provider == "sarvam":
        from voiceops_runtime.adapters.sarvam import SarvamLLM

        return SarvamLLM(
            api_key=config.sarvam_api_key,
            base_url=config.sarvam_base_url,
            model=config.sarvam_llm_model,
        )
    raise ValueError(_UNKNOWN.format(kind="LLM", name=config.llm_provider))


def make_tts(config: RuntimeConfig) -> TTSProvider:
    if config.tts_provider == "mock":
        return MockTTS()
    if config.tts_provider == "sarvam":
        from voiceops_runtime.adapters.sarvam import SarvamTTS

        return SarvamTTS(
            api_key=config.sarvam_api_key,
            base_url=config.sarvam_base_url,
            model=config.sarvam_tts_model,
        )
    raise ValueError(_UNKNOWN.format(kind="TTS", name=config.tts_provider))


def make_telephony(config: RuntimeConfig, *, env: dict | None = None) -> TelephonyProvider:
    if config.telephony_provider == "mock":
        return MockTelephony()
    if config.telephony_provider == "livekit":
        import os

        from voiceops_runtime.adapters.telephony import LiveKitTelephony

        e = env if env is not None else os.environ
        return LiveKitTelephony(
            livekit_url=e.get("LIVEKIT_URL"),
            api_key=e.get("LIVEKIT_API_KEY"),
            api_secret=e.get("LIVEKIT_API_SECRET"),
        )
    raise ValueError(_UNKNOWN.format(kind="telephony", name=config.telephony_provider))
