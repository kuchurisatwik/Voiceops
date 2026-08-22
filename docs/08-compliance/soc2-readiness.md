# SOC 2 Readiness

SOC 2 readiness treated as a **control system**, not a certificate. VoiceOps is
**not pursuing a formal SOC 2 attestation yet** (PRD decision Q-009: no formal
certification at launch). However, because the launch vertical handles patient
health data, the underlying controls are **built and maintained from the start**,
so an attestation can be pursued later without re-architecting.

This document maps SOC 2-style control areas to the controls VoiceOps already
operates and the docs that describe them.

## Position

- **No formal attestation is pursued yet.** Controls are maintained continuously
  so readiness is a state, not a scramble.
- India DPDP Act and SOC 2 readiness are re-evaluated **before onboarding
  production clinics** (roadmap Phase R5 compliance checkpoint).
- The security baseline (RBAC, encryption in transit/at rest, audit logging,
  tenant isolation) is held strict from the start regardless of certification
  status.

## Control areas → platform controls

| Control area | What VoiceOps does | Where it lives |
|---|---|---|
| **Access control** | `organization_id` from the authenticated principal + Postgres RLS backstop; RBAC role hierarchy; JWT auth + bcrypt; least-privilege; short-TTL signed URLs for recordings after ownership check | [`../07-security/access-control.md`](../07-security/access-control.md), [`../07-security/security-architecture.md`](../07-security/security-architecture.md) |
| **Change management** | Every architecture change → an ADR; every production-affecting change → tests; small tested increments; gated CI before promotion | [`../04-decisions/`](../04-decisions/), [`../09-devops/ci-cd.md`](../09-devops/ci-cd.md), [`../09-devops/development-guide.md`](../09-devops/development-guide.md) |
| **Incident response** | Severity model, detect→triage→contain→eradicate→recover→review lifecycle, playbooks (cross-tenant leak, toll fraud) | [`../07-security/incident-response.md`](../07-security/incident-response.md), [`../09-devops/runbooks.md`](../09-devops/runbooks.md) |
| **Vendor / sub-processor management** | Subprocessor register; per-provider DPA, retention-disabled, no-training, least-privilege keys; providers config-selectable behind abstractions (ADR-0002) | [`subprocessors.md`](./subprocessors.md), [`data-processing-agreement.md`](./data-processing-agreement.md) |
| **Logging & monitoring** | Append-only `audit_logs`; structured logs (PII redacted/tokenized); OpenTelemetry traces; Prometheus/Grafana + Sentry; correlation by `call_id`/`session_id`/`request_id` | [`../07-security/security-architecture.md`](../07-security/security-architecture.md), [`../03-architecture/cost-performance-architecture.md`](../03-architecture/cost-performance-architecture.md) |
| **Backup & recovery** | Managed RDS backups; S3 durability + lifecycle; deploy + rollback documented and tested | [`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md), [`../09-devops/deployment.md`](../09-devops/deployment.md), [`../09-devops/runbooks.md`](../09-devops/runbooks.md) |
| **Risk management** | Maintained threat/risk register with ratings and mitigations; risks feed back from incident reviews | [`../07-security/threat-risk-register.md`](../07-security/threat-risk-register.md) |
| **Evidence collection** | Audit logs retained as compliance evidence; deletion jobs record what/how many/when; CI produces scan/test artifacts; ADRs record decisions | [`../07-security/data-retention.md`](../07-security/data-retention.md), [`../09-devops/ci-cd.md`](../09-devops/ci-cd.md) |

## Data protection alignment

- **Encryption:** TLS in transit; encryption at rest (RDS, S3 SSE-KMS).
- **Confidentiality:** tenant isolation is fail-closed via RLS; recordings are
  private + KMS-encrypted with audited, signed-URL access.
- **Data lifecycle:** `retention_until` + scheduled deletion across all copies —
  see [`../07-security/data-retention.md`](../07-security/data-retention.md).
- **Privacy:** DPDP alignment in [`privacy.md`](./privacy.md).

## Toward a future attestation

When an attestation is pursued, the gaps to close are mostly formalization, not
engineering:

1. Define the system boundary and select Trust Services Criteria (Security is the
   baseline; add Availability/Confidentiality/Privacy as needed).
2. Write formal policies mirroring the controls above.
3. Automate evidence collection over an observation window.
4. Engage an auditor for a readiness assessment, then a Type I, then a Type II.

## Related documents

- [`privacy.md`](./privacy.md) — DPDP privacy approach
- [`data-processing-agreement.md`](./data-processing-agreement.md) — processor terms
- [`subprocessors.md`](./subprocessors.md) — vendor register
- [`../07-security/`](../07-security/) — the underlying controls
