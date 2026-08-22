# Memory Architecture

## Why memory is split

A voice agent needs to "remember" different things for different reasons: what was
just said, who the caller is, where the call is in its goal, and what the business
knows. Mixing these into one blob is expensive and slow — and sending the full
transcript to the LLM on every turn breaks the cost (ADR-0003) and latency
(ADR-0006) targets and contradicts the routing rule (ADR-0004).

So memory is separated into distinct types, each with a clear owner, lifetime, and
storage location.

## The five memory types

```
┌──────────────────────┐   what was just said, this call
│  1. Session memory   │   (recent turns, live turn state)   → Redis
├──────────────────────┤
│  2. Customer memory  │   who the caller is, prior facts     → PostgreSQL
├──────────────────────┤
│  3. Conversation     │   a running short summary of the     → Redis (live)
│     summary          │   call so far                        → PostgreSQL (durable)
├──────────────────────┤
│  4. Task / workflow  │   where we are in the goal           → Redis (live)
│     state            │   (INTENT, BOOKING, CONFIRM...)      → PostgreSQL (events)
├──────────────────────┤
│  5. Business         │   approved knowledge (docs/FAQs)     → pgvector / PostgreSQL
│     knowledge        │   (see rag-architecture.md)          │
└──────────────────────┘
```

1. **Session memory** — the recent messages and live turn state for the current
   call. Short-lived, high-churn.
2. **Customer memory** — durable facts about a caller across calls (name,
   preferred language, past appointments). Persisted and reused on future calls.
3. **Conversation summary** — a compact rolling summary of the call so far, so the
   agent has context without carrying every message.
4. **Task / workflow state** — the current workflow position and collected slots
   (see the START → GREETING → INTENT → ... → END model in `agent-architecture.md`).
5. **Business knowledge** — the tenant's approved documents, retrieved via RAG.
   Not per-caller; shared, tenant/agent-scoped knowledge.

## The context assembler

The **context assembler** builds the LLM's context for a turn. Its job is to give
the model exactly enough to answer — and nothing more. It **never sends the full
transcript.**

```
                 ┌───────────────────────────┐
 recent messages │                           │
 conversation    │                           │
 summary         │      Context Assembler     │──►  bounded LLM context
 relevant        │  (selects + trims sources) │      (small, capped)
 customer facts  │                           │
 workflow state  │                           │
 retrieved       │                           │
 knowledge (RAG) └───────────────────────────┘
```

The assembled context = **recent messages + conversation summary + relevant
customer facts + current workflow state + retrieved knowledge**.

Why this matters:

- **Bounded size** keeps LLM input tokens low (ADR-0003) and time-to-first-token
  fast (ADR-0006).
- **Relevance** — only *relevant* customer facts and *retrieved* knowledge are
  included, not everything on file.
- Older turns are represented by the **summary**, not replayed verbatim.
- This is also why RAG is not run every turn — retrieved knowledge is added only
  when the relevance decision calls for it (ADR-0004).

## Storage mapping

Storage follows lifetime and durability needs (aligned with ADR-0007's
Redis-backed shared state + PostgreSQL system of record):

| Memory type | Store | Why |
|---|---|---|
| Session memory (recent turns, live turn state) | **Redis** | fast, short-lived, high-churn, expires with the call |
| Conversation summary (live) | **Redis** | updated during the call, low latency |
| Task / workflow state (live) | **Redis** | needs fast read/write on the hot path |
| Customer memory | **PostgreSQL** | durable, reused across calls, tenant-scoped |
| Conversation summary (durable copy) | **PostgreSQL** | persisted at call end for history/analytics |
| Task / workflow milestones | **PostgreSQL** | emitted as durable events to the control plane |
| Business knowledge | **pgvector / PostgreSQL** | see `rag-architecture.md` |

Rules:

- **Redis** holds live session/turn state — anything that only matters while the
  call is active.
- **PostgreSQL** holds durable memory — anything that must survive the call
  (customer facts, summaries, workflow events). PostgreSQL is the system of record.
- All memory is **tenant-scoped**; the isolation model from ADR-0007 applies. The
  LLM never reads memory stores directly — the context assembler does, and hands
  it a bounded context.
