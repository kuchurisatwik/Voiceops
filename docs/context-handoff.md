# VoiceOps — Context Handoff

> Purpose: hand this conversation's full context to another model/assistant (e.g. Claude Max)
> so it can continue seamlessly. Written as of the latest session.

---

> **Update 2026-09-02 (later session):** `instant-demo-call-setup` is now IMPLEMENTED and
> TESTED end to end (see `.kiro/specs/instant-demo-call-setup/tasks.md`). Sections 4–5 below
> describe the pre-implementation state. Also done: the Overview page below the KPI cards was
> redesigned, migration 0012/0013 were applied to the dev SQLite DB, and the seeded clinic
> agent's voice was changed to a valid Bulbul v3 speaker ("ritu"; "anushka" crashes the worker).

## 1. Simply put (start here)

We did two things this session:

1. **Fixed a live bug** where the voice agent kept transferring callers to a human because it
   couldn't answer basic questions (clinic name, dental services). **This is DONE** — code
   implemented, tests passing.
2. **Started a new feature**: a self-serve "instant demo call" setup where a prospect types their
   business info and immediately gets a working demo voice agent. **Requirements and design are
   DONE. The task list was NOT generated yet** (two attempts failed on transient load).

Nothing is committed yet — the whole project is uncommitted work-in-progress on the `main` branch.

---

## 2. What this project is

**VoiceOps** — a multi-tenant voice-AI receptionist platform (think: an AI phone receptionist for
clinics/businesses).

- **`apps/api`** — FastAPI control plane (Python). Tenancy, auth (JWT), agents, knowledge bases,
  documents, calls, billing, tools. SQLAlchemy models + Alembic migrations. Serves a single-page web
  console from `app/web/` (`index.html` + `app.js`).
- **`apps/runtime`** — LiveKit-based voice worker (Python). Runs the actual call: speech-to-text
  (Sarvam), LLM, text-to-speech, and tools like `lookup_clinic_info`. Talks to the control plane
  over HMAC-signed `/internal/*` endpoints.
- **Knowledge/RAG**: documents are chunked + embedded into a knowledge base; at call time the agent
  retrieves relevant chunks to answer questions (ADR-0004).
- **Embedding providers**: `mock` (96-dim, default/offline), `local` (384-dim), `gemini` (768-dim),
  selected by `VOICEOPS_EMBED_PROVIDER`.

Simple call flow:

```
Caller -> LiveKit room -> runtime worker (worker.py)
   worker -> signed /internal/agents/runtime-config  (which agent config?)
   worker -> signed /internal/knowledge/search        (answer from KB)
```

---

## 3. COMPLETED this session — clinic-info-lookup-empty-transfer-fix (bug fix)

**Status: DONE.** Spec at `.kiro/specs/clinic-info-lookup-empty-transfer-fix/`
(`bugfix.md`, `design.md`, `tasks.md` — all 12 tasks executed).

### The bug
The agent transferred callers to a human instead of answering questions the knowledge base could
answer. Root cause (confirmed in code, not guessed):

- Stored chunks and the caller's query were embedded by **different providers** with **different
  vector sizes**.
- `cosine_similarity` silently returned `0.0` on any size mismatch, so every chunk scored zero, fell
  below the relevance threshold, and retrieval returned empty.
- Empty result -> the `lookup_clinic_info` tool returns "offer to transfer" -> agent transfers.

### The fix (control-plane knowledge module only; runtime tool behavior unchanged)
- **`apps/api/app/knowledge/embeddings.py`** — stable `name` on each provider, `provider_from_name()`
  helper, typed `EmbeddingDimensionMismatch` error. `cosine_similarity` equal-length contract
  unchanged.
- **`apps/api/app/models.py`** — `KnowledgeBase` gained nullable `embed_provider` / `embed_dim`.
- **`apps/api/alembic/versions/0012_kb_embed_provider.py`** — migration for those columns
  (down_revision `0011_document_category`).
- **`apps/api/app/knowledge/ingest.py`** — records the provider name/dim on the KB at ingest;
  refuses a conflicting-provider re-ingest (fails loud, preserves existing chunks).
