VOICEOPS  |  UX / PRODUCT DESIGN  |  v1.0 

# **VOICEOPS** 

## **UX / PRODUCT DESIGN SPECIFICATION** 

AI Voice Agent SaaS | Design v1.0 

Purpose: define the user experience, navigation, screens and interaction rules for the VoiceOps control plane. This document is intentionally brief and stays aligned with the existing PRD, System Architecture and AI Voice Agent Architecture. 

### **1. Product UX Principles** 

- Business-first: users configure business goals, rules, knowledge and tools without needing to understand STT, LLM, TTS or SIP internals. 

- Progressive disclosure: simple defaults first; advanced model, workflow and provider settings are optional. 

- Safe by design: destructive actions, sensitive tools and human escalation require explicit confirmation or policy controls. 

- Observable by default: users can inspect every call, transcript, recording, tool execution, outcome, latency and cost. 

- Consistent with runtime: UI concepts map directly to Agent, Goal, Workflow, Knowledge, Memory, Tool, Phone Number, Call and Usage entities. 

### **2. Information Architecture** 

|**Area**|**Primary purpose**|**Connectedplatform capability**|
|---|---|---|
|Overview|Operational snapshot|Calls,agent health,cost, goals|
|Agents|Create and manage agents|Agent version,rules,voice,model,tools|
|Calls|Monitor conversations|Transcript,recording,outcome,tool events|
|Phone Numbers<br>|Manage call entry points<br>|Telephony/SIP assignment<br>|
|Workfows|Defne deterministic business logic|States,conditions,handofs,tools|
|Knowledge|Manage business information|Documents,websites, pgvector/RAG|
|Integrations|Connect external systems|Calendar,CRM,webhooks,APIs|
|Analytics|Measurequalityand economics|Latency,success,cost, goal completion|
|Billing|Manage subscription and usage|Minutes,AI usage, phone numbers|
|Settings|Workspace/securitycontrols|RBAC,API keys,audit,retention|



### **3. Core User Journey** 

Create Agent → Define Business → Define Goals → Configure Behavior → Add Knowledge → Add Tools → Assign Phone Number → Test → Deploy → Monitor → Improve. 

### **4. Agent Creation Experience** 

|**Step**|**User confgures**|**System outcome**|
|---|---|---|
|1. Basic Info|Name,business,industry,description|Creates draft agent|
|2. Purpose & Goals|Tasks such as booking, FAQ, lead<br>qualifcation|Goal defnitions stored|
|3. Behavior|Tone, greeting,rules,escalation|Agentpolicy/instructions<br>|
|4. Voice & Language|Voice,language,accent,speakingstyle|TTS confguration|
|5. Knowledge|Files,website,text|Knowledge source + ingestionjob|
|6. Tools|Calendar,CRM,webhook,transfer|Allowed tool registry|
|7. Phone|Buy/connect number,inbound/outbound|Telephonyroute assigned|
|8. Review & Deploy|Summary+ test call|Versionpublished to runtime|



Connected foundation: PRD • System Architecture • AI Voice Agent Architecture 

VOICEOPS  |  UX / PRODUCT DESIGN  |  v1.0 

### **5. Agent Detail Screen** 

The agent page is the operational control center. Header shows status, assigned number and Test/Pause/Edit actions. Tabs: Overview, Configuration, Workflow, Tools, Knowledge, Calls, Analytics. 

- Overview KPIs: calls, goal completion, transfer rate, average duration, latency, cost. 

- Configuration: human-friendly settings mapped to the agent schema and versioning. 

- Workflow: visual state/condition editor with selected-node configuration. 

- Calls: filtered calls for this agent; Analytics: performance and cost over time. 

### **6. Call Monitoring UX** 

|**Screen element**|**Required behavior**<br>|
|---|---|
|Call list|Search/flter by date, agent, direction, outcome, intent, duration,<br>cost.|
|Call detail|Audio player, transcript, caller/agent identity, outcome, goal<br>status.|
|Timeline|Show turn timing,tool calls,RAG retrieval,transfers and errors.|
|AI analysis|Intent,sentiment, goal completion,agent score,failure reason.|
|Cost breakdown|Telephony,STT,LLM,TTS,runtime/storage allocation.|
|Export/audit|Permission-controlled transcript/metadata export; respect<br>retentionpolicy.|



### **7. Workflow Builder** 

Use a node-based canvas for business logic. Users work with bounded nodes rather than writing code. 

Core nodes: Start, Greeting, Intent, Ask Question, Condition, Knowledge Search, Tool Call, Goal Check, Human Transfer, End. 

Rules: every node has validation, timeout/failure behavior and permissions; tool nodes can only use tools allowed for the agent; published versions are immutable for running calls. 

