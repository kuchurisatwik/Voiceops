# VoiceOps — Webhook / Event Specification

- **Status:** Current
- **Scope:** The durable call-lifecycle event contract emitted by the realtime
  runtime (LiveKit Agents) to the control plane's **signed internal ingress**.
- **Related:** ADR-0007 (signed webhook/event ingress preserved), ADR-0005
  (INR cost accounting), `api-specification.md`, `database-data-model.md`.

The runtime owns only live session state. The control plane is the system of
record. The runtime makes state durable by emitting **immutable, replay-safe**
lifecycle events to the internal ingress endpoint:

```
POST /internal/events
```

This is the one channel where `organization_id` (as `tenant_id`) is trusted
from the payload — and only because the payload is cryptographically
authenticated.

---

## 1. Security

### 1.1 Signing
- Each request is signed with **HMAC-SHA256** over the exact string
  `"{timestamp}.{body}"`, where `body` is the raw request bytes.
- The signature is sent in `X-Signature` (hex digest); the timestamp in
  `X-Timestamp` (Unix seconds).
- The signing secret comes from the secret manager, shared between runtime and
  control plane. It is never carried in the payload.

```
X-Signature = HEX( HMAC_SHA256( secret, "{X-Timestamp}.{raw_body}" ) )
```

### 1.2 Timestamp freshness
- Requests outside a tolerance window (default **300 s**) are rejected.
- This bounds the replay window and rejects stale or forged timestamps.

### 1.3 Replay protection
- Each accepted signature is recorded in a replay cache (Redis in production)
  for at least the freshness window.
- A previously-seen signature is rejected as a replay.
- Verification order: (1) timestamp freshness → (2) constant-time signature
  compare → (3) replay-cache check.

### 1.4 Trust and tenancy
- Only **after** verification is the payload trusted.
- `tenant_id` from the verified payload is used to bind the Row-Level Security
  tenant context before any write.
- A malformed, unsigned, stale, or replayed request returns **`400`** and is
  never applied.

### 1.5 Responses
- `202 Accepted` on success (event durably applied / enqueued).
- `400 Bad Request` on any verification failure.
- The ingress is idempotent on `event_id`: re-delivery of the same event is
  acknowledged without duplicating state.

---

## 2. Event envelope

Every event shares one envelope. Business detail lives in `payload`.

```json
{
  "event_id": "evt_01J9Z8ABCDXYZ",
  "event_type": "tts.first_audio",
  "occurred_at": "2026-09-01T09:41:03.221Z",
  "tenant_id": "org_9a0e2b7d5a2c",
  "agent_id": "agt_2b7d5a2c1f01",
  "call_id": "call_77cc88dd",
  "session_id": "sess_5f6a7b8c",
  "schema_version": "1.0",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "payload": {
    "provider": "sarvam-bulbul-v3",
    "latency_ms": 640,
    "estimated_cost_inr": 0.011,
    "status": "ok"
  }
}
```

### 2.1 Envelope fields
| Field | Type | Notes |
|---|---|---|
| `event_id` | string (UUID) | Unique; ingress dedupes on this. |
| `event_type` | string | One of the lifecycle types in §3. |
| `occurred_at` | RFC 3339 UTC | When the event happened in the runtime. |
| `tenant_id` | string (UUID) | The `organization_id`; trusted only post-verification. |
| `agent_id` | string (UUID) | Owning agent. |
| `call_id` | string (UUID) | Correlates all events for a call. |
| `session_id` | string | Live runtime session identifier. |
| `schema_version` | string | Semantic version of the envelope/payload contract. |
| `trace_id` | string | OpenTelemetry trace, propagated from the control plane. |
| `payload` | object | Event-specific detail (§3, §4). |

### 2.2 Common payload attributes
Where meaningful, `payload` carries a consistent set of attributes so analytics,
cost, and observability derive from one shape:

| Attribute | Type | Meaning |
|---|---|---|
| `tenant_id` | string | Echo of tenant for payload-local consumers. |
| `agent_id` | string | Echo of agent. |
| `call_id` | string | Echo of call. |
| `session_id` | string | Echo of session. |
| `provider` | string | Provider/adapter used (e.g. `sarvam-stt`, `sarvam-bulbul-v3`, telephony provider), behind the provider abstraction. |
| `latency_ms` | integer | Stage latency; feeds TTFA and latency targets. |
| `estimated_cost_inr` | number | Stage cost in **INR**, from configured rates + measured usage (ADR-0005). Never a hard-coded price. |
| `status` | string | `ok` / `error` / stage-specific. |

---

## 3. Call lifecycle event types

Events are fine-grained and ordered by `occurred_at`. Not every call emits every
event (e.g. `tool.*` only when a tool runs). All events are immutable and
replay-safe.

