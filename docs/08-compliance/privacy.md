# Privacy

How VoiceOps handles personal and health data for its India-first launch. VoiceOps
operates AI voice agents for dental/medical clinics, so calls routinely involve
personal data and patient health data. This document sets out the privacy approach;
the enforcing controls (retention, deletion, encryption, access) live in
[`../07-security/data-retention.md`](../07-security/data-retention.md) and
[`../07-security/security-architecture.md`](../07-security/security-architecture.md).

## Applicable law

VoiceOps is India-first with a health-data launch vertical, so the **India Digital
Personal Data Protection Act, 2023 (DPDP Act)** is the directly applicable law.
VoiceOps acts as a **Data Processor** on behalf of each clinic (the **Data
Fiduciary / controller**); see [`data-processing-agreement.md`](./data-processing-agreement.md).

## DPDP principles and how VoiceOps meets them

| Principle | What it means | How VoiceOps supports it |
|---|---|---|
| **Purpose limitation** | Use data only for the stated, lawful purpose | Data is collected to handle the clinic's call (booking, FAQ, transfer). No secondary use without a fresh basis. |
| **Data minimization** | Collect only what the purpose needs | A booking needs name, contact, and slot — not more. Structured logs and events exclude transcripts, audio, secrets, and unnecessary PII by default. |
| **Storage limitation** | Keep data only as long as needed | `retention_until` on every recording/transcript; scheduled deletion sweeps expired data — see [`../07-security/data-retention.md`](../07-security/data-retention.md). |
| **Consent / notice** | The data principal is told and, where required, consents | Spoken AI + recording disclosure at call start (below). |
| **Accuracy** | Data is correct and current | Tool results are the source of truth; customer memory is correctable and deletable per workspace. |
| **Data-subject rights** | Access, correction, deletion | Data-subject deletion path spans DB, S3, derived data, and backups within policy — see below. |
| **Security safeguards** | Reasonable protection | Encryption in transit and at rest, RBAC, tenant isolation, audit logging — see [`../07-security/security-architecture.md`](../07-security/security-architecture.md). |

## Consent and disclosure at call start

Every call opens with a **non-skippable spoken AI + recording disclosure** (PRD
decision Q-004), played in the caller's language (Telugu, Hindi, or Indian
English, including code-switching). The disclosure:

- states that the caller is speaking with an AI agent, and
- states that the call is being recorded.

The disclosure exists per supported language (ADR-0001) and its playback is logged
per call (`disclosure_played`), so consent/notice can be evidenced. This is a
platform-level requirement, not a per-clinic option to disable.

## Personal and health data collected, and why

| Data | Category | Why collected |
|---|---|---|
| Caller phone number | Personal (contact) | Route the call, identify returning callers, enable callbacks |
| Caller name | Personal | Complete a booking or identify a patient record |
| Appointment details (slot, reason) | Personal + may be health-related | Fulfil the clinic's booking/enquiry |
| Call recording (audio) | Personal (voice) + potentially health | Quality, dispute resolution, evidence of disclosure |
| Transcript (text, with language) | Personal + potentially health | Operator inspection, agent evaluation, grounding |
| Customer memory | Personal + potentially health | Recognise returning callers and personalise service |

Health-related content can appear in any free-text field or the recording because
callers describe symptoms or treatments. VoiceOps therefore treats recordings,
transcripts, and memory as sensitive by default.

## Retention and deletion support privacy

Storage limitation is enforced by the retention controls, not by manual cleanup:

- **Recordings:** default 90 days. **Transcripts:** default 1 year. **Customer
  memory:** until explicitly deleted (PRD decision Q-007). All configurable per
  workspace.
- `retention_until` is set on write; a scheduled job deletes expired data across
  **all copies** — database rows, S3 objects, derived data (embeddings, analytics
  read models), and backups within their policy window.
- A **data-subject deletion request** triggers the same multi-store deletion path
  and is audited.

Full detail: [`../07-security/data-retention.md`](../07-security/data-retention.md).

## Access, logging, and minimization

- Recording downloads require an RBAC + ownership check and a short-TTL signed
  URL; every access is written to the append-only `audit_logs`.
- Sensitive values that must appear in logs/events are redacted or tokenized
  (masked phone numbers, argument hashes). No secrets in logs, prompts, code, or
  the frontend.

## Breach handling

Suspected or confirmed personal-data breaches follow the incident process in
[`../07-security/incident-response.md`](../07-security/incident-response.md). DPDP
breach-notification obligations to the Data Protection Board and affected data
principals are assessed during the post-incident review; processor→controller
notification terms are in [`data-processing-agreement.md`](./data-processing-agreement.md).

## Related documents

- [`data-processing-agreement.md`](./data-processing-agreement.md) — processor/controller terms
- [`subprocessors.md`](./subprocessors.md) — who else processes data
- [`soc2-readiness.md`](./soc2-readiness.md) — control system
- [`../07-security/data-retention.md`](../07-security/data-retention.md) — retention/deletion controls
