# VoiceOps as it actually is (2026-09-13)

Written from tracing code and live calls, not from the intended design. Where the two differ the
difference is called out, because that gap is where the bugs have been.

> The repository also has a numbered documentation tree (`docs/03-architecture/`,
> `docs/09-devops/`). This file and its siblings under `docs/performance/` and
> `docs/optimization/` follow the paths named in the optimisation brief. Worth consolidating.

## Two planes, one repository

    apps/runtime/   the realtime plane: a LiveKit agent worker, one OS process per call
    apps/api/       the control plane: FastAPI + SQLAlchemy, and the console it serves
    docker/         postgres-init only; there is no production deployment here yet

There is no message broker, no Redis, no object storage and no Kubernetes. Nothing measured so far
requires them.

## The realtime path, as traced

    caller
      -> LiveKit Cloud (SIP trunk + dispatch rule, or a browser demo token)
      -> agent worker process (voiceops_runtime/worker.py, entrypoint per job)
         -> Silero VAD                      speech / not speech
         -> RuleTurnDetector                has the sentence finished?
         -> Sarvam STT (saarika:v2.5)       streaming, flushed early on Silero end-of-speech
         -> ConversationEngine              deterministic router and state machine
              -> fixed phrase  |  typed tool via the gateway  |  knowledge  |  fast LLM
         -> Sarvam TTS (bulbul:v3)          clause-chunked, streaming
      -> LiveKit Cloud -> caller

Identity is resolved before anything else: SIP attributes, then job metadata, then - for a real
phone call - a signed lookup of the dialled number against the control plane, which decides the
tenant and agent. Only then is the agent's live config fetched (cached per process, short TTL).

### Who owns the conversation

The engine, not the model. `ConversationEngine.turn()` classifies intent, fills typed slots and
chooses between a fixed phrase, a tool, a knowledge answer or the model. The model is used for open
questions and phrasing, never for business rules, and its context is bounded to a system line, the
business profile, the task state, retrieved passages and the last five turns.

Goals are declarative (`workflow.goals[]`): slots, per-language questions, confirmation text and
the tool to call. Adding a job is data, not code.

## The control plane

FastAPI, 18 routers (`agents`, `calls`, `knowledge`, `tools`, `goals`, `phone_numbers`,
`requests`, `billing`, `analytics`, `compliance`, `audit`, `demo`, ...), 40 models, 17 Alembic
migrations. SQLite in development; Postgres is configured but is not the path anything runs on yet.

Two trust boundaries:

- **tenant API** - bearer token, org-scoped, RBAC by role.
- **internal signed channel** - HMAC over `timestamp.body` with a nonce and a replay cache. The
  worker reaches runtime config, customer lookup, number lookup, tools and events through it. It is
  not authenticated as a user, so each of these endpoints establishes its own tenant scope.

Tools run through a gateway that validates arguments against a schema and enforces tenant scope,
timeout and idempotency, auditing every execution. The model proposes; the gateway decides.

## Observability, honestly

Every call writes a timeline - `turn.metrics`, `voice.turn.completed`, `intent.detected`,
`goal.result`, `call.ended` - plus a transcript. Per-turn latency is decomposed into end of
utterance, tool, LLM first token, TTS first byte, and an unattributed remainder.

Missing: no tracing backend, no metrics exporter, no dashboards, no alerting. The data exists per
call and is queried by hand. p95/p99 are computed ad hoc. There is no aggregate provider-health
view, which is why a provider running out of credits was first noticed as "the agent went quiet".

## What has actually been measured

See `docs/performance/latency.md`. Of a caller's ~1.3 s wait: ~42% transport, ~26% endpointing,
~20% TTS first byte, and about **6% our own code**.

## Known gaps and risks

- **Concurrency is unmeasured.** One process per call on one host; Silero VAD is latency-sensitive
  to scheduling, and a loaded host measurably degraded every call on it.
- **Postgres untested under load.** No pool tuning, no N+1 audit, no index review against real
  query patterns. SQLite is what development actually exercises.
- **No deployment.** Worker and API run from a laptop: no image for either, no health/readiness
  wiring, no rollback path. CI exists (`.github/workflows/ci.yml`).
- **Provider concentration.** Sarvam supplies STT, TTS and the LLM. The model has a fallback
  adapter; speech has no provider abstraction, so a Sarvam outage is a total outage - which has
  already happened once, when credits ran out mid-call.
- **Cost is estimated, not invoiced.** Three provider rates are assumptions; `APP_PRICING_*`
  overrides exist so real figures can replace them.
