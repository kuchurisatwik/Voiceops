# User Flows

- **Related:** [`ux-product-design.md`](ux-product-design.md), [`design-system.md`](design-system.md),
  [`../01-product/prd.md`](../01-product/prd.md),
  [feature specs](../01-product/feature-specs/README.md)

This document describes the core user flows and the navigation model that ties the
[screens](ux-product-design.md) together. It follows the core user journeys in
[`../01-product/prd.md`](../01-product/prd.md).

## Navigation model

- **Persistent sidebar** — top-level areas: Overview, Agents, Calls, Knowledge,
  Integrations, Phone Numbers, Analytics, Billing, Settings.
- **Top bar** — workspace switcher, environment/status, search, user menu.
- **List → detail** — list screens (Agents, Calls) open a focused detail screen
  (Agent Detail, Call Detail).
- **Modals** — quick actions (assign number, confirm deploy, connect a tool).
- **Wizards** — multi-step creation (Create Agent), with a review-and-deploy step.

```
[ Top bar: workspace ▾ | search | user ▾ ]
┌───────────┬─────────────────────────────┐
│ Sidebar   │  Content area               │
│ Overview  │   list ──▶ detail           │
│ Agents    │            (modals / wizard)│
│ Calls     │                             │
│ Knowledge │                             │
│ ...       │                             │
└───────────┴─────────────────────────────┘
```

## Flow 1 — Signup → create workspace → create & deploy an agent

This is the primary onboarding journey (PRD §4; backed by
[`agent-builder.md`](../01-product/feature-specs/agent-builder.md)).

```
Sign up
   ↓
Create workspace (organization)
   ↓
Agents ▸ Create Agent  (wizard)
   ↓
1. Identity & hours ──▶ 2. Goals ──▶ 3. Behaviour & escalation
   ↓
4. Language & voice   (Telugu / Hindi / Indian English → voice → provider)  [ADR-0001]
   ↓
5. Knowledge ──▶ 6. Tools ──▶ 7. Assign phone number
   ↓
8. Review ──▶ Test Call
   ↓
Deploy  (publishes an immutable, rollback-safe version)  [FR-016]
   ↓
Agent is Active and receiving calls
```

Steps:
1. Sign up and verify; land on an empty **Overview**.
2. Create the workspace; you become Owner.
3. Start **Create Agent**; pick a template or blank config (FR-010).
4. Configure identity/hours, goals, behaviour and escalation (FR-011..FR-013).
5. Set the per-language voice mapping (FR-014, ADR-0001).
6. Attach knowledge and grant tools (FR-040, FR-050).
7. Assign a phone number (FR-060).
8. Run a **Test Call**, then **Deploy** — a versioned config goes live (FR-016).

## Flow 2 — Monitor a call

Backed by [`calls-monitoring.md`](../01-product/feature-specs/calls-monitoring.md).

```
Calls (list)
   ↓  filter by date / agent / outcome / language / cost
Open a call ──▶ Call Detail
   ↓
Recording + transcript
   ↓
Per-turn timeline:  routing strategy · tool calls · RAG · transfers · latency · errors
   ↓
Cost breakdown (per component)  ──  Outcome (successful / failed / transferred / abandoned)
   ↓
Mark issue / create improvement action
```

Steps:
1. Open **Calls** and filter to the calls of interest (FR-071).
2. Open a call to see recording + transcript with per-turn language (FR-072).
3. Read the timeline: which routing strategy answered each turn, tool calls, RAG
   retrievals, transfers, latency, and any stage-labelled errors (ADR-0004).
4. Review the per-component cost and the final outcome (FR-072, FR-073).
5. Flag an issue or open an improvement action.

## Flow 3 — Handle an agent failure

Backed by [`calls-monitoring.md`](../01-product/feature-specs/calls-monitoring.md)
and [`agent-builder.md`](../01-product/feature-specs/agent-builder.md).

```
Detect failure  (Overview alert / failed-outcome call)
   ↓
Open Call Detail ──▶ identify stage
        telephony · STT · routing · LLM · tool · TTS
   ↓
Inspect latency / error trace + cost impact
   ↓
Determine impact  (one call? pattern across calls?)
   ↓
Apply fix in Agent Builder  (config / knowledge / tool / voice)
   ↓
Run regression scenarios  (booking / FAQ / transfer / failure / ambiguous, per language)  [PRD criterion 12]
   ↓
Deploy new version   ──(if needed)──▶  Roll back to previous immutable version  [FR-016]
```

Steps:
1. Detect the failure from Overview or a failed-outcome call.
2. Open **Call Detail** and identify the failing stage from the timeline.
3. Inspect the latency/error trace and cost impact.
4. Decide whether it is a one-off or a pattern.
5. Fix in the **Agent Builder** (configuration, knowledge, tool, or voice).
6. Run the regression scenarios across the supported languages.
7. Deploy a new version, or roll back to a previous immutable version if the fix
   is not ready (FR-016).

## Notes

- Wizards always end in **review → deploy**; deploy is a confirmed action.
- Detail screens are read-first; edits route back through the Agent Builder or a
  modal quick action.
- Every flow respects tenant scope and server-side authorization; the UI only
  reflects what the backend allows (see [`ux-product-design.md`](ux-product-design.md)).
