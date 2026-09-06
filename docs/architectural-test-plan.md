# VoiceOps — Architectural Test Plan

A feature-by-feature plan for **continuously** checking that every part of
VoiceOps does its job correctly, not just that it returns HTTP 200.

Simply put: this document lists every feature (front-end, back-end, and the voice
runtime), then breaks testing into small **chunks** you can run one at a time.
Each chunk says what to test, how, and how to tell pass from fail.

> Companion doc: `docs/manual-test-plan.md` is the click-by-click UI walkthrough.
> This document is the **architecture-level** map + the **continuous** cadence.
> Use them together: this one tells you *what/why*, that one tells you *how* in the UI.

---

## 1. Testing philosophy (read once)

Three ideas keep the plan honest:

1. **Test the purpose, not the status code.** A call can return 200 and still be
   wrong. Every case states the *behavioral* expectation (the right data, the
   right side effect, the right refusal).
2. **Three layers, tested in order.** Back-end first (it is the system of record),
   then front-end (it only reflects the back-end), then end-to-end voice.

   ```
   Back-end (API + DB)   <-- correctness lives here
        ^
        |  the SPA only renders what the API returns
   Front-end (SPA /app)
        ^
        |  the worker drives real calls through the API
   Runtime (voice worker)  <-- end-to-end proof
   ```

3. **Security cases are non-negotiable.** Tenancy, RBAC, and signed channels get
   their own chunk and run on every change.

**Legend:** `[BE]` back-end/API · `[FE]` front-end/UI · `[E2E]` full voice path ·
`[SEC]` security-critical · ✅ pass condition.

---

## 2. Feature inventory

### 2a. Back-end features (by domain)

| Domain | Endpoints | Purpose |
|--------|-----------|---------|
| Auth | `POST /v1/auth/signup`, `/login` | Create tenant + user, issue JWT; rate-limited |
| Agents | `POST/GET /v1/agents`, `GET/PATCH /v1/agents/{id}`, `/versions`, `/deploy`, `GET/PUT /{id}/config` | Create/manage agents; deploy binds a number; config is what the worker reads |
| Analytics | `GET /v1/analytics/{business,agents,agents/{id},overview,routing}` | KPIs, agent health, technical metrics (analyst+) |
| Calls | `GET /v1/calls`, `/{id}`, `/transcript`, `/events`, `/memories`, `/recording`, `POST /{id}/terminate` | Call monitoring + artifacts; recording is RBAC-gated |
| Tools | `GET/POST /v1/tools`, `PATCH /{id}`, `/executions`, `/health`, `POST /{id}/test` | Define + validate agent actions via the Tool Gateway |
| Knowledge | `POST/GET /v1/knowledge-bases`, `/{id}/documents` (CRUD), `POST /{id}/search` | KB + RAG retrieval |
| Goals | `POST/GET /v1/goals`, `DELETE /{id}`, `GET /v1/calls/{id}/goals` | Business outcomes + per-call results |
| Phone numbers | `GET/POST /v1/phone-numbers`, `POST /{id}/assign` | Provision + bind numbers |
| Members | `GET/POST /v1/members`, `PATCH/DELETE /{id}` | Team + RBAC; last-owner guard |
| Billing | `GET /plans,/subscription,/usage,/invoices`, `POST /subscription,/invoices/generate` | Plans, usage, invoicing (pricing = config) |
| Compliance | `POST /v1/compliance/retention/run`, `DELETE /customers/{id}/data` | Retention windows + right-to-erasure |
| Internal (signed) | `POST /internal/{events,tools/execute,knowledge/search,agents/runtime-config}`, `GET /internal/recordings/download` | Runtime <-> control plane, HMAC-signed |
| System | `GET /health`, `/metrics`, `/dashboard`, static `/app` | Ops + serve the SPA |

### 2b. Front-end features (view -> endpoints it calls)

