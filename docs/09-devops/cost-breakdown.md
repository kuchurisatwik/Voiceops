# Cost Breakdown (per call)

## Simply put

Every minute a call is connected, VoiceOps spends a small amount of money on
outside services (phone line, speech-to-text, text-to-speech, the AI model) plus
our own servers. This page shows exactly how much, and where it goes.

Our rule (ADR-0003): **stay at or below INR 5 per minute, and aim for INR 3–4.**

All numbers below come from the cost simulator (`app/cost_sim.py`), which uses the
*same* pricing config and calculator the live system uses for real billing. So
these estimates reconcile with real accounting — they are not a separate guess.

Reproduce them any time:

```powershell
# from apps/api
.\.venv\Scripts\python.exe scripts\cost_sim.py
```

## Why we track this

Voice AI can get expensive fast if every caller turn hits a large language model.
Our whole design (routing hierarchy, ADR-0004) exists to keep cost low by
answering most turns *without* the LLM. This page proves the design works: even a
10-minute call stays comfortably in the target band.

## Where the money goes (one connected minute)

Think of the cost of one minute like a pie. Here is the pie for a typical
Indian-English call:

```
TTS (speaking)        ~42%   the biggest cost — generating the voice audio
Telephony (phone)     ~28%   the carrier minute
STT (listening)       ~14%   turning caller audio into text
Infra (our servers)   ~14%   compute for the call
Tools + LLM           ~2%    the AI model is almost free per call, by design
```

The AI model (LLM) is the *smallest* slice. That is the point: good routing means
the model is used sparingly, so the expensive parts are the phone line and voice
synthesis, not the AI.

## Itemised example — a 3-minute English call

Real output of the simulator for scenario `3min-en-IN`:

| Component        | Cost (INR) | Share |
|------------------|-----------:|------:|
| TTS (voice out)  |     4.5000 | 42.0% |
| Telephony        |     3.0000 | 28.0% |
| STT (voice in)   |     1.5000 | 14.0% |
| Infra allocation |     1.5000 | 14.0% |
| Tool calls       |     0.2000 |  1.9% |
| LLM input        |     0.0180 |  0.2% |
| LLM output       |     0.0058 |  0.1% |
| **Total**        | **10.7238**|  100% |
| **Per minute**   |  **3.5746**|       |

## The full validation matrix

The roadmap (R4) requires 1 / 3 / 5 / 10-minute calls across Telugu, Hindi,
Indian English, and mixed-language. Every one lands in the target band:

| Scenario     | Total INR | INR/min | Band   |
|--------------|----------:|--------:|--------|
| 1min-te      |    3.4474 |  3.4474 | TARGET |
| 1min-hi      |    3.3574 |  3.3574 | TARGET |
| 1min-en-IN   |    3.5079 |  3.5079 | TARGET |
| 1min-mixed   |    3.5685 |  3.5685 | TARGET |
| 3min-te      |   10.5421 |  3.5140 | TARGET |
| 3min-hi      |   10.2721 |  3.4240 | TARGET |
| 3min-en-IN   |   10.7238 |  3.5746 | TARGET |
| 3min-mixed   |   10.9054 |  3.6351 | TARGET |
| 5min-te      |   17.6368 |  3.5274 | TARGET |
| 5min-hi      |   17.1868 |  3.4374 | TARGET |
| 5min-en-IN   |   17.9396 |  3.5879 | TARGET |
| 5min-mixed   |   18.2424 |  3.6485 | TARGET |
| 10min-te     |   35.0736 |  3.5074 | TARGET |
| 10min-hi     |   34.1736 |  3.4174 | TARGET |
| 10min-en-IN  |   35.6792 |  3.5679 | TARGET |
| 10min-mixed  |   36.2848 |  3.6285 | TARGET |

**16 / 16 scenarios within the INR 3–4 target band** (hard limit 5.0/min).

Per-minute cost is essentially flat as calls get longer, which is what we want:
no runaway cost on long calls.

## How the numbers are produced (technical)

- **Rates** live in `app/pricing.py` (`PricingConfig`, ADR-0005: pricing-as-config).
  LLM rates are INR 4 / 1M input tokens and INR 16 / 1M output tokens.
- **Calculator**: `app/cost.py` (`ProviderCostCalculator`, `UsageAccumulator`)
  converts raw usage (STT seconds, TTS characters, tokens, telephony minutes,
  tool calls) into per-component INR. This is the exact class used at call time in
  `app/services/call_service.py`, where cost is derived from server-side usage —
  never trusted from the client.
- **Simulator**: `app/cost_sim.py` feeds illustrative per-language usage into that
  calculator. The usage figures (`_PER_MIN`, `_STT_SECONDS_PER_MIN`,
  `_TOOLS_PER_MIN`) are the knobs to tune once real telemetry is available; the
  calculator itself does not change.
- **Tests**: `tests/test_cost_sim.py` asserts every scenario stays within band.

## What to do next

1. Once real calls flow, replace the illustrative `_PER_MIN` usage in
   `cost_sim.py` with measured averages from analytics.
2. Watch the live `avg_cost_per_minute_inr` on the dashboard / `GET
   /v1/analytics/overview`; the dashboard highlights it red if it exceeds INR 5.
3. If TTS dominates too much, shorten agent replies (fewer characters) — that is
   the single biggest lever on cost.
