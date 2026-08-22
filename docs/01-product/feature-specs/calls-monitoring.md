# Feature Spec: Calls & Monitoring

- **Requirements:** FR-070, FR-071, FR-072, FR-073
- **Decisions:** [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md) (routing strategy per turn),
  [ADR-0003](../../04-decisions/ADR-0003-cost-target.md) (per-component cost),
  [ADR-0001](../../04-decisions/ADR-0001-language-scope.md) (per-call/turn language)
- **Related:** [`../../02-design/ux-product-design.md`](../../02-design/ux-product-design.md),
  [`billing-usage.md`](billing-usage.md),
  [`tools-integrations.md`](tools-integrations.md),
  [`../../06-api/webhook-event-spec.md`](../../06-api/webhook-event-spec.md)

## Purpose

Give operators full visibility into every call: what happened, how it was
answered, how well, how fast, and at what cost. This is the surface for the
[monitor-a-call](../../02-design/user-flows.md) and
[handle-a-failure](../../02-design/user-flows.md) journeys.

## Scope

Read-only monitoring: call history, search/filter, and end-to-end inspection of a
single call. It does not configure agents ([`agent-builder.md`](agent-builder.md))
or produce invoices ([`billing-usage.md`](billing-usage.md)), though it links to both.

## Call history & search — FR-071

- **Call list** with search and filter by date range, agent, caller, direction
  (inbound/outbound), outcome, intent, duration, language, and cost.
- List rows show agent, caller, duration, outcome, and cost at a glance (FR-072).
- Paginated and tenant-scoped; retention rules from
  [`../../07-security/data-retention.md`](../../07-security/data-retention.md)
  govern how far back records and recordings are available (FR-070).

## End-to-end call inspection — FR-072

Opening a call shows the full record:

- **Header:** agent, caller, direction, duration, final outcome, total cost, and
  primary language / code-switching detected (ADR-0001).
- **Recording + transcript:** audio player aligned to a per-turn transcript, each
  turn tagged with its detected/selected language.
- **Timeline (per turn):**
  - **Routing strategy used** for the turn (deterministic → business-state → tool
    → RAG → fast LLM → fallback), recorded per
    [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md).
  - **Tool calls** — which tool, arguments (sanitized), status, timing (links to
    [`tools-integrations.md`](tools-integrations.md)).
  - **RAG retrievals** — when a relevance decision fired and what was retrieved
    (links to [`knowledge-management.md`](knowledge-management.md)).
  - **Transfers** — human transfer events and reason.
  - **Latency** — turn timing and TTFA against the < 800 ms target.
  - **Errors** — stage-labelled (telephony / STT / routing / LLM / tool / TTS).
- **Cost breakdown:** per-component estimate — `telephony_cost`, `stt_cost`,
  `tts_cost`, `llm_input_cost`, `llm_output_cost`, `tool_cost`, `infra_allocation`,
  `total_estimated_cost` (ADR-0003). Same source of truth as
  [`billing-usage.md`](billing-usage.md).

## Outcomes — FR-073

- Every call resolves to a final outcome: **successful**, **failed**,
  **transferred**, or **abandoned**, plus any configured agent-specific outcomes
  (e.g. "appointment booked", "FAQ answered") tied to the agent's goals.
- Outcome and goal completion are shown on both the list and the detail view.

## UX states

| State | Behaviour |
|---|---|
| Normal | List + detail with timeline, cost, and outcome. |
| Loading | Skeleton rows while querying; progressive load of recording/transcript. |
| Empty | "No calls yet" with guidance to place a test call or assign a number. |
| Error | Failed loads are retryable; a call with runtime errors shows the stage-labelled error trace rather than a generic failure. |

## API & data contract

- Resources: `Call` / session record + lifecycle `Event`s + per-turn transcript +
  recording metadata + usage/cost events. See
  [`../../06-api/api-specification.md`](../../06-api/api-specification.md),
  the [event spec](../../06-api/webhook-event-spec.md), and the
  [data model](../../06-api/database-data-model.md).
- The runtime emits durable events to the control plane, which is the system of
  record; inspection reads from control-plane state, not live session state.

## Authorization & tenant isolation

- Calls are strictly workspace/tenant-scoped (FR-001); zero cross-tenant access is
  covered by automated authorization tests.
- Transcript/recording export is permission-controlled and audited, and respects
  retention policy.
- Sensitive data (raw credentials, unrestricted PII) is never shown in normal views.

## Observability

- 100% of calls are correlated by organization / agent / call / session ID (PRD
  NFR: trace coverage).
- The timeline is built from the same lifecycle events and OTel spans used for
  system observability, so what operators see matches what traces show.

## Cost & usage impact

- Displays cost; does not create it. Cost figures trace to configured rates +
  recorded usage (ADR-0005), identical to billing.

## Acceptance criteria (feature)

1. Operators filter/search calls and open any call end-to-end (FR-071).
2. The detail view shows agent, caller, duration, outcome, routing strategy per
   turn, tool usage, latency, cost, and language (FR-072).
3. Each call has a final outcome distinguishing successful / failed / transferred /
   abandoned plus configured outcomes (FR-073).
4. Records honour retention policy and tenant isolation (FR-070, FR-001).
5. Core failures surface actionable, stage-labelled traces (PRD acceptance criterion 9).