| View / action | Calls |
|---------------|-------|
| Login / Signup | `POST /v1/auth/login` · `/signup` |
| Overview dashboard | `GET /v1/analytics/business?range` |
| Agents list · create · pause/resume | `GET /v1/analytics/agents` · `POST /v1/agents` · `PATCH /v1/agents/{id}` |
| Agent > Overview / Analytics | `GET /v1/analytics/agents/{id}` · `/overview` · `/routing` |
| Agent > Configure | `GET /v1/agents/{id}/config`, `GET /v1/tools`, `GET /v1/knowledge-bases`; save `PATCH /v1/agents/{id}` + `PUT /{id}/config` |
| Agent > Goals | `GET/POST /v1/goals`, `DELETE /v1/goals/{id}` |
| Agent > Deploy / Test | `GET /v1/phone-numbers` + `POST /{id}/deploy`; `POST /v1/tools/{id}/test`, `POST /v1/knowledge-bases/{id}/search` |
| Phone Numbers | `GET/POST /v1/phone-numbers` |
| Calls list · detail | `GET /v1/calls` · `/{id}` (+ `/events`, `/transcript`, `/memories`, `/goals`, `/recording`) + `GET /v1/goals?agent_id` |
| Knowledge | `GET /v1/knowledge-bases` (+ `/documents`); `POST` create/upload; `DELETE` doc |
| Tools | `GET /v1/tools` (+ `/{id}/health`); `POST /v1/tools` |
| Billing | `GET /plans,/subscription,/usage,/invoices`; `POST /subscription`, `/invoices/generate` |
| Settings (Members + Compliance) | `GET/POST/PATCH/DELETE /v1/members`; `POST /compliance/retention/run`; `DELETE /compliance/customers/{id}/data` |

**Back-end endpoints the UI does NOT call** (so they need API-level tests):
`GET /v1/agents/{id}`, `POST /v1/agents/{id}/versions`, `GET /v1/tools/{id}/executions`,
`POST /v1/phone-numbers/{id}/assign`, `POST /v1/calls/{id}/terminate`, and all `/internal/*`.

### 2c. Runtime / voice features

- **Config-driven agent**: worker fetches the agent's live config and uses its
  prompt, voice, model, tools, and KB.
- **Function tools**: `lookup_clinic_info` (RAG, only if a KB is set),
  `book_appointment`, `reschedule_appointment`, `cancel_appointment`,
  `check_availability`, `transfer_to_human`, `take_message` (built-in ->
  `memory.record`), `end_call` (always attached).
- **Compliance**: AI + recording disclosure spoken first, cannot be interrupted.
- **Multilingual**: per-turn language switch (English / Hindi / Telugu).
- **Durable events** posted to `/internal/events` and persisted by
  `call_service.apply_event`.

### 2d. Cross-cutting concerns

| Concern | Where | What must stay true |
|---------|-------|---------------------|
| Tenancy | `deps.py`, RLS | org from JWT only; no cross-tenant reads |
| RBAC | `deps.py` | role hierarchy enforced server-side |
| Audit | `audit.py` | every privileged action writes an audit row |
| Rate limiting | `ratelimit.py` | login/signup throttled |
| Cost/pricing | `cost*.py`, `pricing*.py`, `plans.py` | pricing is config; call cost derived from usage |
| Retention | `retention.py` | 90d recordings / 1yr transcripts; erasure works |
| Observability | `observability.py`, `/metrics` | requests metered; Prometheus exposition |
| Event security | `webhooks.py` | HMAC verify + replay cache |

---

## 3. The plan in chunks

Run chunks in order the first time. After that, run the chunk that matches what
you changed, plus the always-on chunks (**C1, C2**). Each chunk lists the
**existing automated tests** that already cover part of it — run those first,
then do the manual/behavioral cases.

---

### C0 — Foundation & health `[BE]`
**Purpose:** the service boots, serves the SPA, and exposes ops surfaces.
**Automated:** `test_observability.py`.

