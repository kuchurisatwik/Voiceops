# ADR-0005: Provider pricing as configuration + usage accounting

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

Provider prices change. Sarvam's published rates today are illustrative, not
permanent business assumptions. Hard-coding prices in application logic makes
every rate change a code change and risks silent, wrong cost accounting.

Current published Sarvam rates (illustrative, treat as configuration values):

- STT: INR 30 / hour
- Bulbul v3 TTS: INR 30 / 10,000 characters
- Sarvam 105B LLM: INR 29.28 / M input tokens, INR 73.20 / M output tokens

## Decision

- Provider pricing lives in configuration and/or a `provider_configs` table,
  not in code constants.
- A `ProviderCostCalculator` converts measured usage (STT seconds, TTS
  characters, LLM input/output tokens, telephony minutes, tool invocations) into
  INR using the current configured rates.
- Usage is recorded as durable, append-oriented facts (`usage_events`,
  `provider_usage`, `cost_events`) so billing, analytics, and unit economics all
  derive from the same source.
- Rates can be updated (including per-tenant negotiated rates) without a code
  deploy. Historical cost records reference the rate that applied at the time.

## Consequences

- Cost figures anywhere in the product trace back to configured rates + recorded
  usage, never to constants in code.
- Currency is INR throughout the cost/billing path.
- The cost simulator reads the same configuration, so simulations match runtime
  accounting.
