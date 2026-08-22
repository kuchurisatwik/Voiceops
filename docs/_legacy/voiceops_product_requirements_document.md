**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

### **VOICEOPS** 

# **Product Requirements Document** 

A configurable AI voice-agent platform for creating, deploying, operating, and monitoring business-specific voice agents. 

|**Document**|**Value**|
|---|---|
|**Product**|VoiceOps — AI Voice Agent Platform|
|**Document type**|Product Requirements Document (PRD)|
|**Version**|0.1 — Foundation Draft|
|**Date**|16 August 2026|
|**Status**|Draft / Architecture & MVP Planning|
|**Primary audience**|Founders, Product, Design, Engineering, DevOps, Security|



#### **Document purpose** 

This PRD is the product source of truth for the first production-oriented version of VoiceOps. It defines the customer problem, product scope, user experience, functional requirements, non-functional requirements, MVP boundaries, success metrics, and acceptance criteria. It intentionally avoids locking the product to a single AI, telephony, STT, TTS, or realtime provider. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

## **Document Map** 

|**Section**|**What it answers**|
|---|---|
|1. Executive Summary|What are we building and why?|
|2. Problem & Opportunity|What customer problem are we solving?|
|3. Goals & Non-Goals|What does success look like and what is out of scope?|
|4. Target Users & Personas|Who will use the product?|
|5. Product Principles|What design and engineering principles guide decisions?|
|6. Core User Journeys|How does a customer go from signup to production calls?|
|7. Product Scope|What capabilities belong in the platform?|
|8. Functional Requirements|What must the system do?|
|9. Voice Agent Experience|How should a call behave?|
|10. Data, Memory & Knowledge|How should agent context work?|
|11. Reliability, Security & Compliance|What quality and security baseline is required?|
|12. Non-Functional Requirements<br>|How fast, reliable, scalable and observable must it be?<br>|
|13. MVP Defnition & Phases|What do we build frst?|
|14. Success Metrics|How will we measure product and technical success?|
|15. Acceptance Criteria|When is MVP considered ready?|
|16. Risks & Dependencies|What could prevent success?|
|17. Open Questions|What must be decided before later phases?|



## **1. Executive Summary** 

VoiceOps is a multi-tenant SaaS platform that allows businesses to create and operate AI voice agents for inbound and outbound phone conversations without requiring the business owner to understand telephony, speech models, prompts, agent orchestration, retrieval systems, or backend integrations. 

The core product abstraction is an “AI employee.” A business defines what the agent is for, what it is allowed to do, what information it can access, what tools it can use, when it should transfer a caller to a human, and how success should be measured. VoiceOps turns these business settings into an executable voice-agent configuration and provides an operational layer for calls, transcripts, recordings, costs, quality and analytics. 

#### **Product thesis** 

The product should compete on business control and operational visibility rather than on owning a proprietary speech or foundation model. AI providers, telephony providers, and realtime infrastructure should be replaceable behind provider interfaces. 

### **1.1 Product statement** 

“Create, deploy and manage AI voice employees from one place.” 

### **1.2 Initial wedge** 

The initial product should focus on inbound business calls with clear, measurable tasks such as appointment booking, FAQ handling, lead qualification, order lookup, basic customer support, and human transfer. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

## **2. Problem & Opportunity** 

### **2.1 Customer problems** 

- Businesses want automated phone support but current voice-agent tooling can be too technical, fragmented, or difficult to operate at production quality. 

- A business often needs to configure telephony, voice, prompts, knowledge, workflows, integrations, recordings, analytics and billing across several tools. 

- A generic chatbot does not reliably perform business actions such as booking, rescheduling, order lookup or CRM updates. 

- Teams need visibility into what an agent said, what it did, why a call failed, how much the call cost, and whether the business goal was achieved. 

- Poor latency, weak turn-taking, hallucination, and unreliable tool usage can make an otherwise capable voice agent unusable in production. 

### **2.2 Opportunity** 

VoiceOps can unify the customer lifecycle into a single control plane: configure → test → deploy → monitor → evaluate → improve. The product can hide technical complexity from business users while retaining advanced controls for technical teams and agencies. 

## **3. Goals & Non-Goals** 

### **3.1 Product goals** 

- Enable a non-developer to create a production-ready business voice agent through guided configuration. 

