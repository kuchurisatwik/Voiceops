# Design Document

## Overview

This feature turns the existing demo-seed script (`apps/api/scripts/seed_demo_clinic.py`) into a
self-serve, form-driven flow. A prospect ("Guest") fills in a business name plus category-based
business information, submits, and — with no login — gets a working AI voice agent they can call
straight from the browser. The agent answers from a knowledge base built out of what they typed.

Almost every building block already exists in the platform. The bulk of the *net-new* work is a
single, well-bounded area: **minting a LiveKit access token and dispatching the runtime worker to a
browser (WebRTC) call** — because the platform has never had a browser-initiated call path (only
inbound SIP/telephony). The design flags that area explicitly as the largest new surface.

### What is reused vs. net-new (at a glance)

| Area | Status | Where |
| --- | --- | --- |
| Org / Agent / AgentVersion / KB / Document / DocumentChunk models | **Reused** | `app/models.py` |
| Provisioning steps (agent + live version + KB + ingest) | **Reused pattern** | `scripts/seed_demo_clinic.py` |
| Ingestion (clean → chunk → embed → store; provider binding) | **Reused** | `app/knowledge/ingest.py` |
| Retrieval (tenant/KB-scoped, provider-matched) | **Reused** | `app/knowledge/retrieve.py` |
| Signed runtime endpoints (`/internal/agents/runtime-config`, `/internal/knowledge/search`) | **Reused** | `app/routers/events.py` |
| Runtime worker (disclosure-first, config-driven, RAG lookup) | **Reused + small change** | `apps/runtime/.../worker.py` |
| Rate limiting / body cap / audit | **Reused** | `app/ratelimit.py`, `app/main.py`, `app/audit.py` |
| Retention / cleanup pattern | **Reused pattern** | `app/retention.py` |
| Demo form categories (hours, services, pricing, …) | **Reused** | `app/web/app.js` `DOC_TEMPLATES` |
| **LiveKit token minting + WebRTC agent dispatch (control plane)** | **NET-NEW (largest surface)** | new `app/livekit_dispatch.py` |
| Public unauthenticated demo endpoints | **NET-NEW** | new `app/routers/demo.py` |
| Demo provisioning service (no principal) | **NET-NEW** | new `app/services/demo_service.py` |
| `DemoSession` table + `Organization.is_demo` + migration `0013` | **NET-NEW** | `app/models.py`, `alembic/versions` |
| Worker reads dispatch metadata + enforces 300s cap | **NET-NEW (small)** | `apps/runtime/.../worker.py` |
| Public `#/demo` web route + form + `livekit-client` join | **NET-NEW** | `app/web/*` |
| Expiry sweep `purge_expired_demos` | **NET-NEW (small)** | `app/retention.py` |

### Resolved Open Questions (approved decisions)

All five Open Questions from the requirements are resolved as follows and drive this design:

1. **Access model** → **Public / guest flow is the primary path.** No login. This mandates the
   Requirement 7 abuse controls (rate limiting, body cap, audit) and Requirement 8 tenant isolation.
2. **Call transport** → **In-browser WebRTC via a minted LiveKit access token + room**, with the
   runtime worker dispatched to that room. A **guided console-mode fallback** is included. This is
   the net-new LiveKit work.
3. **Structured vs. free-text** → **Category fields** matching the web console's `DOC_TEMPLATES`
   (hours, services, pricing, insurance, policies, staff, location, emergency, faq). Each non-empty
   category becomes one `Document` ingested into the demo KB.
4. **Identity capture** → **Optional contact email** (used for follow-up and per-identity rate
   limiting), never required.
5. **Numeric limits** → accepted: **24h** demo expiry, **300s** max call, **5** demos/IP/hour,
   **20000-char** business-information cap, **200-char** name cap.

## Architecture

### Simple picture (what happens)

```
Guest → fills demo form → API provisions a private demo (org+agent+KB) → API says "ready"
Guest → clicks "Start call" → API mints a LiveKit token + dispatches the agent → browser joins
Browser audio ↔ LiveKit room ↔ runtime worker (disclosure → answers from the demo KB)
24h later (or on request) → demo data is deleted
```

### Current architecture (today — inbound telephony only)

```mermaid
flowchart LR
    Caller["Phone caller"] -->|PSTN| SIP["SIP trunk (Exotel)"]
    SIP -->|"dispatch rule, room_prefix voiceops-call-"| LK["LiveKit room"]
    LK -->|"dispatches agent_name 'voiceops-inbound'"| W["Runtime worker<br/>(worker.py)"]
    W -->|"org/agent from SIP attrs or env VOICEOPS_DEFAULT_*"| W
    W -->|signed HMAC| RC["/internal/agents/runtime-config"]
    W -->|signed HMAC| KS["/internal/knowledge/search"]
    RC --> CP["Control plane API"]
    KS --> CP
    CP --> DB[("DB: orgs, agents,<br/>agent_versions, KBs,<br/>documents, chunks")]
```

Key facts about today's flow that the demo must respect:

- The worker registers with `agent_name="voiceops-inbound"`, which in LiveKit means **explicit
  dispatch** — the agent only joins a room when something explicitly dispatches it. Today that
  "something" is the **SIP dispatch rule** (`scripts/setup_sip_trunk.py`).
- The worker learns *which tenant/agent* it is serving from **SIP participant attributes**
  (`voiceops.org`, `voiceops.agent`) or, when there is no SIP caller (console/dev), from **env vars**
  (`VOICEOPS_DEFAULT_ORG`, `VOICEOPS_DEFAULT_AGENT`, `VOICEOPS_KB_ID`).
- The control plane API has **no LiveKit dependency at all** today — `LIVEKIT_*` credentials live
  only in the runtime.

### New demo flow (net-new pieces highlighted)

