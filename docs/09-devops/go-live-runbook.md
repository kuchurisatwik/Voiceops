# Go-Live Runbook — taking VoiceOps from mock to real

## Simply put

Everything in VoiceOps works today except three things that need the outside
world: a real phone number, a real voice-media server (LiveKit), and a way to
take payments. This runbook is the checklist to switch each one from "mock" to
"live" — in the safe order, with a test at every step.

Nothing here is new code. The adapters are already wired behind configuration, so
going live is mostly credentials + a few flips of a switch.

## The three things we're turning on

```
1. Telephony   -> a phone number + LiveKit SIP so real callers connect
2. STT         -> real speech-to-text on that live call audio
3. Payments    -> charge the invoices we already generate
```

Do them in this order. Each step is independently testable, and earlier steps
de-risk later ones.

---

## Before you start (prerequisites)

- The control plane deployed on Postgres (not SQLite) with migrations applied.
- Redis/Valkey reachable (shared rate-limit / replay / toll-fraud state).
- A Sarvam API key (already proven for TTS + LLM).
- Secrets set from your secret manager, never in source:
  - `APP_SECRET_KEY` (>= 32 bytes; the app refuses to boot otherwise in non-local)
  - `APP_DATABASE_URL` (app role), `APP_MIGRATION_DATABASE_URL` (owner role)
  - `APP_INTERNAL_EVENT_SECRET` (runtime <-> control-plane signing)
  - `APP_RECORDING_URL_SECRET`, `APP_REDIS_URL`, `APP_ENVIRONMENT=production`

Verify the base system first:

```powershell
# from apps/api
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest -q          # expect green
```

---

## Step 1 — Telephony (phone number + LiveKit)

### 1a. Provision the number (external, long lead time)

- Register a business number through an India SIP-capable provider and complete
  **TRAI compliance + DLT registration**. This has external lead time — start it
  well before you need it (roadmap "external track", begins in R0).
- Get SIP trunk credentials from the provider.

### 1b. Stand up LiveKit

- Deploy LiveKit (cloud or self-hosted) and create a SIP inbound trunk that points
  at your provisioned number.
- Collect `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
- Install the SDK in the runtime environment:

```powershell
# in the runtime venv
pip install livekit-api livekit
```

### 1c. Flip the runtime to live telephony

In the runtime `.env` (gitignored):

```dotenv
VOICEOPS_TELEPHONY_PROVIDER=livekit
LIVEKIT_URL=wss://your-livekit-host
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
```

### 1d. What the code already does

The `LiveKitTelephony` adapter (`apps/runtime/voiceops_runtime/adapters/telephony.py`)
implements the call-control state machine (answer -> ensure room, play -> publish
audio, hangup -> close room) and is unit-tested. The only parts that run for the
first time against live infra are the LiveKit SDK calls and the WebRTC media
frames. Assign the number to a deployed agent as usual
(`POST /v1/agents/{id}/deploy`).

### 1e. Verify

- Place a test call to the number. Confirm: the AI disclosure plays in the greeting
  language, a two-way conversation holds, and a call record appears with a
  transcript, timeline, and cost.
- Watch `GET /metrics` and the dashboard during the call.

**Rollback:** set `VOICEOPS_TELEPHONY_PROVIDER=mock` and redeploy the runtime. No
control-plane change needed.

---

## Step 2 — Real STT on live audio

The Sarvam STT adapter (`SarvamSTT`) is already real (REST). It only needs live
call audio, which Step 1 provides.

```dotenv
VOICEOPS_STT_PROVIDER=sarvam
SARVAM_API_KEY=...          # same key as TTS/LLM
SARVAM_STT_MODEL=saarika:v2.5
```

### Verify

- On a test call, speak in Telugu, Hindi, and Indian English (and a code-switched
  sentence). Confirm the transcript segments carry the right per-turn language and
  the agent responds sensibly.
- Check time-to-first-audio (TTFA) on the dashboard stays under the 800 ms target
  for normal turns.

**Note:** the first cut buffers audio and returns one final result per turn. If
latency needs improvement, switch to Sarvam's WebSocket streaming endpoint — that
is an internal change behind the same `STTProvider` Protocol, no call-site changes.

---

## Step 3 — Payments (charge the invoices)

Billing already meters usage and generates immutable invoices (ADR-0008). Step 3
connects a payment provider at the invoice boundary.

### 3a. Choose a provider

- India-first: **Razorpay** (UPI/cards/netbanking) is the natural default;
  Stripe works for international. Pick one payment provider of record.

### 3b. Wire it at the invoice boundary (small, contained change)

- On `generate_invoice`, create a matching payment order/intent with the provider
  and store its id on the invoice.
- Add a signed **webhook** endpoint (mirror `/internal/events` HMAC verification)
  to receive `payment.succeeded` / `payment.failed` and flip the invoice
  `status` to `paid` / keep `issued`.
- Add a customer billing portal link (provider-hosted) or a pay button in the
  dashboard.

### 3c. Guardrails

- Never store card data (use the provider's tokenized/hosted flow — stays out of
  PCI scope).
- Reconcile monthly: provider payouts vs `invoices` totals vs `usage_events`.

### Verify

- Generate an invoice in a sandbox, complete a test payment, confirm the webhook
  marks it `paid`, and confirm reconciliation matches.

---

## Final go-live checklist (for real clinics)

- [ ] Number provisioned; TRAI/DLT registration complete
- [ ] LiveKit deployed; SIP trunk -> number; SDK installed in runtime
- [ ] Runtime: `VOICEOPS_TELEPHONY_PROVIDER=livekit` + LiveKit creds
- [ ] Runtime: `VOICEOPS_STT_PROVIDER=sarvam` (+ STT/TTS/LLM keys)
- [ ] Test call verified: disclosure, two-way convo, transcript, cost, TTFA < 800 ms
- [ ] Payment provider integrated at the invoice boundary; webhook verified
- [ ] Retention job scheduled (`scripts/run_retention.py` on cron/scheduled task)
- [ ] Regression suite green (API + runtime); load test at target concurrency
- [ ] SOC 2 readiness + India DPDP compliance checkpoint signed off
- [ ] Deploy + rollback rehearsed and documented

## Rollback posture

Each live provider is selected by configuration, so any step reverts to mock with
a config flip and a redeploy — no code change. Billing is additive: not wiring
payments simply leaves invoices in `issued` status; metering and invoicing keep
working.
