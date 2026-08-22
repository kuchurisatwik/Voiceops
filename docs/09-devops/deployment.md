# Deployment

Operational steps for deploying VoiceOps. The **architecture** (deployable units,
networking, scaling model) lives in
[`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md)
and is not duplicated here — this document summarizes the operational procedure.

## Environments

| Environment | Purpose | Shape |
|---|---|---|
| **local** | Development | docker-compose: Postgres+pgvector, Redis; mock/test provider doubles |
| **staging** | Pre-production validation | Full AWS stack at reduced scale; real provider credentials, gated |
| **prod** | Production | Single-region initially; autoscaled control plane; managed data services |

Configuration and credentials differ per environment and are **never baked into
images**.

## Where things run (summary)

- **Control plane** (FastAPI): AWS **ECS/Fargate**, stateless, scales horizontally
  behind a load balancer. System of record.
- **Realtime runtime** (LiveKit Agents): LiveKit Cloud initially, or ECS/Fargate;
  scales by concurrent sessions.
- **Async workers**: ECS/Fargate; scale by backlog.
- **Web dashboard** (Next.js): CloudFront + managed/container hosting.
- **Data services**: RDS PostgreSQL (+pgvector), managed Redis/Valkey, S3.

See [`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md)
for the full topology.

## Secrets

- All secrets (provider credentials, DB credentials, signing keys) come from
  **AWS Secrets Manager**, injected at runtime — never in images, source, or the
  database.
- The **weak-secret boot guard** blocks startup with insecure secrets in deployed
  environments (ADR-0007).
- Secret scanning is enforced in CI ([`ci-cd.md`](./ci-cd.md)).

## Release procedure

The pipeline is GitHub Actions → container image registry (ECR) → ECS. On `main`,
a staging deploy runs only after all gates pass.

1. **Gate** — secret scan, lint, type-check, SAST, and tests (incl. tenant
   isolation) must pass. See [`ci-cd.md`](./ci-cd.md).
2. **Build & push** — build the container image, tag it, push to ECR.
3. **Database migration** — run `alembic upgrade head` as a controlled release
   step, using the admin migration role, from the fresh baseline (ADR-0007). Apply
   migrations **before** routing traffic to the new tasks. Keep migrations
   backward-compatible so the previous task revision keeps working during the
   rolling deploy (expand-then-contract).
4. **Rolling deploy** — update the ECS service; new tasks start behind health
   checks; traffic shifts as they pass.
5. **Verify** — health checks green, error/latency metrics normal, a smoke call
   path works, cost/min within the ADR-0003 band.

## Rollback

- **App rollback:** redeploy the previous known-good image (ECS keeps prior task
  definition revisions); traffic shifts back as healthy tasks come up.
- **Migration rollback:** because migrations are expand-then-contract, rolling the
  app back does not require a schema downgrade in the normal case. Only run a
  schema downgrade if a migration itself is the fault, and only after confirming no
  new task revision depends on the changed schema.
- Deploy **and** rollback are documented and tested before production onboarding
  (roadmap Phase R5 exit criteria).
- The failed-deploy runbook is in [`runbooks.md`](./runbooks.md).

## Related documents

- [`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md) — architecture (source of truth)
- [`ci-cd.md`](./ci-cd.md) — pipeline gates
- [`runbooks.md`](./runbooks.md) — failed-deploy rollback and other procedures
- [`development-guide.md`](./development-guide.md) — migrations and local workflow
