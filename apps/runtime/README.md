# VoiceOps Runtime (LiveKit realtime voice worker)

R1 streaming skeleton. Owns only live call-session state and publishes durable,
signed events to the control plane. All providers sit behind **streaming**
Protocols (ADR-0006) so the runtime can begin speaking on the first safe chunk
and hit the TTFA < 800 ms target. Providers are configuration (ADR-0002).

Pipeline (ADR-0006): Telephony/SIP → LiveKit → streaming STT → routing decision →
streamed LLM (only when chosen) → chunk-level TTS → playback. The runtime never
writes durable business state on the hot path — it emits signed events, and it
never prices anything: `call.ended` carries a usage block that the control plane
prices at the tenant's configured rates (ADR-0005).

## What exists now (mocks-first)

- `voiceops_runtime/providers.py` — **streaming** `STTProvider` (incremental
  `STTResult`), `LLMProvider` (streamed text), `TTSProvider` (chunked audio), and
  `TelephonyProvider` Protocols, plus deterministic mock implementations (no
  external credentials). Includes the `Language` enum (Telugu / Hindi / Indian
  English, ADR-0001).
- `voiceops_runtime/voices.py` — per-language `VoiceMap` (language → voice →
  provider, ADR-0001). A single global voice is not allowed.
- `voiceops_runtime/session.py` — streaming `CallSession`. Plays the mandatory
  per-language disclosure (Q-004) before any conversation, then runs
  streaming STT → route → streamed LLM → chunk TTS → playback, measures TTFA per
  turn, accumulates usage, and emits fine-grained lifecycle events
  (`call.started`, `call.connected`, `stt.*`, `intent.detected`, `llm.*`,
  `tts.started/first_audio/completed`, `call.transcript.ready`, `recording.ready`,
  `call.ended`).
- `voiceops_runtime/publisher.py` — HMAC-signs events and POSTs them to the
  control plane's `/internal/events`.
- `simulate_call.py` — drives a full mock inbound call end-to-end in Telugu,
  Hindi, or Indian English against a running control plane.

## Run the tests

```powershell
# from apps/runtime, using the API venv (which has pytest):
..\api\.venv\Scripts\python.exe -m pip install -e .
..\api\.venv\Scripts\python.exe -m pytest -q
```

## Run a simulated call

```powershell
# with the control plane running and an org + agent created:
python simulate_call.py --org <org_id> --agent <agent_id> `
  --control-plane http://localhost:8000 --secret <APP_INTERNAL_EVENT_SECRET> `
  --language en-IN   # or hi / te
```

## Not yet wired (R1 continuation → then real services)

- Full **routing hierarchy** (ADR-0004) — R1 uses the LLM per turn but already
  records `routing_strategy` on `intent.detected`; the deterministic/business-state/
  tool/RAG routing lands in R2.
- Real **LiveKit** session + SIP, real **Sarvam** STT / Bulbul v3 TTS / LLM
  adapters, and real telephony provisioning. These implement the same streaming
  Protocols and are selected by config once the mock end-to-end path is proven
  (it is — see `apps/api/tests/test_runtime_e2e.py`).
- Real **barge-in** (caller interrupts playback) — structured for in the loop;
  requires the real media layer.
