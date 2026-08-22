# Feature Spec: Agent Builder

- **Requirements:** FR-010, FR-011, FR-012, FR-013, FR-014, FR-015, FR-016
- **Decisions:** [ADR-0001](../../04-decisions/ADR-0001-language-scope.md) (language scope),
  [ADR-0002](../../04-decisions/ADR-0002-provider-stack.md) (provider stack),
  [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md) (routing)
- **Related:** [`../../02-design/user-flows.md`](../../02-design/user-flows.md),
  [`../../05-ai/agent-architecture.md`](../../05-ai/agent-architecture.md),
  [`tools-integrations.md`](tools-integrations.md),
  [`knowledge-management.md`](knowledge-management.md)

## Purpose

The Agent Builder lets a non-technical business owner define an "AI employee"
through guided configuration and deploy it as a running, versioned voice agent.
It is the primary create/configure surface and the entry point for the
[create-and-deploy journey](../../02-design/user-flows.md).

## Scope

Guided, step-based configuration of a single agent, plus versioning and deploy.
It does **not** cover live call handling (runtime), call inspection
([`calls-monitoring.md`](calls-monitoring.md)), or billing
([`billing-usage.md`](billing-usage.md)).

## Configuration model

The builder is presented as a wizard for creation and as tabbed sections on the
Agent Detail screen for editing. Each section maps to a requirement.

### 1. Identity & operating hours — FR-011
- Name, business identity, purpose/description, and **operating hours**.
- Hours feed the deterministic responder (strategy 1 in
  [ADR-0004](../../04-decisions/ADR-0004-routing-hierarchy.md)), so "Are you open
  today?" is answered without the LLM.

### 2. Goals & outcomes — FR-012
- One or more goals with expected outcomes (e.g. book appointment, answer FAQ,
  qualify lead). Goals drive outcome tracking surfaced in
  [`calls-monitoring.md`](calls-monitoring.md).

### 3. Behaviour & escalation — FR-013
- Allowed behaviour, prohibited behaviour, and **escalation rules** (when to hand
  off to a human). Escalation maps to the first-class Human Transfer tool in
  [`tools-integrations.md`](tools-integrations.md).

### 4. Per-language voice mapping — FR-014 (ADR-0001, ADR-0002)
- A structured **language → voice → provider** mapping, not a single global voice.
- Covers Telugu, Hindi, Indian English, and code-switched speech. A single voice
  for all languages is not acceptable (ADR-0001).
- Voices resolve to provider config (Sarvam Bulbul v3 by default) via the provider
  abstraction; provider/voice are configuration, never hard-coded (ADR-0002).

Example (illustrative shape):

```
languages:
  - language: te        # Telugu
    voice: <bulbul-voice-id>
    provider: sarvam
  - language: hi        # Hindi
    voice: <bulbul-voice-id>
    provider: sarvam
  - language: en-IN     # Indian English
    voice: <bulbul-voice-id>
    provider: sarvam
```

### 5. Response-length policy — FR-015
- Default **concise** (1–2 short sentences). Configurable per agent. Validated per
  language, since token/character counts differ across scripts (ADR-0001).

### 6. Knowledge — FR-040..FR-042 (linked)
- Attach tenant/agent-scoped knowledge sources. Full behaviour lives in
  [`knowledge-management.md`](knowledge-management.md).

### 7. Tools — FR-050..FR-053 (linked)
- Grant the agent tools from the tenant tool registry. Full behaviour lives in
  [`tools-integrations.md`](tools-integrations.md).

### 8. Versioning & deploy — FR-016
- Saving produces a **draft**; deploying publishes an **immutable version** to the
  runtime.
- Deployed versions are rollback-safe: rolling back re-points the assigned number
  to a previous immutable version. Running calls continue on the version they
  started with.
- Who created / changed / deployed a version is recorded (FR-003).

## UX states

| State | Behaviour |
|---|---|
| Normal | Wizard steps or detail tabs; a **Test Call** validates before deploy. |
| Loading | Show progress on deploy and on knowledge ingestion / number provisioning. |
| Empty | New workspace shows "Create your first agent" with a template or blank start (FR-010). |
| Error | Validation errors identify the field and section; deploy failures name the affected component and keep the last good deployed version live. |

## API & data contract

- Resources: `Agent`, `AgentVersion` (immutable), plus references to `Goal`,
  language→voice mapping, granted tools, and attached knowledge bases. See
  [`../../06-api/api-specification.md`](../../06-api/api-specification.md) and the
  [data model](../../06-api/database-data-model.md).
- Draft edits mutate the working config; deploy freezes an `AgentVersion`.
- Validation (required fields, valid language/voice pairs, granted-tool scope) is
  enforced **server-side**; the UI is advisory only.

## Authorization & tenant isolation

- All agent config is workspace/tenant-scoped (FR-001) with RLS backstop.
- Create/edit/deploy require the appropriate role, enforced server-side (FR-004).
- A tenant can only map voices/providers and grant tools/knowledge that belong to
  its own workspace.

## Observability

- Config changes and deploys are written to the append-only audit log (FR-003).
- Deploy emits an event correlated by organization / agent / version ID.

## Cost & usage impact

- Configuration itself is not billable, but voice/provider and response-length
  choices affect per-call cost (ADR-0003). Surface the expected cost implication
  of the response-length policy where practical.

## AI regression

- Deploying a new version changes behaviour: a regression scenario set
  (booking / FAQ / transfer / failure / ambiguous) must pass across Telugu, Hindi,
  and Indian English before promotion (PRD acceptance criterion 12; see
  [`../../05-ai/ai-evaluation.md`](../../05-ai/ai-evaluation.md)).

## Acceptance criteria (feature)

1. A new workspace creates an agent from a template or blank config without code (FR-010).
2. Identity, hours, goals, behaviour, and escalation are configurable and persisted (FR-011..FR-013).
3. Per-language voice mapping is enforced with at least Telugu, Hindi, and Indian English (FR-014).
4. Response-length policy defaults to concise and is configurable (FR-015).
5. Deploy publishes an immutable, rollback-safe version; rollback is tested (FR-016).
6. All create/edit/deploy actions are authorized server-side and audited (FR-003, FR-004).
