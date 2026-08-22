# Data Retention & Deletion

How VoiceOps retains, protects, and deletes data. Retention defaults follow PRD
decision Q-007 and are configurable per workspace. This document covers the
controls; the legal framing (India DPDP Act) lives in `../08-compliance/`.

## Retention defaults

| Data | Default retention | Configurable per workspace | Notes |
|------|-------------------|:--------------------------:|-------|
| Recordings (audio) | **90 days** | Yes | Voice PII; private + SSE-KMS bucket |
| Transcripts | **1 year** | Yes | Text of calls; may contain caller PII |
| Customer memory | **Until explicitly deleted** | Yes | Per-workspace; removable on request |
| Audit logs | Long-lived (compliance evidence) | No | Append-only; not deleted on the schedules above |

A workspace may shorten (or, within policy, lengthen) recording and transcript
retention. Customer memory persists until a workspace or data-subject request
deletes it.

## `retention_until` enforcement

- Every recording and transcript is written with a `retention_until` timestamp,
  computed from the workspace's configured retention at creation time.
- Records are not served past their `retention_until`; expired data is treated as
  deleted pending physical removal.
- Changing a workspace's retention setting applies going forward and can recompute
  `retention_until` for existing records within policy.

## Scheduled deletion jobs

- A scheduled job sweeps for records past `retention_until` and deletes them.
- Deletion covers **all copies**: database rows, S3 objects (via bucket lifecycle
  policy plus the job), and **derived data** — embeddings/vectors, analytics read
  models, and backups within their policy window.
- S3 lifecycle rules provide a backstop on the bucket even if the job lags.
- Each deletion is recorded (what class of data, how many records, when) for
  compliance evidence.

## Audited access

- Every access to a recording or transcript is written to the append-only
  `audit_logs` (who, when, which tenant, which object).
- Recording downloads go through a short-TTL signed URL issued only after an
  RBAC + ownership check (see `access-control.md`); the issuance is audited.
- Correlation is by `call_id` / `session_id` / `request_id`.

## Redaction & tokenization

- Structured logs and events **exclude** transcripts, audio, secrets, and
  unnecessary PII by default.
- Sensitive values that must appear in logs/events are **redacted or tokenized**
  (e.g., masked phone numbers, argument **hashes** instead of raw tool arguments).
- No secrets ever appear in logs, prompts, code, or the frontend.
- Data minimization: store only what the business goal needs (a dental booking
  needs name, contact, and slot — not more).

## Data-subject deletion

- The data model lets records be located by caller identity so a data-subject
  deletion request can be fulfilled across recordings, transcripts, and memory.
- Fulfilling a request triggers the same multi-store deletion path (DB, S3,
  derived data, backups within policy) and is audited.

## Alignment with India DPDP Act

VoiceOps is India-first with a health-data launch vertical, so the DPDP Act is the
directly applicable law. These controls support DPDP principles — purpose
limitation, data minimization, storage limitation, and data-subject rights. Full
obligations, consent handling, and breach-notification detail live in
`../08-compliance/`.

## Related documents

- `security-architecture.md` — encryption, recording access, audit logging
- `access-control.md` — who may download recordings
- `incident-response.md` — breach handling
- `../08-compliance/` — DPDP Act detail
