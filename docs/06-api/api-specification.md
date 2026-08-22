# VoiceOps — Control-Plane API Specification

- **Status:** Current
- **Scope:** REST/JSON control-plane API exposed by the FastAPI control plane
  (the system of record). Realtime media and the runtime's internal event
  ingress are **not** part of this public API — see `webhook-event-spec.md`.
- **Related:** ADR-0005 (pricing-as-config), ADR-0007 (clean rewrite baseline),
  `database-data-model.md` (field-level schema), `../README.md` (canonical facts).

This document defines conventions and the resource surface. It intentionally does
**not** restate field-level schema — see `database-data-model.md` for that.

---

## 1. Conventions

### 1.1 Transport and base URL
- REST/JSON over HTTPS only. Plain HTTP is rejected.
- All endpoints are versioned under a base path of `/v1`.
- Request and response bodies are `application/json; charset=utf-8`.

### 1.2 Authentication
- Bearer authentication: `Authorization: Bearer <access_token>` (JWT).
- Tokens are issued by `auth/login` and carry the authenticated principal
  (user) and the active `organization_id`.
- Weak-secret boot guard and bcrypt password hashing apply (preserved per
  ADR-0007).

### 1.3 Tenancy — `organization_id` is never client-supplied
- `organization_id` is **always** derived from the authenticated principal
  (the token), **never** from the request body, query string, or header.
- Any `organization_id` present in a client body is ignored.
- Postgres Row-Level Security is a fail-closed backstop behind the application
  check.
- The **only** place `organization_id` is trusted from a payload is the signed
  internal event ingress, and only because that payload is cryptographically
  authenticated (see `webhook-event-spec.md`).

### 1.4 Identifiers
- All resource IDs are opaque UUID strings. Sequential integers are never
  exposed to clients.

### 1.5 Idempotency
- All side-effecting endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) accept an
  `Idempotency-Key` header (client-generated UUID).
- A repeated request with the same key and same principal returns the original
  result rather than performing the action twice.
- Keys are retained for a bounded window (configuration).

### 1.6 Pagination
- List endpoints use opaque cursor pagination.
- Request: `?limit=<1..100>&cursor=<opaque>`.
- Response envelope:

```json
{
  "data": [ { "...": "..." } ],
  "page": { "next_cursor": "b3BhcXVlLi4u", "has_more": true }
}
```

- Cursors are opaque and must not be parsed or constructed by clients.

### 1.7 Error format
All errors return a structured body with a stable machine-readable `code`:

```json
{
  "error": {
    "code": "resource_not_found",
    "message": "The requested resource does not exist.",
    "details": [ { "field": "phone_number_id", "issue": "unknown" } ],
    "request_id": "req_01J9Z6C..."
  }
}
```

- `code` — stable enum-style string (e.g. `validation_error`,
  `unauthenticated`, `permission_denied`, `resource_not_found`,
  `idempotency_conflict`, `rate_limited`, `budget_exceeded`,
  `provider_unavailable`).
- `message` — human-readable, safe to log; never leaks internal detail.
- `details` — optional array of per-field or per-item context.
- `request_id` — correlates to logs and traces.

### 1.8 Observability
- Every request accepts and/or is assigned an `X-Request-ID`; it is echoed in
  the response and included in the error `request_id`.
- Requests are traced end-to-end with OpenTelemetry; the trace context
  propagates to the runtime and appears on lifecycle events as `trace_id`.

### 1.9 Rate limiting
- Limits are enforced per **tenant × role × endpoint class** (Redis-backed).
- Exceeding a limit returns `429` with error `code: rate_limited` and a
  `Retry-After` header.
