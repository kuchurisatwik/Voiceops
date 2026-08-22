# Feature Specifications

This folder holds the feature-level specifications for the VoiceOps control plane
and runtime. Each spec translates the functional requirements in
[`../prd.md`](../prd.md) into a concrete, buildable feature, and defers to the
relevant [ADR](../../04-decisions/README.md) rather than restating a decision.

These specs are downstream of the [product vision](../vision.md) and
[roadmap](../roadmap.md), and upstream of the design docs in
[`../../02-design/`](../../02-design/ux-product-design.md).

## Index

| Spec | Purpose | PRD requirements |
|---|---|---|
| [agent-builder.md](agent-builder.md) | Guided agent configuration, versioning, and deploy | FR-010..FR-016 |
| [knowledge-management.md](knowledge-management.md) | Upload sources, async ingestion, scoped relevance-gated retrieval | FR-040..FR-042 |
| [tools-integrations.md](tools-integrations.md) | Tool registry, first-class + generic tools, Tool Gateway enforcement | FR-050..FR-053 |
| [calls-monitoring.md](calls-monitoring.md) | Call history, search, end-to-end inspection, outcomes | FR-070..FR-073 |
| [billing-usage.md](billing-usage.md) | Usage metering, live per-call cost, plans, invoices | FR-080..FR-083 |

## Definition of done (shared)

A feature is **done** only when every item below is satisfied. This applies to
every spec in this folder; individual specs add feature-specific criteria on top.

- **Requirement approved and linked.** The feature traces to an approved PRD
  requirement (FR-xxx) and to at least one MVP acceptance criterion in
  [`../prd.md`](../prd.md).
- **UX flow covers all states.** The screen or flow handles the normal path plus
  **loading**, **empty**, and **error** states (see
  [`../../02-design/ux-product-design.md`](../../02-design/ux-product-design.md)).
- **API / data contract defined.** Request/response shapes, validation, and
  persisted entities are specified against
  [`../../06-api/api-specification.md`](../../06-api/api-specification.md) and the
  [data model](../../06-api/database-data-model.md).
- **Authorization + tenant isolation verified.** Server-side RBAC and
  workspace/tenant scoping are enforced and covered by automated tests
  (FR-001, FR-004; see [`../../07-security/access-control.md`](../../07-security/access-control.md)).
- **Tests exist and pass.** Unit + integration tests for the feature, including
  the negative/authorization cases, pass in CI.
- **Observability.** The feature emits the logs, metrics, and trace spans needed
  to diagnose it, correlated by organization / agent / call / session ID.
- **Usage / cost impact understood.** Any per-call cost or usage the feature adds
  is metered and accounted through the cost runtime (ADR-0003, ADR-0005).
- **Docs updated.** This spec, the PRD cross-references, and any affected design
  or API docs are updated in the same change.
- **AI regression scenario.** If the feature changes agent behaviour, a scenario
  is added to the regression suite across the supported languages
  (see [`../../05-ai/ai-evaluation.md`](../../05-ai/ai-evaluation.md)).
- **Rollback mechanism.** The change can be reverted safely — behaviour-affecting
  configuration is versioned and rollback-safe (FR-016), and deploys follow the
  documented rollback procedure.

## How to use these specs

- Reference requirements by number (FR-xxx) and decisions by ADR number.
- Do not redefine canonical facts (languages, cost bands, provider defaults);
  link to the [docs README](../../README.md) or the owning ADR instead.
- Keep business rules in the backend. Screens described here render state and
  call APIs; they must not implement authorization or business logic client-side.
