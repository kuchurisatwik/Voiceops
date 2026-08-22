# Agent Architecture — the Agent Orchestrator

## What this is

The **Agent Orchestrator** is the component that decides how each conversational
turn is answered. Its guiding rule (canonical fact, ADR-0004): **never call the
LLM on every turn.** It answers as cheaply and deterministically as possible and
only reaches for a language model when nothing cheaper can answer confidently.

It sits inside the runtime (LiveKit Agents), close to telephony ingress, and works
turn by turn: caller speaks → transcript arrives → Orchestrator chooses a strategy
→ a safe response is produced and streamed back as audio.

## Where it fits

```
   Caller audio
       │  (streaming STT — ADR-0006)
       ▼
  Incremental transcript
       │
       ▼
  ┌─────────────────────┐
  │  Agent Orchestrator │  ← chooses ONE strategy per turn
  └─────────────────────┘
       │  (streamed output only if LLM is chosen)
       ▼
  Sentence/chunk TTS  →  audio playback (starts on first chunk)
```

The Orchestrator owns only live session decisions. Durable state (calls, usage,
events) is emitted to the control plane; the Orchestrator never touches a database
directly (ADR-0004, ADR-0007).

## Routing hierarchy (ADR-0004)

Every turn runs through this ordered hierarchy. **The first strategy that can
confidently answer wins, and routing stops there.**

```
Turn transcript
   │
   ▼
1. Deterministic response .......... greetings, business hours, static policy
   │  (no confident answer)
   ▼
2. Business-state lookup ........... read-only facts from platform state
   │                                 (appointment status, slot/task state)
   ▼
3. Tool call ....................... business action/lookup via Tool Gateway
   │                                 (book appointment, order status)
   ▼
4. RAG retrieval ................... grounded answer from approved knowledge
   │                                 (gated by a relevance decision)
   ▼
5. Fast LLM ........................ low-cost default model, open turns
   │
   ▼
6. Policy-gated fallback LLM ....... stronger model, ONLY when a policy reason
                                     applies and within fallback_budget
```

Illustrative mapping (from ADR-0004):

| Caller intent | Strategy |
|---|---|
| "Are you open today?" | 1 — business-hours config |
| "What's the status of order 1234?" | 3 — order-lookup tool |
| "What is your refund policy?" | 4 — RAG |
| "Help me choose between two slots?" | 5 — fast LLM |
| Complex failure / escalation | 6 — fallback per policy |

Why the order matters: strategies 1–3 are deterministic and effectively free;
strategy 4 costs a retrieval; strategies 5–6 cost LLM tokens and add latency.
Answering low means lower cost (ADR-0003) and lower latency (ADR-0006).

## Recording which strategy answered

For every turn the Orchestrator records the **resolution strategy** used
(`deterministic`, `business_state`, `tool`, `rag`, `fast_llm`, `fallback_llm`),
plus the detected/selected language (ADR-0001). This record drives:

- **Cost accounting** — attribute spend to the strategy that caused it (ADR-0003/0005).
- **Quality/eval** — measure how often each strategy answers and whether it was
  correct (see `ai-evaluation.md`).
- **Fallback auditing** — every use of strategy 6 carries a recorded policy reason
  (ADR-0004).

These are emitted as durable turn/usage events to the control plane, never held
only in memory.

## Workflow / agent-state model

Alongside the per-turn routing decision, the Orchestrator tracks **where the call
is in its goal**. This is a simple, mostly deterministic workflow — prefer this
over open-ended agentic behaviour (ADR-0004).

```
START
  │
  ▼
GREETING            (deterministic; language selection + disclosure per ADR-0001)
  │
  ▼
INTENT              (classify what the caller wants)
  │
  ├──────────────┬──────────────┬──────────────┐
  ▼              ▼              ▼              ▼
 FAQ          BOOKING        SUPPORT         HUMAN
(RAG /       (tool +        (tool /        (Human
 determ.)     business-      RAG /          Transfer
              state)         LLM)           tool)
  │              │              │              │
  └──────────────┴──────────────┴──────┐      │
                                        ▼      │
                              GOAL EXECUTION    │
                              (run the chosen   │
                               tool/workflow)   │
                                        │       │
                                        ▼       │
                                    CONFIRM      │
                              (read back result, │
                               high-risk needs   │
                               confirmation)     │
                                        │        │
                                        ▼        ▼
                                       END ◄──────┘
```

- **START → GREETING** — pick the language and speak the per-language disclosure.
- **INTENT** — route to FAQ, BOOKING, SUPPORT, or HUMAN.
- **Branch → GOAL EXECUTION** — the branch decides which strategies apply
  (e.g. BOOKING leans on tools + business-state; FAQ leans on RAG/deterministic).
- **CONFIRM** — read the result back; high-risk actions require explicit caller
  confirmation before they commit (see `tool-specification.md`).
- **HUMAN** — a Human Transfer path available from any state (see `tool-specification.md`).
- **END** — close the call and finalize durable events.

The workflow state is part of the assembled LLM context (never the full transcript;
see `memory-architecture.md`).

## Staying within cost and latency budgets

**Cost (ADR-0003):** the fleet target is INR 3–4 per connected minute, warning
4–4.5, hard limit 5. The Orchestrator helps hold this by:

- Answering low in the hierarchy whenever confident (avoids LLM/TTS cost).
- Gating RAG behind a relevance decision and caching repeats (not every turn).
- Bounding loops: repeated tool calls, repeated RAG, LLM retries, TTS
  regeneration, and provider fallback are all capped and audited.
- Using the fast LLM by default; the fallback model only within `fallback_budget`
  and only with a recorded policy reason.

Cost estimation runs **alongside** audio generation, never as blocking work on the
hot path (ADR-0006).

**Latency (ADR-0006):** target TTFA < 800 ms. The Orchestrator helps by:

- Short-circuiting deterministic/business-state/tool/RAG paths ahead of the LLM.
- Streaming: it begins speaking on the first safe response chunk rather than
  waiting for a full response.
- Keeping the default response short (1–2 sentences), which lowers both TTS cost
  and time-to-first-audio.

When cost and quality/latency conflict, the fallback policy decides explicitly —
cost optimisation never silently degrades speech quality or breaks the TTFA target
(ADR-0003, ADR-0006).
