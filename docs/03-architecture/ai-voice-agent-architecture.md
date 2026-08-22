# VoiceOps — AI Voice-Agent Architecture

_The realtime call flow in detail. Follows the streaming pipeline (ADR-0006), the
routing hierarchy (ADR-0004), the provider stack behind abstractions (ADR-0002),
and the language scope (ADR-0001). See `system-architecture.md` for the big
picture and `cost-performance-architecture.md` for the cost runtime._

## 1. Scope

This document describes what happens inside the **realtime runtime** (LiveKit
Agents) from the moment a call arrives to the moment its durable record is
persisted. The runtime holds only live session state; the control plane (FastAPI)
is the system of record and receives durable signed events.

## 2. Streaming call flow (happy path)

The runtime is streaming end to end. The agent begins speaking as soon as the
first safe response chunk is ready — it does not wait for a full response
(ADR-0006). Deterministic, business-state, tool, and RAG paths short-circuit ahead
of the LLM to reduce both latency and cost.

```
 ingress ─► session creation ─► streaming STT ─► routing decision
                                                     │
                    ┌────────────────────────────────┤ (ADR-0004)
                    ▼                                 ▼
        deterministic / business-state /       fast LLM (streamed)
        tool / RAG  (short-circuit)             or fallback (policy-gated)
                    │                                 │
                    └───────────────┬─────────────────┘
                                    ▼
                        sentence / chunk-level TTS
                                    ▼
                          audio playback (first chunk)
                                    ▼
                        completion + durable persistence
```

### 2.1 Ingress

- Inbound call arrives via the telephony/SIP provider abstraction and is connected
  into LiveKit. The runtime is kept close to telephony ingress to avoid extra
  network hops (ADR-0006).
- The call is correlated from the first moment by
  `organization_id` / `agent_id` / `call_id` / `session_id`.

### 2.2 Session creation

The runtime loads the **immutable agent version** and its configuration before the
conversation starts:

- Tenant + agent version (immutable deployed config).
- Policy: response-length policy (default 1–2 short sentences), escalation/transfer
  rules, safety constraints, budgets.
- Tools enabled for this agent, and their schemas.
- Voice + language config: the structured **language → voice → provider** mapping
  (ADR-0001). A single global voice for all languages is not acceptable.
- Live per-call cost state is initialised (see cost-performance doc).

The per-language spoken disclosure (recording + AI disclosure, Q-004) is played in
the selected language.

### 2.3 Streaming STT

- Incremental transcription streams partial results as the caller speaks.
- **Turn detection** decides when the caller has finished a turn.
- **Barge-in:** caller speech interrupts current playback and starts a new turn.
- STT must handle Telugu, Hindi, Indian English, and Telugu/Hindi-English
  code-switching (ADR-0001). Detected/selected language is recorded per turn.

### 2.4 Routing decision (ADR-0004)

The **Agent Orchestrator** resolves each turn through the ordered hierarchy; the
first strategy that can confidently answer wins and the runtime stops there:

1. **Deterministic response** — greetings, business hours, static policy from config.
2. **Business-state lookup** — read-only platform facts (e.g. appointment status).
3. **Tool call** — deterministic action/external lookup via the Tool Gateway.
4. **RAG retrieval** — grounded answer from approved knowledge, relevance-gated.
5. **Fast LLM** — low-cost default model for open conversational turns.
6. **Fallback LLM** — stronger model, only when a policy reason applies and within
   `fallback_budget`.

The strategy that answered each turn is recorded for cost, quality, and eval. The
LLM never receives direct database access and never gets the full transcript;
context is assembled from recent messages + summary + relevant memory + workflow
state + retrieved knowledge.

### 2.5 Streamed LLM (only when chosen)

- The LLM is invoked **only** when strategy 5 or 6 is selected.
- LLM tokens stream out; the first safe sentence is handed to TTS immediately.

### 2.6 Sentence / chunk-level TTS

- The **TTS Router** synthesizes at sentence/chunk granularity using the
  per-language voice (Bulbul v3 by default per ADR-0002).
- Playback starts on the first audio chunk to protect TTFA.

### 2.7 Playback

- Audio streams back to the caller through LiveKit and telephony.
- Barge-in during playback cancels remaining synthesis and opens a new turn.

### 2.8 Completion

On call end, the runtime finalizes and the control plane persists the durable
record (asynchronously, off the hot path):

- Transcript (with language per segment) and recording metadata.
- Outcome / goal result.
- Usage and cost events (per-component cost breakdown → INR via
  `ProviderCostCalculator`, see cost-performance doc).
- Latency measurements per stage.

## 3. Latency budget and TTFA (ADR-0006)

**Target: TTFA < 800 ms for normal responses.** Latency is measured per stage:

| Stage | Metric |
|---|---|
| Time-to-first-audio | TTFA (primary user-perceived metric) |
| STT | finalization latency |
| LLM | time-to-first-token |
| TTS | time-to-first-audio (synthesis) |
| Tool | tool execution latency |
| RAG | retrieval latency |
| Call | total call latency |

Short-circuiting cheaper strategies (deterministic/business-state/tool/RAG) keeps
most turns well under target. Cost estimation runs alongside audio generation and
must never block the hot path.

## 4. Failure handling per stage

Every external provider sits behind an abstraction with timeouts and circuit
breakers. The general degradation ladder (ADR-0002) is:

```
   retry (bounded)  ─►  alternate provider (config)  ─►  human transfer
```

Internal errors are never leaked to the caller. Every retry, provider switch, and
transfer is audited, and repeated fallback is bounded and counted against
`fallback_budget` (ADR-0003) to prevent runaway spend.

| Stage | Failure | Handling |
|---|---|---|
| **STT** | no/garbled transcription, provider error | bounded retry → alternate STT provider → graceful reprompt → human transfer |
| **LLM** | timeout, error, low confidence | bounded retries (counted) → fallback model within `fallback_budget` → human transfer; never loop indefinitely |
| **TTS** | synthesis error, bad audio | bounded regen (counted) → alternate TTS provider → human transfer; avoid repeated regeneration |
| **Tool** | timeout, error, non-idempotent risk | tool-specific timeout; idempotency prevents duplicate actions; unsafe/non-idempotent tools are not blindly retried → surface safe message or transfer |
| **Telephony** | drop, SIP failure | detect + persist partial record; reconnect/alternate provider where possible |
| **Knowledge (RAG)** | retrieval failure / no relevant chunk | relevance gate fails closed (no fabrication) → deterministic/tool path or LLM without RAG → transfer if unresolved; RAG is not re-run repeatedly |

All amplification guards (tool loops, repeated RAG, LLM retries, TTS regen,
infinite workflow loops, repeated fallback) are bounded and audited — see
`cost-performance-architecture.md`.
