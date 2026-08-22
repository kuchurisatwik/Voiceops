# VoiceOps — Database / Data Model

- **Status:** Current — **field-level source of truth** for the schema.
- **Baseline:** Fresh migration baseline per **ADR-0007** (clean rewrite; no
  preservation of old rows/migrations).
- **Related:** ADR-0005 (pricing-as-config), `api-specification.md`,
  `webhook-event-spec.md`, `../README.md` (canonical facts).

This document is the single place field lists are defined. Other docs reference
tables by name and **must not** duplicate full field lists.

---

## 1. Modeling principles

### 1.1 Multi-tenancy
- Every **customer-owned** table carries `organization_id` (UUID) as the tenant
  boundary.
- **Postgres Row-Level Security (RLS)** is enabled on every such table as a
  fail-closed backstop behind the application check. The application sets the
  RLS tenant context per request from the authenticated principal (or, for the
  internal event ingress, from the cryptographically verified payload).
- Where a table is a child of another tenant-owned row (e.g. `agent_versions`),
  `organization_id` is **denormalized** onto it so RLS applies per-table without
  a join.

### 1.2 Identifiers
- Primary keys are opaque **UUID** strings. Sequential integers are never
  exposed to clients.

### 1.3 Timestamps
- All timestamps are timezone-aware UTC (`timestamptz`).
- Tables that are queried by recency carry a `created_at` (and where relevant an
  `occurred_at` / `started_at` / `ended_at`).

### 1.4 Evolving configuration → JSONB
- Config that evolves independently of the relational schema is stored as
  **JSONB** (e.g. `model_config`, `voice_config`, `rules`, tool schemas,
  provider pricing, customer attributes). This avoids a migration for every
  config shape change while keeping columns typed where querying matters.

### 1.5 Money
- All monetary columns are **INR**. Provider pricing is **configuration**
  (`provider_configs`), never a hard-coded constant (ADR-0005). Historical cost
  rows reference the rate that applied at the time.

### 1.6 Immutability
- `agent_versions` are immutable once created.
- `audit_logs` and the usage/cost fact tables are append-only (INSERT only; no
  update/delete path in code).

---

## 2. Tenancy and identity

### `organizations`
The tenant root.
- `id` (PK, UUID)
- `name`
- `plan_id` (nullable; links to subscription plan)
- `status` (`active` | `suspended`)
- `created_at`

### `users`
Global identity (a user may belong to multiple organizations).
- `id` (PK, UUID)
- `email` (unique, indexed)
- `password_hash` (bcrypt)
- `status` (`active` | `disabled`)
- `created_at`

### `organization_members`
Join table binding a user to an organization **with a role**.
- `id` (PK, UUID)
- `organization_id` (FK → organizations, indexed)
- `user_id` (FK → users, indexed)
- `role` (`owner` | `admin` | `agent_manager` | `analyst` | `viewer`)
- `created_at`
- Unique: (`organization_id`, `user_id`).

---

## 3. Agents

### `agents`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `name`
- `description` (nullable)
- `status` (`draft` | `active` | `paused`)
- `current_version_id` (nullable; points to the deployed `agent_versions.id`)
- `created_by` (FK → users)
- `created_at`
- Unique: (`organization_id`, `id`).

### `agent_versions`
Immutable snapshot of an agent's behavior configuration. Deployed versions are
rollback-safe.
- `id` (PK, UUID)
- `agent_id` (FK → agents, indexed)
- `organization_id` (denormalized tenant key, FK, indexed)
- `version` (integer; unique per agent)
- `prompt` (text)
- `model_config` (JSONB) — routing/model selection, fast/fallback policy.
- `voice_config` (JSONB) — **per-language voice mapping** (language → voice →
  provider), pace control (ADR-0001, ADR-0002).
- `rules` (JSONB) — behaviour, prohibited behaviour, escalation rules.
- `response_length_policy` (JSONB) — default concise; per-language validated.
- `created_by` (FK → users)
- `created_at`
- Unique: (`agent_id`, `version`).

---

## 4. Telephony and customers

### `phone_numbers`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `provider` (e.g. telephony provider behind the abstraction)
- `number` (E.164)
- `agent_id` (FK → agents, nullable — assignment)
- `status` (`available` | `assigned` | `released`)
- `created_at`
- Unique: (`organization_id`, `number`).

### `customers`
End-callers known to a tenant.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `phone` (indexed, nullable)
- `name` (nullable)
- `attributes` (JSONB, nullable)
- `created_at`

---

## 5. Calls and observability

