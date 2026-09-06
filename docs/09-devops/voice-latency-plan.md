# Voice response latency: findings and the plan to get under one second

- **Status:** measured on 2026-09-03 against the live demo path (LiveKit Cloud India South,
  Sarvam saarika:v2.5 / sarvam-105b-conversations / bulbul:v3, worker on a Windows laptop).
- **Target:** first agent audio < 1 s after the caller stops talking (the product target in
  `03-architecture/cost-performance-architecture.md` is TTFA < 800 ms).
- **Tooling:** `apps/runtime/scripts/latency_probe.py` (a real LiveKit participant that plays
  recorded questions and times the agent's audio) plus the worker's `turn.metrics` call events.

## 1. What a turn looked like before (2-3 s, often more)

Measured with the worker's own metrics on the first baseline call (a knowledge question such as
"What are your opening hours?"):

| Phase | Measured | Cause |
|---|---|---|
| Caller stops -> transcript final | 0.73-1.26 s | Sarvam only sends the final transcript after its **server-side** end-of-speech (0.5-0.8 s), and LiveKit cannot commit the turn without it. |
| LLM round 1 (decides to call `lookup_clinic_info`) | 0.3-0.6 s to first token, then tool-call tokens | Every knowledge question was an LLM -> tool -> LLM round trip. |
| `lookup_clinic_info` tool | **2.04 s** | The worker called `http://localhost:8000`; on Windows `localhost` resolves to `::1` first and the IPv4-only API made every request wait ~2 s (15 ms via `127.0.0.1`). |
| LLM round 2 | 0.4-0.6 s to first token at 14-20 tokens/s | 105B model; the first *sentence* (20-25 tokens) took 1-1.5 s to finish. |
| TTS | 0.25 s to first byte | The plugin sends text one sentence at a time and the Sarvam server waits for 50 characters, so audio could not start before the first sentence was complete. |
| Playout to the caller | 0.3 s | Agent output queue (200 ms) + WebRTC. |
| Silent extras | up to 2.5 s / turn | LiveKit's default end-of-turn model was on (never configured): a cloud round trip per turn in `dev` mode and a 2.5 s wait whenever it was unsure. Preemptive generation was being invalidated (and its LLM call discarded) by the knowledge prefetch. |

Knowledge turns therefore cost 5-7 s and plain turns 2.5-3.5 s. Nothing in the audio transport
was slow: publish -> SFU -> subscribe on this machine is 30-60 ms (loopback probe), inbound lag
from the probe to the worker's VAD is 100-250 ms, and bulbul:v3 puts only 10-80 ms of silence
in front of speech.

## 2. What is fixed now (all in `apps/runtime/voiceops_runtime/worker.py`, env-overridable)

| Change | Knob | Measured effect |
|---|---|---|
| Control plane over `127.0.0.1` | `CONTROL_PLANE_URL` | tool call 2035 ms -> 8-20 ms; call setup 6.6 s -> 1.7 s |
| Knowledge prefetch on turn end (one LLM call, no tool round trip) | `VOICEOPS_KNOWLEDGE_PREFETCH=1` | removes a whole LLM round trip (~1.5 s) from knowledge turns; retrieval itself is 10-20 ms |
| VAD-driven turn commit instead of the LiveKit end-of-turn model | `VOICEOPS_TURN_DETECTION=vad` | no cloud round trip, no 2.5 s "unsure" wait |
| Sarvam high VAD sensitivity + 0.3 s Silero silence | `VOICEOPS_STT_HIGH_VAD_SENSITIVITY=1`, `VOICEOPS_VAD_MIN_SILENCE=0.3` | transcript 0.7 s -> 0.17-0.30 s after the last word on most turns (one in three still ~0.63 s); turn committed 0.32 s after the last word |
| Clause-level TTS chunking + 30-char server buffer | `VOICEOPS_TTS_CHUNKING=clause`, `VOICEOPS_TTS_MIN_BUFFER=30` | first token -> first audio 0.7-1.1 s (was 1.2-1.9 s with sentence chunking) |
| Short-first-sentence style appended to every prompt | `VOICEOPS_RESPONSE_STYLE` | fewer tokens before the first clause |
| Telemetry off the event loop; per-turn `turn.metrics` (eou/llm/tts/tool/vad) on the call timeline | - | no audio stalls from the control plane; latency is now visible per call |
| Preemptive generation off (it was invalidated every turn) | `VOICEOPS_PREEMPTIVE_GENERATION=0` | one wasted LLM call per turn saved |

