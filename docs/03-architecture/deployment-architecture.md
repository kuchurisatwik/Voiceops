# VoiceOps — Deployment Architecture

_Pragmatic, AWS-oriented container deployment. Aligns with the two-plane model in
`system-architecture.md`. Provider choices remain configuration (ADR-0002)._

## 1. Guiding principle

> **No microservices and no Kubernetes unless the workload justifies it.**

VoiceOps ships as a small number of containerized services on **AWS ECS/Fargate**
initially. We start simple, measure, and only add operational complexity when
concurrency, deployment independence, or infrastructure economics demand it.

## 2. Deployable units

| Unit | Runtime | Notes |
|---|---|---|
| **Control plane** (FastAPI) | ECS/Fargate service | Stateless API; scales horizontally. System of record. |
| **Realtime runtime** (LiveKit Agents) | LiveKit Cloud initially, or ECS/Fargate | Owns live session state; scales by concurrent sessions. |
| **Async workers** | ECS/Fargate service(s) | Ingestion/embedding, summaries, analytics, billing aggregation. |
| **Web dashboard** (Next.js) | CloudFront + managed/container hosting | Control-plane UI. |

Managed data services: **Amazon RDS PostgreSQL** (with pgvector), **managed
Redis/Valkey**, **S3** for objects.

```
        Internet
           │
      CloudFront ──► Web dashboard (Next.js)
           │
        ALB / API gateway
           │
   ┌───────┴────────┐
   │  Control plane │  (ECS/Fargate, FastAPI)  ──► RDS PostgreSQL (+pgvector)
   │                │                          ──► Redis/Valkey
   │                │                          ──► S3
   └───────┬────────┘
           │ signed events / config
   ┌───────┴────────┐
   │ Realtime runtime│ (LiveKit)  ──► telephony/SIP (provider abstraction)
   └────────────────┘
           │
      Async workers (ECS/Fargate)
```

## 3. Environments

| Environment | Purpose | Shape |
|---|---|---|
| **local** | Development | docker-compose: PostgreSQL+pgvector, Redis; mock/test provider doubles. |
| **staging** | Pre-production validation | Full AWS stack at reduced scale; real provider credentials gated. |
| **prod** | Production | Single-region initially; autoscaled control plane; managed data services. |

Configuration and credentials differ per environment and are never baked into
images.

## 4. Networking

- Public entry via CloudFront (web) and a load balancer / API gateway (control
  plane).
- Application services run in private subnets; data services (RDS, Redis) are not
  publicly reachable and are accessed only from within the VPC.
- TLS in transit everywhere; data encrypted at rest.
- Telephony/SIP connectivity terminates at the runtime through the provider
  abstraction.
- Network-exposed endpoints must enforce authentication; no unauthenticated
  service is deployed.

## 5. Secrets

- All secrets (provider credentials, DB credentials, signing keys) come from
  **AWS Secrets Manager** (or equivalent), injected at runtime.
- No plaintext secrets in the database, images, or source.
- A weak-secret boot guard prevents startup with insecure secrets (preserved per
  ADR-0007). Secret scanning is enforced in CI.

## 6. Scaling approach

- **Control plane:** stateless — scale ECS tasks horizontally behind the load
  balancer.
- **Realtime runtime:** scale by concurrent voice sessions.
- **Workers:** scale by queue depth / backlog.
- **PostgreSQL:** scale independently (vertical first; read replicas / partitioning
  for high-volume `calls` and `call_events` later).
- Connection pooling for PostgreSQL and Redis; timeouts and circuit breakers around
  every external provider, with configurable per-tenant/agent fallbacks
  (ADR-0002).

## 7. Release strategy

- CI/CD: GitHub Actions → container image registry → ECS deployment.
- Pipeline gates: secret scan, lint, type-check, SAST, and tests must pass before
  promotion (per the roadmap engineering guardrails).
- Rolling deploys on ECS with health checks; deploy + rollback documented and
  tested before production onboarding.
- Database migrations run from a fresh baseline (ADR-0007) via Alembic, applied as
  a controlled step in the release.

## 8. When to reconsider (future, not now)

Introduce queue-based worker fan-out, provider routing, or multi-region only when
measurements justify them. Kubernetes/EKS is considered **only** when concurrency,
deployment independence, and infrastructure economics clearly outweigh the added
operational complexity — not before.
