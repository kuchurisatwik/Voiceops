# VoiceOps Runtime (LiveKit realtime voice worker)

Phase 1 skeleton. Owns only live call-session state and publishes durable events
to the control plane. All providers sit behind swappable interfaces (decision Q-005).

Pipeline: Telephony/SIP → LiveKit Agents → STT (Deepgram Flux) → Context Builder
→ LLM (GPT-4.1 mini) → TTS (Cartesia) → LiveKit → caller. The runtime never
writes durable business state on the hot call path — it emits signed events.

## What exists now

- `voiceops_runtime/providers.py` — `STTProvider` / `LLMProvider` / `TTSProvider` /
  `TelephonyProvider` Protocols + mock implementations (no external credentials
  needed). Production adapters (Deepgram, OpenAI, Cartesia, Exotel/Twilio)
  implement the same Protocols and are selected by config.
- `voiceops_runtime/session.py` — `CallSession` orchestrator. Enforces the
  mandatory spoken AI + recording disclosure (decision Q-004) *before* any
  conversation, then runs the STT → LLM → TTS loop and emits durable events.
- `voiceops_runtime/publisher.py` — HMAC-signs events and POSTs them to the
  control plane's `/internal/events` (matches the server's webhook verifier).
- `simulate_call.py` — drives a full mock inbound call end-to-end against a
  running control plane (proves persistence + RLS + audit without any provider).

## Run a simulated call

```powershell
# with the control plane running and an org + agent created:
python simulate_call.py --org <org_id> --agent <agent_id> `
  --control-plane http://localhost:8000 --secret <APP_INTERNAL_EVENT_SECRET>
```

## Not yet wired (needs credentials / infra)

Real LiveKit session + SIP, real Deepgram/OpenAI/Cartesia adapters, and real
telephony provisioning. These slot in behind the existing Protocols.