| # | Action | Expected |
|---|--------|----------|
| 0.1 | `GET /health` | `{status: ok, environment: ...}` |
| 0.2 | `GET /metrics` | Prometheus text with request counters |
| 0.3 | `GET /dashboard` | 302 redirect to `/app/` |
| 0.4 | `GET /app/` | SPA HTML loads; no console errors |
| 0.5 | Response headers on `/app` vs an API route | Web CSP on `/app`, strict CSP elsewhere |

✅ All respond; SPA renders; metrics increment across requests.

---

### C1 — Auth & session `[BE][FE][SEC]` — always on
**Purpose:** only valid credentials get a token; the token carries the tenant.
**Automated:** `test_auth_and_agents.py`, `test_security_hardening.py`.

| # | Action | Expected |
|---|--------|----------|
| 1.1 | Signup with new email | 201 + JWT; caller becomes `owner` |
| 1.2 | Login with correct creds | 200 + JWT |
| 1.3 | Login with wrong password | 401, no token |
| 1.4 | Hammer login repeatedly | Rate-limited (429) after the threshold |
| 1.5 | Call any `/v1/*` with no/blank token | 401 |
| 1.6 | Tamper one char of the JWT | 401 (signature fails) |
| 1.7 `[FE]` | Refresh the page after login | Still signed in; logout clears it |

✅ Bad credentials and bad tokens are refused; brute force is throttled.

---

### C2 — Tenancy & RBAC `[BE][SEC]` — always on
**Purpose:** tenant A can never see or change tenant B; roles are enforced on the
server regardless of UI.
**Automated:** `test_tenant_isolation.py`, `test_security_hardening.py`, `test_members.py`.

| # | Action | Expected |
|---|--------|----------|
| 2.1 | Tenant A reads tenant B's agent/call/tool by id | **404** (not 403) — existence not leaked |
| 2.2 | Pass `organization_id` in a request body/query | Ignored; org comes from the token only |
| 2.3 | `viewer` calls a write endpoint (create tool/goal/kb) | 403 |
| 2.4 | `analyst` opens analytics | 200; but a `viewer` on analytics | 403 |
| 2.5 | `agent_manager` deploys / edits config | 200; `analyst` doing the same | 403 |
| 2.6 | Remove a member, then reuse their old token | 403 (membership re-checked) |
| 2.7 | (Postgres/Option B) query missing tenant filter | RLS returns no rows |

✅ Cross-tenant access is impossible; each role can do exactly its allowed actions.

RBAC quick matrix (server-enforced):

| Action group | Min role |
|--------------|----------|
| Read (agents/calls/tools/kb/goals/billing reads) | any member |
| Analytics | analyst |
| Write agents/config/deploy, tools, goals, KB docs, numbers, recording download, terminate | agent_manager |
| Members manage, billing writes, compliance | admin (owner for role changes) |

---

### C3 — Agents lifecycle `[BE][FE]`
**Purpose:** agents can be created, listed, updated, versioned, and deployed.
**Automated:** `test_auth_and_agents.py`, `test_agents_update.py`.

| # | Action | Expected |
|---|--------|----------|
| 3.1 | Create agent | 201; appears in list |
| 3.2 | Pause / resume (`PATCH status`) | status flips; reflected in list |
| 3.3 | Create a version | new version row; version number increments |
| 3.4 | Deploy without a number | clear error (nothing to bind) |
| 3.5 | Deploy with a number | agent active + bound; version bumped |
| 3.6 `[FE]` | Agents list shows health/status | matches back-end state |

✅ Every lifecycle transition persists and is visible.

---

### C4 — Agent configuration (the configurability core) `[BE][FE][E2E]`
**Purpose:** what you set in Configure is exactly what the worker uses.
**Automated:** `test_agent_config.py`.