- **`apps/api/app/knowledge/retrieve.py`** — CORE FIX: embeds the query with the KB's **recorded**
  provider (so query and stored vectors always match, regardless of ambient `VOICEOPS_EMBED_PROVIDER`);
  raises `EmbeddingDimensionMismatch` (logged) on residual mismatch instead of silently returning empty.
- **Deliberately NOT changed**: `min_score` (0.05) and the empty-result fallback string — both are
  correct for genuinely-absent content.

### Tests added (all passing)
- `test_knowledge_provider_mismatch_bug.py` — exploration test (failed pre-fix, passes post-fix).
- `test_knowledge_preservation.py` (API) + `test_worker_preservation_contract.py` (runtime) —
  regression guards.
- `test_knowledge_embedding_binding.py` — unit tests for the new primitives.
- `test_knowledge_lookup_integration.py` (API) + `test_worker_lookup_integration.py` (runtime) —
  end-to-end through the signed search endpoint.
- Full API + runtime suites pass.

### IMPORTANT follow-up action for this fix
The fix helps KBs ingested **after** the change (they record their provider). The existing seeded
demo KB was created **before** the fix, so it has no recorded provider. **Re-seed / re-ingest the
demo clinic KB** (`apps/api/scripts/seed_demo_clinic.py`) and make sure the server and seed script
use the **same** `VOICEOPS_EMBED_PROVIDER`. There is no `apps/api/.env`, so both default to `mock`
today — set it explicitly to keep them aligned. Then re-test the console call ("what's the clinic
name?") to confirm the agent answers instead of transferring.

---

## 4. IN PROGRESS — instant-demo-call-setup (new feature)

**Status: requirements DONE, design DONE, tasks NOT generated, nothing implemented.**
Spec at `.kiro/specs/instant-demo-call-setup/` (`requirements.md`, `design.md`, `.config.kiro`).

### What the feature is
A public, self-serve demo: a prospect enters their business/clinic name + business info (by
category), submits, and instantly gets a working demo voice agent they can call from the browser.
The agent answers from a knowledge base built from their info. It's a form-driven version of
`seed_demo_clinic.py`.

### Approved decisions (baked into the design)
1. **Public/guest flow** (no login), with rate limiting + audit.
2. **In-browser WebRTC call** via a minted LiveKit token + room — **this is the largest net-new
   surface** (the control plane has no LiveKit dependency today). Guided console-mode fallback included.
3. **Category-based info fields** matching the web console's `DOC_TEMPLATES` (hours, services,
   pricing, insurance, policies, staff, location, emergency, faq). Each becomes a Document.
4. **Optional contact email**.
5. **Limits**: 24h demo expiry, 300s max call, 5 demos/IP/hour, 20,000-char info cap.

### Design highlights (see design.md for full detail)
- **"Demo = its own tenant org"** — each demo gets its own `Organization` (inherits all tenant
  isolation; cleanup is a scoped delete).
- **New**: `DemoSession` table + `Organization.is_demo` column + migration `0013_demo_sessions`.
- **New**: `app/routers/demo.py` (public: `POST /v1/demos`, `GET /v1/demos/{id}`,
  `POST /v1/demos/{id}/call-token`, `POST /v1/demos/{id}/claim`, `DELETE /v1/demos/{id}`).
- **New**: `app/services/demo_service.py` (provisioning without a principal; reuses `ingest_document`,
  so it inherits the embed-provider consistency guarantee from the bug fix).
- **New**: `app/livekit_dispatch.py` (LiveKit token minting + explicit agent dispatch; passes
  org/agent/KB to the worker via `ctx.job.metadata`). Adds `livekit-api` dependency + `LIVEKIT_*`
  config.
- **Runtime change (small)**: `worker.py` reads `ctx.job.metadata` for org/agent/KB (precedence:
  SIP attrs -> dispatch metadata -> env) and enforces the 300s cap.
- **`main.py`**: widen CSP `connect-src` to the LiveKit WSS host; self-host `livekit-client`.
- **Web UI**: public `#/demo` route + category form + start-call panel (countdown + disclosure) +
  console fallback.
- **`retention.py`**: `purge_expired_demos` wired into `run_retention`.
- **16 correctness properties** defined; testing strategy introduces **Hypothesis** (property-based,
  100+ examples, mock embedder).