```mermaid
flowchart TB
    subgraph Browser["Guest browser (no login)"]
      Form["Demo form #/demo<br/>(category fields)"]
      JS["livekit-client join<br/>(WebRTC mic/audio)"]
    end

    subgraph API["Control plane API"]
      DR["POST /v1/demos (public) -- NET-NEW"]
      DT["POST /v1/demos/{id}/call-token (public) -- NET-NEW"]
      SVC["DemoProvisioningService -- NET-NEW"]
      LKD["livekit_dispatch: mint token +<br/>explicit agent dispatch -- NET-NEW"]
      ING["ingest_document (reused)"]
      INT["/internal/* signed endpoints (reused)"]
    end

    Form -->|name + categories + optional email| DR
    DR --> RL{"IP rate limit 5/h<br/>+ body cap 1MiB<br/>+ validation"}
    RL -->|ok| SVC
    SVC -->|"create org(is_demo), agent+live version, KB"| DB[("DB")]
    SVC --> ING --> DB
    SVC --> DS[("demo_sessions<br/>-- NET-NEW")]
    DR -->|demo_session_id + ready| Form

    Form -->|Start call| DT --> LKD
    LKD -->|AccessToken room-scoped| JS
    LKD -->|"dispatch 'voiceops-inbound', metadata=org/agent/KB -- NET-NEW"| LKROOM["LiveKit room<br/>voiceops-demo-{session}"]
    JS <-->|WebRTC audio| LKROOM
    LKROOM --> W["Runtime worker<br/>(reads ctx.job.metadata -- NET-NEW,<br/>300s cap -- NET-NEW)"]
    W -->|signed HMAC| INT --> DB
```

### How the demo's org/agent/KB reach the worker (the crux)

Today the worker gets identity from SIP attributes or env. A browser WebRTC call has **neither**.
The design passes identity through **LiveKit agent-dispatch metadata**:

1. When the Guest starts a call, the control plane calls the LiveKit **AgentDispatchService** to
   create an explicit dispatch of `voiceops-inbound` into the demo room, with a small JSON
   `metadata` payload `{"organization_id","agent_id","knowledge_base_id"}`.
2. The worker reads `ctx.job.metadata` at entrypoint (net-new branch), parses that JSON, and uses it
   exactly like it uses SIP attributes today. From there everything is unchanged: it calls the
   signed `/internal/agents/runtime-config` and `/internal/knowledge/search` endpoints (Req 5.3).

```mermaid
sequenceDiagram
    participant B as Browser (Guest)
    participant A as API /v1/demos/{id}/call-token
    participant L as LiveKit
    participant W as Runtime worker

    B->>A: POST call-token (opaque demo id)
    A->>A: check session ready + not expired + rate limit
    A->>L: create_dispatch(room, agent='voiceops-inbound', metadata={org,agent,kb})
    A->>A: mint AccessToken (grants: join ONLY this room, canPublish/Subscribe)
    A-->>B: { ws_url, token, room, expires_in }
    B->>L: connect(ws_url, token)  (WebRTC)
    L->>W: dispatch job (ctx.job.metadata = {org,agent,kb})
    W->>W: parse metadata → org/agent/kb  (NET-NEW branch)
    W->>A: signed /internal/agents/runtime-config (org, agent)
    W->>A: signed /internal/knowledge/search (org, kb, query)
    W-->>B: disclosure first, then answers from the demo KB
```

### Design principle: the demo is "just another tenant"

The single most important isolation decision: **each demo gets its own `Organization`**. Every
resource the demo touches (agent, agent version, knowledge base, documents, chunks, calls, audit)
already carries `organization_id` and is filtered by it everywhere in the codebase (the platform's
existing tenant boundary, backed by Postgres RLS via `set_tenant_context`). By making a demo a
distinct org, the demo inherits all existing tenant isolation for free (Req 8) and cleanup is a
scoped delete by `organization_id` (Req 9).

## Components and Interfaces

### 1. Public demo API — `app/routers/demo.py` (NET-NEW)

A new router mounted **without** authentication. Unlike every other tenant router, it does **not**
depend on `get_principal`; there is no bearer token. The `organization_id` is always created
server-side and returned to the Guest as part of an opaque demo-session id — it is never accepted
from the client (mirrors the codebase rule in `deps.py`).

#### `POST /v1/demos` — create a demo (public)

Request body:

```json
{
  "business_name": "Apex Dental Clinic",
  "categories": {
    "hours": "We are open Monday to Saturday, 9 AM to 8 PM...",
    "services": "General dentistry, root canal, implants...",
    "pricing": "Consultation INR 300...",
    "insurance": "We accept Star Health...",
    "policies": "Please arrive 10 minutes early...",
    "staff": "Dr. Priya Sharma, lead dentist...",
    "location": "3rd floor, Kondapur Main Road, Hyderabad...",
    "emergency": "For emergencies call...",
    "faq": "No referral needed..."
  },
  "language": "en-IN",
  "voice": "anushka",
  "greeting": "Thanks for calling Apex Dental, how can I help?",
  "contact_email": "prospect@example.com"
}
```

- `business_name` — required, 1–200 chars (Req 2.1, 2.4).
- `categories` — object keyed by the `DOC_TEMPLATES` category names. **At least one** non-empty
  category is required and acts as the "Business_Information" (Req 2.2). The **sum** of category
  text is capped at 20000 chars (Req 2.5). Unknown keys are rejected.
- `language`, `voice`, `greeting` — optional; documented defaults applied when omitted (Req 1.3, 1.4):
  `language="en-IN"`, `voice="anushka"`, `greeting=None` (agent uses its standard opening).
- `contact_email` — optional (Q4 decision); when present, adds a per-email rate-limit key and is
  stored for follow-up.

Response `201`:

