# VoiceOps Telephony (Exotel -> SIP -> LiveKit -> Agent Worker)

This is the live-call path. A caller dials your Exotel number, Exotel forwards the
call over SIP to LiveKit, LiveKit drops it in a room, and the agent worker
(Sarvam STT + LLM + TTS) talks to the caller.

```
Caller -> Exotel number -> SIP -> LiveKit trunk -> room -> Agent Worker -> VoiceOps
```

## Prerequisites

- `apps/runtime/.venv` with the LiveKit stack installed:
  `pip install -e ".[livekit]"`
- `.env` filled in: `SARVAM_API_KEY`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
- The control plane running (so call events are recorded).

## Step 1 - Run the agent worker

The worker is a long-running process that joins each call.

```
.venv/Scripts/python.exe -m voiceops_runtime.worker dev     # local testing
.venv/Scripts/python.exe -m voiceops_runtime.worker start   # production
```

It registers under the name `voiceops-inbound` and waits for calls. Leave it running.

Notes:
- The AI + recording disclosure is spoken first on every call (compliance).
- LLM model: the LiveKit Sarvam plugin uses different model IDs than the REST
  adapter. Default is `sarvam-m`; override with `SARVAM_LIVEKIT_LLM_MODEL`.
  Valid: `sarvam-m`, `sarvam-30b`, `sarvam-30b-16k`, `sarvam-105b`, `sarvam-105b-32k`.

## Step 2 - Create the LiveKit SIP trunk + dispatch rule

Preview first (read-only, changes nothing):

```
.venv/Scripts/python.exe scripts/setup_sip_trunk.py --dry-run
```

Then create for real, passing your Exotel number(s):

```
.venv/Scripts/python.exe scripts/setup_sip_trunk.py --numbers +914012345678
```

This makes an inbound trunk plus a dispatch rule that routes each call to a new
room and dispatches the `voiceops-inbound` agent. The script prints the LiveKit
SIP address at the end (for this project: `voiceops-dhf71vni.sip.livekit.cloud`).
Confirm the exact address in LiveKit Cloud > Telephony > SIP.

## Step 3 - Point Exotel at LiveKit (do this with Exotel support)

Exotel's App Bazaar voicebot flow is NOT used here. You want Exotel to forward
the raw call over SIP. Click "Talk to our Telephony Expert" in the Exotel
dashboard and request:

  "Please forward inbound calls for our number <YOUR NUMBER> over SIP to our
   LiveKit SIP address: voiceops-dhf71vni.sip.livekit.cloud (SIP over TLS)."

Give them the number and that SIP address. They configure the origination/SIP
forward on their side.

Important:
- Your current Exotel number is a TRIAL number. Trial numbers usually only call
  verified numbers and have limits.
- Production requires DLT/TRAI registration (2-4 weeks). Start that now.

## Step 4 - Verify

1. Worker running (Step 1) and SIP trunk created (Step 2).
2. Exotel forwarding live (Step 3).
3. Call your number from a verified phone.
4. You should hear the disclosure, then the agent.
5. Open the control-plane Calls screen - the call, transcript, and cost appear.

## Troubleshooting

- Call rings, no answer: the dispatch rule or Exotel SIP forward is wrong. Re-run
  `setup_sip_trunk.py --dry-run` and confirm a rule dispatches `voiceops-inbound`.
- Answers but silent / cuts you off: VAD/endpointing tuning - adjust
  `min_endpointing_delay` in worker.py.
- No call in the dashboard: the worker cannot reach the control plane. Check
  `CONTROL_PLANE_URL` and `APP_INTERNAL_EVENT_SECRET`.
