# Threat & Risk Register

Rated risks for VoiceOps with likelihood, impact, and the platform controls that
mitigate them. Controls are described in `security-architecture.md`,
`access-control.md`, and `incident-response.md`. Provider and cost decisions are
frozen in ADR-0002 (provider stack), ADR-0003 (cost target), ADR-0004 (routing
hierarchy), and ADR-0005 (pricing as config).

**Scales.** Likelihood: Low / Medium / High. Impact: Low / Medium / High /
Critical. Risk = combined severity after considering the mitigation's maturity.

## Register

| ID | Risk | Likelihood | Impact | Mitigation |
|----|------|-----------|--------|------------|
| R-01 | **Cross-tenant data leakage** — one tenant reads another's calls, recordings, or KB | Medium | **Critical** | `organization_id` derived from principal only; PostgreSQL RLS (`FORCE RLS`, `tenant_isolation` policy) as fail-closed backstop; 404-not-403 semantics; per-asset isolation tests in CI |
| R-02 | **Telephony toll fraud / runaway calls** — mass or expensive outbound abuse | High | High | Per-tenant concurrency + daily-call ceilings; India-domestic (`+91`) destination allowlist enforced pre-dial; max call duration; velocity/spend anomaly alerts; auto-suspend on breach |
| R-03 | **Prompt injection** — caller speech or poisoned RAG drives an unsafe action | High | High | LLM treated as untrusted; Policy Engine authorizes actions independent of model output; retrieved content treated as data, not instructions; tool allowlist per agent |
| R-04 | **Cost amplification / runaway LLM spend** — every turn hits the LLM or fallback | Medium | High | Routing hierarchy answers turns cheaply before the LLM (ADR-0004); fallback LLM requires recorded policy reason; per-call + per-tenant budget policies against the ADR-0003 hard limit (INR 5/connected min) |
| R-05 | **Provider outage or pricing change** — Sarvam/telephony/LiveKit unavailable or repriced | Medium | High | Provider abstractions (ADR-0002) allow swap without business-logic change; graceful degradation (retry → alternate provider → human transfer); pricing is configuration, never hard-coded (ADR-0005) |
| R-06 | **Voice latency too high** — TTFA exceeds target, callers hang up | Medium | Medium | Streaming pipeline for TTFA < 800 ms (ADR-0006); routing hierarchy avoids LLM round-trips; latency monitored per turn with alerts |
| R-07 | **LLM hallucination** — agent states wrong clinic info or makes a bad commitment | Medium | High | Business-state/tool/RAG resolution preferred over free LLM generation (ADR-0004); tool results are the source of truth; approval gate on high-impact actions; AI evaluation suite across languages |
| R-08 | **Tool / external API failure** — calendar or webhook target errors mid-call | Medium | Medium | Tool Gateway timeouts + idempotency keys; retries with backoff; graceful fallback to human transfer; failures audited, never leaked to caller |
| R-09 | **Recording / privacy variance** — recordings exposed or retained too long | Medium | High | Private + SSE-KMS bucket (separate CMK); signed ≤5-min URLs after RBAC + ownership; access audited; `retention_until` + deletion jobs (`data-retention.md`); spoken disclosure at call start (Q-004) |
| R-10 | **Credential compromise** — signing key or provider API key leaks | Medium | **Critical** | Secrets in AWS Secrets Manager, never in code/logs/prompts/frontend; weak-secret boot guard; rotation; least-privilege per-provider keys; GuardDuty anomaly detection; toll-fraud caps limit blast radius |
| R-11 | **Vendor lock-in** — business logic coupled to one provider | Low | Medium | STT/TTS/LLM/Telephony provider abstractions (ADR-0002); vendor SDKs only in adapter modules; providers, voices, and pricing resolvable by configuration (ADR-0005) |
| R-12 | **Credential/session forgery** — forged or replayed JWT | Medium | **Critical** | Strong managed signing key; HS256 pinned server-side; weak-secret boot guard; membership recheck per request; planned `token_version` revocation + short TTL |

## Critical-risk focus

R-01, R-10, and R-12 are rated Critical. Each has an independent backstop so no
single failure causes a breach:

- **R-01** — application filter *and* database RLS.
- **R-10 / R-12** — managed strong key *and* boot guard *and* per-request
  membership recheck, with toll-fraud caps bounding financial damage.

## Related documents

- `security-architecture.md` — controls in detail
- `incident-response.md` — playbooks for R-01 and R-02/R-04
- `access-control.md` — authorization model behind several mitigations
