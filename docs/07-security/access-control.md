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

## Related documents

- `security-architecture.md` — authentication, tenant isolation, Tool Gateway
- `threat-risk-register.md` — R-01 (cross-tenant), R-09 (recordings)
- `incident-response.md` — response to access anomalies
