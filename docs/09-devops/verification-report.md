# Verification Report — docs vs implementation

## Simply put

This report cross-checks three things against each other:

1. What the docs say the system does.
2. What the code actually implements (endpoints, database, flows).
3. What the automated tests prove.

It was produced by running the full test suites, the cost simulator, and by
inventorying every API endpoint and database migration in the repo.

**Bottom line: YES — the implemented control plane matches the documented design
for phases R0–R4, with the known mock boundaries (STT + telephony) called out.**

## How this was verified

| Check                         | Command / source                                  | Result            |
|-------------------------------|---------------------------------------------------|-------------------|
| Control-plane tests           | `apps/api` → `pytest`                             | **118 passed**    |
| Runtime tests                 | `apps/runtime` → `pytest`                         | **61 passed**     |
| Lint (control plane)          | `ruff check app tests`                            | All checks passed |
| Lint (runtime)                | `ruff check voiceops_runtime scripts tests`       | All checks passed |
| Security scan                 | `bandit -r app`                                   | No HIGH/MEDIUM    |
| Cost band (ADR-0003)          | `scripts/cost_sim.py`                             | 16/16 in target   |
| Full journey (integration)    | `tests/test_full_journey_e2e.py`                  | passed            |

## API surface — documented vs implemented

Every endpoint below exists in code and is tenant-scoped (org id from the token,
except the signed `/internal/*` endpoints where the body is HMAC-authenticated).

### Public / tenant API (`/v1`)

| Method + path                              | Purpose                        | Tests |
|--------------------------------------------|--------------------------------|-------|
| POST `/v1/auth/signup`                     | create user+org+owner, token   | ✓ |
| POST `/v1/auth/login`                      | authenticate, token            | ✓ |
| POST `/v1/agents`                          | create agent                   | ✓ |
| GET  `/v1/agents`                          | list agents                    | ✓ |
| GET  `/v1/agents/{id}`                     | get agent                      | ✓ |
| POST `/v1/agents/{id}/versions`            | new immutable version          | ✓ |
| POST `/v1/agents/{id}/deploy`              | version + bind number + activate | ✓ |
| GET  `/v1/phone-numbers`                   | list numbers                   | ✓ |
| POST `/v1/phone-numbers`                   | provision number               | ✓ |
| POST `/v1/phone-numbers/{id}/assign`       | assign number to agent         | ✓ |
| GET  `/v1/calls`                           | list calls                     | ✓ |
| GET  `/v1/calls/{id}`                      | call detail                    | ✓ |
| GET  `/v1/calls/{id}/transcript`           | transcript + language          | ✓ |
| GET  `/v1/calls/{id}/events`               | timeline                       | ✓ |
| GET  `/v1/calls/{id}/memories`             | call memories                  | ✓ |
| GET  `/v1/calls/{id}/recording`            | signed recording URL           | ✓ |
| POST `/v1/calls/{id}/terminate`            | end a call                     | ✓ |
| GET  `/v1/tools`                           | list tools                     | ✓ |
| POST `/v1/tools`                           | register tool                  | ✓ |
| POST `/v1/tools/{id}/test`                 | gateway dry-run                | ✓ |
| POST `/v1/goals`                           | define goal                    | ✓ |
| GET  `/v1/goals`                           | list goals                     | ✓ |
| GET  `/v1/calls/{id}/goals`                | goal results for a call        | ✓ |
| POST `/v1/knowledge-bases`                 | create KB                      | ✓ |
| GET  `/v1/knowledge-bases`                 | list KBs                       | ✓ |
| POST `/v1/knowledge-bases/{kb}/documents`  | upload + ingest doc            | ✓ |
| GET  `/v1/knowledge-bases/{kb}/documents`  | list docs                      | ✓ |
| POST `/v1/knowledge-bases/{kb}/search`     | test retrieval                 | ✓ |
| GET  `/v1/analytics/overview`              | volume/cost/TTFA read model    | ✓ |
| GET  `/v1/analytics/routing`               | LLM-skip read model            | ✓ |