```json
{
  "demo_session_id": "d5f...opaque",
  "status": "ready",
  "expires_at": "2026-09-02T10:00:00Z",
  "documents": [
    {"category": "hours", "status": "ready", "chunk_count": 2},
    {"category": "services", "status": "ready", "chunk_count": 3}
  ]
}
```

Behavior and error responses:

| Condition | Status | Detail |
| --- | --- | --- |
| Missing name or all categories empty | `400` | descriptive (Req 2.3) |
| Name > 200 or total info > 20000 | `400` | descriptive (Req 2.6) |
| IP over 5/hour (or per-email limit) | `429` | rate limited (Req 7.1, 7.2) |
| Body over 1 MiB | `413` | handled by existing `SecurityMiddleware` (Req 7.4) |
| Zero chunks produced across all docs | `200` with `status: "failed"` | not-ready + reason (Req 4.5, 11.2) |
| Provisioned OK | `201` `status: "ready"` | (Req 3.5) |

Every call writes an `AuditLog` row with `action="demo.create"`, `outcome`, and `source_ip`
(Req 7.3), reusing `record_audit`.

#### `GET /v1/demos/{demo_session_id}` — status (public)

Returns the current `status` (`provisioning` | `ready` | `failed` | `expired`), `expires_at`, and
per-document readiness. Lookup is by the **opaque session id only**; an id that does not exist, or a
resource belonging to a different demo org, yields `404` (Req 8.2). No cross-demo data is ever
returned.

#### `POST /v1/demos/{demo_session_id}/call-token` — start a call (public, NET-NEW transport)

- Rejects with `409` if the session is not `ready` (Req 5.4), or `404`/`410` if unknown/expired.
- Rate-limited per IP (reuses the limiter) so token minting can't be abused.
- On success: creates the LiveKit agent dispatch and mints the room-scoped access token (see §4).

Response `200`:

```json
{
  "ws_url": "wss://voiceops-xxxx.livekit.cloud",
  "token": "<jwt minted by livekit-api>",
  "room": "voiceops-demo-d5f...",
  "expires_in_seconds": 300,
  "max_call_seconds": 300
}
```

#### `POST /v1/demos/{demo_session_id}/claim` — convert to a full account (Req 12)

Associates the demo's org with a newly-registered account (owner membership) and **cancels expiry**
(`expires_at = NULL`, `status="claimed"`) so cleanup skips it (Req 12.1, 12.2). Reuses signup logic.

#### `DELETE /v1/demos/{demo_session_id}` — guest-requested deletion (Req 10.3)

Deletes the demo org's agent, KB, documents, chunks, and any recordings (scoped delete), then marks
the session `deleted`.

### 2. Demo provisioning service — `app/services/demo_service.py` (NET-NEW)

This is the seed script (`seed_demo_clinic.py`) generalized into a service that runs **without a
principal**. It performs one transactional provisioning pass (Req 3):

```
provision_demo(db, *, business_name, categories, language, voice, greeting, contact_email, source_ip) -> DemoSession
  1. Create Organization(name=business_name, is_demo=True, status=active)          # own tenant (Req 8.1)
  2. Create Agent(org, name="{business_name} Demo Receptionist", status=active)
  3. Create KnowledgeBase(org, agent_id=agent.id, name="{business_name} Demo KB")
  4. For each non-empty category: create Document(category=<cat>) and
     ingest_document(db, doc, text)                                                # reused pipeline (Req 4.1, 4.2)
  5. If total indexed chunks == 0 across all docs: mark session failed (Req 4.5)
  6. Create AgentVersion(prompt, voice_config_json, model_config_json,
        rules_json={tool_names:["lookup_clinic_info"...], knowledge_base_id})       # (Req 3.2)
  7. agent.current_version_id = version.id                                          # (Req 3.3) live config
  8. Create DemoSession(org, agent, kb, status, expires_at=now+24h, contact_email)  # (Req 9.1)
  9. record_audit(demo.create, outcome, source_ip)                                  # (Req 7.3)
```

Notes:

- **Knowledge-lookup capability (Req 3.4):** the demo agent's `rules_json.tool_names` includes the
  knowledge-lookup capability, and `knowledge_base_id` points at the demo KB. In the worker,
  `lookup_clinic_info` is attached whenever a KB is resolvable (`rag_client is not None`), so the
  agent can answer from the KB. The five appointment gateway tools are **not** seeded for a demo (no
  external calendar), keeping the demo self-contained.
- **Embedding-provider consistency (Req 4.2, the just-fixed bug):** the service does **not** choose
  an embedder. It calls `ingest_document(...)` with the default embedder, which records
  `KnowledgeBase.embed_provider`/`embed_dim` on first ingest. `retrieve()` then rebuilds that exact
  provider for the query. Because ingest and retrieval share the KB's recorded provider, the
  retrievability round-trip (Req 4.3) holds regardless of the ambient `VOICEOPS_EMBED_PROVIDER`.
- **Performance (Req 3.6):** provisioning is synchronous and inline (like `upload_document` today).
  With the mock provider under nominal load this is well under 15s; with a network embedder the cap
  is a soft target and is covered by the timeout/error path (§Error Handling).
- **Prompt/voice defaults:** reuse the seed script's `PROMPT`, `VOICE_SETTINGS`
  (`{speaker, temperature, pace, pitch, sample_rate}`) and `MODEL_SETTINGS`
  (`{llm_model: "sarvam-105b-conversations"}`), substituting the business name and (when provided)
  the greeting.

### 3. Runtime worker changes — `apps/runtime/voiceops_runtime/worker.py` (NET-NEW, small)

Two additions, both small and additive (no change to the existing SIP/env paths):

**(a) Read identity from dispatch metadata.** In `entrypoint`, after `ctx.connect()`, read
`ctx.job.metadata` (a JSON string set by the control-plane dispatch) and merge it into the existing
resolution order:

