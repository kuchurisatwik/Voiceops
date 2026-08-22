# ADR-0002: Provider stack — Sarvam STT / Bulbul v3 TTS / Sarvam LLM

- **Status:** Accepted
- **Date:** 2026-08-22
- **Supersedes:** PRD v0.1 decision Q-005 (Deepgram Flux / GPT-4.1 mini / Cartesia)

## Context

ADR-0001 commits the product to Telugu, Hindi, Indian English, and code-switching.
The original provider choices (Deepgram/GPT-4.1 mini/Cartesia) were selected for
an English-only launch and are not the strongest fit for Indian-language speech.
Sarvam provides STT, TTS (Bulbul v3), and an LLM tuned for Indian languages, and
its published pricing is favourable for the cost target in ADR-0003.

## Decision

Primary providers for the first release:

- **STT:** Sarvam (streaming).
- **TTS:** Sarvam Bulbul v3 (streaming, telephony audio formats, per-language voices, pace control).
- **LLM:** `sarvam-105b-conversations` as the fast, low-latency, conversational
  default (direct replies, no heavy reasoning-token burn), behind the LLMProvider
  abstraction. The full `sarvam-105b` reasoning model is used only as a
  policy-gated fallback when routing policy permits (ADR-0004). The older
  `sarvam-m` and `sarvam-30b` are deprecated and rejected by the Chat Completions
  API, so they are not used.
- **Realtime runtime:** LiveKit Agents.
- **Telephony:** provider abstraction supporting SIP + at least one managed India-capable provider.

These are **defaults selected by configuration**, not hard dependencies. All of
them sit behind provider abstractions (STTProvider, TTSProvider, LLMProvider,
TelephonyProvider). Adding Deepgram, Google, Azure, or another vendor later must
not require changes to agent business logic.

## Consequences

- Business logic must never import a vendor SDK directly; only adapter modules may.
- Provider selection, credentials, voices, and pricing are configuration
  (see ADR-0005), resolvable per tenant/agent/language.
- Fallback providers exist behind the same abstractions but are never the default
  route; using one requires a recorded policy reason.
- The runtime must degrade gracefully (retry → alternate provider → human transfer)
  on provider failure, without leaking internal errors to the caller.
