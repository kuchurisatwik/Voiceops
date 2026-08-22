VoiceOps | Database & Data Model 

VoiceOps - Database & Data Model 

_Brief architecture-aligned specification | Version 1.0_ 

# **1. Purpose** 

Defines the logical data model supporting the PRD, System Architecture, AI Voice Agent Architecture, and UX/Product Design. The model is multi-tenant, audit-friendly, and supports agents, calls, workflows, knowledge, memory, tools, usage, billing, and analytics. 

# **2. Design Principles** 

- Tenant isolation is mandatory: every customer-owned record is scoped to an organization/workspace. 

- PostgreSQL is the system of record; pgvector is used initially for semantic knowledge retrieval. 

- Redis holds ephemeral call/session state; S3 stores recordings and uploaded source files. 

- Version agent configuration so deployed calls always reference an immutable agent version. 

- Usage and call events are append-oriented for billing, analytics, and auditability. 

- PII/voice data is access-controlled, encrypted, retained according to policy, and deletable. 

# **3. Core Entity Model** 

Organization -> Users / Agents / Customers / Phone Numbers / Billing Agent -> Agent Versions / Workflows / Tools / Knowledge Bases / Calls Customer -> Calls -> Transcript / Recording / Tool Executions / Goal Results Knowledge Base -> Documents -> Chunks + Embeddings Organization -> Usage Events -> Billing / Analytics 

# **4. Core Tables** 

|**Entity**|**Purpose**|**Key felds**|
|---|---|---|
|organizations|Tenant/workspace boundary|<br>id,name, plan_id,status,created_at|
|users|Identityand membership|id,email,auth_provider_id,status|
|organization_members|RBAC membership|organization_id,user_id,role|
|agents|Logical AI agent|id, organization_id, name, status,<br>current_version_id|
|agent_versions<br>|Immutable deployed confguration<br>|id, agent_id, prompt, model_confg,<br>voice_confg,rules,version<br>|
|workfows|Business conversation fow|id, agent_version_id, defnition_json,<br>version|
|goals|Desired call outcomes|id,agent_id,name,criteria,status|
|phone_numbers|Inbound/outbound identities|id, organization_id, provider, number,<br>agent_id,status|
|customers|End-customer identity|id, organization_id, phone, name,<br>attributes_json|
|calls|Call/session metadata|id, organization_id, agent_id,<br>customer_id, direction, status,<br>started_at, ended_at, duration_ms,<br>outcome|
|call_events|Fine-grained execution/audit events|id, call_id, event_type, timestamp,<br>payload_json, latency_ms,<br>cost_estimate|



Confidential - Project Documentation 

|||VoiceOps|Database & Data Model|
|---|---|---|
|transcripts|Conversation transcript|id, call_id, segments_json, language,<br>status|
|recordings<br>|Audio object references|id, call_id, storage_key, duration_ms,<br>retention_until|
|tool_defnitions|Available business tools|id, organization_id, name,<br>schema_json, permission_policy|
|tool_executions|Actual tool invocations|id, call_id, tool_id, arguments_json,<br>result_json,status,latency_ms|
|knowledge_bases|Business knowledge container|id,organization_id,name,status|
|documents|Uploaded/connected sources|id, knowledge_base_id, source_type,<br>storage_key/url,status,checksum|
|document_chunks|Retrieval units|id, document_id, chunk_text,<br>metadata_json,embedding|
|memories|Persistent customer/agent memory|id, organization_id, customer_id, type,<br>content,metadata_json,confdence|
|usage_events|Billable usage facts|id, organization_id, call_id, provider,<br>metric, quantity,unit_cost,total_cost|
|subscriptions|Commercial plan state|id, organization_id,<br>provider_customer_id, plan, status,<br>period_start, period_end|
|audit_logs|Security/compliance trail|id, organization_id, actor_id, action,<br>resource_type, resource_id,<br>metadata_json,timestamp|



# **5. Relationships & Ownership** 

- Organization owns all tenant resources. Never query customer-owned records without organization_id filtering. 

- Agent owns versions, goals, workflows, and assigned phone numbers. 