```
org/agent/kb precedence:
  SIP participant attributes (voiceops.org / voiceops.agent)   # existing, telephony
  → ctx.job.metadata {organization_id, agent_id, knowledge_base_id}  # NET-NEW, WebRTC demo
  → env VOICEOPS_DEFAULT_ORG / _AGENT / VOICEOPS_KB_ID          # existing, console/dev
```

The rest of the entrypoint is unchanged: it still fetches config via `AgentConfigClient` and
retrieves via `RagClient` over the signed endpoints, and still plays the disclosure first
(`session.say(DISCLOSURE_BY_LANGUAGE[...], allow_interruptions=False)`) — satisfying Req 5.3 and 6.1
with no modification.

**(b) Enforce the 300s demo call cap (Req 9.2).** When the dispatch metadata marks the job as a demo
(e.g. `metadata.demo = true` or presence of a `max_call_seconds`), schedule a hard stop:

```python
max_secs = int(meta.get("max_call_seconds") or 0)
if max_secs > 0:
    async def _cap():
        await asyncio.sleep(max_secs)
        await ctx.delete_room()      # ends the call; triggers existing shutdown/metering
    ctx.create_task(_cap())          # cancelled naturally if the caller hangs up first
```

This reuses the existing room-deletion path the `end_call` tool already uses, so metering, transcript,
and `call.ended` events fire exactly as they do today.

### 4. LiveKit token minting + room + dispatch — `app/livekit_dispatch.py` (NET-NEW — largest surface)

This is the only genuinely new capability in the control plane. **The API has no LiveKit dependency
today**, so this component adds one and isolates all LiveKit specifics behind a thin, testable seam
(mirroring how the runtime isolates LiveKit behind `LiveKitControlClient`).

New dependency: `livekit-api` (server SDK) added to `apps/api/pyproject.toml`.

New settings (in `app/config.py`, `APP_`-prefixed, from env/Secrets Manager):

```
livekit_url: str | None            # wss://<project>.livekit.cloud
livekit_api_key: str | None
livekit_api_secret: str | None
demo_agent_name: str = "voiceops-inbound"   # must match WorkerOptions(agent_name=...)
demo_max_call_seconds: int = 300
demo_token_ttl_seconds: int = 300
```

Interface:

```python
@dataclass
class DemoCallGrant:
    ws_url: str
    token: str
    room: str
    expires_in_seconds: int
    max_call_seconds: int

class LiveKitDemoDispatcher(Protocol):
    def start_demo_call(self, *, organization_id: str, agent_id: str,
                        knowledge_base_id: str, demo_session_id: str) -> DemoCallGrant: ...
```

Real implementation responsibilities:

