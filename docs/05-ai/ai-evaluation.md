# AI Evaluation

## Why evaluate

We need to know the agent is **good, fast, and affordable** — and stays that way
as we change prompts, models, tools, and knowledge. Evaluation measures three
things together: **quality**, **latency** (ADR-0006), and **cost** (ADR-0003).
A change that improves one but breaks another is not an improvement.

Evaluation reuses the per-turn signals the Orchestrator already records — which
strategy answered, the language, and the cost — so metrics trace back to real
runtime data (see `agent-architecture.md`).

## Quality metrics

| Metric | What it measures | Why it matters |
|---|---|---|
| **Intent accuracy** | did INTENT classify the caller's goal correctly? | wrong intent = wrong branch (FAQ/BOOKING/SUPPORT/HUMAN) |
| **Tool selection accuracy** | was the right tool chosen for the turn? | wrong tool = wrong or failed action |
| **Tool parameter accuracy** | were the tool inputs correct? | e.g. right date/slot for a booking |
| **Goal completion** | did the call achieve the caller's goal? | the ultimate outcome (booked, answered, transferred cleanly) |
| **Grounding / hallucination** | were business facts backed by tool/RAG/state? | the agent must never invent facts (`prompt-specification.md`) |
| **Transfer rate** | how often the agent hands off to a human | too high = agent failing; too low = risky over-automation |

Grounding checks specifically verify that any business fact spoken was backed by a
verified tool result, retrieved knowledge, or business-state lookup — anything
ungrounded is a hallucination and counts against the run.

## Latency metrics (ADR-0006)

Measured per stage so we can see *where* time goes, not just the total:

| Metric | Meaning | Target |
|---|---|---|
| **TTFA** | time-to-first-audio after the caller stops speaking | **< 800 ms** for normal responses |
| STT finalization | time to finalize the transcript | — |
| LLM time-to-first-token | when the LLM path is used | — |
| TTS time-to-first-audio | first audio chunk from TTS | — |
| Tool latency | Tool Gateway round-trip | — |
| RAG latency | retrieval time when RAG runs | — |
| Total call latency | end-to-end per turn / per call | — |

TTFA is the headline number; per-stage numbers explain regressions.

## Cost metrics (ADR-0003, ADR-0005)

| Metric | Meaning |
|---|---|
| **Cost per call** | total variable cost of a call |
| **Cost per connected minute** | the fleet-average unit economic |

Bands (canonical, ADR-0003):

```
Target   : INR 3–4 / connected minute
Warning  : INR 4–4.5 / connected minute
Hard limit: INR 5 / connected minute
```

- The target is a **fleet average**, not a per-call cap; individual calls may
  exceed it only under a permitted fallback policy (ADR-0004).
- Cost is broken down by component (telephony, STT, TTS, LLM input/output, tools,
  infra) and derived from configured rates + recorded usage — never constants
  (ADR-0005).
- Evaluation also tracks **how often each routing strategy answered** — a rising
  share of LLM/fallback answers is an early cost-and-latency warning.

## Regression scenarios

We keep a fixed suite of scenarios that runs on every meaningful change (prompt,
model, tool, or knowledge update). It must cover **all languages and call types**
per ADR-0001.

**Languages (each scenario runs in all four):**

```
Telugu   │  Hindi   │  Indian English  │  Mixed (Telugu-Eng / Hindi-Eng)
```

**Call types:**

| Scenario | What it checks |
|---|---|
| **Booking** | intent → tool selection → parameter accuracy → CONFIRM → goal completion |
| **FAQ** | RAG relevance decision, grounding, no hallucination |
| **Transfer** | correct handoff to human, transfer rate sanity |
| **Failure** | graceful degradation (provider/tool failure → retry → transfer), no leaked errors |
| **Ambiguous** | clarifying behaviour, correct intent recovery, no wrong action |

Matrix (every cell is a test):

```
                Telugu   Hindi   Indian-Eng   Mixed
Booking           ✓        ✓         ✓          ✓
FAQ               ✓        ✓         ✓          ✓
Transfer          ✓        ✓         ✓          ✓
Failure           ✓        ✓         ✓          ✓
Ambiguous         ✓        ✓         ✓          ✓
```

Each cell asserts on quality (correct outcome + grounding), latency (TTFA and
relevant per-stage numbers), and cost (within band). A regression in any of the
three fails the check.

## How evaluation runs

- Scenarios run against the streaming runtime with mock/non-streaming provider
  doubles where needed (ADR-0006), so results are deterministic and repeatable.
- Cost is computed by the same `ProviderCostCalculator` and configured rates used
  in production, so eval cost matches real accounting (ADR-0005).
- A cost simulator and load tests validate the fleet target before onboarding
  (ADR-0003).
- Results are tracked over time so quality/latency/cost trends are visible, not
  just pass/fail on a single run.
