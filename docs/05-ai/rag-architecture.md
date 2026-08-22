# RAG Architecture

## What RAG is here

RAG (Retrieval-Augmented Generation) lets the agent answer questions from a
tenant's **approved documents** — clinic policies, FAQs, service descriptions —
instead of guessing. It is strategy 4 in the routing hierarchy (ADR-0004):
used only when deterministic answers, business-state lookups, and tools cannot
answer, and only when a relevance decision says retrieval will actually help.

Grounding rule (see `prompt-specification.md`): the agent answers **only from
retrieved chunks**, never from general model knowledge, for business facts.

## RAG is NOT run on every turn

This is a core cost and latency rule (ADR-0004, ADR-0003). Running retrieval on
every message wastes compute, adds latency, and pollutes context. Instead:

- A **relevance decision** gates retrieval — only knowledge-style turns trigger it.
- Repeated retrievals are **cached** so the same question in a call (or across
  calls for the same agent) doesn't re-query.
- Retrieval is bounded: fetch the **minimum** chunks needed, not everything.

## Ingestion pipeline (offline)

This runs when a tenant uploads or updates a document — not during a call.

```
Document
   │
   ▼
Extract      pull raw text (PDF, doc, web, pasted text)
   │
   ▼
Clean        strip boilerplate, normalize whitespace/encoding
   │
   ▼
Chunk        split into small, self-contained passages
   │
   ▼
Embed        turn each chunk into a vector
   │
   ▼
Store        write vectors + metadata to pgvector
```

Every stored chunk carries **metadata**: `tenant_id`, `agent_id`, document id,
source, language, version, and timestamps. This metadata is what makes filtering
and scoping possible at query time.

## Runtime pipeline (during a call)

```
Caller query
   │
   ▼
Relevance decision   ── not knowledge-style ──►  skip RAG, use other strategy
   │ (knowledge-style)
   ▼
Cache check          ── hit ──►  reuse prior retrieval result
   │ (miss)
   ▼
Retrieve             fetch the MINIMUM relevant chunks
   │                 (metadata-filtered + vector similarity)
   ▼
Bounded context      assemble a small, capped context window
   │
   ▼
LLM                  answer grounded ONLY in retrieved chunks
```

- **Retrieve minimum chunks** — a small top-k, not a large dump, to keep context
  bounded and cost/latency low.
- **Bounded context** — the retrieved text is capped before it reaches the LLM;
  it is combined with other context by the context assembler, never the full
  transcript (see `memory-architecture.md`).

## Storage: pgvector initially

We use **pgvector** (vector search inside PostgreSQL) to start. Reasons:

- The control plane already runs PostgreSQL — no new infrastructure to operate.
- Tenant scoping, metadata filtering, and RLS-style isolation reuse the same DB
  primitives the platform already relies on (ADR-0007).
- Volumes at launch (clinic FAQs/policies) are small; pgvector is more than enough.

## Metadata filtering and tenant/agent scoping

Retrieval is always **filtered before similarity ranking**, never global search:

- **Tenant-scoped:** a query only ever sees its own `tenant_id` chunks. This is a
  hard isolation boundary (ADR-0007 preserves the tenant-isolation model).
- **Agent-scoped:** filter to the `agent_id` whose knowledge base is in use.
- **Language / version filters:** prefer the caller's language (ADR-0001) and the
  current document version.

```
query → [filter: tenant_id = T, agent_id = A, ...] → vector similarity → top-k
```

The LLM never queries the vector store directly and never touches the database;
retrieval is a service the Orchestrator calls (consistent with ADR-0004).

## Caching repeated retrievals

- Cache keyed on (tenant, agent, normalized query, language).
- Serves repeated or near-identical questions without a fresh vector query.
- Invalidated when the underlying document version changes (ingestion writes a new
  version, which changes the cache key / triggers eviction).

This directly supports the cost target (ADR-0003) by avoiding redundant work.

## Future: hybrid dense + sparse (no infra now)

Later we may add **hybrid retrieval** — combining dense vector similarity with
sparse keyword matching (e.g. BM25-style) for better recall on exact terms like
drug names, procedure codes, or rare keywords.

- This is a **future path**, noted here for design continuity.
- It must not add infrastructure now. pgvector supports the dense path today; a
  sparse signal can be layered in-DB or via the same store when needed.
- The retrieval interface should stay stable so adding a sparse signal later does
  not change how the Orchestrator calls it.
