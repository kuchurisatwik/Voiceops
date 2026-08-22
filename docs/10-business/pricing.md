# Pricing

The customer-facing pricing model for VoiceOps. Currency is **INR** throughout.
This document describes how clinics are charged; the internal cost view is in
[`unit-economics.md`](./unit-economics.md).

> **Example numbers below are illustrative** to show how the model works. Actual
> plan prices, bundle sizes, and overage rates are configuration (ADR-0005) and are
> set commercially — not fixed by this document.

## The model (Q-008)

VoiceOps bills on a **subscription + bundle + overage** model:

1. **Monthly subscription** — a fixed monthly fee per plan.
2. **Included minutes bundle** — a number of connected call minutes included each
   month.
3. **Per-minute overage** — connected minutes beyond the bundle are charged at a
   per-minute rate in INR.

All usage is **metered from `usage_events`** (append-only measured facts), the same
source that feeds cost analytics and unit economics (ADR-0005). Metering covers
call minutes, AI usage, phone numbers, and storage.

## Illustrative plans (example only)

| Plan | Monthly (INR) | Included minutes | Overage (INR/min) |
|---|---|---|---|
| Starter | 2,999 | 500 | 8 |
| Clinic | 7,999 | 1,500 | 7 |
| Multi-clinic | 19,999 | 4,000 | 6 |

These figures are placeholders to illustrate structure. Real values are set in
configuration and may include per-tenant negotiated rates (ADR-0005).

## How a monthly bill is computed

```
subscription (fixed)
+ overage = max(0, connected_minutes_used − included_minutes) × overage_rate
= monthly total (INR)
```

- **Connected minutes** are metered from `usage_events`, so the bill traces back to
  measured usage.
- Included minutes reset each billing period; unused minutes do not roll over
  unless a plan says so.
- Phone numbers and storage may be billed as separate line items where a plan
  defines them.

## Plan limits and notifications

- Each plan defines its included bundle and overage rate; workspaces see usage
  against the bundle in the dashboard.
- Usage notifications warn as the workspace approaches and crosses its included
  bundle (e.g. 80% and 100%), so overage is never a surprise.
- Toll-fraud and cost guards (concurrency, daily ceiling, destination allowlist)
  protect both the clinic and VoiceOps from runaway usage — see
  [`../09-devops/runbooks.md`](../09-devops/runbooks.md) and
  [`../07-security/incident-response.md`](../07-security/incident-response.md).

## Why the model works this way

- Predictable base (subscription) + fair usage (bundle) + elastic headroom
  (overage) suits clinics with variable call volume.
- Metering from a single durable source (`usage_events`) keeps the customer bill,
  internal cost, and analytics consistent (ADR-0005).
- Because prices are configuration, commercial changes do not require a code
  deploy and historical bills reference the rate that applied at the time.

## Related documents

- [`unit-economics.md`](./unit-economics.md) — internal cost and margin view
- [`capacity-planning.md`](./capacity-planning.md) — usage at scale
- [`../04-decisions/ADR-0005-pricing-as-config.md`](../04-decisions/ADR-0005-pricing-as-config.md) — pricing as config
- [`../04-decisions/ADR-0003-cost-target.md`](../04-decisions/ADR-0003-cost-target.md) — internal cost target
