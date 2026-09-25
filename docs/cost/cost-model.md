# What a minute actually costs

Rates verified against each provider's published pricing on **2026-09-13**. Where a figure is an
estimate rather than a published rate, it says so - a number nobody can trace is worse than no
number, because it gets quoted.

## Verified: the services we buy per call

| Service | Rate | Billing unit | Source |
|---------|------|--------------|--------|
| Speech to text (saarika) | INR 30 / hour | per second, rounded up per request | Sarvam published pricing |
| Text to speech (bulbul:v3) | INR 30 / 10,000 chars | per character, rounded up per request | Sarvam published pricing |
| Language model in (Sarvam 105B) | INR 29.28 / 1M tokens | per token | Sarvam published pricing |
| Language model out (Sarvam 105B) | INR 73.2 / 1M tokens | per token | Sarvam published pricing |
| Built-in tools | INR 0 | per invocation | they write to our own database |

### What was wrong before

- **The model was priced at INR 4 in / 16 out per 1M** - 7.3x and 4.6x below Sarvam's published
  105B rates. Those figures predated the current price list and were never revisited.
- **Tools were charged INR 0.20 per invocation**, which nobody pays. Booking, lookup and record
  write to our own database; a webhook calls the tenant's own endpoint. It put roughly
  INR 0.06/min of imaginary cost on every dashboard.

Speech-to-text and text-to-speech were already correct.

### Deliberately not modelled

Sarvam publishes a 25-65% discount on cached input tokens. It is not applied, because we have not
confirmed we receive it, and counting a discount we may not get would understate cost again.

## Estimates: not yet verified against an invoice

| Item | Assumed | Why it is a guess |
|------|---------|-------------------|
| Telephony | INR 1.00 / minute | An Indian inbound SIP minute, provider and plan dependent. No invoice yet. |
| Platform | INR 0.85 / minute | LiveKit Cloud agent-session minute (~USD 0.01) plus the worker's own compute, at INR 85/USD. |

Both are overridable per deployment (`APP_PRICING_*`) and per tenant (`provider_configs`), and the
dashboard labels them as estimates rather than presenting them as fact.

## How usage is measured

- **STT seconds** - the larger of transcribed-segment seconds and *connected* seconds. Streaming
  recognition bills for the audio streamed, silence included, so the connected figure is normally
  the real one.
- **TTS characters** - counted by the plugin as it synthesises. A greeting served from the local
  cache is not counted, because no request is made. The *first* synthesis into that cache happens
  over REST and is billed by Sarvam but not counted here - roughly 1,200 characters
  (about INR 0.004) per worker start, a known and deliberate under-count.
- **LLM tokens** - real counts when the provider reports them. A reply that is interrupted never
  reports, so prompt and completion characters are converted at four characters per token and the
  larger of the two is used. Indic scripts tokenise worse than four characters per token, so this
  fallback under-counts Hindi and Telugu.

## Reading the dashboard

The per-minute breakdown recomputes from each call's stored usage at **today's** rates, so a rate
correction is reflected immediately. Each service is reported on its own line: transcription and
synthesis are bought separately and move independently, and a merged "speech" figure cannot tell
you which one to attack.

A call's stored `cost_estimate` is written once, when the call ends. That is right when rates
change and wrong when they were incorrect, so `scripts/reprice_calls.py` recomputes stored
estimates from recorded usage:

    python scripts/reprice_calls.py --dry-run
    python scripts/reprice_calls.py --apply

Run on 2026-09-13: 74 calls repriced, 63 already correct, 40 skipped for having no recorded usage.
Individual calls moved by up to 24%; the total barely moved (-0.44 INR over 552) because the two
corrections pull in opposite directions.

## Measured on real calls (2026-09-13)

A Hindi furniture-shop call, per minute:

    telephony      1.00   estimate
    transcription  0.11   verified
    voice          1.34   verified
    model          0.28   verified
    tools          0.00   verified
    platform       0.85   estimate
    ----------------------------
    total          3.58
    excluding telephony and platform: 1.73

**The services we actually buy come to about INR 1.73 per minute.** The rest is telephony and
platform, both still estimates.