---

## 5. What's LEFT / remaining work

### Immediate next step
- [ ] **Generate `tasks.md` for instant-demo-call-setup** (design is ready; the tasks-generation step
  failed twice on transient load and needs a retry). The intended task ordering is: data layer ->
  provisioning service -> public router -> LiveKit token/dispatch + call-token -> worker changes ->
  CSP -> web UI -> expiry/cleanup -> claim + billing exclusion -> final test checkpoint.

### Then implement instant-demo-call-setup (nothing built yet)
- [ ] `DemoSession` model + `Organization.is_demo` + migration `0013_demo_sessions` + Pydantic schemas.
- [ ] `app/services/demo_service.py` provisioning service (+ unit/property tests).
- [ ] `app/routers/demo.py` public endpoints (+ validation, rate limit, audit).
- [ ] `app/livekit_dispatch.py` + `livekit-api` dep + `LIVEKIT_*` config + `call-token` endpoint.
- [ ] `worker.py` metadata branch + 300s cap.
- [ ] CSP change + self-host `livekit-client`.
- [ ] Web UI: `#/demo` route, form, start-call panel, console fallback.
- [ ] `purge_expired_demos` + wire into retention.
- [ ] Claim-to-account endpoint + billing exclusion for `is_demo` orgs.
- [ ] Full test pass (API + runtime), incl. Hypothesis property tests.

### Housekeeping
- [ ] **Re-seed the demo KB** and re-test the console call (bug-fix follow-up, section 3).
- [ ] **Commit the work.** Everything below is uncommitted (see section 6). Consider committing the
  completed bug fix separately from the in-progress feature spec.

---

## 6. Git / repo state (important)

- Branch: **`main`**. Latest commit: `785fcf5` (knowledge/dropdown UI work).
- **Everything from this session is UNCOMMITTED.** The entire `.kiro/` directory is untracked, and
  many app files show as modified/untracked. This is the normal state of this WIP repo — it is not a
  half-applied fix.
- Modified (tracked) files include: `apps/api/app/knowledge/{embeddings,ingest,retrieve}.py`,
  `models.py`, `config.py`, `main.py`, several routers, `app/web/app.js`, `index.html`,
  `apps/runtime/.../tool_client.py`.
- Untracked additions include: migrations `0011`/`0012`, `seed_demo_clinic.py`, `worker.py`, the new
  test files, `docs/` plans, and the `.kiro/specs/` for both features.
- Suggested: create a feature branch and commit in logical chunks rather than one giant commit. Stage
  specific files (avoid `git add -A`). Watch for any secrets before committing (`apps/runtime/.env`
  exists and is open in the editor — do not commit real credentials).

---

## 7. Future plans / roadmap (from specs + flagged items)

- **Ship the demo feature** end-to-end (biggest chunk of remaining work; LiveKit browser-call path is
  the main new capability the platform has never had — today it only supports inbound SIP/telephony).
- **Demo -> paid conversion**: `claim` endpoint lets a prospect keep their demo by registering an
  account (cancels expiry). Requirement 12 in the spec.
- **Operational hardening for the public endpoint**: rate limiting, abuse/toll-fraud protection,
  audit, 24h auto-cleanup — all designed, need implementing/verifying.
- **Embedding provider consistency** remains a standing invariant: any new ingestion/retrieval path
  must keep ingest and query on the same KB-recorded provider (Property 1 is the regression guard).
