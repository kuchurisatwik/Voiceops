# Feature Spec: Billing & Usage

- **Requirements:** FR-080, FR-081, FR-082, FR-083
- **Decisions:** [ADR-0003](../../04-decisions/ADR-0003-cost-target.md) (cost target + budgets),
  [ADR-0005](../../04-decisions/ADR-0005-pricing-as-config.md) (pricing as config + usage accounting)
- **Related:** [`../../10-business/pricing.md`](../../10-business/pricing.md),
  [`../../03-architecture/cost-performance-architecture.md`](../../03-architecture/cost-performance-architecture.md),
  [`calls-monitoring.md`](calls-monitoring.md)

## Purpose

Meter what customers use, show live per-call cost, enforce plan limits, and
produce invoices — all from the same recorded usage that drives internal unit
economics, so what a customer is billed and what the fleet costs trace to one
source of truth.

## Scope

Usage metering, live per-call cost, plan limits/notifications, and invoicing.
Plan definitions and prices live in
[`../../10-business/pricing.md`](../../10-business/pricing.md); this spec covers
how usage is metered and surfaced, not what the prices are.

## Usage metering — FR-082

- Billable usage is metered **independently of any provider implementation** and
  priced from configuration (ADR-0005), so a provider swap never changes the
  billing contract.
- Usage is recorded as durable, append-oriented facts: `usage_events`,
  `provider_usage`, and `cost_events`.
- The `ProviderCostCalculator` converts measured usage (STT seconds, TTS
  characters, LLM input/output tokens, telephony minutes, tool invocations) into
  INR using the **currently configured** rates. Historical records reference the
  rate that applied at the time (ADR-0005).

## Live per-call cost — FR-080

- Each active call maintains a live estimated cost broken down by component:
  `telephony_cost`, `stt_cost`, `tts_cost`, `llm_input_cost`, `llm_output_cost`,
  `tool_cost`, `infra_allocation`, `total_estimated_cost` (ADR-0003).
- This is the same breakdown shown per call in
  [`calls-monitoring.md`](calls-monitoring.md) — one source of truth.
- Budgets and guards (`warning_threshold`, `hard_limit`, `fallback_budget`, and
  runaway-behaviour guards) are enforced at runtime (FR-081; ADR-0003). Billing
  reflects the outcome of those guards; it does not re-implement them.

## Plans, limits & notifications — FR-083

- Plans define included minutes and per-minute overage (see
  [`../../10-business/pricing.md`](../../10-business/pricing.md)).
- Enforce plan limits and send **usage notifications** (e.g. approaching included
  minutes, overage started) so a workspace is never billed by surprise.
- Currency is **INR** throughout the cost/billing path (ADR-0005).

## Invoices — FR-082, FR-083

- Invoices are generated from metered `usage_events`: subscription + included
  minutes + per-minute overage.
- An invoice is reproducible: it references the usage facts and the rates that
  applied, consistent with per-call cost in [`calls-monitoring.md`](calls-monitoring.md).
- Resources: `Subscription`, `Invoice`.

## UX states

| State | Behaviour |
|---|---|
| Normal | Current-period usage vs plan, live cost trend, invoice history. |
| Loading | Usage aggregation while the current period is computed. |
| Empty | New workspace shows plan details and "no usage yet". |
| Error | Aggregation/billing errors are retryable and never silently under-report; figures reconcile to `usage_events`. |

## API & data contract

- Resources: `usage_events`, `provider_usage`, `cost_events`, `Subscription`,
  `Invoice`. See [`../../06-api/api-specification.md`](../../06-api/api-specification.md)
  and the [data model](../../06-api/database-data-model.md).
- Prices are read from `provider_configs` / plan config, never hard-coded (ADR-0005).

## Authorization & tenant isolation

- Usage, plans, and invoices are workspace/tenant-scoped (FR-001).
- Billing views and plan changes require an Owner/billing role, enforced
  server-side (FR-004).

## Observability

- Usage metering emits events correlated by organization / agent / call ID.
- Metered totals reconcile to the per-call cost breakdowns, giving a single,
  auditable figure across billing, analytics, and unit economics.

## Cost & usage impact

- This feature *is* the cost/usage accounting path. It must add negligible
  per-call overhead and must never become a second, divergent cost source — it
  reads the same `usage_events` and configured rates as the runtime (ADR-0003,
  ADR-0005).

## Acceptance criteria (feature)

1. Billable usage is metered independently of provider implementation and priced
   from config (FR-082; PRD criterion 10).
2. Each call maintains a live per-component estimated cost in INR (FR-080).
3. Plan limits are enforced and usage notifications are sent (FR-083).
4. Invoices are generated from metered usage and reconcile to per-call cost (FR-082).
5. Budgets/guards from ADR-0003 are reflected, not re-implemented, in billing (FR-081).
