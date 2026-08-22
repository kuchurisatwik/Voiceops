# Feature Guide — how to use and test every feature

## Simply put

This is a hands-on tour of what VoiceOps can do today and how to try each piece
yourself. Every feature has two parts here:

- **How to use it** — the API calls, in order.
- **How to test it** — the automated test that proves it works.

Everything runs locally with SQLite and mock providers, so you need no phone, no
Docker, and no cloud account to follow along.

## The big picture

```
Caller ──phone──▶ Runtime (voice worker) ──signed events──▶ Control plane (API) ──▶ DB
                       │                                          │
                   STT/LLM/TTS                              Analytics + Dashboard
                   Routing + Tools + Knowledge
```

- **Control plane** (`apps/api`): the brain of record — accounts, agents, phone
  numbers, knowledge, tools, goals, calls, analytics.
- **Runtime** (`apps/runtime`): handles the live audio conversation and publishes
  signed events back to the control plane.

## Run it locally (once)

```powershell
# from apps/api — point at a throwaway SQLite file and local mode
$env:APP_DATABASE_URL="sqlite:///C:/Users/ksris/Documents/voiceops/apps/api/voiceops_dev.db"
$env:APP_ENVIRONMENT="local"

# create tables without migrations
.\.venv\Scripts\python.exe -c "import app.models; from app.db import Base, engine; Base.metadata.create_all(engine)"

# start the API + dashboard
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Then open http://localhost:8000/dashboard, or the interactive API docs at
http://localhost:8000/docs.

Want data to look at straight away? With the server running, in a second terminal:

```powershell
# from apps/api — drives the whole journey over real HTTP and leaves data behind
.\.venv\Scripts\python.exe scripts\local_demo.py
```

It prints a demo account you can sign into the dashboard with.

Clean up afterwards: stop uvicorn and delete `voiceops_dev.db`.

## Run all the tests (the fast way to trust everything)

```powershell
# control plane — 118 tests
cd apps\api
.\.venv\Scripts\python.exe -m pytest -q