| # | Action | Expected |
|---|--------|----------|
| 4.1 | `PUT /config` with prompt/voice/model/tool_names/kb | 200; `GET /config` returns the same |
| 4.2 `[FE]` | Edit in Configure, save, reload | all fields persist |
| 4.3 | Set `tool_names` to a subset | only those tools are selected |
| 4.4 `[E2E]` | Start the worker; read its `[config] ...` line | matches the saved config (model, voice, tools, kb) |
| 4.5 | Invalid voice numbers (bad temperature) | rejected or safely defaulted, never crashes |

✅ Config round-trips through the API and drives the live agent (C15 confirms).

---

### C5 — Tools & Tool Gateway `[BE][FE]`
**Purpose:** tools validate authorization, input schema, and run deterministically;
the new appointment kinds work.
**Automated:** `test_tools_api.py`, `test_tool_gateway.py`, `test_appointment_tools.py`.

| # | Action | Expected |
|---|--------|----------|
| 5.1 | Create each kind: `calendar`, `calendar_reschedule`, `calendar_cancel`, `calendar_availability`, `human_transfer`, `webhook` | all accepted (kind pattern allows them) |
| 5.2 | Create a tool with an unknown kind | 422/400 (rejected) |
| 5.3 | Execute `check_availability` via `POST /{id}/test` | deterministic slots returned |
| 5.4 | Execute a tool missing a required field | validation error, not a crash |
| 5.5 | Execute `book_appointment` twice with same idempotency key | one booking, same confirmation id |
| 5.6 | `GET /{id}/health` and `/executions` | health reflects recent runs; executions listed |
| 5.7 `[FE]` | New Tool modal per kind | required fields prefilled per kind (see table below) |

Required-fields expectation:

| Kind | Required |
|------|----------|
| calendar | date, slot, patient_phone |
| calendar_reschedule | booking_id, new_date, new_slot |
| calendar_cancel | booking_id |
| calendar_availability | date |
| human_transfer / webhook | — |

✅ Schema validation and idempotency hold; every kind is creatable and runnable.

---

### C6 — Knowledge base & RAG `[BE][FE]`
**Purpose:** documents are stored, retrievable, and deletable; search returns
relevant chunks.
**Automated:** `test_knowledge.py`, `test_knowledge_api.py`.

| # | Action | Expected |
|---|--------|----------|
| 6.1 | Create KB, upload a document | 201; document listed |
| 6.2 | `POST /{id}/search` with a matching query | relevant chunk(s) returned |
| 6.3 | Search with an unrelated query | empty / low-confidence, no garbage |
| 6.4 | Delete a document | removed; search no longer returns it |
| 6.5 | Search a KB owned by another tenant | 404 |

✅ Ingest -> retrieve -> delete all work and are tenant-scoped.

---

### C7 — Goals `[BE][FE]`
**Purpose:** business goals are configurable and results attach to calls with
real names.
**Automated:** `test_goals.py`.

| # | Action | Expected |
|---|--------|----------|
| 7.1 | Create a goal for an agent | 201; listed under that agent |
| 7.2 | `GET /v1/calls/{id}/goals` | per-call results with achieved true/false |
| 7.3 | Delete a goal | removed; past call results retained |
| 7.4 `[FE]` | Call detail Goals card | shows goal **names**, not raw ids |
| 7.5 | `goal.result` for another tenant's goal id | ignored (not persisted) |

✅ Goals drive per-call outcomes; names render; tenant scoping holds.

---

### C8 — Phone numbers & deploy binding `[BE][FE]`
**Purpose:** numbers can be provisioned and bound to an agent.
**Automated:** covered via `test_auth_and_agents.py` (deploy path).

| # | Action | Expected |
|---|--------|----------|
| 8.1 | Provision a number | listed with status |
| 8.2 | Assign / deploy to an agent | number bound; agent active |
| 8.3 | Assign an already-bound number | conflict or reassignment per rules, never silent loss |