| # | `event_type` | Meaning | Notable payload |
|---|---|---|---|
| 1 | `call.started` | Call record initialized | `direction`, `from_number`, `to_number` |
| 2 | `call.connected` | Media path established | `provider`, `latency_ms` |
| 3 | `stt.started` | Speech-to-text began for a turn | `provider`, `language` |
| 4 | `stt.completed` | Transcript segment produced | `provider`, `latency_ms`, `text_len`, `language`, `estimated_cost_inr` |
| 5 | `intent.detected` | Turn routed / intent classified | `intent`, `routing_strategy` |
| 6 | `rag.started` | Knowledge retrieval began | `knowledge_base_id` |
| 7 | `rag.completed` | Retrieval finished | `latency_ms`, `chunks`, `cache_hit` |
| 8 | `tool.started` | Tool invocation began (via Tool Gateway) | `tool_id`, `tool_execution_id` |
| 9 | `tool.completed` | Tool succeeded | `tool_id`, `latency_ms`, `estimated_cost_inr`, `status: ok` |
| 10 | `tool.failed` | Tool failed/timed out | `tool_id`, `error`, `attempts`, `status: error` |
| 11 | `llm.started` | LLM generation began | `provider`, `model`, `route` (fast/fallback) |
| 12 | `llm.completed` | LLM generation finished | `provider`, `latency_ms`, `input_tokens`, `output_tokens`, `estimated_cost_inr` |
| 13 | `tts.started` | Speech synthesis began | `provider`, `voice`, `language` |
| 14 | `tts.first_audio` | First audio byte ready (TTFA marker) | `provider`, `latency_ms` |
| 15 | `tts.completed` | Synthesis finished | `provider`, `chars`, `latency_ms`, `estimated_cost_inr` |
| 16 | `human.transfer_requested` | Escalation to a human triggered | `reason`, `target` |
| 17 | `recording.ready` | Recording stored | `storage_key`, `duration_ms`, `retention_until` |
| 18 | `transcript.ready` | Full transcript assembled | `language`, `segments` |
| 19 | `call.evaluated` | Quality/eval scoring completed | `scores`, `flags` |
| 20 | `call.ended` | Terminal state reached | `status`, `outcome`, `duration_ms`, `estimated_cost_inr` |

`routing_strategy` reflects the routing hierarchy
(deterministic → business-state → tool → RAG → fast LLM → policy-gated
fallback). Use of a fallback provider carries a recorded policy reason
(ADR-0002, ADR-0004).

---

## 4. Representative events

### 4.1 `call.started`
```json
{
  "event_id": "evt_...01",
  "event_type": "call.started",
  "occurred_at": "2026-09-01T09:41:00.010Z",
  "tenant_id": "org_9a0e2b7d5a2c",
  "agent_id": "agt_2b7d5a2c1f01",
  "call_id": "call_77cc88dd",
  "session_id": "sess_5f6a7b8c",
  "schema_version": "1.0",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "payload": {
    "direction": "inbound",
    "from_number": "+9198XXXXXXXX",
    "to_number": "+9180XXXXXXXX",
    "provider": "telephony-sip",
    "status": "ok"
  }
}
```

### 4.2 `llm.completed`
```json
{
  "event_id": "evt_...12",
  "event_type": "llm.completed",
  "occurred_at": "2026-09-01T09:41:02.870Z",
  "tenant_id": "org_9a0e2b7d5a2c",
  "agent_id": "agt_2b7d5a2c1f01",
  "call_id": "call_77cc88dd",
  "session_id": "sess_5f6a7b8c",
  "schema_version": "1.0",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "payload": {
    "provider": "sarvam-llm",
    "model": "sarvam-105b",
    "route": "fast",
    "input_tokens": 512,
    "output_tokens": 84,
    "latency_ms": 220,
    "estimated_cost_inr": 0.021,
    "status": "ok"
  }
}
```

### 4.3 `call.ended`
```json
{
  "event_id": "evt_...20",
  "event_type": "call.ended",
  "occurred_at": "2026-09-01T09:43:31.500Z",
  "tenant_id": "org_9a0e2b7d5a2c",
  "agent_id": "agt_2b7d5a2c1f01",
  "call_id": "call_77cc88dd",
  "session_id": "sess_5f6a7b8c",
  "schema_version": "1.0",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "payload": {
    "status": "completed",
    "outcome": "appointment_booked",
    "duration_ms": 151000,
    "estimated_cost_inr": 8.90
  }
}
```

---

## 5. Delivery guarantees
- **At-least-once** delivery with `event_id` idempotency at the ingress.
- **Ordering** is by `occurred_at`; consumers must tolerate out-of-order arrival
  and reconcile via `event_id` + `call_id`.
- **Immutability:** events are facts about the past and are never mutated;
  corrections are new events, never edits.
- **Replay-safe:** re-delivering any event (up to the freshness window) yields
  the same durable state and is rejected past the window as a replay.

## 6. Schema evolution
- `schema_version` is bumped on any breaking envelope/payload change.
- New optional payload attributes are additive within a version.
- Consumers must ignore unknown fields.