Result on the corrected probe, healthy Sarvam turns: **2.2-2.9 s** from the caller's last sample
to the first audio of the answer (E1/E2 runs), of which:

| Phase (now) | Typical |
|---|---|
| last sample -> worker sees speech end (transport + VAD estimate) | 0.25-0.35 s |
| -> transcript + turn commit (Silero 0.3 s silence) | 0.25-0.35 s |
| -> LLM first token | 0.32-0.57 s |
| -> first clause complete (10-20 tokens/s) | 0.4-0.7 s |
| -> TTS first byte | 0.2-0.25 s (0.5-0.75 s on bad turns) |
| -> caller hears it | 0.25-0.4 s |

With the spoken acknowledgement enabled (`VOICEOPS_ACK_FILLER=1`, "Sure, one moment."), the
caller hears the agent **1.03-1.12 s** after their last sample on every turn (E3 run); the answer
itself follows the acknowledgement, about 0.4 s later than it would otherwise.

An early STT flush on Silero's end-of-speech is implemented (`VOICEOPS_STT_FLUSH_ON_VAD`) but
measured to make no difference: Sarvam ignores a flush until its own VAD has ended the utterance.
`saaras:v3` behaved the same as `saarika:v2.5` here.

## 3. Provider reliability is part of latency

In 15 measured turns tonight the Sarvam LLM endpoint timed out (10 s) three times, returned a
first token after 1.4-2.1 s four times, and one benchmark request stalled 9 s. TTS first-byte
varied 0.2-0.75 s. No pipeline tuning survives that; the plan therefore includes a fallback.

## 4. The road to under one second (ordered by impact)

1. **Ship the defaults above** (this branch) and run the probe as a regression check
   (`scripts/latency_probe.py --wav questions.wav`). Expected: 2.2-2.9 s per LLM answer.
2. **Fallback + tighter timeouts for the LLM.** Wrap the LLM in LiveKit's `FallbackAdapter`
   (Sarvam 105B -> a second OpenAI-compatible provider), request timeout 10 s -> 4 s, and give
   the STT/TTS the same treatment. Removes the 10 s dead turns.
3. **Deterministic and FAQ fast path (ADR-0004, strategies 1-4).** The worker currently sends
   every turn to the LLM. Answer greetings, hours, address, prices and curated FAQ pairs straight
   from configuration/knowledge with `session.say()` and skip the model; keep a pre-synthesized
   audio cache keyed by (text, voice, language) for greetings, acknowledgements and the FAQ
   answers. Expected first audio: **~0.8 s** (0.3 s end-of-speech + 0.25 s transcript + 0.3 s
   playout, no TTS wait). This is the only path that reaches the target with today's providers.
4. **Acknowledgement policy** for turns that do need the model: a rotating set of natural
   acknowledgements, cached audio, spoken only when the first token has not arrived within
   ~400 ms or when a tool is being called. Measured with live TTS: 1.03-1.12 s to first audio.
5. **Fast LLM trial** via env only (`VOICEOPS_LLM_API_KEY`, `SARVAM_LLM_BASE_URL`,
   `SARVAM_LIVEKIT_LLM_MODEL`): a 0.2-0.3 s first token at 100+ tokens/s (Gemini Flash,
   GPT-4.1-mini, Groq/Cerebras-hosted Llama) would put LLM answers at ~1.3-1.6 s. Needs the
   Hindi/Telugu quality eval in `05-ai/ai-evaluation.md` before it becomes the default.
6. **Prompt and tool diet.** Prompts are 760-850 tokens with 4-9 tool schemas; trim the tool set
   per agent and the instructions to cut prefill (part of the 0.3-0.5 s first-token time).
7. **Endpointing guardrails.** The faster end-of-speech raises the chance of talking over a
   caller's mid-sentence pause. Keep `VOICEOPS_MIN_ENDPOINTING_DELAY` at 0.25-0.4 s, and add
   the LiveKit turn-detector model back only if a local (not cloud) model is used under
   `worker start`, with `max_endpointing_delay` capped at 1 s.
8. **Observability in the product.** Surface p50/p95 time-to-first-audio per agent on the
   Overview from the `turn.metrics` events, so regressions and provider degradations show up
   without a probe.
9. **Production placement.** Run the worker with `start` (not `dev`), in the same region as
   LiveKit (India South) and Sarvam, on Postgres (one 498 ms retrieval outlier was SQLite lock
   contention with event inserts).