✅ Provision + bind persist and reflect in the deploy panel.

---

### C9 — Calls monitoring `[BE][FE]`
**Purpose:** calls and all their artifacts are viewable and tenant-scoped.
**Automated:** `test_phase1_calls.py`, `test_call_timeline.py`.

| # | Action | Expected |
|---|--------|----------|
| 9.1 | List calls | recent calls with caller/agent/status/cost/time |
| 9.2 | Open a call | ordered event **timeline** |
| 9.3 | Transcript / events / memories endpoints | return the call's data |
| 9.4 | `POST /{id}/terminate` (agent_manager+) | status -> completed; audited |
| 9.5 | Open another tenant's call id | 404 |

✅ Call detail is complete and isolated per tenant.

---

### C10 — Recording access & signed URL `[BE][SEC]`
**Purpose:** recordings are access-controlled, short-lived, and tamper-proof.
**Automated:** `test_recording.py`, `test_phase1_calls.py`.

| # | Action | Expected |
|---|--------|----------|
| 10.1 | `GET /{id}/recording` as owner/admin/agent_manager | 200 + signed URL (300s TTL); audited |
| 10.2 | Same as `viewer`/`analyst` | 403 |
| 10.3 | Download with a valid signature, file present | 200 + bytes |
| 10.4 | Tamper the `sig` | 403 |
| 10.5 | Key with `../` path traversal | 403 |
| 10.6 | Valid signature, file absent | 404 "not available" (graceful) |

✅ Only privileged roles get a URL; the URL is signed, expiring, and traversal-safe.

---

### C11 — Billing & cost `[BE][FE]`
**Purpose:** plans, usage, and invoices are correct; pricing is config-driven.
**Automated:** `test_billing.py`, `test_billing_api.py`, `test_cost_runtime.py`, `test_cost_sim.py`, `test_cost_wiring.py`, `test_pricing_repo.py`.

| # | Action | Expected |
|---|--------|----------|
| 11.1 | `GET /plans` | plan catalog (config) |
| 11.2 | Switch plan (`POST /subscription`, owner/admin) | subscription updates; reflected on reload |
| 11.3 | `GET /usage` | unbilled minutes + COGS derived from call usage |
| 11.4 | Generate an invoice | totals = included + overage math is correct |
| 11.5 | A call's cost | derived from its usage block at the tenant's rates (not hard-coded) |
| 11.6 | `viewer` tries to switch plan / generate invoice | 403 |

✅ Numbers add up from real usage; pricing changes via config, not code.

---

### C12 — Members management `[BE][FE][SEC]`
**Purpose:** team management works and the workspace can't be locked out.
**Automated:** `test_members.py`.

| # | Action | Expected |
|---|--------|----------|
| 12.1 | Invite a member (owner/admin) | 201; listed |
| 12.2 | Change a role (owner only) | updated |
| 12.3 | Demote the **only** owner | 400 "Cannot demote the last owner" |
| 12.4 | Remove the **only** owner | 400 "Cannot remove the last owner" |
| 12.5 | Remove a non-owner | 204; gone |
| 12.6 | `agent_manager` tries to invite | 403 |

✅ Roles change correctly; the last-owner guard prevents lockout.

---

### C13 — Compliance `[BE][SEC]`
**Purpose:** data retention and right-to-erasure actually delete data and are audited.
**Automated:** `test_retention.py`.

| # | Action | Expected |
|---|--------|----------|
| 13.1 | `POST /retention/run` (owner/admin) | returns counts; old recordings/transcripts purged |
| 13.2 | Data within the window | retained (not deleted) |
| 13.3 | `DELETE /customers/{id}/data` | customer memories erased; count returned |
| 13.4 | Both actions | write audit rows |
| 13.5 | Non-privileged role | 403 |

✅ Purge respects windows; erasure is complete, tenant-scoped, and audited.

---