- Provide a visual and structured way to define business goals, call behavior, tools, knowledge and escalation rules. 

- Provide reliable inbound calling with low perceived response latency and natural turn-taking. 

- Make business actions deterministic through explicit tools, permissions and workflows. 

- Give customers complete visibility into calls, transcripts, recordings, outcomes, costs and quality. 

- Support multi-tenant SaaS operation with strong tenant isolation and auditable access. 

- Keep AI, telephony, STT and TTS providers replaceable so cost and quality can be optimized over time. 

- Build the product so future self-hosted or private runtimes can be introduced without rewriting the product layer. 

### **3.2 Non-goals for MVP** 

- Training or pretraining a foundation model. 

- Building an in-house telecom carrier network. 

- Building custom realtime media infrastructure from scratch. 

- Serving every industry with deeply specialized workflows on day one. 

- Full outbound campaign management at enterprise scale. 

- Enterprise SSO/SAML, advanced SCIM provisioning and custom data residency as launch blockers. 

- Replacing a full CRM, call-center suite, or ERP. 

## **4. Target Users & Personas** 

|**Persona**|**Primary need**|**Primary product surface**|
|---|---|---|
|Business Owner|Create an agent that handles real<br>customer calls without technical setup.|Agent Builder, Calls, Analytics<br>|
|Operations Manager|<br>Monitor agents,review failed calls and|<br>Calls, QA,Analytics,Workfows|
||Confdential working document  •  Version 0.1  •  16 Aug|ust 2026|



**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

|Technical Admin|improve business outcomes.<br>Connect APIs, manage tools,<br>permissions and environments.|Integrations, Tools, Settings|
|---|---|---|
|Agency / Implementer|Create and manage agents for multiple<br>client businesses.|Workspaces, Templates, Agents, Usage|
|Enterprise / Security Reviewer|Understand data access, controls,<br>auditability and vendor usage.|Security, Audit, Settings|



## **5. Product Principles** 

1. Business-first, not model-first — users configure business outcomes, not model internals. 

2. Deterministic where possible — business-critical facts and actions come from tools, databases and explicit rules. 

3. Streaming by default — the system should minimize time-to-first-audio rather than waiting for complete responses. 

4. Provider-agnostic — STT, LLM, TTS, telephony and vector storage must be replaceable. 

5. Observable by design — every important call and tool event should be traceable. 

6. Least privilege — an agent can only access tools and information explicitly granted to it. 

7. Version everything that affects behavior — prompts, agent config, workflows, tools and model selection. 

8. Optimize with evidence — change providers or infrastructure based on measured cost, quality, latency and reliability. 

## **6. Core User Journeys** 

### **6.1 Create and deploy an inbound agent** 

1. Create an account and workspace. 

2. Select “Create Agent”. 

3. Choose a template or start from a blank agent. 

4. Enter business identity, purpose and operating hours. 

5. Define one or more goals such as booking, FAQ or lead capture. 

6. Choose voice, language and communication style. 

7. Add knowledge sources and business policies. 

8. Connect tools such as calendar, CRM, webhook or order lookup. 

9. Configure escalation and human-transfer conditions. 

10. Assign or purchase a phone number. 

11. Run test conversations and fix validation issues. 

12. Deploy a versioned agent configuration. 

13. Receive calls and monitor outcomes in the dashboard. 

### **6.2 Monitor a call** 

Calls dashboard → filter by agent/date/outcome → open call → listen to recording → read transcript → inspect tool calls → inspect AI evaluation → inspect cost → mark issue or create improvement action. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

### **6.3 Handle an agent failure** 

Call failure detected → identify stage (telephony/STT/LLM/tool/TTS) → inspect latency/error trace → determine customer impact → apply provider/workflow/prompt fix → run regression scenario → deploy new agent version. 

## **7. Product Scope** 

### **7.1 Core product modules** 

