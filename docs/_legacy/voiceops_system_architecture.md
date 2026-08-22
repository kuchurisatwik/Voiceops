# **VOICEOPS - SYSTEM ARCHITECTURE** 

AI Voice Agent SaaS | Architecture v1.0 

_Purpose: define the connected technical architecture for agent creation, realtime calls, business logic, RAG, memory, tools, monitoring, billing, security, and future scale._ 

## **1. High-Level Architecture** 

CUSTOMER / CALLER | TELEPHONY / SIP | LIVEKIT RUNTIME | +--------------+--------------+ |              |              | STT         AGENT RUNTIME      TTS |              |              | |      +-------+--------+     | |      |  Context /     |     | |      |  Workflow      |     | |      +---+---+---+----+     | |          |   |   |          | |          v   v   v          | |        RAG Memory Tools    | |          |   |   |          | |          +---+---+----------+ |              | +--------------+ | OBSERVABILITY | PostgreSQL / Redis / S3 

Web control plane: Next.js dashboard -> FastAPI API -> PostgreSQL, Redis, S3/Cloud storage. The control plane stores configuration; the realtime runtime executes calls. This separation keeps product logic independent from voice infrastructure. 

## **2. Architecture Principles** 

- Provider-agnostic: STT, LLM, TTS and telephony are behind provider interfaces so vendors can be changed without rewriting the product. 

- Realtime-first: use streaming STT/LLM/TTS, interruption handling and turn detection to reduce perceived latency. 

- Deterministic business actions: the LLM selects tools; a server-side tool gateway validates permissions and executes APIs. 

- Business knowledge is externalized: use RAG for documents, databases/APIs for live facts, and explicit memory/state for customer context. 

- Multi-tenant by design: every tenant-owned record, cache key, object path, and event carries an organization/workspace boundary. 

- Observable by default: every call becomes a traceable sequence of STT, LLM, RAG, tool, TTS and outcome events. 

VoiceOps System Architecture v1.0 

- Optimize after measurement: start with managed providers, then optimize the largest latency or cost component. 

## **3. Major Components** 

|**Layer**|**Primary component**|**Purpose**|**Key connections**|
|---|---|---|---|
|Web app|Next.js / React|Agent builder, dashboard,<br>workfows,billing,settings|FastAPI|
|API/control plane|FastAPI|Auth, CRUD, orchestration,<br>tenancy, billing, provider<br>confg|Postgres, Redis, S3|
|Realtime voice|LiveKit Agents|Audio sessions, SIP/WebRTC,<br>turn detection, interruption<br>handling|Telephony, STT, LLM, TTS|
|Telephony|Twilio/Telnyx/SIP|Inbound/outbound calls and<br>phone numbers|LiveKit|
|STT|Deepgram Flux initially|Realtime speech recognition<br>and turn detection|LiveKit|
|LLM|GPT-4.1 mini initially|Reasoning, intent, tool<br>selection, response<br>generation|Runtime, RAG, tools|
|TTS|Cartesia / Deepgram initially|Low-latencyspeech synthesis|LiveKit|
|Database|PostgreSQL|Tenants, agents, calls,<br>workfows,usage,memories|FastAPI, workers|
|Vector search|pgvector initially|Business knowledge retrieval|Postgres,RAG service|
|Cache/state|Redis/Valkey|Active call state, caching, rate<br>limits, queues|Runtime, API, workers|
|Object storage|S3|Recordings, documents,<br>exports|Workers, dashboard|
|Observability|OpenTelemetry +<br>Prometheus/Grafana + Sentry|Latency, errors, traces,<br>provider health|All services|
|Async jobs|SQS/Celery/Dramatiq|Document processing,<br>summaries, analytics, billing<br>aggregation|API, Postgres, S3|



## **4. Core User-to-Call Flow** 

1. User creates a workspace and agent in the Next.js application. 

2. FastAPI stores agent configuration, goals, voice, workflows, tools and knowledge references in PostgreSQL. 

3. User connects a phone number through the telephony provider and maps it to the agent. 

4. Incoming call reaches the telephony provider and is connected into LiveKit. 

5. LiveKit streams audio to the STT provider. 

6. The Agent Runtime builds context from current conversation state, agent rules, customer memory and relevant knowledge. 

7. The LLM chooses: direct response, RAG retrieval, tool call, workflow transition, or human transfer. 

8. If a tool is requested, the Tool Gateway validates schema, tenant, permissions, timeout and idempotency before execution. 

9. The LLM response is streamed to TTS and audio is returned to the caller. 

10. Call events, transcript, recording reference, tool events, latency and cost data are persisted asynchronously. 

VoiceOps System Architecture v1.0 

11. After the call, workers generate summary, outcome, goal result and analytics without blocking the live conversation. 

## **5. Agent Runtime Context** 

Every turn should construct a bounded context rather than sending the complete history or complete business knowledge to the model. 

- Agent configuration: identity, purpose, tone, rules, goals, escalation policy. 

- Conversation state: active intent, collected fields, current workflow node, pending confirmation. 

- Short-term context: recent messages only. 

- Customer memory: durable facts and prior relevant interactions. 

- RAG context: only top relevant knowledge chunks. 

- Tool definitions: only tools enabled for this agent. 

- Runtime policy: token, timeout, safety, language and response constraints. 

## **6. Tool Gateway** 

The LLM never receives direct database or privileged infrastructure access. All actions pass through a controlled gateway. 

- Tool registry defines name, description, JSON schema, permissions and version. 

- Authorization verifies organization, agent and role permissions. 

- Validation verifies required parameters and data types. 

- Idempotency prevents duplicate bookings, payments or CRM updates. 