1. **Room name** — deterministic and demo-scoped: `f"voiceops-demo-{demo_session_id}"`. (Parallels
   the SIP path's `voiceops-call-{call_id}` naming.) One room per demo session.
2. **Explicit agent dispatch** — call `AgentDispatchService.create_dispatch(room, agent_name, metadata)`
   where `metadata = json({"organization_id","agent_id","knowledge_base_id","demo": true,
   "max_call_seconds": 300})`. This is the browser-flow equivalent of the SIP dispatch rule and is
   what carries identity to the worker.
3. **Access token** — build a LiveKit `AccessToken` with `VideoGrants(room_join=True, room=<room>,
   can_publish=True, can_subscribe=True)` and a short TTL (`demo_token_ttl_seconds`). The grant is
   scoped to **exactly this one room** so a leaked token cannot join any other room.
4. Return `DemoCallGrant`.

A fake implementing the protocol drives unit tests; the real client is constructed lazily so
importing the module never requires the SDK or live credentials (same lazy pattern as the runtime's
`_RealLiveKitClient`). When LiveKit is not configured, `call-token` returns a `503` and the UI shows
the **console-mode fallback** (see §6).

### 5. CSP / body-cap / networking changes — `app/main.py` (NET-NEW, small but required)

The demo page is served under `/app` (the existing SPA), so it inherits `_CSP_WEB`. Two changes are
required for the browser to reach LiveKit and load the client SDK:

- **`connect-src`** must allow the LiveKit WebSocket origin. Today it is `connect-src 'self'`, which
  blocks `wss://*.livekit.cloud`. Add the configured LiveKit host (and `wss:` for the media
  transport) to `connect-src` for the web surface only.
- **`script-src`** must allow the `livekit-client` bundle. Preferred: **self-host** the
  `livekit-client` UMD bundle under `/app` so no CSP `script-src` change is needed and there is no
  third-party script dependency. Fallback: allow the specific CDN origin.

The **1 MiB body cap already satisfies Req 7.4** (413) — no change needed there; the 20000-char
limit sits far below it and is enforced earlier as a `400`.

### 6. Web UI — `app/web/` (NET-NEW)

- **Public route `#/demo`.** The router in `app.js` currently redirects to `#/login` whenever there
  is no token. Add `demo` (and a post-provision `demo` result view) to the small allowlist of views
  reachable without a token (alongside `login`/`signup`).
- **Demo form.** Renders the business name field plus one textarea per `DOC_TEMPLATES` category,
  reusing the existing `placeholder`/`tip` copy so guidance matches the console. Optional
  language/voice/greeting and optional contact email. Client-side validation blocks empty name and
  all-empty categories (Req 2.1, 2.2) and shows a progress indicator during provisioning (Req 11.1).
- **Start-call panel.** On `ready`, shows a "Start demo call" button. Clicking it calls
  `call-token`, loads `livekit-client`, requests mic permission, connects to the room, and shows a
  live call UI with a visible countdown to the 300s cap and an explicit AI/recording disclosure note.
- **Console-mode fallback (guided).** When LiveKit is not configured (`call-token` → 503), the panel
  shows copy-paste instructions to run the worker locally in console mode with the demo's ids —
  reusing exactly what `seed_demo_clinic.py` already prints:
  `VOICEOPS_DEFAULT_ORG`, `VOICEOPS_DEFAULT_AGENT`, `VOICEOPS_KB_ID`, then
  `python -m voiceops_runtime.worker console`.

### 7. Expiry & cleanup — `app/retention.py` (NET-NEW, small)

Add `purge_expired_demos(db, now=None)` following the existing `purge_expired_*` pattern:

```
for each DemoSession where expires_at IS NOT NULL and expires_at < now and status != 'claimed':
    delete chunks, documents, KB, agent+versions, calls, recordings for that org
    delete the Organization
    mark session 'expired'
return count
```

Wire it into `run_retention(...)` so the existing scheduled retention pass also sweeps demos
(Req 9.3). Claimed sessions (`expires_at = NULL`) are skipped (Req 12.2).

### 8. Billing exclusion (Req 9.4)

Demo orgs are flagged `is_demo = True`. Usage metering / invoicing filters out orgs where
`is_demo` is true, so demo calls never produce `UsageEvent`/`Invoice` rows. (Demo orgs also have no
`Subscription`, which is the other guard.)

## Data Models

### New table: `demo_sessions` (NET-NEW)

The `DemoSession` is the lifecycle record that ties one demo's provisioned resources together and
holds its expiry/cleanup state (the "Demo_Session" glossary entity). The heavy resources
(agent/KB/documents/chunks) live in the existing tables, scoped by the demo's own `organization_id`.

```python
class DemoSessionStatus(StrEnum):
    PROVISIONING = "provisioning"
    READY = "ready"
    FAILED = "failed"
    EXPIRED = "expired"
    CLAIMED = "claimed"
    DELETED = "deleted"

class DemoSession(Base):
    __tablename__ = "demo_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)   # opaque id given to the Guest
    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True, nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agents.id"), nullable=True)
    knowledge_base_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("knowledge_bases.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=DemoSessionStatus.PROVISIONING.value, nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(320), index=True, nullable=True)  # optional (Q4)
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)        # audit / abuse (Req 7.3)
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)  # Req 4.5 / 11.2
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)  # NULL once claimed
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
```

Why a separate table (not just columns on `Organization`): the session carries demo-only lifecycle
fields (expiry, contact email, source IP, failure reason) that do not belong on the general-purpose
`Organization`, and it gives the public API a single opaque handle to look up without exposing
internal org ids.

### Changed table: `organizations` (NET-NEW column)

```python
# add to Organization:
is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
```

Used to (a) exclude demo calls from billing/invoicing (Req 9.4) and (b) let operators identify and
bulk-clean demo tenants. Default `False` keeps every existing org unchanged.

### Reused tables (no schema change)

- `Agent`, `AgentVersion` — the demo agent + its live version carry the config exactly as a normal
  agent does (`prompt`, `voice_config_json`, `model_config_json`, `rules_json = {tool_names,
  knowledge_base_id}`). The worker resolves it through the unchanged runtime-config path.
- `KnowledgeBase` — including `embed_provider`/`embed_dim` (migration `0012`), which is what makes
  the retrievability round-trip reliable.
- `Document` — including `category` (migration `0011`); one document per provided category, tagged
  with that category so the demo mirrors the console's document model.
- `DocumentChunk`, `Call`, `CallEvent`, `AuditLog`, `Recording` — used as-is, all `organization_id`-scoped.

### Migration `0013_demo_sessions` (NET-NEW)

`down_revision = "0012_kb_embed_provider"`. Uses the established `op.batch_alter_table` /
`op.create_table` style (see `0011`, `0012`). It:

1. Creates the `demo_sessions` table with the columns above and indexes on `organization_id`,
   `contact_email`, `expires_at`, `created_at`.
2. Adds `organizations.is_demo` (`Boolean`, `nullable=False`, `server_default=false`).

```python
def upgrade() -> None:
    op.create_table(
        "demo_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id"), nullable=False, index=True),
        sa.Column("agent_id", sa.String(36), sa.ForeignKey("agents.id"), nullable=True),
        sa.Column("knowledge_base_id", sa.String(36), sa.ForeignKey("knowledge_bases.id"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="provisioning"),
        sa.Column("contact_email", sa.String(320), nullable=True, index=True),
        sa.Column("source_ip", sa.String(64), nullable=True),
        sa.Column("failure_reason", sa.String(500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()))

def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_column("is_demo")
    op.drop_table("demo_sessions")
```

### New Pydantic schemas — `app/schemas.py` (NET-NEW)

```
DemoCategories          # object of optional category → text (DOC_TEMPLATES keys)
DemoCreateRequest       # business_name, categories, language?, voice?, greeting?, contact_email?
DemoDocumentOut         # category, status, chunk_count
DemoSessionOut          # demo_session_id, status, expires_at, documents[], failure_reason?
DemoCallTokenOut        # ws_url, token, room, expires_in_seconds, max_call_seconds
DemoClaimRequest        # email, password  (reuses signup semantics)
```

`DemoCreateRequest` enforces the field-level limits with pydantic (`business_name` max 200; a
validator sums category lengths and rejects > 20000; unknown category keys rejected), so most of
Req 2 is enforced declaratively before any provisioning work.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a
system — essentially, a formal statement about what the system should do. Properties serve as the
bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Redundancy elimination (property reflection)

The prework identified many testable criteria. Before finalizing, redundant ones were consolidated
so each property below carries unique validation value:

- **Ingestion (4.1, 4.2, 4.3, 4.4)** collapse into **one** retrievability round-trip: it can only
  pass if info was ingested into ≥1 indexed document (4.1, 4.4) using the KB's recorded provider
  (4.2), and it directly asserts the round-trip (4.3).
- **Provisioning (3.1, 3.2, 3.3, 3.4)** and the greeting-persistence half of **6.5** collapse into
  one "runtime-resolvable, KB-enabled demo agent" property — they all describe the same provisioned
  artifact viewed through the resolution path.
- **Cleanup (9.3, 10.2, 10.3)** collapse into one deletion round-trip; scheduled expiry and
  on-request deletion exercise the same scoped-delete invariant.
- **Rate limit (7.1, 7.2)** are the admit/reject halves of one property.
- **Not-ready blocks call (5.4)** and the "not presented as ready" half of **11.2** are one property;
  the zero-chunk half of 11.2 is covered by the failure property (P2).
- UI-only criteria (1.2, 1.3, 2.1, 2.2, 11.1), performance (3.6), reused body-cap (7.4), and
  runtime/LLM behaviors (5.3, 6.1–6.4, 11.3) are **not** property-based tests — see the Testing
  Strategy for how each is covered (example, integration, snapshot, or reused test).

### Property 1: Knowledge round-trip with provider-consistent retrieval

*For any* business information that produces at least one indexed chunk, after provisioning a demo
from it, a retrieval query built from that same information returns at least one chunk from the
demo's knowledge base — and the provider used to embed the query is the one recorded on the
knowledge base at ingest time (so no dimension mismatch can occur), regardless of the ambient
`VOICEOPS_EMBED_PROVIDER`.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4**

### Property 2: Zero-chunk provisioning fails safe

*For any* business information that produces zero indexed chunks after cleaning across all provided
categories, the resulting demo session is marked not-ready (failed) with a reported reason, and is
never presented as ready.

**Validates: Requirements 4.5, 11.2**

### Property 3: Provisioned demo agent is runtime-resolvable and knowledge-enabled

*For any* valid demo form, provisioning creates a demo session whose organization, agent, and
knowledge base are linked such that resolving the agent's live configuration (via the same path the
runtime uses) returns a prompt, voice settings, model settings, the knowledge-lookup capability
enabled, and a non-null knowledge base id equal to the session's knowledge base; and when a greeting
was provided, the resolved configuration carries that greeting.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 6.5**