- Call references exactly one organization and agent; customer_id may be nullable for unknown callers. 

- Documents belong to a knowledge base; chunks belong to documents; embeddings are stored with chunks. 

- Tool executions always reference the tool definition used at runtime and the call that initiated it. 

- Agent versions are immutable after deployment; configuration changes create a new version. 

# **6. Runtime State** 

Redis stores temporary state only: active call context, turn state, tool locks/idempotency keys, rate limits, short-lived caches, and queue metadata. PostgreSQL remains the source of truth for durable business state. 

Redis key example: 

voice:{organization_id}:call:{call_id}:state 

Contains: current_intent, goal_state, collected_slots, active_workflow_node, last_activity 

# **7. Knowledge & RAG Model** 

- Source documents are normalized, chunked, embedded, and stored under a knowledge_base_id. 

- Chunks include metadata for tenant, document, section, language, and access policy. 

- Initial retrieval: PostgreSQL + pgvector; future scale may introduce a dedicated vector store without changing the logical model. 

- Retrieval results are context only; the LLM never becomes the source of truth for dynamic business data. 

Confidential - Project Documentation 

VoiceOps | Database & Data Model 

# **8. Call Data Lifecycle** 

CALL START -> call row created -> streaming events -> transcript/recording -> outcome/goal result -> usage events -> analytics aggregation -> retention/deletion policy 

# **9. Security & Compliance Alignment** 

- Row-level tenant isolation at application and database layers where practical. 

- RBAC for users, agents, analytics, recordings, billing, and admin actions. 

- Encryption in transit and at rest; secrets stored outside the database in the cloud secret manager. 

- Recording/transcript access is audited; retention_until supports policy-based deletion. 

- Audit logs are append-only from the application perspective. 

- Sensitive values in logs/events should be redacted or tokenized. 

# **10. Performance & Scalability** 

- Index every high-frequency lookup by organization_id plus relevant identifier/timestamp. 

- Use time-based indexes/partitioning later for high-volume calls and call_events. 

- Paginate calls, events, transcripts, and usage data; never load entire histories into an API response. 

- Use async workers for document ingestion, embedding, transcript post-processing, analytics aggregation, and billing aggregation. 

- Keep large binary data in object storage, not PostgreSQL. 

# **11. Required Indexes (Initial)** 

organizations(id) 

organization_members(organization_id, user_id) agents(organization_id, status) agent_versions(agent_id, version) phone_numbers(organization_id, number) calls(organization_id, started_at DESC) calls(agent_id, started_at DESC) calls(customer_id, started_at DESC) call_events(call_id, timestamp) tool_executions(call_id, created_at) documents(knowledge_base_id, status) document_chunks(document_id) memories(organization_id, customer_id) usage_events(organization_id, timestamp) audit_logs(organization_id, timestamp) 

# **12. Document Connections** 

- PRD: defines these as product capabilities and entities. 

- System Architecture: maps PostgreSQL, Redis, S3, pgvector, and services to this logical model. 

- AI Voice Agent Architecture: consumes agent_versions, workflows, goals, tools, memory, knowledge, calls, and call_events. 

- UX/Product Design: UI screens map directly to agents, calls, phone numbers, knowledge, analytics, billing, and settings entities. 

- Future API Specification: API resources will map to these entities and enforce tenant/RBAC rules. 

- Future Security Architecture: will define encryption, access, retention, audit, and isolation controls over this model. 

Confidential - Project Documentation 

VoiceOps | Database & Data Model 

# **13. MVP Scope** 

- Implement organizations, users/memberships, agents/agent_versions, phone_numbers, calls, transcripts, recordings, tool_definitions/tool_executions, knowledge_bases/documents/chunks, customers, memories, usage_events, and audit_logs. 

- Keep billing records minimal initially; expand after usage metering is proven. 

- Use JSONB for evolving agent/workflow/tool configuration while keeping core relationships relational. 

**Next linked document: API Specification.** It should expose these resources, events, validation rules, authentication, RBAC, idempotency, pagination, and error contracts. 

Confidential - Project Documentation 

