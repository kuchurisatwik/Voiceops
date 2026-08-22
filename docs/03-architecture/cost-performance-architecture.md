# VoiceOps — Cost & Performance Architecture

_The most important architecture document. It defines how VoiceOps keeps calls
profitable and fast at the same time. It implements the cost target (ADR-0003),
routing hierarchy (ADR-0004), pricing-as-config (ADR-0005), and the streaming/TTFA
target (ADR-0006). Currency is **INR throughout**. No price here is permanent —
all rates are configuration (ADR-0005)._

## 1. Why this exists

Unit economics decide whether the product is viable. A voice call spends money on
telephony, STT, TTS, LLM tokens, tools, and infrastructure. Without an explicit,
measured budget, LLM-heavy behaviour quietly makes calls unprofitable.

The fleet cost target (ADR-0003), a **fleet-level average per connected minute**:

| Band | INR / connected minute |
|---|---|
| Target | 3–4 |
| Warning | 4–4.5 |
| Hard limit | 5 |

The target is an average, not a per-call cap. An individual call may exceed it
only when an explicit fallback policy permits (ADR-0004), within `fallback_budget`.

## 2. The cost runtime

Five components track and bound per-call spend. They run **alongside** the audio
pipeline, never in front of it (ADR-0006, see §7).

```
   measured usage                         budgets + policy
        │                                       │
        ▼                                       ▼
 ProviderCostCalculator ──► CostEstimator ──► CostBudgetPolicy ──► CostController
   (usage → INR)            (live per-call     (thresholds,          (enforce /
        │                    cost state)        fallback rules)       guard / act)
        ▼
 UsageEventRecorder ──► durable append-oriented usage/cost facts (PostgreSQL)
```

| Component | Responsibility |
|---|---|
| **ProviderCostCalculator** | Pure function: converts measured usage (STT seconds, TTS characters, LLM input/output tokens, telephony minutes, tool invocations) into INR using the **currently configured** rates (ADR-0005). Unit-tested. |
| **CostEstimator** | Maintains the live per-call estimated cost state, broken down by component, updated as usage accrues. |
| **CostBudgetPolicy** | Holds the exposed budgets and thresholds and decides when a call is approaching/over budget and whether a fallback is permitted. |
| **UsageEventRecorder** | Records usage as durable, append-oriented facts (`usage_events`, `provider_usage`, `cost_events`) so billing, analytics, and unit economics all derive from the same source. |
| **CostController** | Enforces decisions at runtime: applies guards, bounds amplification, and triggers fallback/transfer per policy — without blocking the hot path. |

## 3. Live per-call cost state

Each active call maintains a live estimated cost state (held in Redis during the
call under `voice:{organization_id}:call:{call_id}:state`, persisted durably at
completion). Every component is tracked (ADR-0003):

| Field | Tracks |
|---|---|
| `telephony_cost` | Connected minutes via the telephony provider. |
| `stt_cost` | Streaming speech-to-text usage. |
| `tts_cost` | Synthesized characters. |
| `llm_input_cost` | LLM input (prompt) tokens. |
| `llm_output_cost` | LLM output (generated) tokens. |
| `tool_cost` | Tool invocations. |
| `infra_allocation` | Allocated infrastructure cost per call. |
| `total_estimated_cost` | Sum of the above — the live number budgets act on. |

## 4. Exposed budgets (ADR-0003)

The runtime exposes and enforces four budget values, resolvable per tenant/agent:

| Budget | Meaning |
|---|---|
| `target_per_minute` | The healthy operating rate (INR 3–4/min band). |
| `warning_threshold` | Approaching the ceiling (INR 4–4.5/min) — tighten behaviour, raise signals. |
| `hard_limit` | The ceiling (INR 5/min) — no normal call should cross this. |
| `fallback_budget` | The bounded extra spend a call may use when a fallback policy explicitly permits it (ADR-0004). |

Behaviour as a call climbs the bands: at `warning_threshold` the policy tightens
(prefer cheaper strategies, shorter responses); at `hard_limit` the CostController
stops runaway behaviour and escalates (e.g. human transfer) rather than spending
without bound. Cost control must never override speech quality or the latency
target — when they conflict, the fallback policy decides explicitly (ADR-0003).

## 5. Runaway-spend guards

The single biggest cost driver is calling the LLM (and re-doing work) when a
cheaper strategy would answer (ADR-0004). The CostController bounds and audits
every amplification pattern:

| Guard | What it bounds |
|---|---|
| **Tool loops** | Repeated calls to the same tool in one turn/call. |
| **Repeated RAG** | Re-running retrieval for the same/similar query; relevance-gated + cached. |
| **LLM retries** | Excessive retries on a single turn. |
| **TTS regeneration** | Re-synthesizing the same audio repeatedly. |
| **Infinite workflow loops** | Workflows that never advance to a terminal state. |
| **Repeated fallback** | Repeatedly escalating to the stronger model; counted against `fallback_budget`. |

