# VoiceOps realtime voice-agent audit (2026-09-05)

**Status:** audit before code changes. Nothing in this document is a guess: every latency figure comes
from calls made this week (worker logs, `turn.summary` events, the latency probe) and every code claim
carries a file reference. Where something was not measured, it is marked **not measured**.

**Verdict in one paragraph.** The pipeline is a good LiveKit + Sarvam stack driven the wrong way round:
the language model owns the whole conversation. Every caller turn pays a control-plane hop, a growing
full-history prompt and a 105B-parameter model before any audio can start; a booking costs four model
round trips to produce two hash values; there is no state, no slots, no goals, no guards and no
fallback in the live path, even though a routing hierarchy, a context assembler and a cost guard exist
in the repository as dead code. Quick wins this week brought a healthy model turn from 5-7 s to
2.1-2.9 s. Reaching a professional-receptionist feel (first audio under a second, deterministic
bookings, no repeated questions) needs the worker to run a state machine with slot filling and call
the model only for what the state machine cannot decide.

---

## 1. Current architecture map (what actually runs)

```
Caller (browser WebRTC demo / SIP trunk)
  │  30-60 ms transport (loopback probe), 100-250 ms inbound to the worker's VAD
  ▼
LiveKit Cloud (India South)  ── explicit dispatch "voiceops-inbound" + JSON metadata
  ▼
apps/runtime/voiceops_runtime/worker.py  (LiveKit Agents 1.7.0, `dev` mode: 0 idle processes)
  ├─ prewarm: Silero VAD only (worker.py:170-181)
  ├─ per call: AgentConfigClient.fetch → GET /internal/agents/runtime-config  (urllib, 15 s timeout)
  ├─ Silero VAD (min_silence 0.3 s) → turn_detection="vad", min/max endpointing 0.25 / 2.0 s
  ├─ Sarvam STT saarika:v2.5, WebSocket, language "unknown", high_vad_sensitivity=on
  ├─ Receptionist.on_user_turn_completed → RagClient.search → POST /internal/knowledge/search  (every turn)
  ├─ openai.LLM(model="sarvam-105b-conversations", base_url=api.sarvam.ai)  no timeout, no fallback
  ├─ tools: lookup_clinic_info, check_availability, book/reschedule/cancel_appointment,
  │         transfer_to_human, take_message, end_call  → ToolClient → POST /internal/tools/execute
  ├─ Sarvam TTS bulbul:v3, pooled WebSocket, clause chunking, server buffer 30 chars
  └─ RoomIO output (200 ms queue) → LiveKit → caller
        ▲
        │ every metric/event: EventPublisher → POST /internal/events (urllib, one request per event)
apps/api (FastAPI)
  ├─ /internal/*: HMAC verify + replay cache + tenant context on every request
  ├─ Tool Gateway (tools/gateway.py): SELECT tool → idempotency SELECT → validate → handler → INSERT+COMMIT+REFRESH
  │      handlers.py: calendar/availability/reschedule/cancel are sha256 stubs, no real calendar
  ├─ Knowledge (knowledge/retrieve.py): keyword gate → embed query (mock | gemini HTTPS | local model)
  │      → SELECT all chunks of the KB → Python cosine → top-k. Cache explicitly disabled on this path.
  ├─ SQLite in dev (Postgres + pgvector in prod config; pgvector unused by the code path); Redis off
  └─ Analytics: business_metrics.py, latency_metrics.py (turn.summary / call.config)

Dead in the live path (imported by tests and scripts only):
  session.py (mock pipeline), routing.py (6-strategy hierarchy, 4 responders), context.py
  (bounded context assembler), guards.py (CostGuard), providers.py (protocols + mocks)
```

Sources: worker imports `worker.py:54-63`; routing/session/context/guards not imported anywhere in the
worker; `routing.py:26-32, 212-218`; `context.py:31-56`; `guards.py:19-22`.

## 2. Current agent-caller call sequence (one real call, 2026-09-05 12:42, Telugu, voice Ashutosh)

Times are worker wall-clock from `worker.out.log`.