# runtime — 61 tests
cd ..\runtime
..\api\.venv\Scripts\python.exe -m pytest -q
```

The single most useful test to read is
`apps/api/tests/test_full_journey_e2e.py` — it walks the entire product in one
go and asserts each stage.

---

## 1. Accounts and login

**Use it.** One call creates a user, an organization (workspace), and an owner
membership, and returns a bearer token:

```
POST /v1/auth/signup   { email, password, organization_name }  -> { access_token, organization_id }
POST /v1/auth/login    { email, password }                     -> { access_token, organization_id }
```

Send the token as `Authorization: Bearer <token>` on every other call. Your
`organization_id` always comes from the token, never from the request body — that
is how tenants stay isolated.

**Test it.** `tests/test_auth_and_agents.py`, `tests/test_tenant_isolation.py`.

## 2. Agents and deployment

**Use it.**

```
POST /v1/phone-numbers            { provider, number }              -> number_id
POST /v1/agents                   { name, description }             -> agent_id
POST /v1/agents/{id}/deploy       { phone_number_id }               -> { status: active, version }
```

Deploy snapshots an **immutable version**, binds the phone number, and flips the
agent to `active`. Changing the agent later creates a new version (rollback-safe).

**Test it.** `tests/test_auth_and_agents.py`, and the deploy step in
`tests/test_full_journey_e2e.py`.

## 3. Knowledge base (RAG)

**Simply put:** you upload documents; the agent can later quote them to answer
factual questions ("what are your opening hours?").

**Use it.**

```
POST /v1/knowledge-bases                     { name, agent_id }        -> kb_id
POST /v1/knowledge-bases/{kb}/documents      { title, text }           -> { status: ready }
POST /v1/knowledge-bases/{kb}/search         { query, top_k }          -> [ {content, score} ]
```

Uploading a document runs the pipeline **clean → chunk → embed → store**
inline (a background worker in production). Search is *relevance-gated*: if the
query is not knowledge-style, it returns nothing rather than forcing a match.

**Test it.** `tests/test_knowledge_api.py`; retrieval quality lives in the runtime
RAG responder tests.

## 4. Tools (Tool Gateway)

**Simply put:** tools let the agent *do* things — book an appointment, transfer to
a human, call a webhook. The Tool Gateway validates arguments, enforces timeouts,
records cost, audits, and de-duplicates via idempotency keys.

**Use it.**

```
POST /v1/tools                 { name, kind, input_schema, output_schema, cost_inr }  -> tool_id
POST /v1/tools/{id}/test       { arguments }                                          -> { status }
```

`kind` is one of `calendar`, `human_transfer`, `webhook`. The `/test` endpoint is
a real dry-run through the same gateway the runtime uses live.

During a call, the runtime (not the LLM) calls the signed endpoint
`POST /internal/tools/execute` — the body is HMAC-signed so the tenant is
cryptographically authenticated.

**Test it.** `tests/test_tools_api.py` (create, dry-run, RBAC, isolation, signed
execute).

## 5. Goals and outcomes

**Simply put:** a goal is what a call is *for* (e.g. "book an appointment"). The
runtime reports whether each call met its goal.

**Use it.**

```
POST /v1/goals                        { agent_id, name, description }  -> goal_id
GET  /v1/goals?agent_id={id}                                          -> [ goals ]
GET  /v1/calls/{call_id}/goals                                        -> [ results ]
```

Goal *results* are written by the runtime via the signed `goal.result` event.

**Test it.** `tests/test_goals.py`.

## 6. Calls (the live conversation)

**Simply put:** the runtime runs the actual talking. A `CallSession` streams
speech-to-text → routing → (maybe) LLM → text-to-speech, plays the mandatory AI
disclosure, and publishes signed events for every step.

**Use it (drive a mock call end to end):**

```powershell
# from apps/runtime — scripted caller + mock providers hitting a local control plane
..\api\.venv\Scripts\python.exe scripts\run_live_call.py
```

Read the resulting call:

```
GET /v1/calls                          -> recent calls
GET /v1/calls/{id}                      -> status, outcome, cost_estimate, disclosure_played
GET /v1/calls/{id}/transcript           -> segments with per-turn language
GET /v1/calls/{id}/events               -> full timeline (stt.*, llm.*, tts.*, intent.detected)
```

Cost is **derived server-side** from usage events — the client cannot set it.

**Test it.** `tests/test_runtime_e2e.py`, `tests/test_phase1_calls.py`,
`tests/test_call_timeline.py`.

## 7. Routing hierarchy (the cost saver)

**Simply put:** most caller turns are handled *without* the LLM — by
deterministic answers or a knowledge lookup — so calls stay cheap (ADR-0004).

The order is: **deterministic → tools → RAG → fast LLM → fallback LLM.** Each turn
records its chosen strategy as an `intent.detected` event.

**See it.**

```
GET /v1/analytics/routing   -> { total_turns, llm_skipped_turns, llm_skip_pct, fallback_turns }
```

A high `llm_skip_pct` means the design is working. The runtime routing logic lives
in `apps/runtime/voiceops_runtime/routing.py`.

**Test it.** runtime `tests/test_routing.py`; the aggregate read model in
`tests/test_analytics.py`.

## 8. Analytics and the dashboard

**Use it.**

```
GET /v1/analytics/overview  -> call_count, avg_duration, total_cost, cost/min, TTFA p50/p95
GET /v1/analytics/routing   -> LLM skip rate + strategy distribution
GET /dashboard              -> the operator UI (same-origin HTML, no build step)
```

The dashboard is a single dependency-free page served by the API itself. Sign in
with your email/password; it shows the overview metrics, routing skip rate, and
recent calls. Cost per minute turns red if it breaches INR 5.

**Test it.** `tests/test_analytics.py`, `tests/test_dashboard.py`.

## 9. Observability

**Use it.**

```
GET /metrics    -> Prometheus text (request counts + latency histogram)
GET /health     -> liveness
```

Every response carries an `X-Request-ID` header for log/metric/trace correlation.
If you send your own `X-Request-ID`, it is echoed back.

**Test it.** `tests/test_observability.py`.

## 10. Billing (R5)

**Simply put:** clinics subscribe to a plan (a monthly fee with included minutes);
usage beyond the bundle is billed per minute. Every completed call is metered, and
invoices are generated per period.

**Use it.**

```
GET  /v1/billing/plans                 -> the plan catalog (Starter/Growth/Scale)
GET  /v1/billing/subscription          -> current plan (defaults to Starter)
POST /v1/billing/subscription          { plan_id }        -> change plan (owner/admin)
GET  /v1/billing/usage                 -> unbilled minutes + provider cost this period
GET  /v1/billing/invoices              -> past invoices
POST /v1/billing/invoices/generate     { period_start?, period_end? } -> new invoice
```

Plans are configuration (`app/plans.py`), matching pricing-as-config (ADR-0005,
ADR-0008). Billable minutes round up per call; invoices are immutable snapshots so
repricing never rewrites history.

**Test it.** `tests/test_billing.py` (service), `tests/test_billing_api.py` (API).

## 11. Compliance — retention & deletion (R5)

**Simply put:** old data is purged on a schedule (recordings after 90 days,
transcripts after 1 year), and a customer's data can be erased on request
(India DPDP right to erasure).

**Use it.**

```
POST   /v1/compliance/retention/run                 -> purge expired data (owner/admin)
DELETE /v1/compliance/customers/{id}/data           -> erase a customer's memories
```

Run the purge headless on a schedule:

```powershell
# from apps/api
.\.venv\Scripts\python.exe scripts\run_retention.py
```

**Test it.** `tests/test_retention.py`.

## 12. Workspace members (R5)

**Simply put:** invite teammates and manage their roles. The last owner can't be
removed or demoted, so a workspace never locks itself out.

**Use it.**

```
GET    /v1/members                     -> list members
POST   /v1/members                     { email, password, role } -> invite (owner/admin)
PATCH  /v1/members/{id}                 { role }   -> change role (owner)
DELETE /v1/members/{id}                            -> remove (owner/admin)
```

**Test it.** `tests/test_members.py`.

## 13. Load harness

**Simply put:** a tool to fire many concurrent mock calls and measure throughput /
latency, so we can see how the system behaves under pressure before real traffic.

**Use it.**

```powershell
# from apps/runtime
..\api\.venv\Scripts\python.exe scripts\load_test.py
```

**Test it.** `apps/runtime/tests/test_loadtest.py`.

## What is real vs mocked today

| Feature                         | Status                                   |
|---------------------------------|------------------------------------------|
| TTS (voice out) — Sarvam        | **Live-proven** with a real API key      |
| LLM — Sarvam `105b-conversations` | **Live-proven**                        |
| STT (voice in) — Sarvam Saarika | Adapter wired (REST); needs live audio via telephony to exercise |
| Telephony — LiveKit             | Adapter wired behind a control-client seam; going live needs a SIP number + LiveKit deployment |
| Everything else (control plane) | Real, fully tested                       |

Real providers sit behind clean abstractions, so swapping mock → live is a config
change, not a rewrite. The telephony control logic (answer/play/hangup) is unit
tested with an injected fake client; only the WebRTC media frames and LiveKit SDK
calls require a live deployment.