- Standard headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`,
  `X-RateLimit-Reset`.

### 1.10 Cross-tenant access
- A request for a resource owned by another tenant returns **`404`**
  (`resource_not_found`), never `403`. Existence is never leaked across tenants.

### 1.11 Standard status codes
`200` OK · `201` Created · `202` Accepted · `204` No Content ·
`400` validation · `401` unauthenticated · `403` permission denied
(same-tenant, insufficient role) · `404` not found / cross-tenant ·
`409` idempotency or state conflict · `422` semantic validation ·
`429` rate limited · `5xx` server/provider errors.

---

## 2. Roles (RBAC)

Roles are assigned per `organization_member`. Server-side enforcement is
authoritative.

| Role | Purpose | Representative capability |
|---|---|---|
| **Owner** | Full control incl. billing, deletion, member/role management | everything |
| **Admin** | Full operational control except transfer of ownership | manage agents, numbers, integrations, members (non-owner) |
| **Agent Manager** | Build and operate agents | create/edit/deploy agents, knowledge, tools |
| **Analyst** | Read analytics and call detail | read calls, transcripts, analytics, usage |
| **Viewer** | Read-only, minimal | read agents and call summaries |

Least privilege: recording/transcript access is additionally gated by ownership
and short-TTL signed URLs, and every access is written to `audit_logs`.

---

## 3. Core resources and representative endpoints

Unless noted, endpoints require authentication and are scoped to the caller's
tenant automatically.

### 3.1 Auth
| Method | Path | Role | Notes |
|---|---|---|---|
| `POST` | `/v1/auth/signup` | public | Creates organization + owner user |
| `POST` | `/v1/auth/login` | public | Returns bearer token + `organization_id` |
| `POST` | `/v1/auth/logout` | any | Revokes/blacklists the token |
| `GET`  | `/v1/auth/me` | any | Current principal, org, role |

### 3.2 Agents
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/agents` | Viewer+ |
| `POST` | `/v1/agents` | Agent Manager+ |
| `GET` | `/v1/agents/{agent_id}` | Viewer+ |
| `PATCH` | `/v1/agents/{agent_id}` | Agent Manager+ |
| `DELETE` | `/v1/agents/{agent_id}` | Admin+ |
| `GET` | `/v1/agents/{agent_id}/versions` | Viewer+ |
| `POST` | `/v1/agents/{agent_id}/versions` | Agent Manager+ (creates immutable version) |
| `GET` | `/v1/agents/{agent_id}/versions/{version}` | Viewer+ |
| `POST` | `/v1/agents/{agent_id}/deploy` | Agent Manager+ (side-effecting, idempotent) |

### 3.3 Phone numbers
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/phone-numbers` | Viewer+ |
| `POST` | `/v1/phone-numbers` | Admin+ (provision/register) |
| `POST` | `/v1/phone-numbers/{id}/assign` | Agent Manager+ (assign to agent) |
| `POST` | `/v1/phone-numbers/{id}/release` | Admin+ |

### 3.4 Calls
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/calls` | Analyst+ (filter/search, cursor paginated) |
| `GET` | `/v1/calls/{call_id}` | Analyst+ |
| `GET` | `/v1/calls/{call_id}/transcript` | Analyst+ |
| `GET` | `/v1/calls/{call_id}/recording` | Analyst+ (returns short-TTL signed URL; audited) |
| `POST` | `/v1/calls/{call_id}/terminate` | Agent Manager+ (side-effecting) |

### 3.5 Knowledge bases and documents
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/knowledge-bases` | Viewer+ |
| `POST` | `/v1/knowledge-bases` | Agent Manager+ |
| `GET` | `/v1/knowledge-bases/{kb_id}/documents` | Viewer+ |
| `POST` | `/v1/knowledge-bases/{kb_id}/documents` | Agent Manager+ (upload; async index) |
| `GET` | `/v1/documents/{doc_id}` | Viewer+ (indexing status/errors) |
| `DELETE` | `/v1/documents/{doc_id}` | Agent Manager+ |

### 3.6 Tools
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/tools` | Viewer+ |
| `POST` | `/v1/tools` | Agent Manager+ (register definition) |
| `PATCH` | `/v1/tools/{tool_id}` | Agent Manager+ |
| `POST` | `/v1/tools/{tool_id}/test` | Agent Manager+ (dry-run via Tool Gateway) |

### 3.7 Integrations
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/integrations` | Admin+ |
| `POST` | `/v1/integrations` | Admin+ (connect external system; secrets to secret manager) |
| `DELETE` | `/v1/integrations/{id}` | Admin+ |

### 3.8 Analytics
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/analytics/calls` | Analyst+ (volume, outcomes, latency) |
| `GET` | `/v1/analytics/cost` | Analyst+ (INR cost per minute vs. band) |
| `GET` | `/v1/analytics/quality` | Analyst+ (evaluation summaries) |