### Property 4: Documented defaults for omitted optional fields

*For any* valid demo form with an arbitrary subset of the optional fields (language, voice, greeting)
omitted, the provisioned demo configuration carries the documented default for each omitted field
and the supplied value for each provided field.

**Validates: Requirements 1.4**

### Property 5: Input validation rejects missing or over-limit inputs

*For any* demo creation request that is missing the business name, has all business-information
categories empty, has a business name longer than 200 characters, or has total business information
longer than 20000 characters, the create endpoint rejects it with a 400 status; and *for any*
within-limits request with a name and at least one non-empty category, the request is not rejected
for validation reasons.

**Validates: Requirements 2.3, 2.4, 2.5, 2.6**

### Property 6: Per-session tenant isolation of demo resources

*For any* set of provisioned demo sessions, every agent, knowledge base, document, and chunk created
for a session carries that session's own organization identifier, and no two distinct sessions share
an organization, agent, or knowledge base identifier.

**Validates: Requirements 8.1**

### Property 7: Cross-demo resource access is not found

*For any* two distinct demo sessions, referencing one session's resource through the other session's
identifier (or any organization other than the owning one) results in a 404 status.

**Validates: Requirements 8.2**

### Property 8: Retrieval is strictly tenant and knowledge-base scoped

*For any* retrieval query against a demo's knowledge base while other demos' knowledge bases exist,
every returned chunk belongs to the requested organization and the requested knowledge base.

**Validates: Requirements 8.3**

### Property 9: IP rate limit caps demo creation

*For any* sequence of N demo creation requests originating from a single client IP within one hour,
at most 5 are admitted and every subsequent request is rejected with a 429 status.

**Validates: Requirements 7.1, 7.2**

### Property 10: Every creation attempt is audited

*For any* demo creation attempt, whether it succeeds or fails, exactly one audit record is written
carrying the outcome and the request's source IP address.

**Validates: Requirements 7.3**

### Property 11: Expiry assigned within 24 hours

*For any* created demo session, an expiry time is set that is strictly after creation and no later
than 24 hours after creation.

**Validates: Requirements 9.1**

### Property 12: Expiry and deletion remove all demo data (cleanup round-trip)

*For any* demo session, after it is purged at expiry or deleted on request, no agent, agent version,
knowledge base, document, chunk, or recording belonging to that session's organization remains.

**Validates: Requirements 9.3, 10.2, 10.3**

### Property 13: Claimed demos survive cleanup

*For any* demo session that has been claimed (converted to a registered account), its expiry is
cleared and a cleanup pass leaves all of its resources intact.

**Validates: Requirements 12.2**

### Property 14: Demo calls are excluded from billing

*For any* demo organization, generating usage and invoices produces no billing records attributable
to that organization.

**Validates: Requirements 9.4**

### Property 15: The demo call grant carries session identity and the duration cap

*For any* ready demo session, starting a call produces a dispatch/grant whose metadata carries
exactly that session's organization, agent, and knowledge base identifiers and a maximum call
duration of 300 seconds.

**Validates: Requirements 5.2, 9.2**

### Property 16: A non-ready session cannot start a call

*For any* demo session not in the ready state (provisioning, failed, expired, deleted), the
start-call endpoint refuses to issue a call grant and returns the blocking reason.

**Validates: Requirements 5.4, 11.2**

## Error Handling

The demo flow spans a public API, a provisioning transaction, an external real-time service
(LiveKit), and a background sweep. Each has a defined failure mode.

### Validation and request errors (create)

| Failure | Response | Notes |
| --- | --- | --- |
| Missing name / all categories empty | `400` | Enforced by pydantic + a service guard (Req 2.3) |
| Name > 200 or total info > 20000 | `400` | pydantic field/validator (Req 2.6) |
| Unknown category key | `400` | Only `DOC_TEMPLATES` keys accepted |
| Body > 1 MiB | `413` | Existing `SecurityMiddleware` (Req 7.4) |
| IP over 5/hour (or per-email limit) | `429` | Reused limiter (Req 7.2) |

