# Feature Spec: Tools & Integrations

- **Requirements:** FR-050, FR-051, FR-052, FR-053
- **Decisions:** [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md) (tools are strategy 3; LLM never touches a DB),
  [ADR-0007](../../04-decisions/ADR-0007-clean-rewrite.md) (tenant isolation, signed webhooks),
  [ADR-0003](../../04-decisions/ADR-0003-cost-target.md) (cost bounding)
- **Related:** [`../../05-ai/tool-specification.md`](../../05-ai/tool-specification.md),
  [`agent-builder.md`](agent-builder.md),
  [`calls-monitoring.md`](calls-monitoring.md)

## Purpose

Let agents take verified real-world actions — book an appointment, transfer to a
person, call an external system — safely. Every action passes through the **Tool
Gateway**, so the LLM proposes actions but never touches a database directly. The
authoritative design is in
[`../../05-ai/tool-specification.md`](../../05-ai/tool-specification.md); this spec
covers the product surface and its requirements.

## Scope

Managing the tenant tool registry, connecting first-class and generic tools, and
the enforcement + confirmation rules the runtime applies. It does not cover how a
turn decides to call a tool (see
[ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md)).

## Tool registry — FR-050

- A **tenant-scoped** catalogue of available tools. Each tool declares, at minimum:
  `name`, `description`, `input_schema`, `output_schema`, `authorization`,
  `timeout`, `retry_policy`, `idempotency_policy`, `audit_logging`, `cost_policy`.
- Declarations are configuration resolved per tenant/agent — not hard-coded
  business logic.
- Agents are granted tools from their own tenant registry in
  [`agent-builder.md`](agent-builder.md).

## First-class and generic tools

- **Calendar (first-class)** — native booking / reschedule / availability for the
  launch clinic vertical, with **idempotent booking** so retries never
  double-book.
- **Human Transfer (first-class)** — hand the call to a person; available from any
  workflow state. Backs the escalation rules configured in
  [`agent-builder.md`](agent-builder.md).
- **Generic Webhook** — tenants configure endpoint + input/output schema + auth so
  new integrations need no new code. Signed ingress/egress conventions from
  [ADR-0007](../../04-decisions/ADR-0007-clean-rewrite.md) apply.

## Tool Gateway enforcement — FR-051, FR-052

Every tool call passes through the Gateway in this order (fail closed):

1. **Permission validation** — authorization + tenant scope; if it fails, the call
   never reaches the business API (FR-051).
2. **Input validation** — arguments checked against `input_schema`; malformed or
   out-of-scope arguments are rejected (FR-051).
3. **Business API call** — with `timeout`, `retry_policy`, and `idempotency_policy`
   applied.
4. **Sanitize result** — shaped to `output_schema`; raw rows, internal errors, and
   unneeded PII never reach the LLM.
5. **Audit + cost recording** — every execution is logged append-only with timing,
   status, and sanitized metadata, and records usage/cost events (FR-052).

The LLM never touches a database; all actions go through the Gateway
(ADR-0004, ADR-0007).

## High-risk confirmation — FR-053

- High-risk actions (charging, cancelling, sending external messages, irreversible
  changes) require confirmation before committing.
- The workflow enters a **CONFIRM** state, reads the action back to the caller, and
  executes only after explicit caller confirmation, or a required human/staff
  approval where policy demands it.
- **Policy outranks capability:** even if a tool can act, policy can still require
  confirmation first. Both the confirmation and the action are audit-logged.

## UX states

| State | Behaviour |
|---|---|
| Normal | Tool cards showing name, purpose, connected status, permissions, a **Test** action, and execution logs. |
| Loading | Connection tests and webhook validation show progress. |
| Empty | "Connect your first tool" with the first-class options surfaced. |
| Error | Failed tests / executions show a sanitized reason and stage; secrets and raw credentials are never displayed. |

## API & data contract

- Resources: `Tool` registry entries + permission policy + append-only execution
  log. See [`../../06-api/api-specification.md`](../../06-api/api-specification.md)
  and the [data model](../../06-api/database-data-model.md).
- Webhook auth uses signed conventions (ADR-0007); credentials are stored via the
  secret manager, never in plain config.

## Authorization & tenant isolation

- Tools and executions are workspace/tenant-scoped (FR-001); a tool call can only
  act within its own tenant's data and permissions.
- Registry management and high-risk grants require the appropriate role,
  enforced server-side (FR-004). Unauthorized tool use is blocked server-side and
  covered by automated tests.

## Observability

- Every execution is logged with timing, status, and sanitized input/output, and
  appears in the call timeline in [`calls-monitoring.md`](calls-monitoring.md),
  correlated by organization / agent / call ID (FR-052).

## Cost & usage impact

- Each tool call records usage → cost events via the cost runtime (ADR-0003,
  ADR-0005). `cost_policy` bounds expensive tools; repeated tool loops are capped
  and audited to prevent runaway spend.

## AI regression

- Adding or changing a tool changes behaviour: booking and transfer scenarios must
  pass, including the high-risk confirmation path
  (see [`../../05-ai/ai-evaluation.md`](../../05-ai/ai-evaluation.md)).

## Acceptance criteria (feature)

1. A tenant-scoped registry holds tools with the full declaration set (FR-050).
2. The agent books an appointment via the Calendar tool through the Gateway with
   auth + schema + idempotency + audit (FR-051, FR-052; PRD criterion 4).
3. The agent transfers to a human on configured conditions (FR-053; PRD criterion 5).
4. Unauthorized or malformed tool calls are blocked server-side (FR-051).
5. High-risk actions require confirmation/approval and are audited (FR-053).
