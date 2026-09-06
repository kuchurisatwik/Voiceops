# Implementation Plan — instant-demo-call-setup

Executed 2026-09-02. Order follows the design: data layer → provisioning service → public
router → LiveKit grant → worker → CSP → web UI → expiry/cleanup → claim + billing → tests.

- [x] 1. Data layer
  - [x] 1.1 `Organization.is_demo` (Boolean, server default false) + `DemoSession` model with
        nullable org/agent/KB foreign keys (cleared on purge), `business_name`, status enum
        (provisioning/ready/failed/expired/claimed/deleted), contact email, source IP, failure
        reason, expiry, claimed_at — `app/models.py`
  - [x] 1.2 Migration `0013_demo_sessions` (down_revision `0012_kb_embed_provider`), applied to
        the local dev SQLite database
  - [x] 1.3 Pydantic schemas: `DemoCreateRequest` (loosely typed so every rejection is an
        audited 400), `DemoSessionOut` (+ `console_env`, `call_available`), `DemoCallTokenOut`,
        `DemoClaimRequest`; `RetentionRunOut.demos_purged` — `app/schemas.py`
  - [x] 1.4 Settings: `demo_*` limits and `livekit_url/api_key/api_secret` — `app/config.py`

- [x] 2. Provisioning service — `app/services/demo_service.py`
  - [x] 2.1 `validate_demo_input`: name 1–200, ≥1 non-empty category (free text maps to
        `general`; text with no letters/digits counts as empty), total ≤ 20,000, known
        category keys, language/voice allow-lists, greeting ≤ 300, optional email
  - [x] 2.2 `provision_demo`: own org (`is_demo`), agent + live version (prompt with business
        name/greeting, voice, model, `tool_names=["transfer_to_human"]`, KB id), KB, one
        `Document` per category ingested via `ingest_document` (records the KB's provider),
        `DemoSession` with 24h expiry; zero indexed chunks ⇒ `failed` + reason; any unexpected
        error ⇒ purge + re-raise. Owned by a disabled platform "demo-system" user.
  - [x] 2.3 `purge_demo_org` / `purge_session` / `purge_expired_demos` / `claim_demo`

- [x] 3. Public router — `app/routers/demo.py` (mounted when `APP_DEMO_ENABLED`)
  - [x] `POST /v1/demos` (201 ready / 200 failed / 400 / 429 / 413 via middleware; audited)
  - [x] `GET /v1/demos/{id}` (404 for unknown; lazy `expired` status)
  - [x] `POST /v1/demos/{id}/call-token` (409 not ready, 410 expired, 503 LiveKit not
        configured, 502 grant error; per-IP limit; audited)
  - [x] `POST /v1/demos/{id}/claim` (owner account on the demo org, expiry cancelled,
        `is_demo=false`, returns an access token)
  - [x] `DELETE /v1/demos/{id}` (scoped purge, 204)
  - [x] Rate limiters `demo_ip_limiter` / `demo_email_limiter` / `demo_call_limiter` —
        `app/ratelimit.py`, reset in `tests/conftest.py`

- [x] 4. LiveKit grant — `app/livekit_dispatch.py` (+ `livekit-api` dependency)
  - [x] Room-scoped `AccessToken` (`voiceops-demo-<session>`, publish/subscribe only, short
        TTL) whose `RoomConfiguration` dispatches `voiceops-inbound` with the JSON metadata
        `{organization_id, agent_id, knowledge_base_id, demo_session_id, demo, max_call_seconds}`.
        **Deviation from the design:** dispatch rides in the token's room config (agent
        dispatched when the guest connects) instead of a separate AgentDispatchService call —
        no idle room, no network call at request time. `departure_timeout=15` closes the room
        shortly after the guest hangs up.
  - [x] `FakeDispatcher` seam for tests; 503 when unconfigured

- [x] 5. Worker — `apps/runtime/voiceops_runtime/worker.py` + new `identity.py`
  - [x] Identity precedence SIP attrs → `ctx.job.metadata` → env (`resolve_identity`)
  - [x] 300 s cap task: farewell line then `ctx.delete_room()`; cancelled on normal shutdown
  - [x] Hardening found by the live test: a speaker the Sarvam plugin rejects for bulbul:v3
        falls back to a valid one instead of crashing the job; a crash before the normal
        shutdown hook still publishes `call.ended` (status failed)

- [x] 6. CSP — `build_web_csp` widens `connect-src` to the configured LiveKit host only;
        `livekit-client` is loaded from the already-allowed jsdelivr origin at a pinned version
        (**deviation:** not self-hosted, to keep the repo free of a 590 KB vendored bundle)

- [x] 7. Web UI — `app/web/app.js`: public `#/demo` route (form) and `#/demo/<id>` (session
        page: readiness, documents, browser call with countdown + disclosure note, console-mode
        fallback on 503, keep-as-workspace, delete); "Try a live demo" links on login/signup

- [x] 8. Expiry & cleanup — `purge_expired_demos` wired into `run_retention`

- [x] 9. Claim + billing exclusion — `record_call_usage` skips `is_demo` organizations

- [x] 10. Tests
  - [x] API: `tests/test_demo_setup.py` — examples for every endpoint/state plus Hypothesis
        properties P1 (round trip under ambient-provider drift), P2, P4, P5, P6/7; P3, P8–P16
        covered by example tests. Retention tests updated for `demos_purged`.
  - [x] Runtime: `tests/test_demo_identity.py` (resolver + worker source contract)
  - [x] Live end-to-end in headless Chrome with a fake microphone: form → ready → browser call
        (worker dispatched via token metadata, disclosure played) → hang-up → `call.ended`
        recorded → claim logs the guest into the new workspace