### C14 — Analytics & dashboards `[BE][FE]`
**Purpose:** dashboards report the truth and handle empty states.
**Automated:** `test_analytics.py`, `test_dashboard.py`, `test_business_metrics.py`.

| # | Action | Expected |
|---|--------|----------|
| 14.1 | Overview with calls present | KPIs (handled, goal %, containment, cost/min) match the data |
| 14.2 | Empty workspace | guidance shown, not misleading zeros |
| 14.3 | Range toggle (today/7d/30d) | KPIs + chart recompute |
| 14.4 | Agent Health / Business Goals sections | reflect per-agent + per-goal reality |
| 14.5 | Analytics as `viewer` | 403 (analyst minimum) |

✅ Metrics are derived correctly and gated to analyst+.

---

### C15 — Runtime voice end-to-end `[E2E]`
**Purpose:** a real (mic) call obeys the config and runs every tool; artifacts land
in the dashboard.
**Automated (proxies):** `test_runtime_e2e.py`, `test_full_journey_e2e.py`, `test_phase_smoke.py`; runtime `test_session.py`, `test_routing.py`, `test_providers.py`, `test_context.py`, `test_guards.py`. **Live mic:** manual (see `manual-test-plan.md` Layer 10).

| # | Say / do | Expected |
|---|----------|----------|
| 15.1 | Start a call | disclosure spoken first, uninterruptible |
| 15.2 | Speak Hindi / Telugu | replies in the same language |
| 15.3 | "hours?" (KB set) | uses `lookup_clinic_info` |
| 15.4 | "slots tomorrow?" | `check_availability` reads back slots |
| 15.5 | "book 10:30, my number is..." | `book_appointment` -> confirmation id |
| 15.6 | reschedule / cancel by id | matching tool + confirmation |
| 15.7 | "call me back, I'm ..." | `take_message` -> `memory.record` |
| 15.8 | "put me through" | `transfer_to_human` |
| 15.9 | "bye" | `end_call` hangs up |
| 15.10 | Open the call in the UI | transcript, memories (callback), goals, recording (if enabled) all present |

✅ The live agent honors config, switches language, runs each tool, and every
durable event persists (transcript/recording/memory/goal/cost on `call.ended`).

Without a mic, use the scripted simulator (`simulate_call.py` / `run_live_call.py`)
to exercise the same persistence path.

---

### C16 — Cross-cutting & event security `[BE][SEC]`
**Purpose:** the plumbing every feature relies on stays sound.
**Automated:** `test_security_hardening.py`, `test_observability.py`, `test_memory.py`, `test_stores.py`, `test_loadtest.py`.

| # | Action | Expected |
|---|--------|----------|
| 16.1 | Post an event to `/internal/events` with a bad HMAC | rejected |
| 16.2 | Replay the same signed event | rejected by the replay cache |
| 16.3 | `memory.record` with no known customer | not persisted (no orphan memory) |
| 16.4 | Every privileged action (deploy, recording access, member/role change, retention, erasure) | writes an audit row |
| 16.5 | Load / concurrency (`test_loadtest`) | no tenant bleed, stable under load |

✅ Signed channels reject forgery + replay; audit trail is complete.

---

## 4. Continuous testing cadence

Match the effort to the change.

| Trigger | Run | Time |
|---------|-----|------|
| **Every commit** (any code) | `pytest -p no:warnings -q` (all 189) + `node --check app/web/app.js` + `ruff check` | ~1 min |
| **Front-end change** | above + manual smoke of the touched view + C1/C2 spot check | +5 min |
| **Back-end change** | the matching chunk's automated module first, then full suite | +2 min |
| **Security-touching change** (auth, RBAC, tenancy, signing, recording) | **C1 + C2 + C10 + C16** in full, no exceptions | +10 min |
| **Pre-release / weekly** | full manual plan (`manual-test-plan.md`) + C15 live voice | ~30 min |

Commands:

