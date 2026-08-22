# ADR-0008: Plans as configuration + metered billing

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

R5 turns VoiceOps into a commercial SaaS: clinics subscribe to a plan and are
billed for usage. We need a billing model that is simple to reason about, keeps
margin above the fleet cost target (ADR-0003: INR 3–4/min), and never rewrites
historical charges when we reprice.

## Decision

- **Plans are configuration, not rows** (`app/plans.py`), mirroring
  pricing-as-config (ADR-0005). A plan is a monthly fee that includes a bundle of
  call minutes, plus a per-minute overage rate for usage beyond the bundle.
- **Usage is metered from completed calls** into `usage_events` — the single
  source of truth for billing inputs. Billable minutes round up to the next whole
  minute (standard telecom practice); metering is idempotent per call.
- **Invoices are immutable snapshots.** `generate_invoice` rolls a period's
  unbilled usage into an `invoices` row (subscription fee + metered overage) and
  stamps those usage events with the invoice id so they are never double-billed.
  Repricing a plan never changes past invoices.
- **Subscriptions are one-per-tenant** (`subscriptions`), defaulting to Starter.

Launch catalog (INR): Starter (2,999 / 500 min / 7 overage), Growth (7,999 /
2,000 / 6), Scale (19,999 / 6,000 / 5). Overage rates sit above the cost target to
preserve margin.

## Consequences

- Every charge traces to configured plan values + recorded usage, consistent with
  ADR-0005; the cost simulator (COGS) and billing (revenue) share the usage model.
- Changing prices is a config change gated by release, with no migration and no
  history rewrite.
- Provider-of-record payment integration (e.g. Razorpay/Stripe) plugs in at the
  invoice boundary later; the metering and invoice model do not change.
