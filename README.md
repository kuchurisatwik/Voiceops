# VoiceOps

A configurable, multi-tenant AI voice-agent platform. See the `docs/` folder for the product, architecture, data model, security, and risk specifications, plus the local setup guide.

## Repository layout

```
voiceops/
├─ apps/
│  ├─ api/        # FastAPI control plane (auth, tenancy, agents) — Phase 0
│  ├─ web/        # Next.js dashboard (Phase 1+, placeholder)
│  └─ runtime/    # LiveKit realtime voice worker (Phase 1+, placeholder)
├─ docker-compose.yml   # Local Postgres (pgvector) + Redis
├─ .github/workflows/   # CI: tests + secret scanning
└─ docs/                # Product & architecture specs + setup guide (voiceops_*.md)
```

## Phase 0 — Foundation (this milestone)

Phase 0 delivers the multi-tenant skeleton: a running control plane that enforces
tenant isolation before any voice features exist.

Exit criteria (from the PRD, Section 13):
- A user can sign up, create a workspace (organization), and create a draft agent.
- The automated cross-tenant isolation test passes in CI (tenant A cannot access tenant B).
- Secrets are served from configuration/secret manager, never committed; CI runs secret scanning.
- Staging deploys automatically on merge (CI workflow provided; deploy target wired in Phase 1).

## Quick start

```powershell
# 1. Start local infrastructure (Postgres + Redis)
docker compose up -d

# 2. Set up the API
cd apps/api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 3. Copy environment template and generate a secret
Copy-Item .env.example .env
# edit .env: set APP_SECRET_KEY to a long random string

# 4. Run database migrations
alembic upgrade head

# 5. Run the API
uvicorn app.main:app --reload

# 6. Run the tests (includes the tenant-isolation test)
pytest
```

API docs are served at http://localhost:8000/docs when the app is running.

## Security note

Tenant isolation (`organization_id` derived from the authenticated principal, never
from the client) is the top-rated risk (R-01, Critical). The isolation test in
`apps/api/tests/test_tenant_isolation.py` is the guardrail and must pass in CI.
