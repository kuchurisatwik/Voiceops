# ADR-0006: Streaming realtime pipeline for TTFA < 800 ms

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

Perceived speed on a phone call is dominated by time-to-first-audio (TTFA): how
long the caller waits in silence after they stop speaking. A pipeline that waits
for a complete multi-sentence response before speaking feels slow and unnatural,
regardless of total latency. The previous runtime skeleton used a synchronous,
batch turn loop, which cannot meet a sub-second TTFA target.

## Decision

The runtime is streaming end to end:

```
streaming STT  →  incremental transcription  →  routing/workflow decision
   →  streamed LLM output (only when the LLM is the chosen strategy)
   →  sentence/chunk-level TTS  →  audio playback (starts on first chunk)
```

- **Target:** TTFA < 800 ms for normal responses.
- The agent begins speaking as soon as the first safe response chunk is ready;
  it does not wait for the whole response.
- Barge-in: caller speech interrupts playback and starts a new turn.
- Deterministic and tool/RAG paths (ADR-0004) short-circuit ahead of the LLM to
  reduce latency further.
- Avoid unnecessary network hops; keep the runtime close to telephony ingress.

Provider abstractions expose **streaming** interfaces (incremental STT results,
streamed LLM tokens, chunked TTS audio), with non-streaming mock implementations
used only as test doubles.

## Consequences

- Latency is measured per stage: TTFA, STT finalization, LLM time-to-first-token,
  TTS time-to-first-audio, tool latency, RAG latency, total call latency.
- Response-length policy (default 1–2 short sentences) supports both latency and
  TTS cost (ADR-0003).
- Cost control must not introduce blocking work on the hot path; cost estimation
  runs alongside, not in front of, audio generation.
