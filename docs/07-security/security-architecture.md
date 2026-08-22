# Security Architecture

The security baseline and trust boundaries for VoiceOps, a multi-tenant AI
voice-agent SaaS. VoiceOps is India-first, launching with dental/medical clinics
that handle sensitive health data, so the platform treats caller audio,
recordings, transcripts, and telephony events as high-sensitivity assets.

This document is the security baseline referenced by the rest of `07-security/`.
The tenant-isolation, auth, audit, and provider-abstraction ideas here are the
security controls preserved by the clean rewrite (ADR-0007).

## Guiding principles

- **Fail closed.** When a control is uncertain or a filter is missing, access is
  denied, not granted.
- **Defense in depth.** No single control is the whole guarantee; each critical
  control has a backstop.
- **The LLM is untrusted.** Caller speech, retrieved documents, and model output
  are untrusted until validated. Authorization never lives in the model.
- **Server-side is authoritative.** UI visibility is a convenience, not a
  security boundary.
- **Secrets never in code, logs, prompts, or the frontend.**

## Trust boundaries

```
Caller → Telephony → Runtime (STT→LLM→Tools→TTS) → Control-plane API → Postgres / S3 / Redis
   (1)       (2)              (3)                          (4)                  (5)
```

| # | Boundary | Primary risk | Primary control |
|---|----------|--------------|-----------------|
| 1 | Caller → telephony | Caller-ID spoofing | Caller ID is a hint, never used for authorization |
| 2 | Telephony → VoiceOps | Forged/replayed webhooks | Signed ingress (HMAC + timestamp + replay guard) |
| 3 | Runtime session | Cross-call state bleed | Per-call session keyed by `org + call_id`; no shared mutable state |
| 4 | API request | Cross-tenant access (IDOR) | Principal-derived `organization_id` + RLS + 404 semantics |
| 5 | Data stores | Data leak / theft | RLS, KMS encryption, org-namespaced keys, signed URLs |

## Tenant isolation

Tenant isolation is the top-rated risk (see `threat-risk-register.md`, R-01).
VoiceOps enforces it in two independent layers so one mistake cannot cause a
cross-tenant breach.

**Layer 1 — application (correctness + clear semantics).**
- `organization_id` is derived **only** from the authenticated principal's signed
  JWT claims. It is never read from the request body, query string, or headers.
- Write schemas deliberately omit `organization_id` so a client cannot supply one.
- Every tenant-owned read filters by `organization_id` and returns **404, not
  403**, on a cross-tenant miss so existence is not leaked.
- Membership is re-checked on every request, so a removed user's still-valid
  token stops working immediately.

**Layer 2 — database backstop (fail-closed).**
- PostgreSQL **Row-Level Security** with `FORCE RLS` on every tenant-owned table.
- A `tenant_isolation` policy of the form
  `USING (organization_id = current_setting('app.current_org')::uuid)`.
- The per-request transaction sets `app.current_org` (the GUC) from the
  principal's org. The app connects as a **non-superuser role**, so RLS is
  enforced; migrations run as the owner role.
- Result: a forgotten `WHERE` clause fails closed at the database — another
  tenant's rows are simply invisible.

The tenant key is `organization_id` (UUID) on **every** row, Redis key
(`voice:{org}:...`), S3 prefix (`{org}/recordings/...`), and vector record. This
is a frozen decision. Each new asset type gets its own isolation test.

## Authentication

| Control | Detail |
|---------|--------|
| Tokens | JWT access tokens, algorithm pinned to **HS256** server-side (not env-configurable) to block downgrade / `alg:none` attacks |
| Passwords | **bcrypt**, with 72-byte input truncation handled explicitly |
| Weak-secret boot guard | The app **refuses to boot** in any deployed environment if the signing key is the default or shorter than 32 bytes (RFC 7518 §3.2) |
| Signing key source | AWS Secrets Manager in staging/prod; identical code across environments |
| Membership recheck | Every request re-validates that the principal still belongs to the org |

Planned hardening (see the security review): short-lived access tokens with
`token_version` revocation, and MFA for `owner`/`admin` before production
onboarding.

## Authorization (RBAC)

Five roles — Owner, Admin, Agent Manager, Analyst, Viewer — form a hierarchy
enforced server-side by a `require_role` dependency. Full matrix in
`access-control.md`. Key rules:

