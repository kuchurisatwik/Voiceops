# ADR-0001: Language scope — Telugu, Hindi, Indian English + code-switching

- **Status:** Accepted
- **Date:** 2026-08-22
- **Supersedes:** PRD v0.1 decision Q-002 (India, English only)

## Context

VoiceOps is India-first and the launch vertical is dental/medical clinics.
Real Indian clinic calls are rarely monolingual English. Callers routinely speak
Telugu or Hindi and mix English words mid-sentence (code-switching), for example
"Doctor gaaru available unnara today?" or "Appointment book karna hai kal ke liye."

An English-only agent would fail a large share of real calls, forcing early human
transfer and undermining the core value proposition.

## Decision

The platform supports, from the first release:

- **Telugu**
- **Hindi**
- **Indian English**
- **Telugu-English code-switching**
- **Hindi-English code-switching**

Every layer of the pipeline must handle these: STT (recognition), the LLM
(understanding + generation), and TTS (natural pronunciation with the correct
voice per language). A single global voice for all languages is **not** acceptable.

Agent configuration must carry a structured language → voice → provider mapping
rather than a single voice setting.

## Consequences

- The provider stack must be strong on Indian languages (see ADR-0002).
- The agent's spoken disclosure (Q-004) must exist per supported language.
- The data model must record the detected/selected language per call and per turn.
- Evaluation must include Telugu, Hindi, English, and mixed-language scenarios.
- Response-length policy and prompts must be validated per language, since token
  and character counts (and therefore cost and latency) differ across scripts.