### 3.9 Usage and billing
| Method | Path | Role |
|---|---|---|
| `GET` | `/v1/usage` | Analyst+ (metered usage events) |
| `GET` | `/v1/billing/subscription` | Owner/Admin |
| `GET` | `/v1/billing/invoices` | Owner/Admin |
| `GET` | `/v1/billing/invoices/{id}` | Owner/Admin |

All monetary values in usage/billing/analytics responses are **INR**, computed
from configured provider rates + recorded usage (ADR-0005). No price is
hard-coded in the API layer.

---

## 4. Representative request/response contracts

These illustrate conventions. Field-level definitions live in
`database-data-model.md`; JSONB config blocks are shown abbreviated.

### 4.1 Create Agent

`POST /v1/agents`

```http
Authorization: Bearer <token>
Idempotency-Key: 6f9c1c2e-6b1a-4a1e-9a0e-2b7d5a2c1f01
X-Request-ID: req_01J9Z6C7QJ
Content-Type: application/json
```

```json
{
  "name": "Front Desk — Smile Dental",
  "description": "Handles appointment booking and clinic FAQs."
}
```

Note: the body carries **no** `organization_id`; it is taken from the token.

`201 Created`

```json
{
  "id": "agt_2b7d5a2c1f01",
  "organization_id": "org_9a0e2b7d5a2c",
  "name": "Front Desk — Smile Dental",
  "description": "Handles appointment booking and clinic FAQs.",
  "status": "draft",
  "current_version_id": null,
  "created_at": "2026-09-01T09:15:22Z"
}
```

### 4.2 Deploy Agent

`POST /v1/agents/{agent_id}/deploy`

Deploys an immutable agent version and binds it to a phone number. Idempotent on
`Idempotency-Key`.

```http
Authorization: Bearer <token>
Idempotency-Key: 1a2b3c4d-0000-4a1e-9a0e-000000000001
```

```json
{
  "version": 3,
  "phone_number_id": "pn_44aa22bb"
}
```

`200 OK`

```json
{
  "agent_id": "agt_2b7d5a2c1f01",
  "version": 3,
  "status": "active",
  "phone_number_id": "pn_44aa22bb",
  "deployed_at": "2026-09-01T09:40:11Z"
}
```

Error examples:
- `409 idempotency_conflict` — same key, different payload.
- `404 resource_not_found` — `phone_number_id` belongs to another tenant.
- `422 validation_error` — version not found or not deployable.

### 4.3 Execute Tool (internal)

Tools are executed through the **Tool Gateway**, which validates authorization,
input schema, idempotency, timeout, and cost before running. The LLM never
touches a database directly. This endpoint is an **internal** interface used by
the runtime/orchestrator, not a public tenant endpoint; it is reached over the
signed internal channel and carries an authenticated tenant context.

`POST /internal/tools/{tool_id}/execute`

```json
{
  "call_id": "call_77cc88dd",
  "session_id": "sess_5f6a7b8c",
  "arguments": { "date": "2026-09-05", "slot": "11:30", "patient_phone": "+9198XXXXXXXX" },
  "idempotency_key": "tool-exec-8c7b6a5f",
  "budget_ceiling_inr": 0.50
}
```

`200 OK`

```json
{
  "tool_execution_id": "texec_9911aabb",
  "status": "succeeded",
  "output": { "booking_id": "bkg_123", "confirmed": true },
  "latency_ms": 214,
  "estimated_cost_inr": 0.04,
  "attempts": 1
}
```

Failure (`200` with terminal status, or `502` for gateway/provider errors):

```json
{
  "tool_execution_id": "texec_9911aabb",
  "status": "failed",
  "error": { "code": "tool_timeout", "message": "Upstream did not respond within 300 ms." },
  "latency_ms": 305,
  "estimated_cost_inr": 0.0,
  "attempts": 2
}
```

- Every execution is recorded in `tool_executions` with timing, status, and
  sanitized metadata.
- High-risk tools require confirmation/human approval and will return
  `403 permission_denied` (or a pending-approval state) when unmet.
- `budget_exceeded` is returned when the cost runtime blocks the call.

---

## 5. Non-goals of the public API
- No realtime media/audio transport (owned by the runtime).
- No direct database or vendor SDK access.
- No endpoint accepts a client-supplied `organization_id` as authoritative.
