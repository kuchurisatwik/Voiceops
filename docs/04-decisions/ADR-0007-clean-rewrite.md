# ADR-0007: Clean rewrite of the codebase against the new plan

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

The existing codebase implemented Phase 0 and most of Phase 1 for an English-only,
Deepgram/GPT-4.1/Cartesia design. ADR-0001 and ADR-0002 change the language and
provider direction, and ADR-0003/0004/0006 introduce a cost-aware, streaming,
routed runtime that the current synchronous skeleton was not designed for. The
team has chosen a clean rewrite over incremental migration.

## Decision

Rewrite the application code from scratch against this documentation set, while
**preserving the design ideas that are still correct**. Specifically:

**Preserve (re-implement, do not discard the ideas):**
- Tenant isolation model: `organization_id` from the authenticated principal only,
  plus Postgres Row-Level Security as a fail-closed backstop.
- Auth (JWT, bcrypt, weak-secret boot guard), RBAC role hierarchy, append-only
  audit logging.
- Signed webhook/event ingress (HMAC + timestamp + replay protection).
- Recording access control via short-TTL signed URLs after RBAC + ownership.
- Toll-fraud guard (concurrency, daily ceiling, destination allowlist).
- Provider-abstraction seam.

**Replace / add:**
- Streaming provider interfaces and real Sarvam adapters.
- Agent Orchestrator implementing the routing hierarchy.
- Cost runtime and pricing-as-config.
- RAG, memory, tools/Tool Gateway, goals, workflows, billing.
- Fine-grained observability (OpenTelemetry + Prometheus) and lifecycle events.
- Redis-backed shared state (rate limits, counters, replay, session) instead of
  in-process stores.

**Backwards compatibility:** the external event envelope and tenancy contracts
should stay compatible where practical, but there is no requirement to preserve
the old database rows or migrations. The rewrite starts from a fresh migration
baseline.

## Consequences

- Documentation is updated first (this set), then code is rewritten in small,
  tested increments following `01-product/roadmap.md`.
- Every architecture-affecting change references an ADR; every
  production-affecting change ships with tests.
- Old code and docs are archived under `docs/_legacy/` and the previous app
  packages are replaced, not edited in place.
