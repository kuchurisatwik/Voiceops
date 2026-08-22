# **VoiceOps — Security Architecture** 

_Brief foundation document aligned with PRD, System Architecture, AI Voice Agent Architecture, UX/Product Design, and Database/Data Model_ 

## **1. Purpose & Scope** 

Define the security controls protecting tenant data, voice conversations, agent configuration, business knowledge, tool access, credentials, billing data, and platform infrastructure. This document is the security baseline for the product and will be expanded for formal compliance work such as SOC 2. 

## **2. Security Principles** 

- Tenant isolation by default: every customer resource is scoped to an organization/tenant. 

- Least privilege: users, services, agents, and tools receive only required permissions. 

- Defense in depth: application, network, identity, data, AI, and provider controls overlap. 

- Secure by design: recordings, transcripts, prompts, memories, and tool results are treated as customer data. 

- Provider abstraction: external AI/telephony vendors are isolated behind controlled interfaces and secrets. 

- Auditability: security-sensitive actions and administrative changes are recorded with actor, tenant, time, and outcome. 

## **3. Security Architecture** 

Security controls follow the same layered architecture defined in the System Architecture. 

Internet → CloudFront/WAF → Next.js → FastAPI/API layer → authenticated tenant services → PostgreSQL/pgvector + Redis/Valkey + S3 → LiveKit/Telephony → STT/LLM/TTS → controlled Tool Gateway → customer business systems. 

## **4. Identity, Authentication & RBAC** 

- Use a managed identity provider or secure application authentication with short-lived access tokens and refresh-token rotation. 

- Require MFA for workspace owners/admins and support SSO for enterprise plans later. 

- Roles: Owner, Admin, Agent Manager, Analyst, Viewer. 

- Authorization is enforced server-side on every tenant-scoped resource; frontend visibility is not a security boundary. 

- Service-to-service access uses workload identities/service roles rather than shared credentials. 

## **5. Tenant Isolation** 

All core records carry tenant/workspace ownership. API queries, background jobs, object-storage paths, vector searches, caches, and audit records must enforce tenant scope. Cross-tenant access tests are part of CI security testing. 

## **6. Data Protection** 

|**Data**|**Protection baseline**|
|---|---|
|Call recordings|Encrypted object storage; private buckets;<br>signed/temporaryaccess URLs;confgurable retention.|
|Transcripts & memory|Encrypted database; tenant-scoped access; least-privilege<br>service roles.<br>|
|Business knowledge|Encrypted source fles and embeddings; tenant-scoped<br>retrieval flters.|



VoiceOps — Security Architecture | Foundation v1.0 

|Credentials/API keys|AWS Secrets Manager or equivalent; never store raw<br>secrets in logs or source control.|
|---|---|
|Data in transit|TLS for browser, API, provider, database, and internal<br>service connections where supported.<br>|
|Backups|Encrypted backups with defned retention and restore<br>testing.|



## **7. AI & Agent Security** 

- Never allow an LLM direct database access; all external actions go through the Tool Gateway. 

- Tool permissions are defined per agent and enforced outside the model. 

- Validate tool arguments with strict schemas before execution. 

- Use confirmation/approval for high-impact actions such as refunds, payments, destructive changes, or privileged account updates. 

- Treat retrieved documents and caller-provided content as untrusted input to reduce prompt-injection risk. 

- Maintain agent/prompt/model/tool versions so behavior changes are traceable. 

## **8. Voice & Call Data Controls** 

- Define configurable recording behavior, retention, deletion, and access rules. 

- Display or support required recording/AI disclosure and consent behavior based on the deployment jurisdiction and customer policy; obtain legal review before production launch. 

- Restrict recording/transcript access by RBAC and log access to sensitive call content. 

- Separate call metadata from large audio objects; use private object storage and temporary access URLs. 

## **9. Network & Infrastructure Security** 

- Use private subnets for databases/cache where practical; expose only required public endpoints. 

- Use WAF/rate limiting at the public API edge. 

- Restrict security-group/service access to explicit ports and trusted sources. 

- Separate development, staging, and production environments and credentials. 

- Patch base images and dependencies continuously; scan container images and infrastructure configuration. 

## **10. Secrets & Key Management** 

- Store provider credentials, database credentials, signing keys, and webhook secrets in AWS Secrets Manager (or equivalent). 

- Rotate secrets on a defined schedule and immediately after suspected compromise. 

- Use separate credentials per environment and, where possible, per provider/service. 

- Never place secrets in Git, Docker images, frontend bundles, prompts, logs, or telemetry payloads. 

## **11. Logging, Auditing & Monitoring** 

Use OpenTelemetry for distributed traces, Prometheus/Grafana for metrics, and Sentry or equivalent for application errors. Security audit events should include authentication changes, role changes, agent deployment, tool configuration changes, data deletion, API-key changes, billing/admin actions, and sensitive recording/transcript access. Logs must avoid sensitive audio, full transcripts, credentials, and unnecessary PII. 

## **12. Security Threats & Controls** 

|**Threat**|**Primary controls**|
|---|---|



VoiceOps — Security Architecture | Foundation v1.0 

|Cross-tenant data access|Tenant flters,authorization middleware,integration tests.|
|---|---|
|Prompt injection|<br>Untrusted-content handling, tool allowlists, schema<br>validation,bounded workfows.|
|Unauthorized tool execution|<br>Server-side RBAC/agent permissions, approval gates, audit<br>logs.|
|Credential leakage|Secrets Manager, log redaction, rotation, no secrets in<br>client code.|
|Call/recordingexposure|Private storage,RBAC,signed URLs,retention controls.|
|API abuse|Authentication, rate limits, WAF, quotas, anomaly<br>monitoring.|
|Provider compromise/outage|Provider abstraction, least privilege, timeouts, fallback<br>strategy.|
|Data loss|Automated encrypted backups and restore testing.|



## **13. Incident Response** 

Detection → triage → contain → investigate → eradicate → recover → notify where required → post-incident review. Maintain runbooks for database outage, telephony outage, AI-provider outage, credential compromise, suspected data exposure, abnormal call volume, and security incidents. 

## **14. Compliance Readiness** 

This architecture is intended to support future SOC 2 and customer-security reviews. Maintain evidence for access reviews, change management, vulnerability management, incident response, backups/restores, vendor reviews, security training, logging, and policy approvals. Formal SOC 2 scope, control design, and legal/privacy requirements must be reviewed with qualified compliance and legal professionals. 

## **15. Security Documentation Dependencies** 

- Depends on: PRD, System Architecture, AI Voice Agent Architecture, UX/Product Design, Database/Data Model. 

- Feeds into: API Specification, RAG & Memory Specification, Tool-Calling Specification, Deployment Architecture, AI Evaluation, Incident Runbooks, Privacy Policy, DPA, and SOC 2 control/evidence work. 

## **16. Initial Security Acceptance Criteria** 

- No authenticated API path can access another tenant’s resources. 

- All sensitive provider credentials are stored outside source code and frontend bundles. 

- Every tool call is authorized and schema-validated server-side. 

- Recordings/documents are private by default and accessed only through authorized temporary URLs. 

- Security-sensitive actions are auditable. 

- Production backups are encrypted and restore-tested. 

- Security tests cover authentication, authorization, tenant isolation, secret handling, and common prompt/tool abuse cases. 

VoiceOps — Security Architecture | Foundation v1.0 