### `calls`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `agent_id` (FK, nullable)
- `customer_id` (FK, nullable)
- `direction` (`inbound` | `outbound`)
- `status` (`queued` | `ringing` | `in_progress` | `completed` | `failed` | `transferred` | `abandoned`)
- `outcome` (nullable; configured outcome label)
- `from_number`, `to_number` (nullable)
- `language` (nullable; detected/selected per ADR-0001)
- `disclosure_played` (bool)
- `started_at`, `ended_at` (nullable)
- `duration_ms` (nullable)
- `cost_estimate` (INR, nullable)
- `created_at` (indexed)

### `call_events`
Durable per-turn/per-stage lifecycle facts (see `webhook-event-spec.md`).
- `id` (PK, UUID)
- `organization_id` (indexed)
- `call_id` (FK → calls, indexed)
- `event_type`
- `payload` (JSONB, nullable)
- `latency_ms` (nullable)
- `cost_estimate` (INR, nullable)
- `created_at` (indexed)

### `transcripts`
- `id` (PK, UUID)
- `organization_id` (indexed)
- `call_id` (FK → calls, indexed)
- `segments` (JSONB — turn segments)
- `language` (nullable)
- `status` (`pending` | `ready` | ...)
- `created_at`

### `recordings`
- `id` (PK, UUID)
- `organization_id` (indexed)
- `call_id` (FK → calls, indexed)
- `storage_key` (object-store key; access via short-TTL signed URL after RBAC + ownership)
- `duration_ms` (nullable)
- `retention_until` (nullable; enforces data-retention policy)
- `created_at`

---

## 6. Goals

### `goals`
Per-agent (tenant-scoped) objectives and expected outcomes.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `agent_id` (FK → agents, indexed)
- `name`
- `definition` (JSONB — success criteria)
- `created_at`

### `goal_results`
Outcome of a goal for a given call.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `goal_id` (FK → goals, indexed)
- `call_id` (FK → calls, indexed)
- `achieved` (bool)
- `detail` (JSONB, nullable)
- `created_at`

---

## 7. Tools (Tool Gateway)

### `tools` / `tool_definitions`
Tenant-scoped registry. Each tool declares name, purpose, schemas,
authorization, timeout, retry, idempotency, audit, and cost policy.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `name`
- `purpose`
- `input_schema` (JSONB), `output_schema` (JSONB)
- `authorization` (JSONB — required role/permission; high-risk approval flag)
- `timeout_ms`, `retry_policy` (JSONB), `idempotent` (bool)
- `cost_policy` (JSONB — INR ceiling)
- `created_at`
- Unique: (`organization_id`, `name`).

### `tool_executions`
Append-only log of every invocation (validated server-side before running).
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `tool_id` (FK → tools, indexed)
- `call_id` (FK → calls, nullable, indexed)
- `status` (`succeeded` | `failed` | `timeout` | `denied`)
- `arguments` (JSONB, sanitized), `output` (JSONB, sanitized)
- `latency_ms`
- `cost_estimate` (INR)
- `attempts`
- `created_at` (indexed)

---

## 8. Knowledge (RAG)

### `knowledge_bases`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `agent_id` (FK, nullable — scope)
- `name`
- `created_at`

### `documents`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `knowledge_base_id` (FK → knowledge_bases, indexed)
- `source` (upload/reference)
- `status` (`pending` | `indexing` | `ready` | `error`)
- `error` (nullable)
- `created_at`

### `document_chunks`
Indexed, embedded chunks for retrieval.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `document_id` (FK → documents, indexed)
- `chunk_index`
- `content` (text)
- `embedding` (**pgvector** `vector`)
- `metadata` (JSONB)
- `created_at`
- Index: vector index (e.g. HNSW/IVFFlat) on `embedding`, scoped by tenant.

### `memories`
Per-agent/customer durable memory used by the runtime.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `agent_id` (FK, nullable), `customer_id` (FK, nullable)
- `kind`
- `content` (JSONB)
- `created_at`

---

## 9. Workflows

### `workflows`
Tenant-scoped multi-step business processes an agent can drive.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `agent_id` (FK, nullable)
- `name`
- `definition` (JSONB — steps, transitions, guards)
- `created_at`

---

## 10. Cost, usage, and pricing (ADR-0005)

### `provider_configs`
**Pricing-as-config.** Provider selection, credentials reference, voices, and
rates — updatable per tenant without a code deploy.
- `id` (PK, UUID)
- `organization_id` (FK, nullable — null = platform default; set = per-tenant negotiated)
- `provider` (e.g. STT/TTS/LLM/telephony adapter)
- `pricing` (JSONB — INR rates: STT/hour, TTS/char, LLM input+output token, telephony/min, tool invocation)
- `effective_from`, `effective_to` (nullable — rate history)
- `created_at`

