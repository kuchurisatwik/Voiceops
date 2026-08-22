# Unit Economics

The internal cost view of a VoiceOps call: what a connected minute costs us, how
that relates to the customer price, and the levers that protect margin. Currency is
**INR**. This is the internal counterpart to the customer-facing
[`pricing.md`](./pricing.md).

> **Provider rates used below are illustrative configuration, not permanent
> assumptions (ADR-0005).** Provider prices change; they live in configuration /
> `provider_configs`, and a `ProviderCostCalculator` converts measured usage into
> INR at the currently configured rates. Do not treat these numbers as fixed.

## The cost target (ADR-0003)

Internal **variable cost per connected call minute**, measured as a **fleet-level
average** (not a per-call cap):

| Band | INR / connected minute |
|---|---|
| **Target** | 3–4 |
| **Warning** | 4–4.5 |
| **Hard limit** | 5 |

Individual calls may exceed the average only when an explicit fallback policy
permits (ADR-0004). If unit economics are wrong, the product is not viable — so
this ceiling is enforced by the cost runtime, not just documented.

## Cost components

Each active call maintains a live estimated cost state broken down by component
(ADR-0003):

- `telephony_cost` — PSTN/SIP minutes.
- `stt_cost` — Sarvam STT (speech→text).
- `tts_cost` — Sarvam Bulbul v3 (text→speech).
- `llm_input_cost` + `llm_output_cost` — Sarvam LLM tokens.
- `tool_cost` — tool/external API invocations.
- `infra_allocation` — hosting/data allocation per minute.
- `total_estimated_cost` — the sum, tracked live.

## Illustrative provider rates (config — ADR-0005)

Current published Sarvam rates, treated as configuration values:

| Provider metric | Illustrative rate |
|---|---|
| STT | INR 30 / hour (= INR 0.50 / min) |
| Bulbul v3 TTS | INR 30 / 10,000 characters |
| Chat LLM input (`sarvam-105b`) | INR 4 / M input tokens |
| Chat LLM output (`sarvam-105b`) | INR 16 / M output tokens |
| Chat LLM output (`sarvam-30b`, fast default) | ~INR 10 / M output tokens |

The fast default is `sarvam-30b`; `sarvam-105b` is the policy-gated fallback
(ADR-0004). Telephony and infra are additional and provider/region dependent.

## Illustrative cost-per-minute (structure, not a quote)

A one-minute call that answers most turns cheaply (deterministic / business-state /
tool) and uses the fast LLM sparingly, with short responses (1–2 sentences):

| Component | Illustrative INR/min |
|---|---|
| Telephony | ~1.00 |
| STT (~0.50/min) | ~0.50 |
| TTS (short responses) | ~0.40 |
| LLM (fast `sarvam-30b`, few turns) | ~0.05 |
| Tool + infra allocation | ~0.30 |
| **Total** | **~2.25** |

This illustrates *how* the target band is reached — cheap routing + short responses
keep a call inside INR 3–4. The exact figure comes from measured `usage_events` at
the configured rates, never from constants.

## How customer price relates to internal cost/min

- The customer pays a **subscription + included bundle + per-minute overage**
  ([`pricing.md`](./pricing.md), Q-008).
- Internally, each connected minute costs the fleet-average INR figure above.
- **Gross margin per minute (illustrative)** = customer effective INR/min − internal
  INR/min. Example: at an illustrative INR 7/min effective customer rate and ~INR
  2.25/min internal cost, gross margin ≈ INR 4.75/min (~68%). Numbers are illustrative;
  the relationship (price comfortably above the cost band) is the point.
- Because both the bill and the cost derive from the same `usage_events` at
  configured rates, margin is measurable per call and per tenant.

## Levers that protect margin

Margin is protected by architecture, not by cutting quality:

1. **Routing hierarchy (ADR-0004)** — never call the LLM on every turn. Resolve
   turns deterministic → business-state → tool → RAG → fast LLM → policy-gated
   fallback. Cheaper routes answer most turns.
2. **Response-length policy** — default 1–2 short sentences; shorter responses cut
   both TTS characters and LLM output tokens (the most expensive token class).
3. **Caching** — RAG/retrieval and repeated answers are cached; RAG runs only when
   the relevance decision fires, not on every turn.
4. **Amplification guards** — bounded tool loops, LLM retries, TTS regeneration,
   and fallback repeats stop runaway spend (ADR-0003).
5. **Fallback discipline** — the stronger, more expensive model is used only when a
   recorded policy reason permits (ADR-0002/0004).

Cost optimisation must never override speech quality or the TTFA latency target;
when they conflict, the fallback policy decides explicitly (ADR-0003/0006).

## Related documents

- [`pricing.md`](./pricing.md) — customer-facing model
- [`capacity-planning.md`](./capacity-planning.md) — cost/latency at scale
- [`../04-decisions/ADR-0003-cost-target.md`](../04-decisions/ADR-0003-cost-target.md) — cost bands
- [`../04-decisions/ADR-0005-pricing-as-config.md`](../04-decisions/ADR-0005-pricing-as-config.md) — pricing as config
- [`../04-decisions/ADR-0004-routing-hierarchy.md`](../04-decisions/ADR-0004-routing-hierarchy.md) — routing hierarchy
- [`../03-architecture/cost-performance-architecture.md`](../03-architecture/cost-performance-architecture.md) — cost runtime