### System endpoints

| Method + path        | Purpose                              | Tests |
|----------------------|--------------------------------------|-------|
| GET `/health`        | liveness                             | ✓ |
| GET `/metrics`       | Prometheus text (R4 observability)   | ✓ |
| GET `/dashboard`     | operator UI (same-origin HTML)       | ✓ |

### Signed internal endpoints (runtime → control plane)

These trust `organization_id` from the body **only** because the body is
HMAC-signed and verified first (replay-protected).

| Method + path                    | Purpose                        | Tests |
|----------------------------------|--------------------------------|-------|
| POST `/internal/events`          | durable call events ingress    | ✓ |
| POST `/internal/tools/execute`   | run a tool via the gateway     | ✓ |
| POST `/internal/knowledge/search`| grounded retrieval for a turn  | ✓ |
| GET  `/internal/recordings/download` | verify signed recording URL | ✓ |

## Database — migrations vs features

Alembic migrations `0001`–`0009` are present and each maps to a documented
feature area:

| Migration                     | Feature                                |
|-------------------------------|----------------------------------------|
| 0001_initial                  | users, orgs, memberships, agents       |
| 0002_rls_and_audit            | Postgres RLS + audit log               |
| 0003_calls_and_telephony      | calls, transcripts, events, numbers    |
| 0004_provider_configs         | pricing-as-config (ADR-0005)           |
| 0005_session_and_language     | session id + per-call language         |
| 0006_tools                    | tool definitions + executions          |
| 0007_goals                    | goals + goal results                   |
| 0008_knowledge                | knowledge bases, documents, chunks     |
| 0009_memories                 | per-call memory                        |

Tests run against SQLite (schema created from the same models); tenant isolation
is enforced in application code and verified by `test_tenant_isolation.py`. RLS is
the Postgres-level backstop for production.

## Flows — caller ↔ agent, verified end to end

The `test_full_journey_e2e.py` integration test exercises this exact path and
asserts each stage:

```
signup ─▶ provision number ─▶ create agent ─▶ deploy (bind + activate)
   └▶ knowledge base + document ingest + retrieval
   └▶ tool registry + gateway dry-run
   └▶ goal definition
   └▶ drive streaming call (mock STT/LLM/TTS) via signed /internal/events
        └▶ call persisted, completed, disclosure played, cost derived > 0
        └▶ timeline events recorded
   └▶ analytics overview + routing reflect the call
   └▶ dashboard served
```

The routing hierarchy (deterministic → tools → RAG → fast LLM → fallback,
ADR-0004) is verified in the runtime routing tests, and its aggregate effect
(LLM skip rate) surfaces in `GET /v1/analytics/routing`.

## Will the current approach work? — YES, with limitations

- **YES** for the control plane, routing, tools, knowledge, goals, analytics,
  observability, dashboard, and cost accounting — all implemented and tested.
- **Live-proven**: Sarvam TTS and LLM (`105b-conversations`) against a real key.
- **Limitation (mocked)**: real STT and telephony/inbound audio still use mocks —
  they need a provisioned phone number, LiveKit, and a live microphone/audio
  bridge. Real providers sit behind abstractions, so wiring them is a config swap,
  not a rewrite.

## Gaps and tech debt

1. **Fresh-migration baseline squash** — migrations `0001`–`0009` are incremental;
   a squashed baseline would speed up new-environment bootstraps. Deferred.
2. **Live STT + telephony** — the last mock boundary; wire after the end-to-end
   mock path is signed off (next milestone).
3. **`/metrics` registry is in-process** — fine for a single instance; swap for a
   real Prometheus client / OpenTelemetry exporter for multi-instance production.
4. **Cost simulator usage figures are illustrative** — replace `_PER_MIN` in
   `cost_sim.py` with measured telemetry once real calls flow.

## What to do next

1. Wire real STT + telephony behind the existing provider abstractions.
2. Add the squashed migration baseline.
3. Feed live telemetry into the cost simulator and watch the dashboard cost/min.