|**Module**|**MVP capability**|**Later expansion**|
|---|---|---|
|Workspace & Users|Multi-tenant workspace, users, basic<br>roles|SSO, SCIM, advanced enterprise roles|
|Agent Builder|Guided agent confguration|Advanced templates, agent cloning,<br>bulk management|
|Workfow|Basic branching and goal fow|Advanced visual workfow engine,<br>subfows|
|Knowledge|Upload text/PDF/web sources, search|Hybrid retrieval, reranking, advanced<br>citations|
|Tools|Calendar, webhook, transfer, simple<br>custom API|Marketplace, OAuth connectors,<br>complex actions|
|Telephony|Inbound number, routing, call status|Outbound campaigns, BYOC, multi-<br>provider routing|
|Calls|History, transcript, recording, outcome|Live monitoring, supervisor controls|
|Analytics|Usage, outcome, latency, cost|Cohort analysis, forecasting,<br>benchmarks|
|Billing|Usage metering and plans|Advanced invoicing, resellers, enterprise<br>contracts|
|Security|RBAC, secrets, audit events|SSO, SCIM, security center, customer-<br>managed keys|



## **8. Functional Requirements** 

### **8.1 Workspace & tenancy** 

FR-001  System SHALL isolate customer data by workspace/tenant. 

FR-002  System SHALL support multiple users within a workspace. 

FR-003  System SHALL record who created, changed, deployed, or deleted an agent configuration. 

FR-004  System SHALL support basic role-based permissions before production use. 

### **8.2 Agent creation** 

FR-010  User SHALL be able to create an agent from a template or blank configuration. FR-011  User SHALL define agent name, purpose, business identity and operating hours. FR-012  User SHALL define one or more goals and expected outcomes. 

FR-013  User SHALL define behavioral instructions, prohibited behavior and escalation rules. FR-014  User SHALL choose language and voice settings. 

FR-015  Agent configurations SHALL be versioned so a deployed version can be reproduced. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

### **8.3 Knowledge** 

FR-020  User SHALL upload supported knowledge sources. 

FR-021  System SHALL process and index knowledge sources asynchronously. 

FR-022  User SHALL see ingestion status and errors. 

FR-023  Runtime SHALL retrieve relevant knowledge only when needed. 

FR-024  Knowledge sources SHALL be scoped to the correct workspace and agent. 

### **8.4 Tools & actions** 

FR-030  System SHALL maintain a registry of tools available to agents. 

FR-031  Each tool SHALL declare name, purpose, input schema, output schema, timeout and permissions. FR-032  Runtime SHALL validate tool arguments before execution. 

FR-033  Agent SHALL only execute tools explicitly allowed by its configuration. 

FR-034  Tool executions SHALL be logged with timing, status and sanitized request/result metadata. FR-035  Destructive or high-risk actions SHALL support confirmation or human approval rules. 

### **8.5 Telephony** 

FR-040  User SHALL assign a phone number to an agent. 

FR-041  System SHALL show call status and direction. 

FR-042  System SHALL support human transfer and agent termination controls. 

FR-043  System SHALL handle provider failures without exposing internal implementation details to callers. 

### **8.6 Calls & monitoring** 

FR-050  System SHALL store call metadata, transcript, outcome and cost data subject to retention policy. FR-051  User SHALL be able to filter and search calls. 

FR-052  User SHALL be able to inspect a single call end-to-end. 

FR-053  System SHALL display agent, caller, duration, outcome, tool usage, latency and cost. 

FR-054  System SHALL distinguish successful, failed, transferred, abandoned and other configured outcomes. 

### **8.7 Billing & usage** 

FR-060  System SHALL meter billable usage independently of provider-specific implementation. 

FR-061  System SHALL calculate estimated cost for each call and aggregate by agent/workspace/date. FR-062  System SHALL support plan limits and usage notifications. 

## **9. Voice Agent Experience Requirements** 

### **9.1 Conversation behavior** 

- Agent should begin speaking promptly after the caller finishes a turn. 

- Agent should support interruption and should stop or adapt speech when the caller interrupts. 

- Agent should keep responses concise enough for natural phone conversations. 

- Agent should ask one necessary clarification at a time unless a workflow explicitly requires a batch of information. 

Confidential working document  •  Version 0.1  •  16 August 2026 

##### **VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

- Agent should never invent unavailable business facts when a knowledge source or tool is required. 

- 

- 

- Agent should clearly disclose transfer/handoff when escalating to a human. 

- Agent should gracefully recover from tool errors, timeouts and unavailable data. 

### **9.2 Response priority** 

|**Priority**|**Source of truth**|
|---|---|
|1|Explicit system/business policy and safety rules|
|2|Current verifed tool result or workfow state|
|3|Relevant business knowledge retrieved from approved<br>sources|
|4|Conversation context and customer memory|
|5|General model knowledge for low-risk conversational content|



