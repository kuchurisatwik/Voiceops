# **VOICEOPS — API SPECIFICATION** 

Service boundaries and contracts for the AI Voice Agent SaaS 

Version 0.1  •  MVP baseline  •  Aligned with PRD, System Architecture, AI Voice Agent Architecture, and UX/Product Design 

## **1. Purpose & Scope** 

This document defines the external API and internal service contracts for VoiceOps. It covers tenant/workspace management, agents, phone numbers, calls, knowledge, memory, tools, deployments, analytics, usage, and billing. It is intentionally brief; detailed implementation belongs in code and OpenAPI schemas generated from FastAPI. 

- Primary style: REST/JSON over HTTPS for control-plane APIs; WebSocket/SIP/media is handled by LiveKit and telephony providers. 

- Every tenant-facing request is authenticated and scoped by organization/workspace. 

- Long-running work uses asynchronous jobs/events rather than blocking API requests. 

## **2. Service Boundaries** 

|**Service**|**Responsibility**|**Key interfaces**|
|---|---|---|
|API Gateway / FastAPI|Auth, validation, tenant scoping, CRUD, rate<br>limits|REST / OpenAPI|
|Agent Service|Agent confg, versions, goals, deployment<br>state|/agents, /deployments|
|Call Service|Call metadata, transcripts, outcomes, call<br>events|/calls, /call-events|
|Knowledge Service|Document ingestion, chunking, retrieval<br>confguration|/knowledge-bases, /documents|
|Tool Gateway|Tool registry, permission checks,<br>execution/audit|/tools, internal RPC|
|Runtime Adapter|LiveKit session lifecycle and provider<br>abstraction|Internal service/API|
|Billing & Usage|Metering, limits, invoice inputs|/usage, /billing|
|Analytics|Aggregations and dashboards|/analytics|
|Integration Service|Calendar, CRM, webhooks and third-party<br>connectors|/integrations|



## **3. Core API Conventions** 

|**Item**|**Standard**|
|---|---|
|Base URL|https://api.<domain>/v1|
|Format|application/json|
|Auth|Bearer access token; service-to-service auth for internal calls|
|Tenant scope|organization_id derived from authenticated principal; never trusted<br>from client body|
|IDs|Opaque UUID/ULID-style IDs; do not expose sequential DB IDs|
|Idempotency|Required for create/deploy/action endpoints that may be retried|
|Pagination|limit + cursor; stable ordering|
|Errors|Structured JSON: code, message, details, request_id|



VoiceOps API Specification • v0.1 

|Tracing|X-Request-ID + OpenTelemetry trace context|
|---|---|
|Versioning|URL major version; backward-compatible additions within v1|



## **4. Authentication, Authorization & Tenant Isolation** 

- User/API access: short-lived access token + refresh/session mechanism. 

- Roles: Owner, Admin, Agent Manager, Analyst, Viewer. Permissions are enforced server-side. 

- Tool execution must perform an independent permission check even when an LLM requests the tool. 

- All primary entities carry tenant ownership; cross-tenant object access must return 404/403 without leaking existence. 

- Secrets and provider credentials are stored in AWS Secrets Manager or an equivalent secret store, never in API payloads or source control. 

## **5. Core Resources & Endpoints** 

|**Resource**|**Representative endpoints**|**Notes**|
|---|---|---|
|Agents|POST /agents; GET /agents/{id}; PATCH<br>/agents/{id}; POST /agents/{id}/deploy|Versioned confguration; deploy creates<br>immutable agent version|
|Phone Numbers|GET /phone-numbers; POST /phone-<br>numbers; POST /phone-numbers/{id}/assign|Provider abstraction for Twilio/Telnyx/SIP|
|Calls|GET /calls; GET /calls/{id}; POST<br>/calls/{id}/terminate|Call metadata, outcome, cost, latency<br>summary|
|Transcripts|GET /calls/{id}/transcript|Speaker turns, timestamps,<br>confdence/metadata when available|
|Knowledge|POST /knowledge-bases; POST /documents;<br>GET /documents/{id}|Async ingestion; pgvector initially|
|Tools|POST /tools; GET /tools; POST<br>/tools/{id}/test|Schemas, permissions, timeout, retry, audit<br>settings|
|Integrations|GET /integrations; POST<br>/integrations/{type}/connect|OAuth/API credentials are never returned<br>after creation|
|Analytics|GET /analytics/overview; GET<br>/analytics/agents; GET /analytics/costs|Pre-aggregated/optimized read models|
|Usage/Billing|GET /usage; GET /billing/subscription|Meter call minutes, AI usage, phone<br>numbers, storage and add-ons|