Each guard has a bounded count/limit and every trip is audited. When a bound is
hit, the runtime degrades safely (retry → alternate provider → human transfer, per
ADR-0002) rather than spending without limit.

## 6. Pricing as configuration (ADR-0005)

Prices change, so they live in configuration / the `provider_configs` table, never
as code constants. The `ProviderCostCalculator` reads the **currently configured**
rates and converts usage to INR. Rates (including per-tenant negotiated rates) can
change without a code deploy, and historical cost records reference the rate that
applied at the time.

Current published **Sarvam rates — illustrative, treated as configuration values,
not permanent assumptions** (ADR-0005):

| Provider usage | Illustrative configured rate |
|---|---|
| STT | INR 30 / hour |
| Bulbul v3 TTS | INR 30 / 10,000 characters |
| Chat LLM — input (`sarvam-105b`) | INR 4 / 1M input tokens |
| Chat LLM — output (`sarvam-105b`) | INR 16 / 1M output tokens |
| Chat LLM — output (`sarvam-30b`, fast default) | ~INR 10 / 1M output tokens (cheaper) |

The fast default model is `sarvam-30b`; `sarvam-105b` is a policy-gated fallback
(ADR-0002, ADR-0004). Defaults use the (higher) 105b rates as a conservative
ceiling.

Telephony and infrastructure rates are likewise configured values. The cost
simulator reads the **same** configuration, so simulations match runtime
accounting.

## 7. Latency budget, TTFA, and keeping cost off the hot path (ADR-0006)

**Target: TTFA < 800 ms for normal responses.** The pipeline is streaming end to
end and starts speaking on the first safe chunk (see
`ai-voice-agent-architecture.md`).

The cost runtime must **not** introduce blocking work on the audio path:

```
   audio hot path:   STT ─► routing ─► (LLM) ─► TTS ─► playback   ← never blocked
                              │
                              │ (async, alongside)
                              ▼
   cost runtime:      CostEstimator updates live state, CostBudgetPolicy checks,
                      UsageEventRecorder writes durable facts
```

- Cost estimation runs **alongside** audio generation, not in front of it.
- Budget checks influence the *next* decision (e.g. which strategy/model to pick),
  they do not stall the current chunk.
- Short-circuiting cheaper routing strategies (ADR-0004) reduces both latency and
  cost together — the two goals are aligned, not opposed.

## 8. Worked example — 3-minute Hindi call

Illustrative only, using the configured rates above. Telephony and infra are shown
as illustrative configured allocations. This call uses the routing hierarchy well:
most turns are answered deterministically or via one tool, the fast LLM handles a
few open turns, and responses stay short (1–2 sentences).

**Assumptions (illustrative):**

- Duration: 3 connected minutes (180 s).
- Telephony: INR 0.50 / min (configured).
- STT: streaming over the full call, ~180 s.
- TTS: agent speaks ~1,500 characters total (short responses).
- Fast LLM (`sarvam-30b`) on ~4 open turns: ~3,200 input tokens, ~240 output tokens total.
- Tools: 1 calendar booking (INR 0.20 configured).
- Infra allocation: INR 0.50 (configured).

**Breakdown** (LLM priced at the 105b ceiling rates, 4 in / 16 out per 1M):

| Component | Calculation | INR |
|---|---|---|
| `telephony_cost` | 3 min × 0.50 | 1.50 |
| `stt_cost` | 180 s = 0.05 h × 30 | 1.50 |
| `tts_cost` | 1,500 / 10,000 × 30 | 4.50 |
| `llm_input_cost` | 3,200 / 1,000,000 × 4 | 0.0128 |
| `llm_output_cost` | 240 / 1,000,000 × 16 | 0.0038 |
| `tool_cost` | 1 × 0.20 | 0.20 |
| `infra_allocation` | configured | 0.50 |
| **`total_estimated_cost`** | | **≈ 8.22** |

**Per connected minute:** 8.22 ÷ 3 ≈ **INR 2.74 / min** — inside the target band
(3–4) with headroom below the warning threshold. The LLM is a negligible fraction
because the routing hierarchy keeps it off most turns *and* the fast model is
cheap — TTS remains the dominant variable cost.

**Reading the example:**

- TTS is the largest variable cost, which is why the response-length policy
  (1–2 short sentences) matters for both cost and latency.
- The LLM is a tiny fraction here **because** the routing hierarchy kept it off
  most turns (ADR-0004). If every turn had called the LLM (and especially the
  fallback model), `llm_*` and repeated `tts_cost` would rise sharply and push the
  call toward `warning_threshold`/`hard_limit` — exactly what the guards in §5
  prevent.
- All figures trace back to configured rates + recorded usage (ADR-0005); none is
  hard-coded as permanent.

## 9. Validation

Before production onboarding, a **cost simulator** (1/3/5/10-min × Telugu / Hindi /
Indian English / mixed) and load/concurrency tests confirm the fleet sits at or
below the INR target band (ADR-0003, roadmap Phase R4). The simulator uses the same
pricing configuration as the runtime so its numbers reconcile with real accounting.