| t | Event | Δ |
|---|---|---|
| 12:42:10.878 | job request received | |
| 12:42:10.897 | "no warmed process available, waiting for one to be created" (dev mode: `num_idle_processes` = 0) | +0.02 |
| 12:42:10.996 | job runner initialised | +0.10 |
| 12:42:11.596 | session configured: ctx.connect, wait_for_participant, config fetch, VAD load | +0.60 |
| 12:42:11.83-12.08 | TTS and STT WebSockets connected (0.24 s) | +0.48 |
| 12:42:12.364 | AEC warm-up: interruptions disabled for 3.0 s | |
| 12:42:12.366 | disclosure starts playing (TTS first byte 0.29 s) | **1.49 s after the job** |
| 12:42:21.292 | disclosure ends: **8.9 s of audio** (Telugu disclosure + question) | |
| 12:42:23.230 | caller starts speaking | |
| 12:42:45.5 → 46.9 | turn 1: caller stops → agent speaks after 1.37 s | |
| 12:42:49.3 → 55.0 | turn 2: caller stops → **5.7 s of "thinking"**, TTS first byte **3.7 s**, then a **16.5 s monologue** | |
| 12:43:22.6 | caller: "నాకు రూట్ కెనాల్స్ సర్వీస…" (I need a root canal) | |
| 12:43:25.3 | model's reply is a `take_message` tool call with `caller_name: "Not provided"` and **no spoken text** (2.7 s of silence) | |
| 12:43:22.9 | caller speaks again (nothing was said to them) | |
| 12:43:28.2 | model calls `transfer_to_human` "caller wants to book an appointment" (the demo agent has no booking tools) | |
| 12:43:30.7 | "our team member will assist you shortly" spoken, **8.1 s after the request** | |

The caller-perceived numbers from the probe (join → first disclosure audio) were 2.2-3.9 s across
this week's runs, because the probe also pays token minting, room join and the AEC warm-up.

## 3. Latency breakdown (measured)

