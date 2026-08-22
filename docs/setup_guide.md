# VoiceOps — Local Setup Guide (no cloud, no paid accounts)

Run the whole platform on your machine with **no AWS, no LiveKit Cloud, and no
paid provider accounts**. Voice is driven by the built-in **mock providers**, so
you can exercise the full call pipeline — signup → agent → deploy → call →
transcript → recording URL → audit — entirely locally.

Local substitutions for the cloud services (all already in the code):

| Production (deferred) | Local equivalent | Where |
|-----------------------|------------------|-------|
| AWS Secrets Manager | `.env` file (gitignored) | `apps/api/.env` |
| AWS KMS + RDS encryption | Local Docker Postgres | `docker-compose.yml` |
| Private S3 + presigned URLs | `LocalSignedUrlProvider` (HMAC-signed local URLs) | `apps/api/app/storage.py` |
| LiveKit / Deepgram / OpenAI / Cartesia | Mock STT/LLM/TTS/telephony | `apps/runtime/voiceops_runtime/providers.py` |
| Real India phone number | `simulate_call.py` (posts signed events) | `apps/runtime/simulate_call.py` |

Everything security-relevant still runs locally: tenant RLS (via the non-superuser
`voiceops_app` role created by the Docker init script), the weak-secret startup
guard (satisfied because `APP_ENVIRONMENT=local`), audit logging, rate limiting,
and signed event ingestion.

---

## 1. Prerequisites

- **Python 3.12** (repo tested on 3.12)
- **Docker Desktop** (for local Postgres + Redis)
- **Git**

No Node, no cloud CLIs, no accounts needed for local mode.

---

## 2. Start local infrastructure

From the repo root:

```powershell
docker compose up -d
```

This starts:
- **Postgres** (pgvector image) on `localhost:5432`, and on first start runs
  `docker/postgres-init/01-app-role.sql` which creates the non-superuser
  `voiceops_app` role — this is what makes Row-Level Security actually enforce.
- **Redis** on `localhost:6379`.

Check they're healthy:

```powershell
docker compose ps
```

---

## 3. Set up the API (control plane)

```powershell
cd apps/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# local config — the example already points at the local Docker DB + app role
Copy-Item .env.example .env
```

The default `.env` is safe for local use as-is:
- `APP_ENVIRONMENT=local` → the weak-secret startup guard is not triggered, so the
  built-in dev secrets are fine (they are refused only in deployed environments).
- `APP_DATABASE_URL` → connects as `voiceops_app` (non-superuser → RLS enforced).
- `APP_MIGRATION_DATABASE_URL` → connects as the admin role to run migrations.

Run the migrations and start the API:

```powershell
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

Run the test suite (all 31 tests, incl. tenant-isolation + security hardening):

```powershell
pytest -q
```

---

## 4. Drive a full call locally (mock voice, no accounts)

With the API running, in a **second terminal** create a workspace, agent, and
number, deploy, then simulate an inbound call. This exercises the real
persistence + RLS + audit path — only the voice providers are mocked.

**4.1 Create org + agent + number + deploy** (PowerShell):

```powershell
$base = "http://127.0.0.1:8000"
$a = Invoke-RestMethod "$base/v1/auth/signup" -Method Post -ContentType application/json `
  -Body '{"email":"owner@clinic.example.com","password":"supersecret123","organization_name":"Bright Smile Dental"}'
$auth = @{ Authorization = "Bearer $($a.access_token)" }

$agent = Invoke-RestMethod "$base/v1/agents" -Method Post -ContentType application/json -Headers $auth `
  -Body '{"name":"Front Desk","description":"dental bookings + FAQ"}'
$num = Invoke-RestMethod "$base/v1/phone-numbers" -Method Post -ContentType application/json -Headers $auth `
  -Body '{"provider":"mock","number":"+911140000000"}'
Invoke-RestMethod "$base/v1/agents/$($agent.id)/deploy" -Method Post -ContentType application/json -Headers $auth `
  -Body ("{`"phone_number_id`":`"$($num.id)`"}") | Out-Null

"ORG=$($a.organization_id)  AGENT=$($agent.id)"
```

**4.2 Simulate the call** (from `apps/runtime`, using the API's venv Python):

```powershell
cd ..\runtime
..\api\.venv\Scripts\python.exe simulate_call.py `
  --org <ORG_from_above> --agent <AGENT_from_above> `
  --control-plane http://127.0.0.1:8000
```

The default `--secret` matches the local `APP_INTERNAL_EVENT_SECRET`, so signed
events are accepted.

**4.3 Inspect the result:**

```powershell
$calls = Invoke-RestMethod "$base/v1/calls" -Headers $auth
$c = $calls[0]
"status=$($c.status) disclosure=$($c.disclosure_played) duration_ms=$($c.duration_ms)"
Invoke-RestMethod "$base/v1/calls/$($c.id)/transcript" -Headers $auth
Invoke-RestMethod "$base/v1/calls/$($c.id)/recording" -Headers $auth   # returns a local signed URL
```

You now have a fully traceable call — transcript, recording URL (signed, local),
outcome, duration, cost estimate, and audit rows — with zero external services.

---

## 5. Where things live in local mode

- **Secrets:** `apps/api/.env` (gitignored). Never commit it.
- **Data:** the Docker Postgres volume `voiceops_pgdata`. `docker compose down -v`
  wipes it and re-runs the init script (recreates the app role).
- **Recordings:** in local mode these are **metadata only** — the mock call does
  not produce real audio bytes. The `/v1/calls/{id}/recording` endpoint still
  mints and verifies a signed URL so the access-control + audit path is exercised.
- **RLS proof:** because the app connects as `voiceops_app` (non-superuser), a
  query missing its tenant filter returns no rows. This is the same guarantee you
  get in production.

Reset everything:

```powershell
docker compose down -v      # stop + wipe DB volume
docker compose up -d        # fresh start (re-creates voiceops_app role)
```

---

## 6. Optional — later, when you go to production

None of this is needed for local development. When you're ready to handle real
calls, these swap in **behind the existing interfaces without changing app logic**:

- **Recordings → S3:** add an `S3SignedUrlProvider` implementing the
  `SignedUrlProvider` Protocol in `storage.py`; select it by config. Private
  bucket + SSE-KMS + Block Public Access.
- **Secrets → AWS Secrets Manager:** same env-var names, injected at runtime.
- **DB → RDS Postgres** (encrypted), same two-role setup you already run locally.
- **Voice → LiveKit Agents + Deepgram/OpenAI/Cartesia plugins:** supply API keys;
  the `EventPublisher` continues to post durable events to `/internal/events`.
- **Real India number:** provider KYC + DLT/TRAI registration (paperwork lead time).

A detailed production version of these steps can be added later; for now, local
mode covers all development and testing.