## **6. Representative Request/Response Contracts** 

### **Create Agent** 

POST /v1/agents 

Request: { name, description, language, model, voice, goals[], tools[], knowledge_base_id, business_profile } 

Response: { agent_id, version, status="draft", created_at } 

### **Deploy Agent** 

POST /v1/agents/{agent_id}/deploy 

Request: { version, phone_number_id, environment, idempotency_key } 

Response: { deployment_id, status="queued" } 

Behavior: validates configuration, tool permissions, phone mapping, provider settings; deployment completion is emitted as an event. 

### **Execute Tool (internal)** 

POST /internal/tools/{tool_id}/execute 

Request: { tenant_id, agent_id, call_id, arguments, deadline_ms } 

VoiceOps API Specification • v0.1 

Response: { execution_id, status, result, latency_ms } 

Behavior: authorization → schema validation → idempotency check → provider/API call → audit event. 

## **7. Call & Realtime Event Contract** 

The realtime voice session is handled by LiveKit Agents and telephony providers. The control plane receives durable lifecycle events. Typical events: 

- call.started 

- call.connected 

- call.transcript.updated 

- tool.started 

- tool.completed 

- tool.failed 

- human.transfer_requested 

- call.ended 

- recording.ready 

- transcript.ready 

- call.evaluated 

Event envelope: { event_id, event_type, occurred_at, tenant_id, agent_id, call_id, payload, schema_version, trace_id }. Events are immutable and safe to replay. 

## **8. Async Jobs & Reliability** 

- Document ingestion, recording post-processing, analytics aggregation, evaluation, and billing reconciliation are asynchronous jobs. 

- Use idempotency keys for deploy, purchase-number, payment, and other side-effecting operations. 

- Use bounded retries with exponential backoff for transient provider failures; do not retry non-idempotent operations blindly. 

- Set explicit deadlines for STT, LLM, TTS, RAG and business tools. A call should fall back to a safe response or human transfer on timeout. 

- Return request_id/trace_id to the client so a failed call can be traced across services. 

## **9. Security & Privacy Requirements** 

- TLS for all external and internal API traffic; encryption at rest for databases, recordings and documents. 

- Recording/transcript access is role-checked and tenant-scoped; access is audit logged. 

- PII-sensitive fields should be minimized, redacted in logs, and retained only according to the product retention policy. 

- Provider webhooks must be signature-verified and replay-protected. 

- API rate limits apply per organization, user, endpoint class and provider-facing integration. 

## **10. Alignment With Other Project Documents** 

|**Document**|**API dependency**|
|---|---|
|PRD|Defnes product features exposed by the APIs: agents, calls,<br>knowledge, tools, phone numbers, analytics, billing.|
|System Architecture|Defnes FastAPI control plane, PostgreSQL, Redis, S3, LiveKit,<br>external AI/telephony services, and observability boundaries.|
|AI Voice Agent Architecture|Defnes runtime actions represented by APIs/events: STT, context,<br>LLM, RAG, memory, tool calling, TTS, handof.|
|UX/Product Design|Maps screens/actions to endpoints and resource states; UI must<br>not implement business rules that belong in APIs.|
|Future DB/Data Model|Will be the source of truth for entity felds, relationships, constraints<br>and indexes.|
|Future Security/Compliance Docs|Will defne control requirements for authentication, tenant|



VoiceOps API Specification • v0.1 

isolation, audit logs, retention, incident handling and vendor access. 

## **11. MVP Non-Goals** 

- No public SDK for arbitrary third-party developers in MVP unless required by a customer integration. 

- No direct client access to internal tool/database services. 

- No provider-specific fields leaking through generic APIs; provider-specific details remain in adapter configuration. 

- No synchronous analytics recomputation on every call; use event-driven aggregation. 

## **12. Definition of Done** 

- All production endpoints have OpenAPI schemas, authentication rules, validation and structured errors. 

- Every side-effecting endpoint supports idempotency where retries are possible. 

- Tenant isolation and role-based authorization are tested. 

- Call events, tool execution and billing usage are traceable by call_id and request/trace IDs. 

- Provider adapters can be swapped without changing public API contracts. 

VoiceOps API Specification • v0.1 