- **Consider adding `apps/api/.env`** (there's only `.env.example`) so `VOICEOPS_EMBED_PROVIDER` and
  other settings are pinned rather than relying on ambient shell defaults.

---

## 8. Key gotchas for whoever continues

- **No `apps/api/.env`** — server defaults to the `mock` embedding provider. Ingest and retrieval
  must use the same provider or RAG returns nothing (this was the whole bug).
- **Runtime worker identity resolution**: today from SIP participant attributes or env vars
  (`VOICEOPS_DEFAULT_ORG`, `VOICEOPS_DEFAULT_AGENT`, `VOICEOPS_KB_ID`). The demo feature adds a third
  source: LiveKit dispatch metadata.
- **Tests**: API tests run from `apps/api` with its venv (`.venv`), pytest + in-memory SQLite via
  `conftest.py`. Runtime tests run from `apps/runtime` with its venv. The `livekit` stack is an
  optional extra and may not be installed in the runtime venv (worker-level tests use a faithful
  contract/replica approach rather than importing the full worker).
- **`console mode` is deprecated** in the LiveKit CLI but still used for local voice testing
  (`python -m voiceops_runtime.worker console`).
- **Spec workflow**: specs live under `.kiro/specs/<name>/` with `.config.kiro` +
  `requirements.md`/`bugfix.md` -> `design.md` -> `tasks.md`. The bug-fix spec is fully executed; the
  demo spec is at design stage.

---

## 9. Quick verification commands

```powershell
# API tests (from apps/api)
.\.venv\Scripts\python.exe -m pytest -q

# Just the knowledge/bug-fix suite
.\.venv\Scripts\python.exe -m pytest tests/test_knowledge_provider_mismatch_bug.py tests/test_knowledge_preservation.py -q

# Runtime tests (from apps/runtime)
.\.venv\Scripts\python.exe -m pytest -q

# Alembic migration head (from apps/api)
.\.venv\Scripts\python.exe -m alembic heads

# Local voice test (from apps/runtime, after setting VOICEOPS_DEFAULT_* env)
.\.venv\Scripts\python.exe -m voiceops_runtime.worker console
```

---

## 10. Voice latency work (2026-09-03)

Measured why calls answered 2-3 s (or more) after the caller stopped and shipped the quick wins in
`apps/runtime/voiceops_runtime/worker.py` + `speech_tuning.py`; full findings, numbers and the
roadmap to < 1 s are in `docs/09-devops/voice-latency-plan.md`.

- Biggest causes: `localhost` -> IPv6 stall (2 s per control-plane call on Windows), an LLM -> tool -> LLM
  round trip on every knowledge question, Sarvam's server-side end-of-speech (0.7 s before the transcript),
  sentence-at-a-time TTS with a 50-char server buffer, and LiveKit's silently-enabled end-of-turn model.
- Now: 2.1-2.9 s per LLM answer on healthy Sarvam turns (was 5-7 s for knowledge questions); with
  `VOICEOPS_ACK_FILLER=1` the caller hears the agent in 1.03-1.12 s.
- Measure with `apps/runtime/scripts/latency_probe.py --wav <questions.wav>` (a real LiveKit participant;
  it fixes the demo rate limit by presenting a fresh documentation-range IP per run) and the `turn.metrics`
  events on the call timeline (eou / llm / tts / tool / vad).
- Sarvam LLM reliability was poor during measurement (three 10 s timeouts, several 1.4-2.1 s first
  tokens in 15 turns); the plan's step 2 (FallbackAdapter + 4 s timeout) addresses it.
- Run the worker as `python -m voiceops_runtime.worker dev` (not `python voiceops_runtime/worker.py`);
  "registered worker" is logged on **stdout**.

## 11. Overview redesign (2026-09-03)

`apps/api/app/web/app.js` Overview module rebuilt for a first-time clinic owner (see the Overview
row in `docs/02-design/ux-product-design.md` for the section list). Backend support in
`app/business_metrics.py`: the `/v1/analytics/business` payload now also carries `business`
(appointments booked/requested, questions answered, callbacks requested, failed calls),
`languages`, `hours` (24 buckets, IST), `minutes`, `setup` (workspace readiness) and `plan`;
`recent_calls[].language` was added; agents with zero calls are no longer flagged
"needs attention". Verified with `scratchpad/cdp_overview.py` screenshots at 1440/1280/1100 and a
brand-new workspace for the first-run state. Note: uvicorn without `--reload` must be restarted to
serve the new backend fields; `app.js` is read from disk on each request.

## 12. Latency observability (2026-09-05)

Worker publishes `call.config` + `turn.summary` (see `voice-latency-plan.md` §6); API aggregates them in
`app/latency_metrics.py` (`/v1/analytics/latency`, `/v1/calls/{id}/turns`); console has a Performance
page (`views.analytics`) and a per-call turn-timing card. Tests: `apps/runtime/tests/test_turn_tracker.py`,
`apps/api/tests/test_latency_metrics.py`.

## 13. Demo voices and opening language (2026-09-05)

- The demo accepts every bulbul:v3 speaker (30; `demo_service.FEMALE_VOICES` / `MALE_VOICES`); the
  agent editor lists the same set. v2-only speakers are rejected because the runtime rejects them.
- The worker now honours `voice_settings.language` (+ optional `voice_settings.greeting`): the opening
  disclosure is spoken in that language in native script (`voiceops_runtime/opening.py`), the TTS starts
  in it, and the prompt tells the model to start in it and follow the caller if they switch. STT tags
  (te/hi) are normalised to the voice tags (te-IN/hi-IN), which also fixed mid-call voice switching.
- Verified with `scripts/latency_probe.py --language te-IN --voice ashutosh`: the stored transcript
  opens with the Telugu disclosure. Telugu replies were ~0.5-1 s slower than English (longer token
  sequences and slower first synthesis).

## 14. Runtime audit (2026-09-05)

`docs/03-architecture/voice-agent-runtime-audit.md` is the principal-architect audit of the live
agent-caller loop: architecture map, a timestamped real call, measured latency per stage, ranked
bottlenecks, conversation failure analysis, the proposed state-machine + routing architecture, the
turn event schema, and the P0-P3 plan. Key facts: the LLM owns the whole workflow (no state, slots,
goals or guards live; routing.py / context.py / guards.py are dead code), a booking costs 4 model
round trips over sha256 stub tools, prompts grow unbounded with 8 tool schemas per turn, Sarvam 105B
has no timeout/fallback, the opening takes 5.5-8.9 s, and dev mode runs zero idle processes.
Implementation is staged: P0 (opening, warm start, model deadline+fallback, ack policy, transport,
per-language endpointing, turn event) before P1 (state machine, slots, typed tools, routing, bounded
prompt, outcomes, 17 scenario tests).

## 15. Engine rewrite and P0-P3 implementation (2026-09-05)

The plan in section 14 was implemented the same day; the measured before/after and the open
items are in `docs/03-architecture/voice-agent-runtime-audit.md` section 11. In short:
`apps/runtime/voiceops_runtime/conversation/` (engine, slots, goals, phrases) now owns the
workflow and the worker (`worker.py`, rewritten) only lends the model for small talk and for
knowledge answers without a ready sentence. The API gained persisted appointments (migrations
0014-0015), phone-based `find_appointment` / cancel / reschedule, workflow config on agent
versions, `/internal/customers/lookup`, a retrieval cache and tool timeouts; the runtime gained a
keep-alive signed transport (`http_client.py`), cached opening audio, a supervisor script and
probe tooling (`scripts/make_probe_wav.py`, pause injection in `latency_probe.py`).
Later the same day the receptionist gained a per-call clinic profile so general questions (services, which clinic, hours) are answered by the model in the caller's language instead of deflected; see the audit doc's addendum. Nothing is committed. Runtime tests: 387; API tests: 366 (both green on 2026-09-05). Later still: sentence-level synthesis for ready replies, interruption tuning, a rule-based end-of-turn detector, and the cost metering fix (connected STT seconds, token estimates, INR 0.85/min platform rate, `APP_PRICING_*`, per-call cost breakdown, `scripts/recompute_call_costs.py`); see the audit doc's last addendum.
Gotchas: run pytest from `apps/runtime` (package not installed); the worker streams STT in the
agent's configured language by default; `VOICEOPS_TURN_DETECTION=model` is measured but not the
default (see the audit doc).

## 16. Declarative goals and webhook tools (2026-09-06)

Agents can now be given new jobs as data: `workflow.goals[]` declares typed slots with
per-language questions, a confirmation template, an action tool with an argument mapping and a
success line; the engine runs them through the same collect -> confirm -> act path as the
receptionist goals (`docs/03-architecture/declarative-goals-and-webhooks.md`, with a full
order-taking example). The `webhook` tool kind is real: signed JSON POST (`X-VoiceOps-Signature`
HMAC over `timestamp.body`), `Idempotency-Key`, response mapping, timeout and an egress guard;
the console's webhook form gained a signing-secret field. Tests: `apps/runtime/tests/
test_declared_goals.py`, `apps/api/tests/test_webhook_tool.py`. Not yet built: role templates and
a goal editor in the console, model-assisted intent fallback, outbound calling.

## 17. Jobs in the console (2026-09-06)

Declared goals are now configured in the console, not by script: **Agents → Jobs** (route
`#/agents/{id}/goals`, which used to create analytics-only labels) lists the built-in receptionist
jobs plus each declared job, and its editor writes the agent version's `workflow.goals[]` — trigger
words, typed slots with questions in English, Hindi and Telugu, the confirmation, the tool and its
argument mapping, the closing line — and can create the webhook tool inline as part of saving.
The template library (`GET /v1/role-templates`, `apps/api/app/roles/templates.json`) ships take an
order, check order status, capture a lead and raise a support ticket; a runtime contract test
(`apps/runtime/tests/test_role_templates.py`) fails the build if a template would not run.
Engine additions: the longest trigger word wins between jobs, a sentence whose placeholder has no
value is not spoken, free text named in the opening request is not asked for again, and bare
quantities survive speech-to-text homophones. Verified end to end: a support-ticket job created in
the browser ran on a live call and posted the signed webhook. Runtime tests 433, API tests 382.

## 18. One-click roles and the requests inbox (2026-09-06)

Configuring a job by hand is now the fallback, not the path. **Agents → Jobs** leads with "Set it
up for me": business-type packs (`GET /v1/role-packs`, `apps/api/app/roles/packs.json` — restaurant,
service centre, sales line, clinic) whose words are matched against the agent's name and profile so
the right one is recommended. One click creates the tools and writes the jobs. Demo provisioning
does the same automatically (`pack_jobs` in `demo_service`), so a restaurant demo can take an order
on its first call and a clinic demo is left with the built-ins it already has.