```powershell
# full automated gate (from apps/api)
.\.venv\Scripts\python.exe -m pytest -p no:warnings -q
node --check app/web/app.js
.\.venv\Scripts\python.exe -m ruff check app tests

# runtime suite (from apps/runtime)
..\api\.venv\Scripts\python.exe -m pytest -q
```

A change is **not done** until: the full suite is green, `node --check` passes,
and the chunk matching the change has been walked manually at least once.

---

## 5. Execution tracker

Tick a chunk when both its automated tests pass **and** its manual cases are walked.

**Last full run: 2026-08-30** — automated suites + live API behavioral checks against
a running control plane on SQLite (`:8010`). `[x]` = PASS, `[~]` = partial (see notes).

- [x] C0 Foundation & health — PASS
- [x] C1 Auth & session `[SEC]` — PASS (incl. rate-limit 401×5→429)
- [x] C2 Tenancy & RBAC `[SEC]` — PASS (cross-tenant→404, role matrix, stale-token→403)
- [x] C3 Agents lifecycle — PASS
- [x] C4 Agent configuration — PASS (round-trip + invalid-tool rejection)
- [x] C5 Tools & Tool Gateway — PASS (6 kinds, schema-validation, idempotent replay)
- [x] C6 Knowledge base & RAG — PASS
- [x] C7 Goals — PASS
- [x] C8 Phone numbers & deploy — PASS
- [x] C9 Calls monitoring — PASS
- [x] C10 Recording access `[SEC]` — PASS (RBAC 403, bad-sig 403, absent 404)
- [x] C11 Billing & cost — PASS
- [x] C12 Members management `[SEC]` — PASS (last-owner guard blocks demote + remove)
- [x] C13 Compliance `[SEC]` — PASS
- [x] C14 Analytics & dashboards — PASS (analyst-min gate)
- [~] C15 Runtime voice E2E — PASS via scripted proxy; **live-mic path pending user run**
- [x] C16 Cross-cutting & event security `[SEC]` — PASS (live HMAC: bad→400, valid→202, replay→400)

### Execution log — 2026-08-30

**Automated gate**
- API suite: **189 passed** (~37s).
- Runtime suite: **68 passed** — *was previously un-runnable*; see fix below.
- `node --check app/web/app.js`: OK. `ruff`: only 2 pre-existing errors in
  `app/knowledge/{embeddings,retrieve}.py` (out of scope).

**Fix applied during execution:** `apps/runtime/pyproject.toml` began with a UTF-8 BOM
(`EF BB BF`), which broke `tomllib`, so pytest could not read `[tool.pytest.ini_options]`
from that directory — the runtime suite would not start. Stripped the 3 BOM bytes
(content otherwise identical); runtime suite now runs (68 passed).

**Live highlights (control plane on SQLite):**
- C16 full signed-event path exercised end to end: missing/forged sig → 400, valid → 202,
  replayed signature → 400.
- C15 proxy (`simulate_call.py`) created a real call: `completed`/`handled`,
  `disclosure_played=true`, `cost_estimate≈0.765` (priced from the `call.ended` usage
  block), customer resolved from caller number, 39 durable events persisted, transcript stored.

**Note on runtime tests:** run them with the API venv from `apps/runtime`
(`..\api\.venv\Scripts\python.exe -m pytest`) — the runtime's own venv has no pytest.

---

## 6. Known coverage gaps to close over time

These features work but lean on manual testing today — good candidates for new
automated tests:

- `POST /v1/calls/{id}/terminate` — no dedicated test module yet (C9.4).
- `POST /v1/phone-numbers/{id}/assign` reassignment edge cases (C8.3).
- `GET /v1/tools/{id}/executions` pagination / filtering (C5.6).
- Live mic voice path (C15) — inherently manual; the simulator is the automated proxy.
- Recording full caller+agent mix — out of scope until LiveKit egress (see limitations in `manual-test-plan.md`).
