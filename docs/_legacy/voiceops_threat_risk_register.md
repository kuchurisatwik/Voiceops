# **VoiceOps — Threat & Risk Register** 

_Brief project risk baseline aligned with PRD, System Architecture, AI Voice Agent Architecture, UX, Database, and Security Architecture_ 

**Purpose.** Identify major threats and operational risks for the multi-tenant AI Voice Agent SaaS, define baseline controls, and provide owners/actions for implementation. This register is a living document and should be reviewed during each major release. 

## **1. Risk Rating** 

Likelihood: Low / Medium / High. Impact: Low / Medium / High. Risk level is a practical prioritization of likelihood and impact; critical items require mitigation before production launch. 

## **2. Threat / Risk Register** 

|**ID**|**Risk / Threat**|**Area**|**Likelihood**|**Impact**|**Risk**|**Primary**<br>**Control /**<br>**Mitigation**|**Owner**|
|---|---|---|---|---|---|---|---|
|R-01|Cross-tenant<br>data exposure<br>between<br>businesses|Security / Multi-<br>tenancy|Medium|Critical|Critical|Tenant-scoped<br>authorization on<br>every API/query;<br>tenant_id<br>isolation;<br>negative<br>authorization<br>tests;audit logs.|Backend/<br>Security|
|R-02|Unauthorized<br>access to call<br>recordings/trans<br>cripts|Privacy / Storage|Medium|High|High|RBAC, signed<br>URLs,<br>encryption,<br>short-lived<br>access,<br>retention policy,<br>audit events.|Backend/<br>Security|
|R-03|Prompt injection<br>causes unsafe<br>agent behavior|AI Security|High|High|Critical|Treat<br>retrieved/user<br>content as<br>untrusted; tool<br>allowlists; policy<br>layer;<br>output/tool<br>validation;<br>adversarial<br>tests.|AI/Security|
|R-04|LLM calls the<br>wrong tool or<br>wrong<br>arguments|AI Reliability|Medium|High|High|Strict schemas,<br>server-side<br>validation, tool<br>permissions,<br>confrmations<br>for sensitive<br>actions,<br>idempotency.|AI/Backend|
|R-05|Agent<br>hallucinates<br>business<br>information|AI Quality|Medium|High|High|RAG for<br>business<br>knowledge; APIs<br>for live facts;<br>constrained<br>prompts;<br>evaluation suite;<br>fallback/handof|AI|
|R-06|STT/TTS/LLM<br>provider outage|Availability|Medium|High|High|.<br>Provider<br>abstraction,<br>health checks,<br>timeout/fallback<br>policy, graceful<br>degradation,<br>incident<br>runbook.|Platform/Infra|



VoiceOps — Threat & Risk Register | Internal Engineering Document 

|R-07|High call latency<br>creates poor<br>user experience|Performance|Medium|High|High|Streaming<br>STT/LLM/TTS;<br>latency budgets;<br>tracing;<br>minimize serial<br>work; regional<br>deployment<br>wherepractical.|Realtime/Infra|
|---|---|---|---|---|---|---|---|
|R-08|Telephony/SIP<br>failure or<br>number outage|Telephony|Medium|High|High|Provider<br>abstraction,<br>webhook<br>retries,<br>monitoring,<br>alternate<br>carrier/SIP plan,<br>status-page<br>monitoring.|Telephony/Infra|
|R-09|Sensitive data<br>stored longer<br>than intended|Privacy /<br>Compliance|Medium|High|High|Confgurable<br>retention,<br>deletion<br>workfows,<br>lifecycle<br>policies, backup<br>retention<br>controls, legal<br>review|Security/<br>Backend|
|R-10|Credential/API-<br>key leakage|Security|Medium|Critical|Critical|.<br>AWS Secrets<br>Manager, no<br>secrets in<br>code/logs,<br>rotation, least<br>privilege, secret<br>scanning|DevOps/<br>Security|
|R-11|Abuse/fraud<br>causes<br>unexpected<br>telecom or AI<br>spend|Financial /<br>Abuse|High|High|Critical|.<br>Rate limits,<br>spend limits,<br>anomaly<br>detection, per-<br>tenant quotas,<br>call<br>concurrency<br>controls, fraud<br>rules|Billing/Platform|
|R-12|Tool executes<br>destructive or<br>unauthorized<br>business action|Application<br>Security|Medium|Critical|Critical|.<br>RBAC + per-<br>agent tool<br>permissions;<br>server-side<br>policy checks;<br>confrmation for<br>high-impact<br>actions; audit<br>trail|Backend/<br>Security|
|R-13|Database<br>loss/corruption|Availability /<br>Data|Low|Critical|High|.<br>Automated<br>backups, point-<br>in-time<br>recovery,<br>restore testing,<br>migration<br>controls,<br>replication<br>strategy as<br>scalegrows|DB/Infra|
|R-14|RAG retrieves<br>irrelevant or<br>stale<br>information|AI Quality|Medium|Medium|Medium|.<br>Document<br>versioning,<br>metadata flters,<br>retrieval<br>evaluation,<br>freshness<br>checks, source<br>attribution<br>where<br>aroriate|AI/Knowledge|
|R-15|Voice-agent<br>recording<br>consent/privacy<br>requirements<br>mishandled|Legal / Privacy|Medium|High|High|ppp.<br>Confgurable<br>disclosure/cons<br>ent fow by<br>region/use case;<br>legal review;|Product/Legal|



VoiceOps — Threat & Risk Register | Internal Engineering Document 

|||||||recording<br>controls;<br>retention/deleti<br>on controls.||
|---|---|---|---|---|---|---|---|
|R-16|Production<br>release<br>introduces<br>agent regression|Engineering / AI|Medium|High|High|Versioned agent<br>confgs,<br>prompt/model/t<br>ool versions,<br>automated<br>regression suite,<br>staging,<br>canary/rollback.|Engineering/AI|
|R-17|Customer<br>integration/API<br>is slow or<br>unavailable<br>|Integration<br>Reliability|Medium|Medium|Medium|Timeouts,<br>circuit breakers,<br>retries with<br>backof, async<br>jobs where<br>possible,<br>cached non-<br>sensitive data,<br>graceful<br>fallback.|Backend|
|R-18|Insuficient<br>audit evidence<br>for SOC 2<br>readiness|Compliance|Medium|High|High|Control owners,<br>evidence<br>collection,<br>access reviews,<br>change<br>management,<br>incident<br>records, vendor<br>inventory,<br>periodic control<br>testing.|Security/<br>Compliance|



## **3. Top Production Risks** 

- Cross-tenant isolation and unauthorized access. 

- Prompt injection and unsafe tool execution. 

- Unexpected usage/fraud and cost overruns. 

- Voice latency and provider outages. 

- Privacy/consent/retention of recordings and transcripts. 

## **4. Risk Management Process** 

1. Identify risk during product/architecture/design changes. 

2. Assign owner and severity. 

3. Add preventive and detective controls. 

4. Create a test/evidence item. 

5. Review unresolved High/Critical risks before production releases. 

6. Record incidents and update the register after postmortems. 

## **5. Cross-Document Dependencies** 

This register is directly connected to: Product Requirements (scope and success criteria); System Architecture (components and failure boundaries); AI Voice Agent Architecture (STT/LLM/TTS, RAG, memory, tools, handoffs); Database/Data Model (tenant isolation and sensitive entities); Security Architecture (controls, encryption, RBAC, secrets, audit); UX/Product Design (consent, warnings, human handoff); API Specification (authentication, validation, rate limits); Deployment/Operations (monitoring, backups, incident response). 

VoiceOps — Threat & Risk Register | Internal Engineering Document 

## **6. Release Gate** 

No Critical risk should remain without an accepted mitigation and named owner. High risks require a documented mitigation, test evidence, and rollback/contingency plan before production launch. 

VoiceOps — Threat & Risk Register | Internal Engineering Document 