- Server-side authorization is authoritative; the UI hiding a button is not a
  security control.
- Recording download requires an elevated role.
- Tool execution runs an **independent permission check** even when the LLM
  requests the tool — the model cannot grant itself capability.

## Audit logging

- Append-only `audit_logs` table; the system of record for security events.
- Records signup, login, agent changes, authorization decisions, tool
  executions, and every recording-access grant.
- Stores actor, tenant, action, target, and result — plus argument **hashes**,
  never raw sensitive values.
- Correlation is by `call_id` / `session_id` / `request_id` (see
  `incident-response.md`).

## Encryption

- **In transit:** TLS 1.2+ everywhere, including service-to-service and to
  providers. Media uses SRTP/TLS.
- **At rest:** SSE-KMS for S3, KMS-encrypted RDS and Redis. A **separate CMK for
  recordings** so recording access can be controlled and audited independently.

## Secrets management

- All secrets come from **AWS Secrets Manager**, injected into tasks at runtime.
- Never in source, logs, prompts, or client bundles; `.env` is gitignored and
  gitleaks runs in CI.
- Service-to-service identity via IAM task roles, not shared static keys.
- CI/CD assumes a deploy role via OIDC — no long-lived AWS keys in the pipeline.

## Signed ingress (webhooks / events)

Every provider webhook and every durable event the runtime posts to the control
plane is verified **before** processing:

- HMAC signature over the raw body,
- a timestamp within an allowed skew window,
- replay protection (reject reused signatures / nonces),
- idempotency so retries do not double-apply.

Forged or replayed events are rejected and cause no state change.

## Recording access

Recordings are voice PII and are guarded end-to-end:

- Private bucket, Block Public Access on, default-deny policy, SSE-KMS with the
  dedicated recordings CMK.
- Object keys are tenant-namespaced: `{org}/{yyyy}/{mm}/{call_id}.ogg`.
- Access is **only** through a backend-minted **short-TTL signed URL (≤5 min)**,
  issued after an RBAC + tenant-ownership check, with every issuance written to
  `audit_logs`.
- `retention_until` is set on write; lifecycle + deletion jobs enforce it (see
  `data-retention.md`).
- The spoken AI/recording disclosure at call start (PRD decision Q-004) is a
  non-skippable step and its playback is logged.

## Voice-specific protections

The voice pipeline introduces risks a normal SaaS API does not.

| Threat | Control |
|--------|---------|
| Telephony abuse / toll fraud | Per-tenant concurrency + daily-call ceilings and a destination allowlist (India `+91` by default), enforced **before** a call is placed or accepted |
| Runaway calls | Max call duration and turn limits; per-tenant spend caps tied to the cost target of ADR-0003 (hard limit INR 5/connected min) |
| Tool loops | Per-call tool-invocation ceilings, timeouts, and idempotency keys in the Tool Gateway |
| Prompt injection (direct + indirect) | Caller speech, RAG docs, and tool output treated as untrusted data; the Policy Engine authorizes actions regardless of what the model "decides" |
| Cost amplification / runaway LLM spend | Routing hierarchy answers turns cheaply before the LLM (ADR-0004); fallback LLM requires a recorded policy reason; per-call and per-tenant budget policies |
| Provider API misuse | Provider abstractions (ADR-0002) with least-privilege, per-provider credentials; egress restricted to required destinations; retention/training disabled at providers via DPA |
| Cross-tenant access | Context builder loads only current-tenant/current-agent data; RAG and memory queries hard-filtered by `org_id`; per-call memory namespace |

## Tool Gateway (LLM → action boundary)

The LLM never touches a database or provider directly. Every proposed tool call
passes through the Tool Gateway, which checks, in order: trusted server-side call
context, tenant scope, agent allowlist, argument schema, value policy (including
SSRF egress allowlist), idempotency, rate/spend caps, approval gate for
high-impact actions, and audit. Tool output is validated before returning to the
model so a result cannot inject new instructions.

## Related documents

- `threat-risk-register.md` — rated risks and mitigations
- `access-control.md` — full RBAC matrix
- `incident-response.md` — detection and response playbooks
- `data-retention.md` — retention and deletion controls
- `../08-compliance/` — India DPDP Act and compliance detail