## **10. Data, Memory & Knowledge Requirements** 

### **10.1 Context layers** 

|**Layer**|**Purpose**|**Typical storage**|
|---|---|---|
|Current turn|Immediate user utterance and partial<br>conversation state|Realtime session state|
|Short-term conversation|Recent messages needed for continuity|Runtime/session cache|
|Task state|Current goal, slots, workfow state and<br>pending actions|PostgreSQL + runtime cache|
|Customer memory|Persistent business-relevant facts and<br>preferences|PostgreSQL|
|Business knowledge|Documents, policies, FAQs and<br>approved content|PostgreSQL + pgvector / later vector DB|
|Call history|Historical transcripts, outcomes,<br>recordings and metrics|PostgreSQL + object storage|



### **10.2 Knowledge retrieval requirements** 

- Retrieval SHALL be scoped to the current tenant and agent. 

- Retrieved content SHOULD include source metadata so operators can understand where an answer came from. 

- System SHOULD avoid retrieval when the requested information is already available from authoritative structured data. 

- System SHOULD support a future hybrid retrieval path combining semantic and keyword search. 

## **11. Reliability, Security & Compliance Requirements** 

### **11.1 Security baseline** 

- TLS in transit for all service communication. 

- Encryption at rest for customer data and recordings where supported by the storage layer. 

- Secrets SHALL be stored in a managed secrets system, not source code or frontend configuration. 

- Backend authorization SHALL enforce tenant and role boundaries for every sensitive operation. 

- Tool execution SHALL apply explicit allowlists and permissions. 

- Audit events SHALL be retained for security-relevant administrative actions. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

- 

- Customer recordings and transcripts SHALL follow configurable retention and deletion rules. 

### **11.2 SOC 2 readiness principle** 

SOC 2 readiness is treated as a control system, not a single document. The product and engineering organization should establish access control, change management, incident response, vendor management, logging, backup/recovery, risk management, and evidence collection from the start. A formal SOC 2 examination/attestation can be pursued later within an appropriately defined scope. 

### **11.3 Reliability** 

- The platform SHOULD degrade gracefully when a non-critical analytics or dashboard dependency is unavailable. 

- A voice call SHALL have bounded timeouts around external tools. 

- Critical runtime failures SHALL be observable and correlated to a call ID/session ID. 

- The product SHOULD support provider-level fallback for suitable AI services over time. 

## **12. Non-Functional Requirements** 

|**Area**|**MVP target**|**Measurement**|
|---|---|---|
|Voice latency|Target sub-second to roughly 1 second<br>perceived response start for common<br>turns|Time from user turn end to frst agent<br>audio|
|Availability|99.5%+ application target initially|Monthly service availability|
|Tool latency|Most internal tools under 300 ms|P50/P95 tool duration|
|RAG latency|Target under 150 ms for common<br>retrievals|P50/P95 retrieval duration|
|Tenant isolation|Zero cross-tenant data access|Automated authorization and security<br>tests|
|Observability|100% of production calls correlated by<br>call/session ID|Trace coverage|
|Scalability|Support horizontal application scaling|Load tests and concurrency limits|
|Recovery|Document RTO/RPO before production<br>customer onboarding|Disaster recovery exercise|



### **12.1 Performance budget** 

For normal turns, the system should minimize sequential waits. Streaming STT, model streaming, early TTS generation, fast tool execution, and prompt/context discipline are preferred over maximizing model size. 

### **12.2 Cost optimization requirements** 

- Provider costs SHALL be recorded by call and component where measurable. 

- The system SHOULD avoid unnecessary RAG, external API calls, or expensive model calls. 

- The product SHOULD support model/provider routing by task complexity in a later phase. 

- Idle infrastructure should be minimized during early-stage demand. 

- Customer-visible pricing should be traceable to measurable usage. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

## **13. MVP Definition & Delivery Phases** 

Each phase below states its **Goal**, its **Deliverables**, an objective **Exit criteria** (how we know it is done), and **Dependencies**. Phases are sequential for their core path, but external, paperwork-gated work (notably India telephony registration) must start earlier than the phase that consumes it. Acceptance-criteria references map to Section 15.

**Sequencing note — start early:** India telephony provisioning (TRAI compliance, DLT registration for a business number; ref. decisions Q-002/Q-003) has external lead time. Begin this during Phase 0 even though it is not consumed until Phase 1.