- Timeouts and retries are tool-specific; unsafe or non-idempotent actions should not be blindly retried. 

- Every execution is audited with call_id, tool_id, arguments hash, result status and duration. 

## **7. RAG, Memory and Business Data** 

|**Data type**|**System of record**|**Runtime use**|
|---|---|---|
|Current call state|Redis|Fast access duringconversation|
|Customerprofle/facts|PostgreSQL|Durablepersonalized context|
|Business documents|S3 + PostgreSQL metadata|Source fles and versions|
|Document embeddings|pgvector|<br>Semantic retrieval|
|Live business facts|Business APIs / tools|Authoritative realtime data|
|Call transcript/summary|PostgreSQL + S3 where appropriate|Monitoring,analytics, QA|



## **8. Data and Service Boundaries** 

- Control plane services own durable configuration and tenant data. 

- Realtime services own active media/session state only and publish durable events asynchronously. 

- Workers perform expensive/non-realtime tasks such as document ingestion, call summaries, analytics and billing aggregation. 

- PostgreSQL is the source of truth for product state. Redis is not the permanent source of truth. 

- S3 stores large immutable objects; database stores metadata and references. 

## **9. Multi-Tenancy and Security** 

- Every request resolves an authenticated user and organization context. 

- All database access is tenant-scoped; never trust tenant_id supplied only by the client. 

VoiceOps System Architecture v1.0 

- Use RBAC for owner, admin, manager, analyst and viewer roles. 

- Secrets/API keys are stored in AWS Secrets Manager or an equivalent secret store, never in the database as plaintext. 

- Encrypt data in transit and at rest; restrict recording and transcript access to authorized roles. 

- Audit agent configuration changes, tool executions, access to recordings/transcripts, exports and billing actions. 

## **10. Reliability, Scalability and Latency** 

- Stream all realtime audio and model output. 

- Keep synchronous call-path work minimal: authentication/session setup, context retrieval, model/tool decisions and TTS. 

- Move summaries, analytics, billing aggregation and document processing to async workers. 

- Use connection pooling for PostgreSQL and Redis. 

- Use timeouts and circuit breakers around external providers. 

- Keep provider fallbacks configurable per tenant/agent. 

- Scale API workers horizontally; scale voice workers based on concurrent sessions; scale database separately. 

- Track time-to-first-audio as the primary user-perceived latency metric. 

## **11. Observability** 

Every call should produce a correlated trace using organization_id, agent_id, call_id and session_id. 

- Metrics: calls, success rate, transfer rate, goal completion, latency, provider errors, cost/minute and concurrency. 

- Traces: STT, context build, RAG, LLM, tool, TTS and telephony segments. 

- Logs: structured JSON logs without sensitive transcript content by default. 

- Business analytics: outcome, intent, sentiment, cost and agent quality score. 

## **12. Deployment - Initial Production** 

- Next.js: AWS CloudFront + managed/static hosting or containerized app. 

- FastAPI: AWS ECS/Fargate with autoscaling. 

- PostgreSQL: Amazon RDS PostgreSQL. 

- Redis/Valkey: managed cache. 

- S3: recordings and documents. 

- LiveKit Cloud: realtime agent/telephony runtime initially. 

- CI/CD: GitHub Actions -> image registry -> ECS deployment. 

- Secrets: AWS Secrets Manager. 

- Observability: OpenTelemetry -> monitoring stack. 

## **13. Future Scaling Path** 

- Phase 1: managed realtime and AI providers; single-region production. 

- Phase 2: provider routing, queue-based workers, stronger RAG and multi-region data strategy. 

- Phase 3: dedicated voice runtime capacity for high-volume tenants and stronger isolation. 

- Phase 4: Kubernetes/EKS only when concurrency, deployment independence and infrastructure economics justify the added operational complexity. 

- Phase 5: optional self-hosted model or speech providers behind the same provider interfaces. 

VoiceOps System Architecture v1.0 

## **14. Key Non-Functional Targets** 

|**Area**|**Initial target**<br>|**Measurement**|
|---|---|---|
|Realtime response|Target < 800 ms time-to-frst-audio for<br>common turns|Call trace p50/p95|
|Tool execution|Prefer < 300 ms for internal tools|Tool durationp50/p95|
|RAG retrieval|Prefer < 100 ms before modelgeneration<br>|Retriever latency|
|Availability|Defneproduction SLOper release stage|Uptime / failed calls|
|Tenant isolation|100% isolation|Securitytests + audit|
|Billingaccuracy|Deterministic usage events|Reconciliationjobs|



## **15. Connected Documentation Set** 

This architecture document is the technical parent for the remaining project documents. Each document must reference the components and boundaries defined here. 

- PRD -> defines what the system must do. 

- UX/Product Design -> maps to the control-plane modules and user flows. 

- API Specification -> defines the FastAPI contracts shown in this architecture. 

- Database Design -> defines PostgreSQL entities referenced here. 

- Agent Architecture -> expands the realtime and AI runtime. 

- RAG/Memory Specification -> expands context construction and retrieval. 

- Tool Specification -> expands the Tool Gateway. 

- Security Architecture -> expands tenancy, secrets, encryption and audit controls. 

- Deployment Architecture -> expands AWS networking and environments. 

- AI Evaluation -> measures quality, latency and cost of the runtime. 

- Billing/Unit Economics -> consumes usage events produced by the call runtime. 

**Architecture decision summary:** Start with a modular control plane and a managed realtime voice runtime. Keep STT, LLM, TTS and telephony replaceable. Keep the live call path small and fast, and move durable/expensive work to asynchronous workers. 

VoiceOps System Architecture v1.0 

