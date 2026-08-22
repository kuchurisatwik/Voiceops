# VoiceOps — System Architecture

_Provider-agnostic system overview. Vocabulary and decisions follow `docs/README.md`
and the ADRs in `04-decisions/`. Where a rate, target, or provider choice is stated,
it is governed by an ADR and must not be redefined here._

## 1. Purpose

This document defines how VoiceOps fits together as a whole: which systems exist,
what each one owns, and how a call and its data flow through them. It is the
technical parent for the other `03-architecture/` documents:

- `ai-voice-agent-architecture.md` — the realtime call flow in detail.
- `data-architecture.md` — how data is stored and flows.
- `deployment-architecture.md` — how it runs on AWS.
- `cost-performance-architecture.md` — the cost and latency runtime.

## 2. Two planes: control plane vs realtime runtime

VoiceOps is split into two cooperating planes with a hard boundary between them.

- **Control plane (FastAPI)** — the **system of record**. It owns all durable
  state: tenancy, users, agents and immutable agent versions, phone numbers,
  calls, transcripts, recordings metadata, knowledge, memory, usage, and billing.
  Nothing is "true" until it is committed here.
- **Realtime runtime (LiveKit Agents)** — owns **only live call session state**
  while a call is in progress. It holds no durable business data. It emits
  **durable, signed events** to the control plane, which are the authoritative
  record of what happened during the call.

```
        ┌──────────────────────────┐          ┌──────────────────────────┐
        │      CONTROL PLANE        │  signed  │     REALTIME RUNTIME       │
        │        (FastAPI)          │  events  │     (LiveKit Agents)       │
        │  system of record         │◀─────────│  live session state only   │
        │  tenancy / agents / calls │          │  streaming pipeline        │
        │  billing / config         │─────────▶│  loads config at ingress   │
        └──────────────────────────┘  config  └──────────────────────────┘
```

This separation keeps product logic independent of voice infrastructure and lets
each plane scale on its own axis (see §7 and the deployment doc). The signed event
ingress uses HMAC + timestamp + replay protection (preserved per ADR-0007).

## 3. Supporting systems

All providers are selected by configuration (ADR-0002); none is a hard dependency.

| System | Role |
|---|---|
| **PostgreSQL** | System-of-record datastore for all durable tenant state. |
| **Redis / Valkey** | Ephemeral session/turn/cost state, idempotency locks, rate limits, replay cache, counters. Never the source of truth. |
| **pgvector** | Embeddings + semantic retrieval for RAG, inside PostgreSQL initially. |
| **S3-compatible storage** | Recordings, uploaded source documents, exports. Large immutable objects only. |
| **OpenTelemetry** | Distributed tracing across control plane and runtime. |
| **Prometheus / Grafana** | Metrics and dashboards (latency, cost/min, provider health, concurrency). |
| **Sentry** | Error and exception tracking. |
| **Secrets Manager** | Provider credentials and secrets (AWS Secrets Manager or equivalent). Never plaintext in the database. |

## 4. Canonical request / data flow

The end-to-end path of a live call. The runtime is streaming end to end (ADR-0006),
and each turn is resolved through the routing hierarchy (ADR-0004) so the LLM is
used only when cheaper strategies cannot answer.

```
 Customer
    │  (voice)
    ▼
 Telephony / SIP  ──────────────► (provider abstraction, SIP-capable)
    │
    ▼
 LiveKit runtime  (media session, barge-in, turn handling)
    │
    ▼
 Streaming STT  ──► incremental transcription + turn / barge-in detection
    │
    ▼
 Agent Orchestrator  ── routing decision (ADR-0004):
    │      ├─ 1. Deterministic response      (config: hours, static policy)
    │      ├─ 2. Business-state lookup        (read-only platform facts)
    │      ├─ 3. Tool call                    (via Tool Gateway)
    │      ├─ 4. RAG retrieval                (pgvector, relevance-gated)
    │      ├─ 5. Fast LLM                      (streamed, only when chosen)
    │      └─ 6. Fallback LLM                  (policy-gated, within fallback_budget)
    │
    ▼
 TTS Router  ──► sentence / chunk-level synthesis (per-language voice)
    │
    ▼
 Streaming audio ──────────────► Customer  (playback starts on first chunk)
```

Cost estimation and event persistence run **alongside** this path, never in front
of audio generation (ADR-0006, see cost-performance doc). After the call, workers
persist the transcript, recording metadata, outcome, and usage/cost events.

## 5. Service boundaries

- **Control plane owns durable state.** All database access is tenant-scoped;
  `organization_id` is resolved from the authenticated principal only, with
  Postgres Row-Level Security as a fail-closed backstop (preserved per ADR-0007).
- **Runtime owns live media/session state only.** It loads immutable agent-version
  config at ingress and publishes durable events asynchronously. It never writes
  business rows directly and never holds the source of truth.
- **The LLM never touches a database.** Structured reads go through business-state
  services; actions go through the **Tool Gateway** (authz → schema → idempotency
  → timeout → audit → cost).
- **Workers** handle expensive/non-realtime work: document ingestion/embedding,
  transcript post-processing, summaries, analytics, and billing aggregation.
- **S3 stores objects; PostgreSQL stores metadata and references.**

## 6. Multi-tenant runtime model

Every tenant-owned record, cache key, object path, event, and trace carries an
organization/workspace boundary.

- **Isolation:** `organization_id` comes from the token only, never trusted from
  the client, and is enforced again by Row-Level Security at the database.
- **Runtime scoping:** each live session is keyed by organization + agent + call +
  session IDs, and Redis state uses the tenant-scoped key convention
  `voice:{organization_id}:call:{call_id}:state` (see data-architecture.md).
- **Config resolution:** provider selection, voices, and pricing resolve per
  tenant/agent/language (ADR-0002, ADR-0005).
- **Correlation:** every call is correlated end to end by
  `organization_id` / `agent_id` / `call_id` / `session_id` across logs, metrics,
  and traces.

## 7. Scaling axes (summary)

- Scale **API workers** horizontally (stateless behind the control plane).
- Scale **voice runtime** by concurrent sessions.
- Scale **PostgreSQL** independently (read replicas / partitioning later).
- Use timeouts and circuit breakers around every external provider, with
  configurable per-tenant/agent fallbacks (ADR-0002).

Deployment specifics (AWS, ECS/Fargate, environments, networking) live in
`deployment-architecture.md`. Kubernetes is explicitly out of scope until workload
justifies it.
