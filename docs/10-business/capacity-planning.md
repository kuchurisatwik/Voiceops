# Capacity Planning

How VoiceOps plans for concurrent call load, respects provider rate limits, and
validates scaling before onboarding clinics. This complements the deployment
scaling model in
[`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md)
and the cost target in [`unit-economics.md`](./unit-economics.md).

## What drives capacity

A voice agent's load is driven by **concurrent connected calls**, not request
throughput. Each concurrent call holds a live realtime session (STT/LLM/TTS streams
+ telephony leg) and generates durable events to the control plane.

- **Realtime runtime** scales by **concurrent voice sessions**.
- **Control plane** (FastAPI) is stateless and scales horizontally by request load.
- **Async workers** scale by backlog/queue depth.
- **PostgreSQL** scales vertically first, then read replicas / partitioning for
  high-volume `calls`, `call_events`, `usage_events`.

## Provider rate limits

Providers (Sarvam STT/TTS/LLM, LiveKit, telephony/SIP) enforce their own
concurrency and rate limits. Capacity planning must account for:

- Per-provider concurrent-stream and requests-per-second ceilings.
- Telephony channel/concurrency limits on the India number(s) and DLT/TRAI
  constraints.
- Behavior when a limit is hit: the runtime degrades gracefully (retry → alternate
  provider → human transfer) per ADR-0002, never leaking errors to the caller.

Because providers are config-selectable behind abstractions (ADR-0002), headroom
can be added by configuring an alternate provider without changing agent logic.

## Load / concurrency test targets (roadmap)

The Phase R4 load/concurrency harness exercises these concurrency levels:

```
1  →  5  →  10  →  25  →  50   concurrent calls
```

The goal is to confirm the platform holds latency and cost targets as concurrency
rises, and to observe how it behaves at provider limits.

## What to measure

At each concurrency level, record:

| Metric | Why it matters |
|---|---|
| **CPU** | Runtime/control-plane headroom; when to scale tasks |
| **Memory** | Session state footprint; leak detection |
| **Latency** | TTFA vs the **< 800 ms** target under load |
| **Provider rate-limit behaviour** | Where provider ceilings bind; whether fallback/degradation works |
| **Failure rate** | Dropped/failed calls; graceful-degradation effectiveness |
| **Cost/min** | Fleet average stays within the ADR-0003 band (target INR 3–4, hard limit 5) |

The cost simulator (1/3/5/10-min × Telugu/Hindi/Indian English/mixed) and the load
tests must show the fleet at or below the INR target band before production
onboarding (roadmap Phase R4 exit criteria).

## Scaling levers

When measurements show pressure:

1. **Scale the runtime** by concurrent sessions (more tasks / LiveKit capacity).
2. **Scale the control plane** horizontally (stateless ECS tasks behind the load
   balancer).
3. **Scale data services** — vertical first for RDS, then read replicas /
   partitioning; grow Redis memory; use connection pooling, timeouts, and circuit
   breakers around every provider.
4. **Add provider headroom** — configure an alternate provider behind the same
   abstraction (ADR-0002) to raise effective concurrency ceilings.
5. **Protect cost while scaling** — the routing hierarchy, response-length policy,
   and caching keep cost/min in band as volume grows (see
   [`unit-economics.md`](./unit-economics.md)).

Introduce queue-based fan-out, provider routing, or multi-region only when
measurements justify them — not before
([`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md)).

## Related documents

- [`../03-architecture/deployment-architecture.md`](../03-architecture/deployment-architecture.md) — scaling model
- [`unit-economics.md`](./unit-economics.md) — cost bands and levers
- [`../09-devops/runbooks.md`](../09-devops/runbooks.md) — high-latency and provider-outage response
- [`../01-product/roadmap.md`](../01-product/roadmap.md) — Phase R4 load/cost validation
- [`../04-decisions/ADR-0003-cost-target.md`](../04-decisions/ADR-0003-cost-target.md) — cost target