All create attempts — including the 400/429 rejections — are audited with `outcome` and `source_ip`
(Req 7.3). Rate-limit rejections are audited as `outcome="denied"`.

### Provisioning failures

Provisioning runs as **one transaction**. Partial failure must never leave a half-built demo the
Guest could try to call:

- **Zero indexed chunks** (all info was whitespace/punctuation after cleaning, or every document
  errored): the session is committed with `status="failed"` and a `failure_reason`; the response is
  `200` with `status:"failed"` and the Guest is told the demo is not usable (Req 4.5, 11.2). No call
  can be started (Property 16).
- **Embedding-provider mismatch mid-ingest** (e.g. a network embedder configured inconsistently):
  `ingest_document` already fails that document to `ERROR` **without** deleting prior chunks (the
  just-fixed bug behavior). If the net result is zero chunks, the session is `failed` as above.
- **Embedding backend unavailable / slow** (network embedder timeout): the offending document is
  recorded `ERROR`; if no document indexes, the session is `failed` with a clear reason rather than
  hanging. This is also the pressure-relief for the 15s target (Req 3.6): a slow backend yields a
  reported failure, not an unbounded wait.
- **Unexpected exception**: the transaction rolls back; no `Organization`/`DemoSession` is left
  behind; the response is `500` with a generic message (no internals leaked). The audit row records
  the failure.

### Start-call failures

| Failure | Response | Notes |
| --- | --- | --- |
| Session not found / belongs to another demo | `404` | No existence leak (Req 8.2, Property 7) |
| Session not ready (provisioning/failed) | `409` | Reason surfaced (Req 5.4, Property 16) |
| Session expired | `410` | Guest told to create a new demo |
| LiveKit not configured | `503` | UI shows console-mode fallback (§Web UI) |
| LiveKit dispatch/mint error | `502` | Transient; Guest may retry; logged |

### Runtime / in-call failures (reused behavior)

- **Retrieval returns nothing** for a caller question → the worker's `lookup_clinic_info` already
  returns an "offer to take a message / transfer" instruction, so the agent does not invent an
  answer (Req 11.3) — unchanged.