### **8. Knowledge & Memory UX** 

|**Concept**|**UX treatment**|**Backend alignment**|
|---|---|---|
|Knowledge|Upload/search/manage sources and<br>ingestion status|Document → chunks/embeddings →<br>pgvector/RAG|
|Customer memory|Show editable durable facts with<br>source/date|PostgreSQL customer memory|
|Session state|Show current task state onlyto operators|Redis/runtime session|
|Conversation history|Use summaries + recent turns, not full<br>historybydefault|Context builder|
|Retention|Workspace-level recording/transcript<br>retention settings|Security/retention policy|



### **9. Tool & Integration UX** 

Users should connect tools through cards with a clear purpose, permissions and test action. Never expose raw infrastructure details unless the user is in an advanced section. 

- Tool card: name, purpose, connected status, permissions, test, logs. 

- Custom webhook/API tool: name, endpoint, auth method, request/response schema, timeout and retry settings. 

- Dangerous actions: explicit confirmation and role restriction. 

- Tool execution history: success/failure, latency, sanitized input/output, call ID. 

Connected foundation: PRD • System Architecture • AI Voice Agent Architecture 

VOICEOPS  |  UX / PRODUCT DESIGN  |  v1.0 

### **10. UX States & Error Handling** 

- Empty states explain what to do next (for example, “Upload your first knowledge source”). 

- Loading states must show progress for document ingestion, phone provisioning and deployment. 

- Errors must identify the affected component: telephony, STT, LLM, TTS, tool, RAG or database. 

- Degraded mode should show when an agent is paused, a provider is unavailable, or a tool is disabled. 

- Never display provider secrets, raw credentials or unrestricted customer data in normal views. 

### **11. Roles & Permissions** 

|**Role**|**Typical access**|
|---|---|
|Owner|Workspace,billing,security,agents,all data<br>|
|Admin|Agents,calls,integrations,workfows,users<br>|
|Agent Manager|Agents,workfows,knowledge,calls|
|Analyst|Calls,analytics,read-onlyknowledge|
|Viewer|Read-onlyoperational visibility|



Every resource is tenant-scoped. UI permissions are advisory; backend authorization remains authoritative. 

### **12. Design System & Accessibility** 

- Use a clean, enterprise SaaS visual language: strong hierarchy, neutral surfaces, restrained accent color, subtle borders and consistent spacing. 

- Use consistent status semantics: Active, Draft, Paused, Failed, Healthy, Degraded. 

- Keyboard-accessible navigation, form labels, focus states, sufficient contrast and readable tables are required. 

- Responsive behavior should preserve the agent builder and call-monitoring workflows on tablet/mobile without hiding critical status information. 

### **13. UX to Technical Alignment** 

|**UX concept**|**Technical source of truth**|
|---|---|
|Agent|Agent + AgentVersion<br>|
|Goal<br>|Goal defnition + GoalResult<br>|
|Workfow|Workfow defnition/version|
|Tool|Tool registry+permissionpolicy|
|Knowledge|KnowledgeBase + Document + vector index|
|Memory|Customer memory+ session state|
|Call|Call/session record + events|
|Cost|Usage events +provider cost model|
|Security|Tenant,RBAC,audit,retentionpolicy|



### **14. MVP Scope** 

- Responsive dashboard and sidebar navigation. 

- Agent creation wizard with business, goals, behavior, voice, knowledge, tools and phone number. 

- Agent detail page with test/deploy controls. 

- Basic workflow canvas. 

- Calls list + call detail with transcript, recording, outcome and cost. 

- Knowledge upload and ingestion status. 

- Tool/integration management. 

- Basic analytics, usage metering and role-based access. 

Connected foundation: PRD • System Architecture • AI Voice Agent Architecture 

VOICEOPS  |  UX / PRODUCT DESIGN  |  v1.0 

### **15. Connected Documentation** 

This document is downstream of the Product Requirements Document and must stay consistent with the System Architecture and AI Voice Agent Architecture. It should be used as the UX reference for the API/Data Model, RAG & Memory, Tool-Calling, Security, Deployment and AI Evaluation documents. 

### **16. Acceptance Criteria** 

- A new customer can create and deploy a first agent without writing code. 

- Every major UI object maps to a defined backend entity or configuration. 

- A user can trace a call from caller → agent → transcript → tools/RAG → outcome → cost. 

- Permission-restricted actions are hidden or blocked and enforced by the backend. 

- Published agent versions remain reproducible for audit and evaluation. 

- The UX clearly distinguishes business knowledge, customer memory and realtime task state. 

Connected foundation: PRD • System Architecture • AI Voice Agent Architecture 

