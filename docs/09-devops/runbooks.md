# Operational Runbooks

Practical procedures for common operational problems. Each runbook lists
**symptoms**, **checks**, and **actions**. For **security** incidents (cross-tenant
exposure, credential compromise, confirmed abuse), follow the severity model and
lifecycle in [`../07-security/incident-response.md`](../07-security/incident-response.md);
the runbooks here are the operational first response and cross-reference it.

All signals correlate on **`call_id` / `session_id` / `request_id`**, so one
identifier ties a caller turn to the API request, tool call, and audit entry.

---

## 1. Provider outage (STT / TTS / LLM / telephony)

Related risk: R-05. Cross-ref: [`../07-security/incident-response.md`](../07-security/incident-response.md) (SEV-2).

**Symptoms**
- Spike in provider errors/timeouts; calls failing to greet or dropping mid-turn.
- Signature/health-check failures from a provider; latency alarms.

**Checks**
- Which provider and which stage (STT/TTS/LLM/telephony)? Check traces and error
  logs by provider adapter.
- Is it one tenant/agent (config) or fleet-wide (provider)?
- Provider status page and credential validity (expired/rotated key?).

**Actions**
- Confirm the runtime is degrading gracefully: retry → alternate provider →
  human transfer (ADR-0002). Providers are config-selectable — fail over to a
  configured alternate behind the same abstraction.
- Using a fallback provider requires a recorded policy reason (ADR-0002/0004);
  confirm it is being recorded.
- If a credential is implicated, rotate it in AWS Secrets Manager.
- Never leak internal errors to the caller.

---

## 2. Toll-fraud / cost-runaway spike

Related risks: R-02, R-04. **This is a SEV-1 security incident** — follow the
toll-fraud playbook in [`../07-security/incident-response.md`](../07-security/incident-response.md).

**Symptoms**
- Per-tenant spend or call-velocity anomaly.
- Cost/min trending toward the **ADR-0003 hard limit (INR 5/connected min)**.
- Concurrency ceiling hit repeatedly.

**Checks**
- Identify the tenant/agent and destinations dialed.
- Genuine spike vs abuse vs compromised credential (R-10)?
- Are routing hierarchy (ADR-0004) and cost guards being honored (tool loops, LLM
  retries, TTS regen, fallback repeats bounded)?

**Actions**
- Auto-suspend the tenant's outbound calling; tighten the destination allowlist to
  `+91`.
- Lower the tenant's concurrency/daily caps; block the abused destination range.
- If a provider key is implicated, rotate it.
- Reconcile provider spend; restore limits once safe; tune anomaly thresholds.
  Record any pricing/config change under ADR-0005.

---

## 3. High latency (TTFA breach)

Related risk: R-06. Cross-ref: [`../07-security/incident-response.md`](../07-security/incident-response.md) (SEV-3 unless widespread).

**Symptoms**
- Time-to-first-audio (TTFA) exceeding the **< 800 ms** target; callers report the
  agent feels slow or talks over them.

**Checks**
- TTFA percentiles in metrics; which stage dominates (STT, routing, LLM, TTS)?
- Is the LLM being called when a cheaper route should have answered? Check the
  recorded routing strategy per turn (ADR-0004).
- Provider-side latency vs our processing latency; DB/Redis latency.

**Actions**
- Verify the routing hierarchy resolves turns before the LLM
  (deterministic → business-state → tool → RAG → fast LLM → fallback).
- Check response-length policy (default 1–2 short sentences) is enforced; long
  responses inflate TTS/LLM time and cost.
- Scale the control plane / runtime if resource-bound; investigate provider
  latency and fail over if degraded (see runbook 1).
- Confirm cost optimisation is not overriding latency — when they conflict the
  fallback policy decides explicitly (ADR-0003/0006).

---

## 4. Database / Redis issues

Cross-ref: [`../07-security/incident-response.md`](../07-security/incident-response.md) if data exposure is suspected (SEV-1).

**Symptoms**
- API errors, connection-pool exhaustion, elevated query latency.
- Redis errors affecting rate limiter, replay cache, or counters.

**Checks**
- RDS: connections, CPU, storage, replication lag; slow queries on hot tables
  (`calls`, `call_events`, `usage_events`).
- Redis/Valkey: memory, evictions, connectivity from private subnets.
- Confirm the app connects as the **non-superuser** role (RLS enforced) — a role
  misconfiguration is both a correctness and an isolation risk.

**Actions**
- Postgres: scale vertically first; add read replicas / partition high-volume
  tables later (per [`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md)).
  Check connection pooling, timeouts, and circuit breakers.
- Redis: scale memory / fix connectivity; rate limiter and replay protection are
  behind interfaces and must fail closed on security-relevant paths.
- If any cross-tenant exposure is suspected, escalate to the R-01 playbook
  immediately.

---

## 5. Failed deploy — rollback

Cross-ref: [`deployment.md`](./deployment.md) for the full release procedure.

**Symptoms**
- New ECS tasks failing health checks; error/latency spike right after a deploy;
  migration step failed.

**Checks**
- ECS service events and task health-check logs.
- Did the Alembic migration apply cleanly? Is the new task revision depending on a
  schema change that did not land?
- Compare error/latency/cost metrics against the previous revision.

**Actions**
- **App fault:** redeploy the previous known-good image (ECS retains prior task
  definition revisions); traffic shifts back as healthy tasks come up.
- **Migration fault:** because migrations are expand-then-contract, rolling the app
  back usually needs no schema downgrade. Only downgrade the schema if the
  migration itself is the fault and no new task revision depends on it.
- After recovery, add a test that would have caught the failure (production-affecting
  change ⇒ tests) and note the fix.

---

## Related documents

- [`../07-security/incident-response.md`](../07-security/incident-response.md) — security incident lifecycle and playbooks
- [`../07-security/threat-risk-register.md`](../07-security/threat-risk-register.md) — risk ratings (R-01…R-11)
- [`deployment.md`](./deployment.md) — release and rollback
- [`../10-business/capacity-planning.md`](../10-business/capacity-planning.md) — scaling levers and load targets
- [`../04-decisions/ADR-0003-cost-target.md`](../04-decisions/ADR-0003-cost-target.md) — cost bands