What makes that possible is the **`record` tool kind** (`RecordHandler`, migration `0016_requests`):
a job's action can keep what the caller asked for in VoiceOps instead of calling an endpoint nobody
has built. It returns a spoken reference (`ORD-K7MPQ`), the console lists everything under
**Requests** (`/v1/requests`, filter by status/kind/call, mark done), and a webhook's `response_map`
value is exposed under the same `reference` name — so pointing a job at the tenant's own system
later changes nothing the caller hears. Verified end to end: a pack installed in the browser took a
real call and the order appeared in Requests with the reference the agent read out.
Runtime tests 437, API tests 393.

## 19. Billing page redesign (2026-09-06)

The billing screen was three raw tiles (one of them labelled "Unbilled cost (COGS)" with four
decimal places) above bare plan cards. It now answers the three questions a billing page exists
for. **Estimated bill this period**: plan fee plus overage, with the bundle as a progress bar that
turns amber past the limit, the true share (520%, not a capped 100%) and the overage arithmetic
written out. **Cost to serve**: the provider cost, the cost per minute and the margin behind the
plan, said plainly to be the operator's cost and not something the tenant is charged. **Plans**:
compared at the tenant's *actual* usage this period, with "Best at this usage" and one sentence
naming the cheapest plan and the saving. Invoices gained a real table (minutes, plan fee, overage,
total, status) and an empty state explaining when invoices appear. All amounts use Indian digit
grouping; the owner-only actions are unchanged. Verified in headless Chrome at 1440/1280/1100 and
in the over-the-bundle state, with no console errors and no horizontal overflow.

## 20. Phone numbers page (2026-09-06)

The page was a four-column table whose empty state said "No numbers yet." It now explains what a
number is for, how to get one, and offers a browser demo call instead; and for each number it shows
a status derived from what would actually happen on a call — a number attached to a draft or paused
agent reads "Not answering", with the reason — plus an inline agent picker and Release. Numbers are
grouped for reading aloud (Indian mobiles 5+5, landlines keep the STD code; other countries stay in
E.164 rather than guessing).

Three API gaps it exposed, now fixed with tests (`apps/api/tests/test_phone_numbers.py`):
`POST /v1/phone-numbers/{id}/release` did not exist, so a mistyped number was permanent; adding a
number twice returned a 500 (now 409 with an explanation); re-adding a released number now puts the
same row back in service instead of failing. A duplicated block in `app.js` (a bad slice when the
view was swapped) meant the old numbers view was the one actually running — removed, each view is
defined once. API tests 399.
