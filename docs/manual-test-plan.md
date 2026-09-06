# VoiceOps — Manual Test Plan

A layer-by-layer guide for manually testing the whole application by hand, from
starting the services to exercising every screen and the live voice path.

Simply put: the automated suite (189 tests) proves the code is correct in
isolation. This document is how a **human** confirms the running product behaves
correctly end to end, one layer at a time.

---

## 1. How to use this document

- Work top to bottom. Each layer builds on the previous one.
- Every step has an **Action** (what you do) and an **Expected** (what you should
  see). If Expected does not happen, stop and note it.
- `✅` marks the pass condition for a layer.
- Commands are **Windows PowerShell** (this repo's dev environment). Use `;` to
  chain, `$env:NAME="value"` for environment variables.

---

## 2. The system at a glance

You are testing two independent processes that talk over signed HTTP.

```
   Browser (SPA at /app)
        |
        v
  Control Plane  ......  the system of record
  (FastAPI :8000)        auth, agents, tools, calls, billing, DB
        ^
        | signed events (/internal/events) + signed tool calls
        |
  Runtime Worker
  (LiveKit voice agent)  live call: STT -> LLM -> TTS, tools, recording
```

- **Control plane** — always required. Serves the API *and* the web console.
- **Runtime worker** — only needed for Layer 10 (the live voice path). Everything
  else is testable with the control plane alone.

---

## 3. Prerequisites and starting the services

### 3.1 Start the control plane (required for all layers)

Two options. Option A is the fastest and is what has been verified end to end.

**Option A — SQLite quick start (no Docker, pre-seeded demo data)**

```powershell
cd apps/api
$env:APP_DATABASE_URL="sqlite:///voiceops_dev.db"
$env:APP_ENVIRONMENT="local"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

- Uses the checked-in `apps/api/voiceops_dev.db`, which already contains an
  **APEX** demo workspace, a **Receptionist** agent, and the three appointment
  tools (`check_availability`, `reschedule_appointment`, `cancel_appointment`).
- Good for functional UI + API testing. Note: SQLite does **not** enforce
  Postgres Row-Level Security, so use Option B when you specifically want to test
  tenant-isolation-at-the-database guarantees.

**Option B — Docker Postgres (full production-like security, real RLS)**

Follow `docs/setup_guide.md` (docker compose up, `alembic upgrade head`, then
`uvicorn app.main:app --reload`). Use this when testing RLS/tenant isolation.

### 3.2 Open the console

Open **http://localhost:8000/app/** in a browser.
(`http://localhost:8000/dashboard` redirects here; API docs are at `/docs`.)

✅ You see the VoiceOps sign-in screen. The API docs at `/docs` list all routers
(auth, agents, calls, tools, knowledge, billing, members, compliance, ...).

### 3.3 (Layer 10 only) Start the runtime worker

Needed only for the live voice console. Requires `SARVAM_API_KEY` in
`apps/runtime/.env`.

```powershell
cd apps/runtime
$env:CONTROL_PLANE_URL="http://localhost:8000"
$env:VOICEOPS_DEFAULT_ORG="732f31bc-f4dc-426e-acec-03c33a76d25b"      # APEX demo org
$env:VOICEOPS_DEFAULT_AGENT="f8c8150b-62ab-44b8-84ac-8a2a4fde829f"   # APEX Receptionist
# Optional grounded RAG: $env:VOICEOPS_KB_ID="<knowledge-base-id>"
# Optional recording:    $env:VOICEOPS_RECORDINGS_DIR="C:\Users\ksris\Documents\voiceops\apps\api\recordings"
.\.venv\Scripts\python.exe -m voiceops_runtime.worker console
```

- `console` uses your local **mic + speakers** — no phone number and no LiveKit
  Cloud account required.
- The worker and control plane must share the same `APP_INTERNAL_EVENT_SECRET`
  (both default to the local dev secret, so no action needed for Option A).

> This step cannot be run headlessly — it needs a microphone and a Sarvam key,
> so **you** must run it on your machine. See Layer 10 for what to say and check.

---

## 4. Test layers

### Layer 0 — Smoke / health

| # | Action | Expected |
|---|--------|----------|
| 0.1 | Visit `http://localhost:8000/health` (or `/healthz`) | JSON status ok |
| 0.2 | Visit `http://localhost:8000/app/` | Sign-in screen renders, no console errors |
| 0.3 | Visit `http://localhost:8000/docs` | Swagger UI lists all endpoints |

✅ All three respond; the SPA loads its stylesheet and shows the tagline panel.

---

### Layer 1 — Auth and tenancy

The org (`organization_id`) always comes from the logged-in principal, never from
the client. Creating a workspace gives you an isolated tenant.

| # | Action | Expected |
|---|--------|----------|
| 1.1 | Click **Create your workspace**, fill workspace name + email + password (min 8), submit | Redirected to **Overview**; you are the `owner` |
| 1.2 | Note the empty state | "No calls yet" guidance, not misleading zeros |
| 1.3 | Refresh the page | Still logged in (token persisted in the browser) |
| 1.4 | Sign out, then sign back in with the same credentials | Land on Overview again |
| 1.5 | Open a private window, hit `#/overview` without logging in | Bounced to the login screen |

✅ You can sign up, sign in, stay signed in across refresh, and cannot reach app
views while logged out.

---

### Layer 2 — Agents and the Configure tab

This is the heart of "configurable agent" behavior. The Configure tab writes the
exact config the runtime worker reads at call time.

| # | Action | Expected |
|---|--------|----------|
| 2.1 | Go to **Agents** → **Create** (blank or from template) | New agent appears in the list |
| 2.2 | Open the agent → **Configure** tab | Loads name, System prompt, Voice, Model, Tools, Knowledge base |
| 2.3 | Edit the **System prompt**, change **voice** settings (speaker/temperature/pace/pitch) and **model**, Save | "Saved" confirmation; values persist after reload |
| 2.4 | In **Tools**, tick some tools to attach; Save | Selection persists on reload |
| 2.5 | Pick a **Knowledge base** (after Layer 4), Save | Persists |
| 2.6 | Reopen the agent | Every saved value is still shown |

✅ Config round-trips. Confirm via API: `GET /v1/agents/{id}/config` returns your
`prompt`, `voice_settings`, `model_settings`, `tool_names`, `knowledge_base_id`.

> Tip for Layer 10: the worker attaches an appointment tool only when the tool's
> **name** matches a canonical backend name — `book_appointment`,
> `reschedule_appointment`, `cancel_appointment`, `check_availability`,
> `transfer_to_human`. The seeded APEX tools already use these names.

---

### Layer 3 — Tools (including the new appointment kinds)

Tools give an agent real actions. Every tool has a **kind**, and the create modal
prefills the **required fields** the agent must collect before running it.

| # | Action | Expected |
|---|--------|----------|
| 3.1 | Go to **Tools** | "Available integrations" cards, one per kind |
| 3.2 | Confirm the kinds present | Calendar (Book), **Calendar (Reschedule)**, **Calendar (Cancel)**, **Calendar (Availability)**, Human Transfer, Webhook |
| 3.3 | Create a **Calendar (Availability)** tool | Modal prefills required = `date`; saves and lists with its pill |
| 3.4 | Create **Calendar (Reschedule)** | Required prefilled = `booking_id, new_date, new_slot` |
| 3.5 | Create **Calendar (Cancel)** | Required prefilled = `booking_id` |
| 3.6 | Switch **kind** in the create modal | Required-fields list updates to match the new kind |

Required fields per kind (what you should see prefilled):

| Kind | Label | Required fields |
|------|-------|-----------------|
| `calendar` | Calendar (Book) | date, slot, patient_phone |
| `calendar_reschedule` | Calendar (Reschedule) | booking_id, new_date, new_slot |
| `calendar_cancel` | Calendar (Cancel) | booking_id |
| `calendar_availability` | Calendar (Availability) | date |
| `human_transfer` | Human Transfer | — |
| `webhook` | Webhook | — |

✅ All three new appointment kinds create successfully (this exercises the
`ToolCreate.kind` pattern fix that previously rejected them). The gateway
execution of these tools is covered by the automated suite and by the live worker
in Layer 10.

---

### Layer 4 — Knowledge base

| # | Action | Expected |
|---|--------|----------|
| 4.1 | Go to **Knowledge** → create a knowledge base | New KB listed |
| 4.2 | Add a document/FAQ (title + content) | Saved and listed under the KB |
| 4.3 | Attach the KB to an agent (Layer 2, step 2.5) | Agent config shows the `knowledge_base_id` |

✅ A KB exists and can be attached to an agent. In Layer 10, asking the agent a
clinic-facts question routes through `lookup_clinic_info` (RAG) when the KB is set.

---

### Layer 5 — Calls and the call detail page

You need at least one call to test this. The quickest no-hardware way is the
**simulated call** in Section 5 below; the live mic path is Layer 10.

| # | Action | Expected |
|---|--------|----------|
| 5.1 | Go to **Calls** | List of calls with caller, agent, status, cost, time |
| 5.2 | Open a call | Event **timeline** (call.started → disclosure → stt/llm/tts → transcript → ended) |
| 5.3 | Check the **Transcript** | Caller/agent turns with language |
| 5.4 | Check the **Memories** card | Shows `callback` memories when `take_message` ran (else "No memories captured.") |
| 5.5 | Check the **Goals** card | Shows real **goal names** (not raw IDs) with ✓/✗ |
| 5.6 | Check the **Recording** card | Audio player if a recording exists, else "Recording not available yet." |

✅ Timeline, transcript, and the three cards render. The Goals card shows human
names (this is the goal-name polish); the Recording card plays back a captured
WAV when one is present (see limitations).

---

### Layer 6 — Overview dashboard

| # | Action | Expected |
|---|--------|----------|
| 6.1 | Go to **Overview** with calls present | KPI cards: Calls Handled, Goal Completion, AI Containment, Successful Calls, Cost/min, Cost/Successful |
| 6.2 | Toggle the time range (7d, etc.) | Chart + KPIs update |
| 6.3 | Review **Agent Health**, **Business Goals**, alerts, cost, recent calls | Populated from real call data |

✅ KPIs and sections reflect the calls you generated; empty workspace shows
guidance instead of zeros.

---

### Layer 7 — Billing

| # | Action | Expected |
|---|--------|----------|
| 7.1 | Go to **Billing** | Current plan/subscription, usage, invoices render |
| 7.2 | Compare usage to calls handled | Usage tracks the calls you generated |

✅ Billing page loads and reflects plan + usage.

---

### Layer 8 — Members (roles and the last-owner guard)

Managing members needs `owner`/`admin`. Role change needs `owner`. Roles:
`owner, admin, agent_manager, analyst, viewer`.

| # | Action | Expected |
|---|--------|----------|
| 8.1 | **Settings** → Team members → **Invite** (email + password + role) | New member row appears |
| 8.2 | Change a member's **role** via the dropdown | "Role updated" |
| 8.3 | Try to **demote the only owner** to a non-owner role | Rejected: "Cannot demote the last owner" (dropdown reverts) |
| 8.4 | Try to **remove the only owner** | Rejected: "Cannot remove the last owner" |
| 8.5 | Remove a non-owner member | "Removed"; row disappears |

✅ Invites work; the workspace cannot be locked out of its last owner.

---

### Layer 9 — Compliance (retention + right to erasure)

Privileged (`owner`/`admin`), tenant-scoped, and audited.

| # | Action | Expected |
|---|--------|----------|
| 9.1 | **Settings** → Compliance → **Run retention now** | Toast: "Purged N recordings, M transcripts" (0/0 is fine on fresh data) |
| 9.2 | **Delete customer data**: enter a customer UUID, confirm the warning | Toast: "Deleted K memories" |
| 9.3 | Enter a blank/invalid ID | Blocked with a validation message |

✅ Retention runs and customer erasure returns a deletion count. (Recordings are
purged after 90d, transcripts after 1yr.)

---

### Layer 10 — Runtime voice path (live console + tools)

This is the end-to-end voice test. Start the worker as in Section 3.3, then speak
into your mic. The agent is **config-driven**: it uses the prompt, voice, model,
tools, and KB you set in Layer 2.

When the worker starts a call it prints a line like:
`[config] agent=... model=... voice=... tools=[...] kb=yes|no` — confirm it
matches your Configure tab.

| # | Say to the agent | Expected behavior |
|---|------------------|-------------------|
| 10.1 | (just listen first) | Speaks the AI + recording **disclosure** before anything else (cannot be interrupted) |
| 10.2 | Speak in **Hindi** or **Telugu** | Replies in the **same language** (per-turn language switch) |
| 10.3 | "What are your opening hours?" | Uses **lookup_clinic_info** (RAG) when a KB is set; otherwise offers to take a message |
| 10.4 | "What slots are open tomorrow?" | Calls **check_availability**, reads back deterministic slots |
| 10.5 | "Book me the 10:30 slot, my number is ..." | Calls **book_appointment**, reads out a confirmation ID |
| 10.6 | "Reschedule booking <id> to next Monday 2pm" | Calls **reschedule_appointment**, confirms new date/slot |
| 10.7 | "Cancel booking <id>" | Calls **cancel_appointment**, confirms cancellation |
| 10.8 | "Can someone call me back? I'm <name>, <phone>, about ..." | Calls **take_message** → a `callback` memory is recorded |
| 10.9 | "Put me through to a person" | Calls **transfer_to_human** |
| 10.10 | "That's all, thanks, bye" | Brief goodbye, then **end_call** hangs up |

After the call, open it under **Calls** (Layer 5) in the same workspace:

- Transcript shows your turns and the agent replies.
- The **Memories** card shows the callback from 10.8.
- If recording was enabled, the **Recording** card plays back your audio.

✅ The live agent honors your configuration, switches language, runs each tool,
and the call + its artifacts appear in the dashboard.

---

## 5. Simulated call without a phone or microphone

If you cannot run the mic console (no Sarvam key or no mic), you can still drive a
full call through the control plane with a **scripted mock caller**. This proves
the whole persistence + transcript + cost + timeline path.

Create a fresh agent (or reuse one), then from `apps/runtime`:

```powershell
# fully mocked providers, no accounts needed:
..\api\.venv\Scripts\python.exe simulate_call.py `
  --org <ORG_ID> --agent <AGENT_ID> `
  --control-plane http://localhost:8000 --language en-IN   # or hi / te
```

- `run_live_call.py` is the same idea but uses **live Sarvam** LLM + TTS with a
  scripted caller (needs `SARVAM_API_KEY`); handy to hear real model replies
  without a mic.
- Then inspect the call under **Calls** exactly as in Layer 5.

✅ A call appears with a transcript, outcome, duration, and cost — with no phone
number and no microphone.

---

## 6. What is automated vs what you must run by hand

| Check | How | Who runs it |
|-------|-----|-------------|
| API unit/integration suite (189 tests) | `cd apps/api; .\.venv\Scripts\python.exe -m pytest -p no:warnings -q` | Automated |
| Frontend syntax | `node --check apps/api/app/web/app.js` | Automated |
| Appointment tools via the Tool Gateway | in the suite (`test_appointment_tools.py`, `test_phase_smoke.py::test_trackc_smoke`) | Automated |
| Callback memory, recording serving | in the suite (`test_callback_memory.py`, `test_recording.py`) | Automated |
| Control plane + browser console (Layers 0–9) | Section 3.1–3.2 + click through | **You** |
| Live voice console (Layer 10) | Section 3.3 (mic + Sarvam key) | **You** |
| Simulated call (Section 5) | one command | You (no hardware) |

---

## 7. Known limitations (be honest during testing)

- **Recording is opt-in and OFF by default.** It only records when the worker is
  started with `VOICEOPS_RECORDINGS_DIR` set, and that directory must be the same
  one the control plane serves from (its `recordings_dir`, default
  `apps/api/recordings`). If it is unset, the Recording card correctly shows
  "not available yet."
- **Recording captures the caller's audio only** (local WAV). A full
  caller + agent mix needs LiveKit egress + object storage, which is a production
  concern and intentionally out of scope here.
- **No live telephony.** There is no real phone number in this environment. The
  voice path is tested via the local mic console (Layer 10) or the simulated
  caller (Section 5). Real SIP/telephony is documented in
  `apps/runtime/TELEPHONY.md` for later.
- **SQLite vs Postgres.** Option A (SQLite) is for fast functional testing and
  does not enforce Postgres Row-Level Security. Use Option B (Docker Postgres) to
  test tenant-isolation-at-the-database guarantees.
- **Providers are mocked unless configured.** Real Sarvam STT/LLM/TTS require
  `SARVAM_API_KEY`; without it, use the mock/simulated paths.