## 5. Expected outcome

| Scenario | First audio | Full answer starts |
|---|---|---|
| Today's defaults, LLM answer (measured) | 2.2-2.9 s | same |
| + acknowledgement (measured) | 1.03-1.12 s | 2.6-3.5 s |
| + cached acknowledgement audio (step 4) | ~0.8 s | 2.2-2.9 s |
| FAQ / deterministic fast path (step 3) | ~0.8 s | ~0.8 s |
| + fast LLM provider (step 5) | ~0.8 s (ack) | 1.3-1.6 s |

## 6. Observability shipped (2026-09-05)

Every call now records what it ran with and how long each turn took, so changes can be compared
on real traffic instead of probe runs:

- **`call.config`** (once per call, from `voiceops_runtime/turn_tracker.py::config_snapshot`): every
  latency knob (model, STT model and sensitivity, turn detection, VAD silence, endpointing, TTS
  chunking and buffer, prefetch, acknowledgement) plus a `config_key` hash of them.
- **`turn.summary`** (once per caller turn, `TurnTracker`): caller stopped, transcript wait, model first
  token, tool time, speech first byte, **time to first audio**, reply length, tokens, what the caller
  said. Emitted when the next turn starts or at hangup, so late-arriving metrics are included and an
  acknowledgement filler still counts as first audio.
- **API**: `GET /v1/analytics/latency?range=&agent_id=` (percentiles vs the 1 s target, stage profile,
  per-day series, per configuration / agent / model / tool, slowest turns) and `GET /v1/calls/{id}/turns`.
  Aggregation lives in `app/latency_metrics.py`.
- **Console**: the **Performance** page (nav, analyst role and above) and a "Response timing, turn by
  turn" card on each call, with the runtime settings the call used.

Note: `ttfa_ms` starts at the worker's own end-of-speech detection (Silero, ~0.3-0.45 s after the
caller's last word), so it reads 0.3-0.6 s lower than the probe, which starts at the last audio sample.
Compare like with like: probe runs against probe runs, dashboard turns against dashboard turns.

Workflow for a tuning round: change a knob (env var), restart the worker, make calls, then compare
the new `config_key` row with the previous one on the Performance page.

## 7. Where it landed (2026-09-05)

The engine rewrite (docs/03-architecture/voice-agent-runtime-audit.md, section 11) replaced steps
3-5 above. Measured with `scripts/latency_probe.py` on the three WAVs built by
`scripts/make_probe_wav.py`: FAQ from the knowledge base 1.2-1.7 s, booking turns 1.2-1.7 s
(worker-side 0.58-1.03 s, no model call), model turns 2.4-2.8 s, opening 1.6-2.3 s after join.
Knobs that matter now: `VOICEOPS_MIN_ENDPOINTING_DELAY` (0.4; 0.25 answered half-sentences),
`VOICEOPS_STT_LANGUAGE` (configured; auto mislabels fragments), `VOICEOPS_ACK_AFTER_MS` (650),
`VOICEOPS_LLM_TIMEOUT_S` (4) and `VOICEOPS_LLM_FALLBACK_MODEL`, `VOICEOPS_OPENING_CACHE`,
`VOICEOPS_IDLE_PROCESSES`. Run the worker under `scripts/run_worker.py` in production.

## 8. Speech continuity (2026-09-05, later)

`scripts/latency_probe.py` now reports the agent audio heard per reply and the silences inside it.
Clause-level synthesis of a ready reply produced 0.5-0.8 s seams; whole replies are now synthesised
per sentence (`speech_tuning.AdaptiveClauseStream`), leaving only the voice's 0.3-0.4 s pauses at
commas and sentence ends. Interruptions need 0.6 s of speech with a transcribed word; a false one
resumes after 1.0 s; `turn_detector.RuleTurnDetector` waits up to 1.4 s after a dangling word, a
comma or a half-dictated phone number. Knobs: `VOICEOPS_RULE_TURN_DETECTION`,
`VOICEOPS_MAX_ENDPOINTING_DELAY`, `VOICEOPS_INTERRUPTION_MIN_DURATION`, `VOICEOPS_INTERRUPTION_MIN_WORDS`,
`VOICEOPS_FALSE_INTERRUPTION_TIMEOUT`, `VOICEOPS_LLM_ATTEMPT_TIMEOUT_S`, `VOICEOPS_LLM_MAX_TOKENS_INDIC`.
