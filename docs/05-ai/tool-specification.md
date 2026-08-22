# Tool Specification

## What tools are

A **tool** lets the agent *do* something real — book an appointment, look up an
order, transfer to a human — instead of just talking. Tools are strategy 3 in the
routing hierarchy (ADR-0004) and are how the agent takes verified actions.

Two rules shape everything below:

- **The LLM never touches a database.** All actions go through the Tool Gateway
  (ADR-0004, ADR-0007).
- **Tools are tenant-scoped.** A tool call can only ever act within its own
  tenant's data and permissions (ADR-0007 tenant isolation).

## Two components: Registry + Gateway

- **Tool Registry** — the catalogue of available tools and their declarations
  (what a tool is, what it needs, what it returns, who may call it).
- **Tool Gateway** — the single authoritative runtime path that every tool call
  passes through. It validates permission, input, timeout, idempotency, and cost,
  then calls the business API and returns a sanitized result (glossary; ADR-0004).

```
Tool Registry              Tool Gateway
(declarations)     ───►    (enforcement at call time)
```

## Tool declaration

Every tool in the Registry declares, at minimum:

| Field | Meaning |
|---|---|
| `name` | stable identifier |
| `description` | what it does (used for tool selection) |
| `input_schema` | required/optional inputs + types (validated) |
| `output_schema` | shape of the returned result (validated) |
| `authorization` | roles/scopes + tenant scope required to call it |
| `timeout` | max time before the call is aborted |
| `retry_policy` | how many retries, backoff, which errors are retryable |
| `idempotency_policy` | how repeat calls are made safe (e.g. idempotency key) |
| `audit_logging` | what is recorded to the append-only audit log |
| `cost_policy` | expected cost + limits (feeds the cost runtime, ADR-0003) |

These declarations are configuration, resolved per tenant/agent — not hard-coded
business logic.

## Call flow (through the Gateway)

```
LLM proposes a tool call
   │
   ▼
Tool Gateway
   │
   ├─ 1. Permission validation   (authorization + tenant scope — fail closed)
   │
   ├─ 2. Input validation        (against input_schema; reject bad/extra fields)
   │
   ├─ 3. Business API call        (with timeout, retry, idempotency applied)
   │
   ├─ 4. Sanitize result          (shape to output_schema; strip internals/PII)
   │
   └─ 5. Audit + cost recording   (append-only log + usage/cost events)
   │
   ▼
Sanitized result → LLM
```

- **Permission first, fail closed** — if authorization or tenant scope doesn't
  check out, the call never reaches the business API.
- **Input validation** — the LLM's proposed arguments are validated against the
  schema; malformed or out-of-scope arguments are rejected.
- **Sanitized result** — the LLM only ever sees a clean, schema-shaped result;
  raw database rows, internal errors, and unneeded PII never reach the model
  (aligns with `prompt-specification.md` prohibited behaviour).
- **Bounded** — timeouts, retries, and idempotency prevent runaway loops and
  duplicate side effects (ADR-0003 cost control).

## Built-in vs generic tools

- **First-class Calendar** — booking/reschedule/availability for the launch
  vertical (clinics). Native, well-modeled, with idempotent booking.
- **First-class Human Transfer** — hand the call to a person; available from any
  workflow state (the HUMAN path in `agent-architecture.md`).
- **Generic Webhook** — for everything else. Tenants configure a webhook tool
  (endpoint + schema + auth) so new integrations don't require new code. Signed
  ingress/egress conventions from ADR-0007 apply.

This keeps the common clinic actions high-quality while allowing open-ended
integrations without expanding the codebase per tenant.

## High-risk actions require confirmation / approval

Some actions have real consequences (charging, cancelling, sending external
messages, irreversible changes). For these:

- The workflow enters **CONFIRM** (see `agent-architecture.md`) and reads the
  action back to the caller before committing.
- The tool executes only after explicit caller confirmation, or a required
  human/staff approval where policy demands it.
- Policy outranks capability: even if a tool *can* act, policy can still require
  confirmation first (response-priority order in `prompt-specification.md`).
- The confirmation and the action are both audit-logged.

## Cost and safety alignment

- Every tool call records usage → cost events via the cost runtime (ADR-0003,
  ADR-0005). `cost_policy` bounds expensive tools.
- Repeated tool loops are capped and audited (ADR-0003).
- On failure the Gateway degrades gracefully — retry → alternate path → human
  transfer — without leaking internal errors to the caller (ADR-0002).
