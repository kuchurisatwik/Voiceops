# Feature Spec: Knowledge Management

- **Requirements:** FR-040, FR-041, FR-042
- **Decisions:** [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md) (RAG is strategy 4, gated),
  [ADR-0001](../../04-decisions/ADR-0001-language-scope.md) (multi-language content)
- **Related:** [`../../05-ai/rag-architecture.md`](../../05-ai/rag-architecture.md),
  [`../../05-ai/memory-architecture.md`](../../05-ai/memory-architecture.md),
  [`agent-builder.md`](agent-builder.md),
  [`calls-monitoring.md`](calls-monitoring.md)

## Purpose

Let a clinic give its agents approved business information (services, policies,
FAQs) so the agent can answer grounded questions — without ever calling the LLM
with the full document set and without retrieving on every turn.

## Scope

Uploading and managing knowledge sources, tracking asynchronous ingestion, and
scoping what each agent can retrieve. Retrieval itself runs in the runtime and is
governed by [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md); the deep
retrieval design lives in
[`../../05-ai/rag-architecture.md`](../../05-ai/rag-architecture.md).

## Upload sources — FR-040

- Upload supported knowledge sources (documents, text, and configured websites).
- Each source belongs to a **knowledge base** which is attached to one or more
  agents within the workspace.
- Content may be in Telugu, Hindi, or English; ingestion and retrieval must not
  assume English-only text (ADR-0001).

## Asynchronous ingestion — FR-040

Ingestion runs as a background pipeline: **extract → clean → chunk → embed →
store** (into pgvector).

- Sources show a live **ingestion status**: queued, processing, ready, or failed.
- **Errors are surfaced per source** with a reason (e.g. unsupported format,
  extraction failure) and are retryable.
- The agent only retrieves from sources in the **ready** state.

## Scoping — FR-042

- Retrieval is scoped to the correct **tenant and agent**. A query can only ever
  reach knowledge the agent is granted, within its own workspace.
- Tenant isolation is enforced server-side and covered by authorization tests;
  cross-tenant retrieval must be impossible (FR-001).

## Relevance-gated retrieval — FR-041

- RAG is **strategy 4** in the routing hierarchy and runs **only when a relevance
  decision fires** — not on every turn (ADR-0004).
- Deterministic answers, business-state lookups, and tools are preferred first.
- Repeated identical retrievals are **cached** to bound latency and cost
  (RAG P50/P95 target < 150 ms; ADR-0003).
- When retrieval does run, the retrieved context is passed to the assembler, never
  the full transcript or full document set (ADR-0004).

## UX states

| State | Behaviour |
|---|---|
| Normal | Source list with type, status, size, attached agents; add/remove/re-index. |
| Loading | Per-source ingestion progress (queued → processing → ready). |
| Empty | "Upload your first knowledge source" with supported formats. |
| Error | Failed ingestion shows the reason and a retry action; partial failures do not block healthy sources. |

## API & data contract

- Resources: `KnowledgeBase`, `Document`, `DocumentChunk` (with embeddings), plus
  ingestion job status. See
  [`../../06-api/api-specification.md`](../../06-api/api-specification.md) and the
  [data model](../../06-api/database-data-model.md).
- Retrieval results feed the runtime context assembler
  ([`../../05-ai/memory-architecture.md`](../../05-ai/memory-architecture.md)).

## Authorization & tenant isolation

- All knowledge is workspace/tenant-scoped (FR-001, FR-042) with RLS backstop.
- Upload / delete / re-index require the appropriate role, enforced server-side (FR-004).

## Observability

- Ingestion jobs emit status and error events correlated by organization /
  knowledge-base / document ID.
- Retrieval events (when the relevance gate fires, cache hit/miss, latency) appear
  in the call timeline in [`calls-monitoring.md`](calls-monitoring.md).

## Cost & usage impact

- Embedding at ingestion and retrieval at call time consume provider usage metered
  through the cost runtime (ADR-0003, ADR-0005). Relevance gating and caching keep
  RAG off the per-turn hot path to protect the cost target.

## AI regression

- Adding or changing knowledge changes grounded answers: the FAQ scenario set must
  pass across Telugu, Hindi, and Indian English
  (see [`../../05-ai/ai-evaluation.md`](../../05-ai/ai-evaluation.md)).

## Acceptance criteria (feature)

1. A clinic uploads a source and sees ingestion status, including errors (FR-040).
2. The agent answers a configured question grounded in an approved, ready source (FR-040; PRD criterion 3).
3. Retrieval is tenant- and agent-scoped with zero cross-tenant access (FR-042, FR-001).
4. RAG runs only when the relevance decision fires, with caching for repeats (FR-041).
5. The LLM never receives the full transcript or full document set (ADR-0004).