### **Phase 0 — Foundation** 

**Goal:** A running, multi-tenant skeleton with enforced isolation, CI/CD and secrets — before any voice.

Deliverables:

- Product requirements and UX flows approved. 

- Architecture and provider abstraction approved. 

- Repository, environments, CI/CD and secrets established. 

- Core tenant/user model created. 

- Core data model migrated (organizations, users, memberships, agents, agent_versions) with pgvector extension enabled. 

- India telephony registration (TRAI/DLT) initiated (external lead-time item). 

**Exit criteria:** A user can sign up, create a workspace, and create a draft agent; the automated cross-tenant isolation test (tenant A cannot access tenant B) passes in CI; secrets are served from the secret manager with secret-scanning enforced in the pipeline; staging deploys automatically on merge. (Supports AC-8.)

**Dependencies:** None internal. Kicks off the external telephony registration used by Phase 1.

### **Phase 1 — First Working Voice Agent** 

**Goal:** A real inbound English call in India that holds a two-way conversation and leaves a traceable record.

Deliverables:

- Single inbound number. 

- Realtime voice runtime. 

- STT + LLM + TTS pipeline (Deepgram Flux / GPT-4.1 mini / Cartesia per decision Q-005). 

- Basic agent configuration. 

- Spoken AI + recording disclosure at call start (decision Q-004). 

- Test call flow. 

- Basic call record and transcript. 

**Exit criteria:** Calling the number produces a greeting with disclosure, a two-way conversation, and an immutable deployed agent_version; after the call the operator can open transcript + recording + latency + a usage/cost record; every call is correlated by organization/agent/call/session ID. (Supports AC-2, AC-6, AC-7.)

**Dependencies:** Phase 0 complete; India number provisioned (registration started in Phase 0).

### **Phase 2 — Business Actions** 

**Goal:** The agent can complete a deterministic business action and escalate to a human, all audited.

Deliverables:

- Tool registry. 

- Calendar tool (first-class, per decision Q-006). 

- Webhook tool (generic; covers all non-first-class integrations). 

- Human transfer (first-class, per decision Q-006). 

- Tool permissions and audit trail. 

- Goal/outcome tracking. 

**Exit criteria:** The agent books an appointment via the calendar tool through the Tool Gateway (auth + schema + idempotency + audit), transfers to a human on configured conditions, and every tool execution is logged with timing, status and sanitized metadata; unauthorized tool use is blocked server-side. (Supports AC-4, AC-5.)

**Dependencies:** Phase 1 runtime; Tool Gateway.

### **Phase 3 — Knowledge & Memory** 

**Goal:** The agent answers clinic questions grounded in approved knowledge, and remembers returning callers.

Deliverables:

- Document upload. 

- Chunking and embeddings. 

- pgvector retrieval. 

- Customer memory. 

- Conversation summaries. 

- Knowledge-source management UI. 

**Exit criteria:** A clinic uploads a knowledge source, sees ingestion status, and the agent answers a configured question grounded in that source (tenant/agent-scoped retrieval); customer memory persists per retention policy and is isolated by tenant. (Supports AC-3.)

**Dependencies:** Phase 1 runtime; Phase 0 pgvector enabled; async worker pipeline.

### **Phase 4 — Operations Platform** 

**Goal:** Operators can monitor, diagnose and cost every call.

Deliverables:

- Call dashboard. 

- Advanced analytics. 

- Cost tracking. 

- Agent QA scoring. 

- Error/latency traces. 

- Usage metering. 

**Exit criteria:** The call dashboard supports search/filter and end-to-end inspection (timeline, tool calls, RAG, transfers, errors, cost breakdown); core service failures produce actionable logs/metrics/traces; usage is metered sufficiently to compute billing and unit economics. (Supports AC-9, AC-10.)

**Dependencies:** Phases 1–3 emit the events/usage this consumes.

### **Phase 5 — Commercial SaaS** 

**Goal:** The platform can onboard and bill real clinics safely.

Deliverables:

- Plans and billing (monthly subscription + included minutes + per-minute overage, per decision Q-008). 

- Workspace roles. 

- Customer onboarding. 

- Security center. 

- Retention/deletion controls (recordings 90d, transcripts 1yr, memory until deleted, per decision Q-007). 

- Production support and incident processes. 