Per-turn medians from `turn.summary` events (worker clock, starting at Silero's end-of-speech) and
the probe (starting at the caller's last audio sample). Healthy = Sarvam responding normally;
degraded turns are listed separately because they happened in a third of the measured turns.

| Stage | Healthy (p50) | Degraded / worst seen | Critical path to first audio? | Evidence |
|---|---|---|---|---|
| Worker cold start (job → runner) | 0.10 s | – | yes, first call only | log 12:42:10.9-11.0 |
| Config fetch + connect + VAD load | 0.60 s | – | yes | log 12:42:11.0-11.6 |
| TTS/STT WebSocket connect | 0.24 s | 0.98-1.11 s TTS first byte on the opening | yes | log; TTS metrics |
| Greeting audio length | 5.5 s (en) / 8.9 s (te) | 16.5 s monologue | blocks the caller's first turn | TTS metrics |
| Caller stops → Silero end-of-speech | 0.32 s | – | yes | eou_metrics |
| → Sarvam final transcript | 0.17-0.30 s | 0.63-0.88 s on ~1 in 3 turns | yes | transcript_delay_ms |
| Knowledge prefetch (control-plane hop) | 3-20 ms (mock/local embed) | 498 ms (SQLite lock), + a Gemini HTTPS call when `gemini` is configured | yes, every turn | turn.metrics tool |
| Model first token (sarvam-105b) | 0.30-0.58 s | 1.4-2.1 s; three 10 s timeouts in 15 turns | yes | llm_metrics |
| Model first clause (14-20 tok/s) | 0.4-0.7 s | 8-10 tok/s | yes | derived (unattributed_ms) |
| TTS first byte (bulbul:v3) | 0.20-0.25 s | 0.44-0.75 s; 1.1-3.7 s Telugu / cold | yes | tts_metrics |
| Playout to the caller | 0.25-0.40 s | – | yes | probe vs agent_spoke_wall |
| **Time to first audio, model answer** | **1.5-1.8 s (worker)** / **2.1-2.9 s (probe)** | 2.2-3.8 s Telugu; 8.1 s tool turn | | dashboard, probe |
| With spoken acknowledgement | 1.03-1.12 s (probe) | | | probe E3 |
| Tool turn (availability, booking) | + one full model round trip per tool (1.5-2.5 s each) | 4 round trips for a booking | yes | code trace |
| Gateway tool call itself | 8-20 ms network + ≈6-8 DB round trips; handler is a sha256 | 15 s timeout, no retry | yes | gateway.py |

Prompt growth measured on the same calls: 759 → 808 → 848 tokens (English) and 1006 → 1112 → 1172
tokens (Telugu) over three turns; ~950 tokens of that is the fixed floor (instructions + 8 tool
schemas) resent every turn; 18,793 prompt tokens on one 2.2-minute call.

**What blocks the first response:** process spawn (dev mode), config fetch, two provider WebSocket
connects, then a 5.5-8.9 s greeting. **What blocks every subsequent response, in order:** Silero
silence (0.3 s) → Sarvam end-of-speech → transcript → prefetch hop → model first token → first clause
→ TTS first byte → 200 ms output queue → WebRTC. Nothing runs in parallel with the model except TTS
of already-emitted text.

## 4. Identified bottlenecks (ranked by impact on the caller)

1. **The model owns the workflow.** No state, slots, goals or guards in the live path. Consequences
   seen in the log: a tool call with fabricated arguments and no speech (2.7 s silence), a transfer
   because the demo agent lacks booking tools, a 16.5 s monologue, 8.1 s to answer a booking request.
   (`worker.py:160-176` prompt-only rules; grep "goal" in apps/runtime → 0 matches.)
2. **One model round trip per tool, four per booking**, each 1.5-2.5 s, because tools return prose
   that the model must re-read and re-narrate (`worker.py:546-597`), and the handlers behind them
   are sha256 stubs (`handlers.py:27-74`).
3. **Growing full-history prompt** with 8 tool schemas resent every turn; no truncation or summary
   although `ChatContext.truncate` and `context.py` exist. This inflates first-token time and cost and
   degrades the model's ability to avoid repeated questions.
4. **Sarvam 105B is slow and unreliable for this job**: 0.3-0.6 s first token, 14-20 tok/s, no
   timeout, no fallback; three 10 s timeouts in fifteen measured turns.
5. **A blocking control-plane hop on every turn** (prefetch), with a server-side keyword gate that
   passes most sentences (`retrieve.py:43-48`), cache disabled (`events.py:139`), a fresh embedding
   provider object per call (`embeddings.py:196-214`, re-loads the SentenceTransformer model when
   `local`), a full-table cosine scan, all on the API event loop.
6. **Opening too slow and too long**: 1.5 s to first audio after a cold spawn, then 5.5-8.9 s of
   disclosure before the caller may speak, with interruptions disabled for the first 3 s.
7. **TTS first byte variance**: 0.2 s typical but 1.1-3.7 s on Telugu and first synthesis; the opening
   is synthesised live on every call although it is a constant per (language, voice).
8. **Control-plane transport**: stdlib `urllib`, no keep-alive, 15 s timeouts, HMAC + replay-cache +
   tenant context per request, synchronous DB work inside `async def` handlers, and a replay-signature
   collision that turns a legitimate identical retry within the same second into a reported outage
   (`webhooks.py:62-63`, `worker.py:592`).
9. **Endpointing has one global setting** (0.3 s silence, 0.25 s endpointing, high sensitivity) with
   no per-language tuning and no measurement of false interruptions; a caller dictating a phone
   number will be cut off. **Not measured yet.**
10. **Dev-mode worker**: zero idle processes, a hung job blocks the next one ("job shutdown is taking
    too much time", 10 s LiveKit Cloud report upload), and a lost LiveKit connection exits the worker.

## 5. Conversation failure analysis

| Symptom | Root cause in code | Evidence |
|---|---|---|
| Repeats questions already answered | No slot state; the only memory is the raw transcript, which grows every turn and is the one input the model reads worst. Knowledge is injected as an assistant message that is **not persisted** (`agent_activity.py:2503-2510`), so the model's earlier grounded answer has no visible basis next turn. | `worker.py:715-720` |
| Long pauses, "thinking" | Prefetch hop + 105B first token + first clause; on tool turns a second and third model call; prompt of 1000+ tokens. | §3 |
| Wanders, does not close the booking | Nothing anchors the conversation to a goal; goals are not even sent to the runtime (`agent_config.py:76-83`); `end_call` is the model's decision; no completion or escalation criteria. | audit §2 |
| Books with placeholder data | `book_appointment` defaults `patient_name=""`, `service=""`, validates nothing, and the handler always returns `confirmed: true` without checking availability. | `worker.py:531-548`, `handlers.py:27-32` |
| Transfers instead of booking | Demo agents get only `transfer_to_human`; prompt says transfer for "something you cannot do". | `demo_service.py:94` |
| Silence instead of an answer | Model emits a tool call with empty text; there is no acknowledgement policy and no "speak before tool" rule. | log 12:43:25 |
| Cuts callers off / responds to fragments | Global 0.3 s silence + 0.25 s endpointing + high STT sensitivity, no semantic turn model, same setting for every language. | `worker.py:99-121` |
| Metrics say every call succeeded | `outcome="handled"` hardcoded on shutdown; transfers do not change status; `GoalResult` has no production writer. | `worker.py:791-793` |
| Callback messages lost on browser calls | `memory.record` needs a `customer_id` derived from a phone number; browser calls have none. | `call_service.py:120-133` |
| Same tool called repeatedly | `check_availability` has no idempotency key and never reflects bookings; failure strings tell the model to "offer to try again"; `CostGuard` not wired. | `worker.py:583-597` |

## 6. Proposed optimised architecture

Keep LiveKit, Silero, Sarvam STT/TTS and the control plane. Move conversation control into the worker
and make the model a component the state machine calls, not the other way round.

```
caller audio → Silero VAD → Sarvam STT (partials + finals)
      │
      ▼
 TurnRouter (in-process, < 5 ms)                  ← per-language endpointing profile
   1. deterministic reply  (greeting, yes/no, thanks, hours, address, price table, repeat)
   2. state transition     (slot extracted from the utterance → next question from the goal definition)
   3. tool action          (typed call; acknowledgement audio if the tool is slow)
   4. intent extraction    (small model or rules; only when the state machine cannot classify)
   5. knowledge answer     (RAG only for FAQ intents; cached; bounded to 2 short passages)
   6. conversational model (bounded prompt: system ≤ 250 tokens + task state + last 4 turns + summary)
   7. stronger model       (never in the hot path; escalation and offline evaluation only)
      │
      ▼
 ResponseComposer → short sentence(s) → Sarvam TTS (clause streaming) → RoomIO
      │
      └─ voice.turn.completed event (one per turn, all stage timings, bottleneck, cost)

Startup: warm process pool ≥ 1, config cached by agent version (ETag), provider sockets opened in
prewarm, opening audio pre-synthesised per (agent, language, voice) and served from cache, short
one-sentence disclosure + question.

Control plane: keep-alive HTTP client, 2 s tool deadline with a spoken fallback, structured tool
results, events batched per turn, retrieval cache on, embedding provider built once per process.
```

Design principle: **LISTEN → UNDERSTAND (slots) → ASK ONLY WHAT IS MISSING → ACT (tool) → CONFIRM →
COMPLETE**, with the model used for phrasing and for the few classifications rules cannot make.

## 7. Proposed state-machine model

One definition per goal, stored with the agent version (the "workflow" the docs promise), loaded once
per call, executed by a small deterministic engine in the worker. Task state lives beside the chat
history, never inside it.

```yaml
goal: book_appointment
slots:
  required: [service, date, time, customer_name, phone_number]
  optional:  [notes]
  extractors:                      # cheap first, model second
    date:  [relative_date_rules, model_slot_extractor]
    time:  [time_rules, model_slot_extractor]
    phone_number: [digit_rules]     # accepts digit runs across pauses; confirms by read-back
    service: [catalogue_match, model_slot_extractor]
states:
  IDENTIFY_INTENT → COLLECT_SLOTS → CHECK_AVAILABILITY → CONFIRM_DETAILS → BOOK → CONFIRM_SUCCESS → CLOSE
  COLLECT_SLOTS: ask ONE missing required slot per turn, in priority order; skip filled slots
  CHECK_AVAILABILITY: tool check_availability(date, service) with acknowledgement if > 700 ms;
       result.available → CONFIRM_DETAILS; else offer result.slots (max 3) → back to COLLECT_SLOTS(time)
  CONFIRM_DETAILS: read back service + date + time; yes → BOOK; no → re-open the slot the caller corrects
  BOOK: tool book_appointment(idempotent on call_id + slots); success → CONFIRM_SUCCESS; failure → retry once, then ESCALATE
completion:  appointment_id present               → goal.result achieved=true, close after goodbye
failure:     no availability twice, booking fails  → goal.result achieved=false
escalation:  3 failed attempts, caller asks for a person, low-confidence intent twice → transfer_to_human
guards:      max 12 caller turns per goal, same tool with same arguments never called twice, no booking
             without explicit confirmation, never state availability or price from the model
```

Other goals use the same engine with different slots: `faq` (single state, knowledge answer, offer
booking), `reschedule` / `cancel` (slots: booking_id or phone+date, then confirm), `lead_qualification`
(name, need, budget/timeline, callback time → `take_message`), `human_transfer` (reason → transfer).
Multi-slot utterances ("tomorrow at 4 for a root canal") fill three slots in one turn; the engine asks
only for what is still missing.

## 8. Proposed routing hierarchy

| Level | Handles | Latency budget | Model call? |
|---|---|---|---|
| 1 Deterministic | greeting, yes/no/thanks/repeat, hours, address, price list, disclosure, goodbye | < 5 ms + cached audio | no |
| 2 State transition | slot captured → next question; confirmations; corrections ("no, Friday") | < 10 ms | no |
| 3 Tool action | availability, booking, reschedule, cancel, transfer, message | tool deadline 2 s, ack after 700 ms | no |
| 4 Intent / slot extraction | utterances the rules cannot classify or parse | ≤ 300 ms, small model, ≤ 200-token prompt, JSON output | small |
| 5 Knowledge answer | FAQ intents only; cached retrieval, ≤ 2 passages, ≤ 400 tokens | retrieval ≤ 50 ms + small model | small |
| 6 Conversational model | open questions, rephrasing, empathy | bounded prompt, streaming, 4 s deadline | fast model |
| 7 Stronger model | escalation summaries, offline evaluation | off the hot path | rare |

Each turn records which level answered (`intent.detected` with `routing_strategy`), which restores
the analytics view that is empty today. The existing `routing.py` responders are the seed for
levels 1, 3 and 5.

## 9. Proposed observability changes

Extend what already exists (`turn_tracker.py`, `turn.summary`, `latency_metrics.py`, the Performance
page) into one canonical event per turn, plus the same per call:

```json
{"event": "voice.turn.completed", "call_id": "...", "session_id": "...", "turn_id": 7, "trace_id": "...",
 "intent": "book_appointment", "state": "CHECK_AVAILABILITY", "routing_strategy": "tool",
 "language": "te-IN", "stages": [
   {"component": "vad",   "start_ms": 0,    "end_ms": 320,  "status": "ok", "provider": "silero", "critical_path": true},
   {"component": "stt",   "start_ms": 0,    "end_ms": 590,  "status": "ok", "provider": "sarvam", "critical_path": true},
   {"component": "router","start_ms": 590,  "end_ms": 596,  "status": "ok", "provider": "local",  "critical_path": true},
   {"component": "tool",  "start_ms": 596,  "end_ms": 906,  "status": "ok", "provider": "gateway","critical_path": true, "name": "check_availability"},
   {"component": "llm",   "start_ms": 906,  "end_ms": 1066, "status": "ok", "provider": "sarvam", "critical_path": true, "ttft_ms": 160},
   {"component": "tts",   "start_ms": 1066, "end_ms": 1246, "status": "ok", "provider": "sarvam", "critical_path": true, "ttfb_ms": 180}],
 "stt_ms": 590, "router_ms": 6, "rag_ms": 0, "tool_ms": 310, "llm_ttft_ms": 160, "tts_ttfb_ms": 180,
 "e2e_ms": 1246, "bottleneck": "stt", "prompt_tokens": 410, "completion_tokens": 18, "cost_inr": 0.021}
```

Developer log line per turn (worker stdout, one block):

```
VOICE TURN 7  book_appointment / CHECK_AVAILABILITY  via tool
  VAD      320ms   STT      270ms   ROUTER     6ms
  TOOL     310ms   LLM TTFT 160ms   TTS TTFB 180ms
  E2E     1246ms   bottleneck: stt   cost ₹0.021
```

Per call: `voice.call.completed` with outcome (from the state machine, not hardcoded), goal result,
turns, p50/p95 e2e, cost by component (add tool and retrieval cost, fix STT under-metering), and the
config key. The Performance page then adds per-state and per-strategy breakdowns. Alerts: e2e p95 >
2 s, model timeout rate > 2 %, cost/min > ₹4.5 over a rolling hour.

## 10. Prioritised implementation plan

Already shipped this week (measured): control plane over 127.0.0.1 (tool hop 2035 → 8-20 ms),
knowledge prefetch (one model call instead of two on FAQ turns), VAD-driven turn commit, Sarvam high
sensitivity (transcript 0.7 → 0.17-0.30 s), clause TTS chunking + 30-char buffer (0.4-0.8 s per reply),
short-first-sentence style, opening in the configured language, `call.config` + `turn.summary` +
Performance page. Net: healthy model turn 5-7 s → 2.1-2.9 s (probe), 1.5-1.8 s (worker clock).

### P0 — critical latency and reliability (target: first audio ≤ 1.0 s on routine turns, no dead turns)

| # | Change | Expected effect | How it is verified |
|---|---|---|---|
| P0.1 | Opening: one-sentence disclosure + question, pre-synthesised per (language, voice) at config time, cached audio played from the worker; interruptions allowed after 1 s | first audio ≈ 0.3 s after join, greeting 3 s instead of 5.5-8.9 s | probe: join → first audio; TTS ttfb 0 on the opening |
| P0.2 | Warm process pool (`num_idle_processes ≥ 1`, run under `start` with a supervisor), provider sockets opened in prewarm, agent config cached by version with ETag, runtime-config fetched in parallel with `wait_for_participant` | setup 1.5 s → ≈ 0.4 s worker-side | log: job → first audio |
| P0.3 | Model client: 4 s request deadline, one retry with a different provider via LiveKit `FallbackAdapter` (Sarvam 105B → a fast OpenAI-compatible model), streaming on | no 10 s dead turns; p95 first token bounded | Performance page p95, timeout rate |
| P0.4 | Acknowledgement policy with cached audio: speak "Sure, one moment" only when first token has not arrived within 400 ms or a tool is running | first audio ≤ 0.8 s on slow turns | probe E3 pattern |
| P0.5 | Control-plane transport: keep-alive HTTP client, 2 s deadline on tools/retrieval with a spoken fallback, events batched per turn, fix the replay-signature collision (nonce in the signed payload) | removes 15 s stalls and false "system unreachable" | tool p95 on the Performance page |
| P0.6 | Per-language endpointing profiles (silence, endpointing delay, STT sensitivity) in agent config; number/spelling mode with longer silence when a slot expects digits; measure false interruptions with the recorded-speech probe (new WAVs with mid-sentence pauses in en/hi/te) | no cut-offs while dictating numbers | probe: premature-endpoint count |
| P0.7 | Turn event `voice.turn.completed` with stage rows, trace ids, bottleneck and cost; dev log block | one place to see the slow component | Performance page |

### P1 — conversation consistency (target: deterministic bookings, zero repeated questions)

| # | Change |
|---|---|
| P1.1 | Goal definitions with slots, states, completion/failure/escalation stored on the agent version and delivered in runtime-config |
| P1.2 | State-machine engine in the worker (`conversation/engine.py`): slot extraction (rules first, small model second), one question per turn, corrections, confirmation gate before any write, idempotent tool calls, loop bound, escalation |
| P1.3 | Typed tools: structured JSON results (`{"available": true, "slots": [...]}`), argument validation, `timeout_ms` honoured, same-arguments call deduplicated within a call; availability that reflects bookings (real calendar adapter or a persisted booking table) |
| P1.4 | Routing hierarchy in front of the model (levels 1-5 above), `intent.detected` emitted per turn; RAG only for FAQ intents |
| P1.5 | Bounded prompt: system ≤ 250 tokens, task state, last 4 turns, rolling summary (reuse `context.py`), knowledge ≤ 400 tokens; tool schemas only for tools valid in the current state |
| P1.6 | Real outcomes: `goal.result` emitted by the engine, `outcome` from the state (completed / transferred / abandoned / failed), transfers change status, memory read at call start for known numbers |
| P1.7 | Conversation tests against the engine with a scripted STT/LLM: the 17 scenarios in the brief, measuring completion, repeat-question rate, tool accuracy, unexpected termination |

### P2 — cost (target: measured ≤ ₹4/min including everything)

Meter tools and retrieval (rates exist, quantities hardcoded to 0), reconcile STT against Sarvam
billing (measured coverage 7-23 % of connected minutes), include demo traffic in the fleet average,
cap TTS characters per turn, retrieval cache on with a per-tenant key, fix duplicate `call.ended`
duration corruption, live cost state per call with the ₹5 hard limit driving the escalation rule.

### P3 — further optimisation

Semantic turn detector (local model) for the languages it supports, per-language voice map, small
intent/slot model fine-tuned on call transcripts, Sarvam-independent fast-model routing by
language, pgvector retrieval on Postgres, per-tenant opening audio library, load test with 20
concurrent calls.

### Measurement gates

Every change ships with a before/after from the same instruments: `scripts/latency_probe.py`
(caller-perceived), the Performance page (`config_key` rows), and the runtime/API test suites. The
success criteria in the brief map to: probe first audio ≤ 1.0 s on routine turns, ≤ 1.5 s on model
turns; zero repeated questions in the 17 scenario tests; booking completion ≥ 95 % in the scripted
suite; cost/min ≤ ₹4 with all components metered; p95 e2e ≤ 2 s over a day of calls.

## 11. Implementation status (2026-09-05, same day)

Everything below is in the working tree (uncommitted) and was measured with the same probe on the
same machine as sections 2-4. Caller-perceived latency = end of the caller's last audio sample to
the first agent audio heard by the probe; worker-side = Silero end-of-speech to first agent audio.

### What changed

| Area | Before (audit) | Now |
|---|---|---|
| Workflow owner | the model, via 8 function tools | `conversation/engine.py` state machine: rule intents, multilingual slot extraction (`slots.py`), one question per turn, corrections, confirmation before every write, progress-aware re-asks (3 unanswered asks then hand-over), tool retry once then hand-over, goodbye/hang-up |
| Model use | every turn, 760-1170+ token prompt | only small talk and knowledge answers with no ready sentence; bounded prompt (system + task state + last 5 turns + 2 passages, 380-460 tokens), 90-token cap, 4 s deadline, optional `FallbackAdapter`, output guard against tool-call markup |
| FAQ | model over retrieved chunks | matching sentence read straight from the passages (`answer_from_passages`), else the model; no knowledge at all -> "I can take a message or connect you" |
| Tools | sha256 stubs, 300 ms timeouts | persisted `appointments` (migration 0014), structured outputs, 2 s timeouts in a thread, idempotency keys, `find_appointment` by phone, cancel/reschedule by phone (no booking ids over the phone) |
| Opening | 5.5-8.9 s of audio, 7.0 s after join | one-sentence disclosure, pre-synthesised WAV cache, 1.6-2.3 s after join (a 4.4 s LiveKit pre-connect-audio wait was the hidden cost) |
| Transport | urllib per request, replay-signature collisions | keep-alive `httpx` client, nonce per request, per-call deadlines, async event queue with flush at hang-up |
| Endpointing | 0.25 s for every language | 0.4 s (en) / 0.45 s (hi, te), 0.7 s while a phone number is dictated; STT streams in the agent's configured language |
| Observability | `turn.summary` | `voice.turn.completed` with stages, bottleneck, cost; `intent.detected`; `goal.result`; real outcomes (completed / human_transfer / abandoned / handled); VOICE TURN log block |
| Warm start | dev mode, 0 idle processes | `num_idle_processes=1`, config fetched before the room connects, opening cache prewarmed, `scripts/run_worker.py` supervisor |

### Measured (probe, caller-perceived, three question WAVs)

| Scenario | Before | After |
|---|---|---|
| FAQ answered from the knowledge base (3 questions) | 2104 / 2636 / 2948 ms (model on every turn) | 1230 / 1371 / 1479 ms at 0.25 s endpointing; 1480 / 1698 / 1589 ms at the 0.4 s default; worker-side 0.60-0.88 s |
| Booking, five caller turns | not possible end to end (stub tools, 4 model calls) | completed with zero model calls: 1166-1745 ms per turn, worker-side 0.58-1.03 s; appointment written, confirmation before the write, goodbye then hang-up |
| Small talk / question with no ready sentence (model) | 2.1-2.9 s | 2.4-2.8 s (model first token 0.31-0.50 s, 16-20 tok/s, then TTS) |
| Opening after the caller joins | 7.0 s | 1.6-2.3 s |
| Agent talking over a caller who pauses 0.6 s mid-sentence | not measured | 0 of 11 questions in 4 runs; the pause still splits the turn in two at 0.4 s endpointing (0.5 s would bridge it at +0.1 s per turn) |

Worker-side, the deterministic turns meet the 1 s target; end to end the remaining 0.6-0.9 s is
Silero's 0.3 s silence, the endpointing delay and the LiveKit Cloud round trips (0.2-0.35 s in,
~0.2 s out), which no worker change removes.

### Findings that changed the plan

- LiveKit's on-device end-of-turn model merged split questions but rated every Sarvam transcript
  as unfinished (p 0.17-0.35 vs its 0.36 threshold), so every turn waited 2 s. It stays optional
  (`VOICEOPS_TURN_DETECTION=model`, `VOICEOPS_EOT_THRESHOLD`).
- Sarvam auto language detection on sub-second fragments turned "for tomorrow" into Devanagari
  and Bengali script on three of three booking runs; streaming in the configured language fixed
  it. A caller who switches language mid-call is now transcribed in the agent's language.
- `asyncio.wait_for` cancels an async generator: the first acknowledgement helper silently ended
  turns after "One moment."; the LLM metrics (0 tokens) exposed it.

### Still open

Tuned end-of-turn detection; Hindi and Telugu probe runs through the engine; per-language
endpointing values from real recordings; tool and retrieval cost per call on the console; load
test; pgvector; per-language voice map.

### Addendum, same day: general questions are answered from a clinic profile

A live Telugu call exposed two gaps: "which clinic is this?" found no English passage (the demo
knowledge bases use the lexical mock embedder, so a Telugu query scores zero) and fell into the
deflection, and "tell me about your services" reached the model with the demo's old prompt, which
told it to call `lookup_clinic_info`; the resulting tool markup was discarded and the caller got a
menu. Fixed by:

- a **clinic profile** built once per call (business name, the workflow's services and facts, the
  demo's business information, and the knowledge base's "about" passages, bounded to 900
  characters) that the model receives on every turn, with a grounding rule: answer from the profile
  and passages, say you will check with the team when something is not there, never mention tools;
- retrieval queries expanded with English topic words for what was asked (services, hours,
  address, prices, insurance, clinic name, doctors), so Hindi and Telugu questions find English
  passages; more question triggers in all three languages;
- the deflection only when nothing at all is known (no profile and no passages); tenant prompts
  stripped of tool instructions before they reach the model; demo and seed prompts rewritten as
  persona only; the model-output fallback is "I'll check with the team" instead of a menu;
- the FAQ read-out returns two sentences for a two-part question.

Measured after the change (probe, caller-perceived): English "what services do you provide",
"which clinic is this", "do you treat children and do I need a referral", "can I pay by card":
1385 / 1526 / 1448 / 2119 ms, all answered correctly from the knowledge base (the last through
the model). Telugu "which clinic are you calling from", "tell me about your services", "when are
you open": 2668 / 6698 / 3574 ms, answered in Telugu from the profile; the 6.7 s turn was a
4.3 s model first-token stall plus a 0.9 s Telugu TTS first byte, which the acknowledgement covered.

### Addendum, same day: speech that cuts out, and the cost estimate

**"I can't hear what the agent says."** The probe now measures the agent audio it hears per reply
and the silences inside it. Findings: with clause-level synthesis a single reply arrived as several
bursts with 0.5-0.8 s seams between clauses ("We offer teeth cleaning," ... "fillings,"), and on real
calls a reply was cut whenever the caller carried on after a short pause (the fragment became a new
turn and interrupted the answer); a reply paused by noise resumed only after LiveKit's 2 s default.
Changes: a ready reply is now synthesised per sentence (streamed model text keeps clause pieces
for its early start); interruptions need 0.6 s of speech carrying at least one word and a false
interruption resumes after 1.0 s; a rule-based end-of-turn detector waits up to 1.4 s when the
transcript ends in a dangling word ("and", "for", "కి", "और"), a comma, or a half-dictated phone
number; a bare service name no longer starts a booking; Hindi/Telugu replies get a larger token cap
and a "no follow-up question" rule; a stalled model request is retried on a fresh connection after
2.5 s. Measured after: heard audio matches the synthesised speech, and the only silences left are
0.3-0.4 s at commas and sentence ends (a comma-free reply has none). Still open: Sarvam adds "?" to a
half question ("What are your opening?"), which no timing rule can catch.

**Cost per minute.** The dashboard showed about INR 1.5/min against INR 3-4/min on real invoices.
Causes: speech-to-text was priced on transcribed segments only (8 s of an 84 s call, while the
streaming provider bills the whole streamed audio), platform minutes were priced at INR 0.5
(LiveKit Cloud alone is about USD 0.01/min), and model tokens were lost whenever a reply was
interrupted or discarded. Now: STT is billed on connected seconds, tokens are estimated from
prompt and reply text when the provider reports none, the platform rate default is INR 0.85/min,
rates can be set per deployment with `APP_PRICING_*` (per-tenant rows still win), every call page
shows a cost breakdown (`GET /v1/calls/{id}/cost`: components, billed quantities, rates), and
`scripts/recompute_call_costs.py` re-prices stored calls from their measured usage. Set the rates
from the actual Sarvam, LiveKit and telephony invoices; the estimate is only as good as they are.
