# CI/CD

The continuous integration and delivery pipeline for VoiceOps. CI runs on
GitHub Actions for every push and pull request; a gated staging deploy runs on
`main`. The pipeline enforces the roadmap engineering guardrails: **every
architecture change gets an ADR, and every production-affecting change ships with
tests.**

## Pipeline overview

```
push / PR ─┬─► secret scan (gitleaks)
           │
           └─► API job:
                 ruff (lint)
                 bandit (SAST)
                 pip-audit (dependency audit)
                 pytest (tests, incl. tenant isolation)

main only ─► deploy-staging   (runs only after both jobs above pass)
```

## Gates

| Stage | Tool | What it checks | Blocking |
|---|---|---|---|
| **Secret scanning** | gitleaks | No secrets/keys committed to the repo | Yes |
| **Lint** | ruff | Style and correctness lint | Yes |
| **SAST** | bandit (`-r app -ll`) | Common Python security issues | Yes |
| **Dependency audit** | pip-audit | Known vulnerabilities in dependencies | Report now; becomes blocking once the baseline is clean |
| **Tests** | pytest | Unit + integration, **including tenant-isolation tests** | Yes |
| **Deploy (staging)** | GitHub Actions → ECR → ECS | Gated deploy on `main` after all gates pass | Gated |

## Why these gates

- **Secret scanning (gitleaks):** secrets belong in AWS Secrets Manager, never in
  the repo. This backstops the weak-secret boot guard.
- **Lint (ruff):** keeps increments clean; part of the "each increment passes lint,
  type-check, tests" rule.
- **SAST (bandit):** catches insecure patterns before they ship.
- **Dependency audit (pip-audit):** surfaces vulnerable dependencies. Currently
  reports without failing the build; it becomes blocking once the baseline is
  clean.
- **Tests (pytest, incl. tenant isolation):** tenant isolation is the core
  multi-tenant guarantee; an isolation regression must fail CI. New tables/query
  paths require a matching isolation test.

## Gated staging deploy

- The `deploy-staging` job has `needs: [secret-scan, api-tests]` and runs only on
  `refs/heads/main`, so **nothing deploys unless every gate passes**.
- The deploy step builds the image, pushes to ECR, and updates the ECS service —
  see [`deployment.md`](./deployment.md) for the full release procedure (including
  the Alembic migration step and rollback).

## Rule: production-affecting change ⇒ tests

Any change that can affect production behavior must ship with tests (unit +
integration). This is a hard guardrail from [`../01-product/roadmap.md`](../01-product/roadmap.md)
and ADR-0007. Reviewers should reject production-affecting changes that lack tests,
and architecture-affecting changes that lack an ADR in
[`../04-decisions/`](../04-decisions/).

## Related documents

- [`deployment.md`](./deployment.md) — release procedure and rollback
- [`development-guide.md`](./development-guide.md) — running the same gates locally
- [`../07-security/security-architecture.md`](../07-security/security-architecture.md) — secrets and isolation
- [`../08-compliance/soc2-readiness.md`](../08-compliance/soc2-readiness.md) — change management as a control
