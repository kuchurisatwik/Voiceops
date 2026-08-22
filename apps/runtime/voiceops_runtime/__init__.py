"""VoiceOps realtime runtime (Phase 1 skeleton).

Owns only live call-session state and publishes durable events to the control
plane. All external providers (telephony, STT, LLM, TTS) sit behind Protocols so
they are swappable (decision Q-005). Mock providers let the full pipeline run
locally with no external credentials.
"""