### `usage_events`
Append-only measured usage facts (provider-independent).
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `call_id` (FK, nullable, indexed)
- `metric` (e.g. `stt_seconds`, `tts_chars`, `llm_input_tokens`, `llm_output_tokens`, `telephony_minutes`, `tool_invocations`)
- `quantity`
- `occurred_at` (indexed)

### `provider_usage`
Per-provider usage rollup (billing/analytics/unit-economics source).
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `provider`
- `call_id` (FK, nullable)
- `metric`, `quantity`
- `occurred_at` (indexed)

### `cost_events`
Append-only priced facts: usage × configured rate → INR.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `call_id` (FK, nullable, indexed)
- `component` (stt | tts | llm | telephony | tool)
- `amount_inr`
- `rate_ref` (FK → provider_configs rate that applied)
- `occurred_at` (indexed)

### `cost_budgets`
Warning / hard / fallback ceilings and runaway guards.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `scope` (fleet | agent | call)
- `warning_inr`, `hard_inr`, `fallback_allowance_inr`
- `created_at`

### `fallback_events`
Recorded policy reason each time a fallback provider/model is used.
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `call_id` (FK, indexed)
- `reason`
- `from_route`, `to_route`
- `estimated_cost_inr`
- `occurred_at` (indexed)

---

## 11. Billing

### `subscriptions`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `plan_id`
- `status` (`active` | `past_due` | `canceled`)
- `limits` (JSONB — plan usage limits/notifications)
- `current_period_start`, `current_period_end`
- `created_at`

### `invoices`
- `id` (PK, UUID)
- `organization_id` (FK, indexed)
- `period_start`, `period_end`
- `amount_inr`
- `status` (`draft` | `issued` | `paid` | `void`)
- `line_items` (JSONB — derived from usage/cost facts)
- `issued_at`, `created_at`

---

## 12. Audit

### `audit_logs`
**Append-only** security/compliance trail. Application only INSERTs.
- `id` (PK, UUID)
- `organization_id` (nullable — some events, e.g. failed login for unknown email, have no resolved tenant; indexed)
- `actor_id` (nullable)
- `action`
- `resource_type` (nullable), `resource_id` (nullable)
- `outcome` (`success` | `failure` | `denied`)
- `source_ip` (nullable)
- `metadata` (JSONB, nullable)
- `created_at` (indexed)

Written for authentication events, authorization decisions, tenant-scoped
resource changes, and recording/transcript access.

---

## 13. Required indexes

Two patterns dominate the workload; both are tenant-scoped.

### 13.1 Tenant + recency (list/inspect by time)
Composite `(organization_id, created_at DESC)` (or the table's natural time
column) on:
- `calls (organization_id, created_at)`
- `call_events (organization_id, created_at)` and `(call_id, created_at)`
- `tool_executions (organization_id, created_at)`
- `usage_events (organization_id, occurred_at)`
- `provider_usage (organization_id, occurred_at)`
- `cost_events (organization_id, occurred_at)`
- `fallback_events (organization_id, occurred_at)`
- `audit_logs (organization_id, created_at)`

### 13.2 Tenant + foreign key (ownership joins)
- `agent_versions (organization_id)`, `(agent_id, version)` unique
- `phone_numbers (organization_id, number)` unique
- `documents (knowledge_base_id)`, `document_chunks (document_id)`
- `goal_results (goal_id)`, `(call_id)`
- `customers (organization_id, phone)`

### 13.3 Vector
- `document_chunks.embedding` — pgvector similarity index (HNSW or IVFFlat),
  queried within a tenant scope.

---

## 14. Relationship summary

```
organizations 1─┬─* organization_members *─1 users
                 ├─* agents 1─* agent_versions
                 ├─* phone_numbers ─(assign)→ agents
                 ├─* customers
                 ├─* calls 1─┬─* call_events
                 │           ├─1 transcripts
                 │           ├─1 recordings
                 │           ├─* tool_executions
                 │           ├─* goal_results
                 │           └─* usage/cost/fallback events
                 ├─* goals 1─* goal_results
                 ├─* tools 1─* tool_executions
                 ├─* knowledge_bases 1─* documents 1─* document_chunks
                 ├─* memories, workflows
                 ├─* provider_configs (pricing-as-config)
                 ├─* subscriptions, invoices
                 └─* audit_logs (append-only)
```
