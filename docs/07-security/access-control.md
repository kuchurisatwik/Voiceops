# Access Control (RBAC)

VoiceOps uses role-based access control. This document defines the roles and what
each may do. It complements the tenant-isolation and authentication baseline in
`security-architecture.md`.

## Core rules

- **Server-side authorization is authoritative.** Every protected endpoint runs a
  `require_role` check. What the UI shows or hides is a convenience, never a
  security boundary.
- **All access is tenant-scoped first.** A role grants capability *within* the
  principal's `organization_id`; it never crosses tenants. RLS is the backstop.
- **Recording download requires an elevated role** (Owner, Admin, or Agent
  Manager). Recordings are voice PII.
- **Tool execution is independently authorized.** When the LLM requests a tool,
  the Tool Gateway performs its own permission and policy check. The model
  requesting a tool is not authorization to run it.

## Role hierarchy

Roles are cumulative in trust: Owner ⊃ Admin ⊃ Agent Manager ⊃ Analyst ⊃ Viewer.

| Role | Purpose |
|------|---------|
| **Owner** | Full control of the workspace, including billing and ownership transfer |
| **Admin** | Full operational control except billing/ownership actions reserved to Owner |
| **Agent Manager** | Builds and deploys agents and runs calls; no billing or member management |
| **Analyst** | Reviews calls, transcripts, and recordings for quality/insight; read-mostly |
| **Viewer** | Read-only dashboards and call metadata |

## Permission matrix

Legend: **Full** = create/read/update/delete · **Manage** = operate but not
delete/config · **RW** = read + write · **R** = read only · **—** = no access.

| Capability | Owner | Admin | Agent Manager | Analyst | Viewer |
|------------|:-----:|:-----:|:-------------:|:-------:|:------:|
| Agents (create/edit/version) | Full | Full | Full | R | — |
| Deploy / publish agent version | Yes | Yes | Yes | — | — |
| Calls — view metadata | Yes | Yes | Yes | Yes | Yes |
| Calls — initiate outbound | Yes | Yes | Yes | — | — |
| Transcripts — view | Yes | Yes | Yes | Yes | R |
| **Recordings — download** | Yes | Yes | Yes | — | — |
| Tools — configure / allowlist | Yes | Yes | Manage | — | — |
| Tools — execute (via agent) | policy check | policy check | policy check | — | — |
| Billing & plan | Yes | — | — | — | — |
| Workspace settings | Yes | Yes | — | — | — |
| Members & roles | Yes | Yes | — | — | — |
| API keys | Yes | Yes | — | — | — |
| Audit log — view | Yes | Yes | R | R | — |
| Retention config | Yes | Yes | — | — | — |

Notes:
- **Viewer** sees transcripts only where the workspace permits; never downloads
  recordings.
- **Analyst** can read recordings in-app for review but cannot download the file,
  keeping voice PII inside audited surfaces.
- **Billing, ownership transfer, and plan changes** are Owner-only.

## Recording download flow

Recording download is the most sensitive read path and layers several checks:

```
Request → require_role (Owner/Admin/Agent Manager)
        → tenant-ownership check (call belongs to principal's org)
        → mint signed URL (TTL ≤ 5 min)
        → write audit_logs entry (who, when, org, object)
        → return signed URL
```

If the role check fails the response is 403; if the object is not in the
principal's tenant the response is 404 (existence not leaked). RLS makes the row
invisible even if a filter is forgotten.

## Tool execution authorization

Even inside a live call, a tool call proposed by the LLM is authorized
independently by the Tool Gateway before it runs:

1. Trusted server-side call context (`org_id`, `agent_id`, `call_id`) — not
   values the LLM produced.
2. Tenant scope — the tool and all referenced resources belong to the call's org.
3. Agent allowlist — this agent version is explicitly permitted this tool.
4. Argument schema + value policy (including SSRF egress allowlist).
5. Rate/spend caps and idempotency.
6. Approval gate for high-impact/destructive actions.
7. Audit of the decision and result.

The model can *propose*; only the gateway can *authorize*.

## Implementation notes (verified 2026-09-02)

The rules below are what the API enforces today (see `app/rbac.py`, `app/deps.py` and the
routers) and what `tests/test_access_control.py` pins. Where the matrix above and the code
differed, the code was aligned to the matrix.

- **Tenant boundary.** Every token names one workspace; `get_principal` re-checks the
  membership on every request and binds the Postgres RLS context. Cross-tenant ids answer
  404. Disabled users cannot sign in. There is deliberately **no platform-wide role**: an
  owner controls one workspace, and a user in several workspaces switches with
  `POST /v1/auth/switch-workspace` (a fresh token, audited).
- **Member management** (`/v1/members`, owners and admins only): you can only grant a role
  at or below your own, only an owner can grant `owner`, only an owner can change roles or
  remove another owner, and the last owner can never be demoted or removed. Denied attempts
  are audited.
- **Agents.** Creating agents and versions requires owner, admin or agent manager; every
  member may read.
- **Analytics / dashboards** are readable by every member, viewers included.
- **Billing.** Owners and admins may read plans, usage and invoices; only owners may change
  the plan or generate invoices.
- **Audit log.** `GET /v1/audit` is tenant-scoped, read-only, and available to analysts and
  above. `/v1/auth/me` describes the session so the console can hide what a role cannot do;
  the console is advisory and the server remains authoritative.
- **Account hygiene.** `POST /v1/auth/change-password` requires the current password;
  signup and login are rate-limited per IP.
- Not yet implemented from the matrix: in-app (non-download) recording playback for
  analysts, outbound call initiation, API keys.

## Related documents

- `security-architecture.md` — authentication, tenant isolation, Tool Gateway
- `threat-risk-register.md` — R-01 (cross-tenant), R-09 (recordings)
- `incident-response.md` — response to access anomalies