- Compliance re-evaluation checkpoint: assess India DPDP Act and SOC 2 readiness before onboarding production clinics (per decision Q-009). 

**Exit criteria:** All 12 MVP acceptance criteria (Section 15) are met; a regression suite covers booking/FAQ/transfer/failure/ambiguous scenarios; deployment and rollback procedures are documented and tested; retention/deletion runs on schedule. (Supports AC-1, AC-11, AC-12 and confirms the full set.)

**Dependencies:** All prior phases.

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

## **14. Success Metrics** 

### **14.1 Product metrics** 

|**Metric**|**Defnition**|**Initial target**|
|---|---|---|
|Agent activation|New workspaces that deploy an agent<br>within onboarding window|Track and improve monthly|
|Time to frst successful call|Signup to frst completed test/real call|< 30 minutes for standard template|
|Goal completion|Calls where confgured business goal is<br>successfully completed|> 85% for validated templates|
|Human transfer rate|Calls transferred to a human|Track by use case; no blanket target|
|Customer satisfaction|Post-call rating or feedback when<br>enabled|Track baseline then improve|
|Agent retention|Workspaces still using agents after<br>30/90 days|Track cohort trend|



### **14.2 Technical metrics** 

|**Metric**<br>|**Purpose**|
|---|---|
|Time to frst audio|Primary perceived-speed metric|
|STT fnalization latency|Detect transcription/turn-taking bottlenecks|
|LLM time to frst token|Detect model/context delays|
|TTS time to frst audio|Detect synthesis delay|
|Tool P95 latency|Detect slow business integrations|
|Call failure rate|Track production reliability|
|Provider error rate|Identify upstream failures|
|Cost per call/minute|Track unit economics|
|Task/tool accuracy|Track agent correctness|



## **15. MVP Acceptance Criteria** 

1. A new workspace can create an agent using the guided onboarding flow without writing code. 

2. A deployed agent can receive an inbound phone call and hold a two-way realtime conversation. 

3. The agent can answer configured business questions using approved knowledge. 

4. The agent can execute at least one business action through a validated tool. 

5. The agent can transfer the caller to a human based on configured conditions. 

6. Every production call creates a traceable record containing metadata and a final outcome. 

7. The operator can inspect transcript, recording (when enabled), tool calls, latency and cost for a call. 

8. Tenant boundaries and role permissions are enforced by automated tests. 

9. Core service failures produce actionable logs/metrics/traces. 

10. Usage is metered sufficiently to calculate customer billing and internal unit economics. 

11. A regression test suite exists for representative booking, FAQ, transfer, failure and ambiguous-call scenarios. 

12. Production deployment and rollback procedures are documented and tested. 

Confidential working document  •  Version 0.1  •  16 August 2026 

**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT** 

## **16. Risks & Dependencies** 

|**Risk / dependency**|**Impact**|**Mitigation**|
|---|---|---|
|Telephony provider outage or pricing<br>changes|High|Provider abstraction + fallback strategy|
|Voice latency too high|High|Streaming architecture + latency<br>budgets + tracing|
|LLM hallucination|High|RAG + authoritative tools + constrained<br>workfows + evals|
|Tool/API failure|High|Timeouts + retries + fallback + human<br>transfer|
|Cross-tenant data leakage|Critical|Tenant-aware data layer + RBAC +<br>automated isolation tests<br>|
|Recording/privacy requirements vary by<br>market|High|Confgurable consent/retention + legal<br>review|
|AI provider model change|Medium|Provider abstraction + regression testing|
|Unexpected unit economics|High|Per-call cost telemetry from the<br>beginning|
|Vendor lock-in|Medium|Adapter interfaces for<br>telephony/STT/LLM/TTS/vector DB|
|Agent quality varies by industry|High|Templates + evaluation suites +<br>workfow boundaries|
|**17. Open Questons**<br>**ID**|**Question**|**Decision needed before**|
|Q-001|Which initial vertical should be the<br>launch wedge?|Before template and workfow build-out|
|Q-002|Which countries/languages are included<br>in the frst telecom launch?|Before phone-number strategy|
|Q-003|Do we support outbound calling in MVP?|Before telephony architecture<br>expansion|
|Q-004|What consent/recording behavior must<br>be confgurable per market?|Before production customer calls|
|Q-005|Which AI providers are primary and<br>fallback at launch?<br>|Before runtime implementation|
|Q-006|Which tool integrations are frst-class vs<br>generic webhook?|Before integrations UI|
|Q-007|What customer data retention defaults<br>are acceptable?|Before production storage|
|Q-008|What plan/billing model will be<br>launched?<br>|Before metering and checkout|
|Q-009|What is the frst enterprise<br>security/compliance target?|Before enterprise sales|



