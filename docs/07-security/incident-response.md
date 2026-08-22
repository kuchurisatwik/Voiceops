# Incident Response

A practical process for detecting, containing, and recovering from security and
availability incidents in VoiceOps. It assumes the controls in
`security-architecture.md` and the risks in `threat-risk-register.md`.

## Severity levels

| Sev | Definition | Examples | Response |
|-----|------------|----------|----------|
| **SEV-1** | Confirmed or suspected cross-tenant data exposure, or active financial abuse | Cross-tenant leak (R-01), toll fraud in progress (R-02), credential compromise (R-10) | Immediate; page on-call; incident commander assigned |
| **SEV-2** | Serious degradation or contained security event | Provider outage (R-05), auth brute-force, single-account compromise | Same-day; on-call owns |
| **SEV-3** | Limited impact, no data exposure | Elevated latency (R-06), isolated tool failures (R-08) | Next business day |

## Lifecycle

```
Detect → Triage → Contain → Eradicate → Recover → Post-incident review
```

### Detect
Signals feeding detection:
- **Alerts:** spend/velocity anomalies, 404-rate spikes per principal, login
  failure spikes, signature-verification failures, GuardDuty findings.
- **Traces:** OpenTelemetry spans across runtime → control plane.
- **Logs:** append-only `audit_logs` (authz decisions, tool calls, recording
  access) and structured application logs.

All signals correlate on **`call_id` / `session_id` / `request_id`**, so a single
identifier ties a caller turn to the API request, tool call, and audit entry.

### Triage
Confirm the event is real, assign a severity, and record the first timeline entry.
Identify affected tenants (`organization_id`), assets, and time window. Open an
incident channel and assign an incident commander for SEV-1/2.

### Contain
Stop the bleeding without destroying evidence:
- Revoke sessions / bump `token_version`; disable compromised accounts or keys.
- Auto-suspend a tenant's outbound calling if toll fraud is suspected.
- Rotate leaked secrets in AWS Secrets Manager.
- Preserve logs, audit entries, and relevant recordings before cleanup.

### Eradicate
Remove the root cause: patch the missing filter, fix the policy gap, revoke the
abused credential, block the destination range, or roll back a bad agent version.

### Recover
Restore normal service, lift suspensions once safe, verify the fix with tests
(including the relevant tenant-isolation test), and monitor for recurrence.

### Post-incident review
Within a few business days: blameless timeline, root cause, what detection
worked/missed, action items with owners, and any new alert or test added. Feed
material changes back into the threat register and, where architecture-affecting,
a new ADR.

## Playbook — Cross-tenant leak (R-01, SEV-1)

1. **Detect** — 404/denied-access spike per principal, an isolation-test
   regression, or a customer report.
2. **Triage** — reproduce with the reporting principal; identify the query path
   and whether RLS caught it. Determine exact rows/objects exposed by tracing
   `request_id` through `audit_logs`.
3. **Contain** — revoke the involved sessions; if a code path is confirmed
   leaking, disable the endpoint or deploy a hotfix; confirm RLS is enforced
   (app connects as the non-superuser role).
4. **Eradicate** — add the missing `organization_id` filter and/or the RLS policy
   on the affected table; verify `FORCE RLS` is set.
5. **Recover** — add a per-asset isolation test that fails on the bug, ship it as
   a CI gate, re-enable the endpoint.
6. **Review** — confirm scope of exposure; notify affected tenants and assess
   DPDP breach-notification obligations (see `../08-compliance/`).

## Playbook — Toll fraud / cost runaway (R-02, R-04, SEV-1)

1. **Detect** — per-tenant spend or call-velocity anomaly; cost trending toward
   the ADR-0003 hard limit (INR 5/connected min); concurrency ceiling hit
   repeatedly.
2. **Triage** — identify the tenant/agent; separate a genuine spike from abuse or
   a compromised credential (R-10).
3. **Contain** — auto-suspend the tenant's outbound calling; tighten the
   destination allowlist to `+91`; if a provider key is implicated, rotate it.
4. **Eradicate** — lower the tenant's concurrency/daily caps; block the abused
   destination range; if driven by runaway LLM use, verify the routing hierarchy
   (ADR-0004) and fallback policy are being honored.
5. **Recover** — reconcile provider spend, restore limits once safe, and confirm
   budget policies alert earlier next time.
6. **Review** — tune anomaly thresholds; record any pricing/config change under
   ADR-0005.

## Related documents

- `security-architecture.md` — controls and boundaries
- `threat-risk-register.md` — risk ratings referenced above
- `../08-compliance/` — DPDP breach-notification obligations
