# Data Processing Agreement (DPA) — Template

> **Template — requires legal review.** This is an internal outline to structure a
> Data Processing Agreement between VoiceOps and a customer clinic. It is **not
> legal advice** and is **not executable as-is**. Qualified counsel must review and
> adapt it to the India DPDP Act (and any other applicable law) before use.

This DPA supports the privacy approach in [`privacy.md`](./privacy.md) and relies on
the security controls in [`../07-security/`](../07-security/).

## 1. Parties and roles

| Party | Role under DPDP Act |
|---|---|
| **Customer clinic** | **Data Fiduciary / Controller** — decides why and how personal data is processed |
| **VoiceOps** | **Data Processor** — processes personal data only on the controller's documented instructions |

The clinic determines the purposes of processing (handling patient calls). VoiceOps
processes on the clinic's behalf and does not use the data for its own purposes.

## 2. Scope and purpose of processing

- **Purpose:** operating AI voice agents to handle the clinic's inbound (and
  limited outbound reminder/callback) calls — booking, FAQ, and human transfer.
- **Duration:** for the term of the customer's subscription, plus the retention
  windows in Section 8.
- **Nature:** automated speech processing, transcription, tool-based business
  actions, storage of call artifacts, and metering.
- **Instructions:** VoiceOps processes only per the agreement, the product
  configuration the clinic sets, and lawful documented instructions.

## 3. Categories of data and data subjects

**Data subjects:** the clinic's patients and prospective patients who call, and
clinic staff who use the platform.

**Categories of personal data** (see [`privacy.md`](./privacy.md) for the full list
and rationale):

- Contact identifiers (caller phone number, name).
- Appointment details, which may be **health-related**.
- Call recordings (voice) and transcripts (text, with language).
- Customer memory derived from prior calls.
- Account/usage data for clinic staff.

Because the vertical is dental/medical, free-text and audio may contain health
information; it is treated as sensitive by default.

## 4. Processor obligations (VoiceOps)

- Process only on documented instructions; flag any instruction that appears
  unlawful.
- Ensure personnel are bound by confidentiality and least-privilege access (RBAC).
- Apply the technical and organizational measures in Section 6.
- Assist the controller with data-subject rights requests (access, correction,
  deletion) using the deletion path in Section 8.
- Assist the controller with breach notification (Section 7) and, where relevant,
  data protection impact assessments.
- Maintain records and evidence sufficient to demonstrate compliance
  (see [`soc2-readiness.md`](./soc2-readiness.md)).

## 5. Sub-processors

- The controller authorizes VoiceOps to engage sub-processors listed in the
  **subprocessor register**: [`subprocessors.md`](./subprocessors.md).
- Providers are **configuration-selectable** (ADR-0002); the current default stack
  is Sarvam (STT/TTS/LLM), LiveKit (realtime media), a SIP-capable telephony
  provider, and AWS (hosting/data).
- VoiceOps imposes data-protection terms on each sub-processor no less protective
  than this DPA, including a written DPA and, where offered, disabling of provider
  data retention / model-training on customer data.
- VoiceOps gives the controller advance notice of any new or replacement
  sub-processor and a reasonable window to object.

## 6. Security measures

VoiceOps maintains the controls documented in
[`../07-security/security-architecture.md`](../07-security/security-architecture.md),
including:

- Tenant isolation (`organization_id` from the authenticated principal + Postgres
  Row-Level Security backstop).
- Encryption in transit (TLS) and at rest.
- RBAC with least privilege; short-TTL signed URLs for recording access after an
  ownership check ([`../07-security/access-control.md`](../07-security/access-control.md)).
- Append-only audit logging correlated by `call_id` / `session_id` / `request_id`.
- Secrets in AWS Secrets Manager; secret scanning in CI; weak-secret boot guard.
- Toll-fraud guards (concurrency, daily ceiling, destination allowlist).

## 7. Personal-data breach notification

- VoiceOps notifies the controller **without undue delay** after becoming aware of
  a personal-data breach affecting the controller's data.
- Notification includes, as available: nature of the breach, categories and
  approximate number of records affected, likely consequences, and measures taken
  or proposed.
- Handling follows [`../07-security/incident-response.md`](../07-security/incident-response.md).
  DPDP obligations to the Data Protection Board and affected data principals are
  assessed jointly; the controller retains responsibility for statutory
  notifications where it is the fiduciary.

## 8. Data return and deletion

- On termination or on the controller's request, VoiceOps returns and/or deletes
  the controller's personal data, subject to the retention windows the controller
  configured.
- Default retention: recordings 90 days, transcripts 1 year, customer memory until
  explicitly deleted (Q-007). Deletion spans DB, S3, derived data, and backups
  within policy — see [`../07-security/data-retention.md`](../07-security/data-retention.md).
- Audit logs are retained as compliance evidence and are not deleted on the above
  schedules.

## 9. Audit rights

- VoiceOps makes available the information necessary to demonstrate compliance with
  this DPA, including the control documentation in
  [`../07-security/`](../07-security/) and [`soc2-readiness.md`](./soc2-readiness.md).
- The controller may audit (directly or via an independent auditor under
  confidentiality) at reasonable intervals and on reasonable notice, without
  compromising other tenants' data or platform security.

## 10. International transfers

Data is hosted in-region where feasible (see [`subprocessors.md`](./subprocessors.md)
for provider regions). Any transfer outside India is subject to DPDP Act
requirements and must be reviewed by counsel.

## Related documents

- [`privacy.md`](./privacy.md) — privacy approach and DPDP principles
- [`subprocessors.md`](./subprocessors.md) — subprocessor register
- [`soc2-readiness.md`](./soc2-readiness.md) — control system and evidence
- [`../07-security/data-retention.md`](../07-security/data-retention.md) — retention/deletion
