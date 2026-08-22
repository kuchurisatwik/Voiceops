# UX / Product Design — Screen Inventory

- **Related:** [`user-flows.md`](user-flows.md), [`design-system.md`](design-system.md),
  [`../01-product/prd.md`](../01-product/prd.md),
  [feature specs](../01-product/feature-specs/README.md)

This document defines the screen inventory for the VoiceOps control plane: what
each screen is for and its key content. It is downstream of the
[PRD](../01-product/prd.md) and stays consistent with the
[feature specs](../01-product/feature-specs/README.md).

## Design principle: screens render state, the backend owns rules

Every screen maps to one or more **API resources** and renders their state. UI
permissions and validation are **advisory only** — authorization, tenant
isolation, business logic, and cost/budget enforcement live in the backend
(FR-004; [ADR-0004](../04-decisions/ADR-0004-routing-hierarchy.md),
[ADR-0007](../04-decisions/ADR-0007-clean-rewrite.md)). A screen must never
implement a rule that belongs server-side.

## Screen inventory

| Screen | Purpose | Key content | Maps to |
|---|---|---|---|
| **Auth** | Sign up, sign in, and workspace selection. | Login/signup forms, workspace picker, invite acceptance. | Auth / `User`, `Organization` |
| **Overview** | Operational snapshot for the workspace. | KPIs — call volume, agent health, cost/min vs target, goal completion. | `Call`, `Agent`, `usage_events` |
| **Agents** | List and manage agents. | Agent list with status (Active/Draft/Paused/Failed), assigned number, quick actions. | `Agent`, `AgentVersion` |
| **Create Agent** | Guided wizard to create and deploy an agent. | Steps: identity/hours → goals → behaviour/escalation → language & voice → knowledge → tools → phone → review & deploy. | [`agent-builder.md`](../01-product/feature-specs/agent-builder.md) |
| **Agent Detail** | Operational control center for one agent. | Header with status, number, Test/Pause/Edit; tabs — Overview, Configuration, Workflow, Tools, Knowledge, Calls, Analytics. | `Agent`, `AgentVersion`, `Goal` |
| **Workflow Builder** | Define deterministic business logic visually. | Node canvas (Start, Greeting, Intent, Condition, Knowledge Search, Tool Call, Goal Check, Human Transfer, End); node config; versioning. | Workflow definition/version |
| **Knowledge** | Manage business information sources. | Source list, upload, ingestion status/errors, agent scoping. | [`knowledge-management.md`](../01-product/feature-specs/knowledge-management.md) |
| **Integrations** | Connect tools and external systems. | Tool cards (name, purpose, status, permissions, Test, logs); Calendar, Human Transfer, generic Webhook. | [`tools-integrations.md`](../01-product/feature-specs/tools-integrations.md) |
| **Phone Numbers** | Manage call entry points. | Number list, provisioning status, inbound/outbound, agent assignment. | `PhoneNumber`, telephony route |
| **Calls** | Monitor conversations. | Searchable/filterable call list; agent, caller, duration, outcome, cost. | [`calls-monitoring.md`](../01-product/feature-specs/calls-monitoring.md) |
| **Call Detail** | Inspect one call end-to-end. | Recording + transcript, per-turn timeline (routing strategy, tool calls, RAG, transfers, latency, errors), cost breakdown, outcome, language. | `Call`, `Event`, `cost_events` |
| **Analytics** | Measure quality and economics. | Usage, outcomes, latency percentiles, cost/min, fallback rate over time. | `usage_events`, `Call`, `cost_events` |
| **Billing** | Manage subscription and usage. | Usage vs plan, live cost trend, plan limits/notifications, invoices. | [`billing-usage.md`](../01-product/feature-specs/billing-usage.md) |
| **Settings** | Workspace and security controls. | Members/RBAC, API keys, audit log, data retention. | `Organization`, RBAC, audit, retention |
| **Test Call** | Validate an agent before/after deploy. | Launch a test conversation, see live transcript + routing + cost, no real caller. | Runtime session (ephemeral) |

## Cross-cutting UX rules

- **State coverage.** Every screen handles normal, **loading**, **empty**, and
  **error** states (shared definition of done in the
  [feature specs](../01-product/feature-specs/README.md)).
- **Error attribution.** Runtime errors identify the affected component —
  telephony, STT, LLM, TTS, tool, RAG, or database.
- **Safety.** Destructive actions, sensitive tools, and human escalation require
  explicit confirmation or policy controls; secrets and raw credentials are never
  shown.
- **India-language display.** Transcripts and content may be Telugu, Hindi, or
  code-mixed; see script-rendering guidance in [`design-system.md`](design-system.md)
  ([ADR-0001](../04-decisions/ADR-0001-language-scope.md)).

## Acceptance criteria

1. Every screen maps to a defined backend resource or configuration.
2. No screen implements authorization or business rules that belong in the backend.
3. A user can trace a call caller → agent → transcript → tools/RAG → outcome → cost
   across Calls and Call Detail.
4. Permission-restricted actions are hidden or blocked in the UI and enforced by
   the backend.