### **17.1 Resolved Decisions (v0.1)** 

The following decisions were made on 16 August 2026 and resolve the open questions above for the first release. They should be treated as product direction and revisited as evidence accumulates. Where a decision affects architecture, it should also be captured as an ADR.

|**ID**|**Decision**|**Notes / implications**|
|---|---|---|
|Q-001|**Launch vertical: dental / medical clinics.**|High call volume, clear measurable goals (booking, reschedule, FAQ). Patient data is inherently sensitive — see the security note below.|
|Q-002|**Market & language: India, English only, inbound.**|Requires an India-capable telephony provider and awareness of TRAI regulations and DLT registration for business numbers.|
|Q-003|**Telephony scope: inbound + limited outbound (reminders / callbacks only).**|Not campaigns. Needs a scheduling mechanism and consent tracking; observe India calling-hour and DLT rules for outbound.|
|Q-004|**Consent/recording: record all calls with a spoken AI + recording disclosure at call start.**|Disclosure played at greeting. Retention is configurable per workspace (see Q-007).|
|Q-005|**AI providers: documentation defaults.**|STT: Deepgram Flux. LLM: GPT-4.1 mini (with a configured fallback model). TTS: Cartesia (Deepgram Aura fallback). All behind the provider abstraction.|
|Q-006|**Tool integrations: Calendar and Human Transfer are first-class; everything else via the generic webhook tool.**|Covers the core booking + escalation loop. First-class connectors expand later (PMS/CRM).|
|Q-007|**Retention defaults: recordings 90 days, transcripts 1 year, customer memory until explicitly deleted.**|Configurable per workspace; these are the safe defaults.|
|Q-008|**Billing model: monthly subscription with an included-minutes bundle plus per-minute overage.**|Meters to `usage_events` (call minutes, AI usage, phone numbers, storage).|
|Q-009|**Compliance target: no formal certification pursued yet (basic security hygiene).**|**However**, because the launch vertical handles patient health data, the full security baseline (RBAC, encryption in transit/at rest, audit logging, tenant isolation) is maintained as strict from the start. India DPDP Act and SOC 2 readiness should be re-evaluated before onboarding production clinics.|



## **Appendix A — MVP Screen Inventory** 

|**Screen**|**Primary purpose**|
|---|---|
|Overview|Workspace health, call volume, cost and recent activity|
|Agents|View and manage all AI agents|



Confidential working document  •  Version 0.1  •  16 August 2026 

||**VOICEOPS  |  PRODUCT REQUIREMENTS DOCUMENT**|
|---|---|
|Create Agent|Guided agent onboarding<br>|
|Agent Detail|Operate and confgure one agent|
|Workfow Builder|Defne deterministic call logic|
|Knowledge|Manage business knowledge sources|
|Integrations|Connect external systems|
|Phone Numbers|Provision and assign numbers|
|Calls|Search and flter call history|
|Call Detail|Inspect recording, transcript, tools, outcome and cost|
|Analytics|Understand performance and economics|
|Billing|View usage, plans and invoices|
|Settings|Users, roles, security and workspace confguration|



## **Appendix B — Definition of Done for a Feature** 

- Product requirement approved and linked to an acceptance criterion. 

- UX flow defined for normal, loading, empty and error states. 

- API/data contract defined and versioned where relevant. 

- Authorization and tenant isolation verified. 

- Unit/integration tests added. 

- Observability added for operationally important paths. 

- Usage/cost impact understood. 

- Documentation updated. 

- Feature validated against an AI regression scenario if agent behavior is affected. 

- Rollback or disable mechanism exists for production-impacting changes. 

#### **Document status** 

This PRD is a foundation draft. It should be version-controlled and updated through explicit product decisions. Major technical choices should be recorded separately as Architecture Decision Records (ADRs), while detailed security/compliance controls should live in dedicated security and compliance documentation. 

Confidential working document  •  Version 0.1  •  16 August 2026 