- **`EmbeddingDimensionMismatch`** during a demo lookup is caught by the worker's existing
  `try/except` around `lookup_clinic_info`, keeping the call alive. For a freshly provisioned demo
  this cannot occur (ingest and retrieval share the KB's recorded provider — Property 1).
- **300s cap reached** → the cap task deletes the room, which triggers the existing shutdown path
  (metering + `call.ended`). A caller hang-up before 300s cancels the task naturally.
- **Telemetry/config fetch failure** → the worker's existing best-effort `try/except` blocks keep
  the call running on env/defaults; for a demo the dispatch metadata still carries identity.

### Cleanup failures

`purge_expired_demos` deletes per session in its own unit of work; a failure on one session is
logged and does not abort the sweep (other expired demos are still purged). Because deletion is a
scoped delete by `organization_id`, a partially-deleted session is safely re-swept on the next pass
(idempotent).

## Security Considerations

This feature deliberately introduces the platform's **first unauthenticated, resource-creating,
externally reachable endpoint**. That is a significant change to the threat surface and is called out
explicitly here (Assumption A1 in the requirements).

### The public unauthenticated endpoint — threat model and controls

| Threat | Control | Source |
| --- | --- | --- |
| **Client forges/controls tenant** | `organization_id` is **always** created server-side and never read from the request; the Guest only ever receives an opaque `demo_session_id`. This preserves the codebase invariant that org identity is never client-supplied (`deps.py`). | NET-NEW router, reused rule |
| **Resource-exhaustion via mass demo creation** | Per-IP rate limit, default **5/hour** (`make_rate_limiter`, sliding window); optional per-`contact_email` limit when provided. | Reused `ratelimit.py` (Req 7.1/7.2) |
| **Oversized-payload DoS** | 1 MiB body cap → `413` before parsing; 20000-char info cap → `400`. | Reused `main.py` middleware (Req 7.4) |
| **No audit trail for abuse** | Every create attempt (success/failure/denied) writes an `AuditLog` with `source_ip` + outcome. | Reused `audit.py` (Req 7.3) |
| **Cross-demo data access** | Each demo is its own org; all reads/actions are org-scoped; cross-org reference → `404`. | Reused tenant scoping (Req 8, Properties 6–8) |
| **Cost blow-up from long / many calls** | 300s hard call cap; 24h demo expiry + cleanup; **no PSTN egress** (browser WebRTC only — no phone number assigned), so there is no toll-fraud dialing vector; demos excluded from billing. | NET-NEW cap + reused expiry (Req 9) |
| **Unbounded demo data growth** | 24h expiry sweep deletes all demo data (Property 12). | NET-NEW `purge_expired_demos` |

### LiveKit token — least privilege

The minted `AccessToken` is the most sensitive new artifact. It is constrained to:

- **One room only** — `VideoGrants(room_join=True, room="voiceops-demo-{session}")`. A leaked token
  cannot join any other room or the SIP/telephony rooms.
- **Short TTL** — `demo_token_ttl_seconds` (default 300s) so a captured token expires quickly.
- **Issued only for a ready, non-expired session**, behind the same per-IP rate limiter, so token
  minting cannot itself be used to exhaust LiveKit resources.
- **No admin/room-management grants** — publish/subscribe audio only.

The `LIVEKIT_API_KEY`/`SECRET` live only in server config (Secrets Manager in deployed
environments), never sent to the browser — only the derived per-room token is.

### Content Security Policy changes (required, reviewed)

- `connect-src` for the web surface must be widened from `'self'` to also allow the configured
  LiveKit WebSocket origin (`wss://<project>.livekit.cloud`). This is scoped to the specific host,
  not a wildcard.
- The `livekit-client` script is **self-hosted** under `/app` so `script-src` does not need a new
  third-party origin (avoids a supply-chain dependency in the browser). If a CDN is used instead,
  pin the specific origin and version.

These are the only relaxations; the strict `_CSP_STRICT` for API/JSON responses is unchanged.

### Privacy

- Demo call recording is **off by default**; enabling it requires explicit Guest consent (Req 10.1).
- All demo data is subject to the retention/erasure path and can be deleted on request (Req 10.2,
  10.3). Optional `contact_email` is the only PII stored and is removed with the session.
- Disclosure is spoken first on every demo call (reused worker behavior, Req 6.1).

### Signed internal channel (unchanged, reused)

The worker still reaches the control plane only through the HMAC-signed `/internal/*` endpoints.
The demo does not widen that surface: dispatch metadata carries only ids, and the worker uses them
exactly as it uses SIP attributes today, with the same signed calls.

## Testing Strategy

The project uses **pytest** with an in-memory SQLite database (`apps/api/tests/conftest.py`,
`TestClient` + `signup()` helper). Property-based tests are **net-new** for this repo, so the design
introduces a property-testing library rather than hand-rolling generators.

### Dual approach

- **Unit / example tests** — specific happy paths, boundaries, and error branches.
- **Property tests** — the 16 universal properties above, across generated inputs.
- **Integration tests** — the parts that cross into LiveKit/the worker (kept to 1–3 representative
  examples, not property tests).

### Property-based testing library and configuration

- **Library:** [Hypothesis](https://hypothesis.readthedocs.io/) for Python — added to the API's
  `dev` dependencies in `pyproject.toml`. Do **not** hand-roll property testing.
- **Iterations:** each property test runs **at least 100 examples**
  (`@settings(max_examples=100)`).
- **Traceability tag:** every property test carries a comment in the form
  `# Feature: instant-demo-call-setup, Property {n}: {property text}`.
- **Generators:** business-info text (including whitespace-only, punctuation-only, multilingual, and
  long strings up to the cap), category subsets, optional-field subsets, IP strings, and small sets
  of concurrently-provisioned demos. Provisioning/retrieval tests use the **mock** embedding provider
  (offline, deterministic, dim 96) so 100+ iterations are cheap — the `local`/`gemini` providers are
  only ever constructed, never invoked (mirroring `test_knowledge_embedding_binding.py`).

### Property test mapping

| Property | What the test does | Notes |
| --- | --- | --- |
| P1 Knowledge round-trip | Generate info → provision → query with drawn text → assert ≥1 scoped chunk; assert KB `embed_provider` == retrieval provider | Force ambient `VOICEOPS_EMBED_PROVIDER` to differ to prove provider binding |
| P2 Zero-chunk fail-safe | Generate whitespace/punctuation-only info → provision → assert `status="failed"` | |
| P3 Resolvable KB-enabled agent | Generate valid form → provision → resolve config → assert prompt/voice/model/tool+kb/greeting | Uses `resolve_live_version`/internal runtime-config |
| P4 Defaults | Omit random optional subset → assert defaults applied | |
| P5 Validation | Generate missing/over-limit + valid inputs → assert 400 vs accepted | Boundaries at 200 / 20000 |
| P6 Tenant isolation | Provision N demos → assert every resource carries its org; ids disjoint | |
| P7 Cross-demo 404 | Two demos → cross-reference ids → assert 404 | |
| P8 Retrieval scoping | Multiple demo KBs → query one → assert all hits match requested org+kb | Reuses `retrieve()` |
| P9 Rate limit | N creates from one IP → assert ≤5 admitted, rest 429 | Reset limiter per test (as existing tests do) |
| P10 Audit | Any create attempt → assert one audit row with outcome + source_ip | Inspect audit via `app.state.session_factory` |
| P11 Expiry ≤ 24h | Any create → assert 0 < expires_at − created_at ≤ 24h | |
| P12 Cleanup round-trip | Provision → force-expire/delete → purge → assert no org resources remain | |
| P13 Claimed survives | Provision → claim → purge → assert intact and `expires_at is None` | |
| P14 Billing exclusion | Demo org → run usage/invoice generation → assert no billing rows | `is_demo` filter |
| P15 Grant carries ids + cap | Ready demo → start call (fake dispatcher) → assert metadata ids + `max_call_seconds==300` | Fake `LiveKitDemoDispatcher` |
| P16 Not-ready blocks call | Non-ready session → call-token → assert refused with reason | |

### Example / integration / other coverage (non-PBT)

- **Examples:** public reachability (1.1), happy-path create shape (3.5), body cap 413 (7.4),
  console-fallback 503 shape (5.1), claim happy path (12.1), recording-off default + consent (10.1).
- **Snapshot / DOM:** demo form renders required + optional fields and shows a progress state
  (1.2, 1.3, 11.1); client-side empty-field blocking (2.1, 2.2).
- **Integration (1–3 examples, mocked/fake LiveKit where possible):** dispatch metadata reaches the
  worker and it resolves config via the signed endpoints (5.3); disclosure-first ordering (6.1);
  empty-retrieval "offer a message" branch (11.3); 300s cap task ends the call (9.2 enforcement) —
  these reuse the runtime's existing test patterns (`apps/runtime/tests`).
- **Performance (3.6):** one timed smoke with the mock provider under a generous bound; the true
  15s SLO is a load-test concern, not a unit assertion.

### Regression guard for the just-fixed bug

Property 1 is the standing guard that a demo's KB is always retrievable: it fails loudly if any
future change reintroduces ingest/retrieve provider drift, complementing the existing
`test_knowledge_embedding_binding.py` and `test_knowledge_provider_mismatch_bug.py` suites.
