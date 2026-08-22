# VoiceOps — Data Architecture

_How data is stored and flows across VoiceOps. This document describes stores,
ownership, and lifecycle. It does **not** define table fields — the field-level
source of truth is `06-api/database-data-model.md`. Do not duplicate table columns
here._

## 1. Stores and what each one owns

| Store | Owns | Source of truth? |
|---|---|---|
| **PostgreSQL** | All durable tenant state: tenancy, agents/agent versions, calls, transcripts, recording metadata, knowledge metadata, memory, usage, billing. | **Yes — system of record.** |
| **Redis / Valkey** | Ephemeral session/turn/cost state, idempotency locks, rate limits, replay cache, counters. | No — never permanent. |
| **pgvector** | Embeddings and semantic retrieval units for RAG (inside PostgreSQL initially). | Metadata is in Postgres; embeddings are derived. |
| **S3-compatible storage** | Recordings, uploaded source documents, exports — large immutable objects. | Object store; Postgres holds references. |

Principle (per `system-architecture.md` and the data model): **PostgreSQL is the
system of record; Redis holds ephemeral state only; S3 stores objects while the
database stores metadata and references.**

## 2. PostgreSQL — system of record

- Every tenant-owned record is scoped to `organization_id`, resolved from the
  authenticated principal only, with Postgres Row-Level Security as a fail-closed
  backstop.
- Agent configuration is **versioned**: deployed calls always reference an
  immutable agent version.
- Call and usage events are **append-oriented** for billing, analytics, and audit.
- For the exact entities, keys, relationships, and indexes, see
  `06-api/database-data-model.md`.

## 3. Redis — ephemeral session, turn, and cost state

Redis holds only in-flight state for a live call; losing it must never corrupt the
durable record.

- Live call context: current intent, collected slots, active workflow node, last
  activity.
- Per-turn state and the **live per-call cost state** (component costs +
  `total_estimated_cost`, see cost-performance doc).
- Idempotency locks to prevent duplicate tool actions (e.g. double booking).
- Rate limits, replay cache, and counters (shared stores behind interfaces).

**Key convention (tenant-scoped):**

```
voice:{organization_id}:call:{call_id}:state
```

This keeps every runtime key inside a tenant boundary and matches the convention
in the data model.

## 4. pgvector — embeddings for RAG

- Source documents are normalized → chunked → embedded → stored under a knowledge
  base, scoped to the tenant.
- Retrieval is relevance-gated and cached; RAG is **not** run on every turn
  (ADR-0004).
- Retrieved chunks are **context only** — the LLM never becomes the source of
  truth for dynamic business facts.
- The logical model is unchanged if a dedicated vector store is introduced later.

## 5. S3 — recordings and uploads

- Stores call recordings, uploaded knowledge source files, and exports.
- Access is via short-TTL signed URLs granted only after RBAC + ownership checks
  (preserved per ADR-0007); recording/transcript access is audited.
- Retention is policy-driven (recordings retained per the configured schedule);
  PostgreSQL holds the object references and retention metadata.

## 6. Data lifecycle of a call

```
 call starts
    │  control plane creates the durable call record
    ▼
 live session (runtime)
    │  ephemeral state in Redis:  voice:{org}:call:{call_id}:state
    │  streaming events emitted as signed, durable facts
    ▼
 during call
    │  turns, routing strategy, tool executions, latency + live cost state
    ▼
 call ends
    │  transcript (with language) persisted to PostgreSQL
    │  recording stored in S3, metadata + retention in PostgreSQL
    │  outcome / goal result recorded
    ▼
 post-call (async workers)
    │  usage events → cost (INR) via ProviderCostCalculator
    │  summaries, analytics aggregation, billing inputs
    ▼
 retention / deletion
       runs on schedule per policy; Redis state expires
```

The live cost state lives in Redis during the call; the **durable** cost and usage
facts are written to PostgreSQL as append-oriented events for billing and
analytics (pricing-as-config, ADR-0005). See
`cost-performance-architecture.md` for the cost runtime.

## 7. Tenancy and safety (data view)

- Never query customer-owned records without `organization_id` filtering.
- Redis keys, S3 object paths, and events all carry the tenant boundary.
- Secrets/API keys live in Secrets Manager, never plaintext in the database.
- Sensitive values in logs/events are redacted or tokenized.

_Field-level definitions, indexes, and required columns: see
`06-api/database-data-model.md` (authoritative)._
