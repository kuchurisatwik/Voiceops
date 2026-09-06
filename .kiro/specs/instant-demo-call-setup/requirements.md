# Requirements Document

## Introduction

This feature lets a prospective customer create a working voice-agent demo in one short step, without going through full onboarding. The prospect enters their business or clinic name and some free-text information about the business (services, hours, pricing, location, policies). On submit, the system provisions a ready-to-use AI voice agent backed by a knowledge base populated from that information, then gives the prospect a way to immediately try a voice call and hear the agent answer questions from the information they provided — instead of transferring to a human.

The feature is, in effect, a self-serve, form-driven version of the existing demo seed script (`apps/api/scripts/seed_demo_clinic.py`). It reuses the platform's existing building blocks: an `Agent` with a live `AgentVersion` (prompt, voice/model settings, enabled tool names, knowledge-base reference), a `KnowledgeBase` populated by the ingestion pipeline (`app/knowledge/ingest.py`), and the signed runtime endpoints the LiveKit worker already uses to resolve config (`/internal/agents/runtime-config`) and retrieve knowledge (`/internal/knowledge/search`).

### Assumptions

These assumptions were made to produce an initial, testable set of requirements. They are called out here and reflected in the requirements below; each can be revisited (see "Open Questions").

- **A1 — Guest (public) flow is the primary path.** "A client can instantly create a demo" implies a prospect with no account. The primary flow is therefore unauthenticated (guest). Because this introduces a deliberately public endpoint, the requirements below mandate rate limiting, abuse protection, tenant isolation, and automatic expiry. This public endpoint is intentional and is flagged explicitly, not created silently.
- **A2 — Location in the product.** The demo lives as a distinct entry point in the existing single-page web console (`apps/api/app/web/app.js` + `index.html`), reachable at a dedicated route (for example `#/demo`) that does not require login.
- **A3 — Required fields are minimal.** Business/clinic **name** and **business information** are the only required fields. Language, voice, and greeting are optional with sensible defaults.
- **A4 — "Start the demo call" mechanism is a design decision.** These requirements state that the prospect can immediately start a demo call and that the call uses the demo's configuration and knowledge base; the exact transport (in-browser WebRTC via a minted LiveKit token, a dial-in number, or guided console mode) is deferred to design.
- **A5 — Demo data is disposable.** Each demo is time-limited and automatically cleaned up. Demo agents are not billed and do not require a phone-number assignment or full deployment.
- **A6 — Default embedding provider.** The demo knowledge base is ingested and retrieved with the same embedding provider (the platform default unless configured), so retrieval is guaranteed to work for the provided information.

## Glossary

- **Demo_Setup_Service**: The control-plane component that validates the demo form, provisions the demo resources, and manages each demo's lifecycle.
- **Demo_Form**: The web-console form where a prospect enters the business name and business information (and optional language/voice/greeting).
- **Demo_Session**: The provisioned bundle for one demo — an organization, a Demo_Agent, a Demo_Knowledge_Base, and a live agent version — together with its expiry and cleanup state.
- **Demo_Agent**: The AI voice agent created for a Demo_Session, carrying a live agent version (prompt, voice settings, model settings, enabled tool names, and a Demo_Knowledge_Base reference).
- **Demo_Knowledge_Base**: The knowledge base created for a Demo_Session and populated from the provided Business_Information.
- **Business_Information**: The free-text business knowledge a prospect provides (services, hours, pricing, location, policies).
- **Voice_Runtime**: The LiveKit worker (`apps/runtime`) that runs a live call and resolves the agent's configuration and knowledge from the control plane.
- **Retrieval_Service**: The control-plane retrieval component (`app/knowledge/retrieve.py`) used by the runtime's `lookup_clinic_info` tool.
- **Embedding_Provider**: The component that converts text to vectors; a Demo_Knowledge_Base is bound to exactly one Embedding_Provider.
- **Guest**: A prospect using the demo without an authenticated account.
- **Disclosure**: The spoken AI-and-recording notice played at the start of a call for compliance.

## Requirements

### Requirement 1: Demo setup entry point and form

**User Story:** As a prospect, I want a simple form to describe my business, so that I can create a demo without full onboarding.

#### Acceptance Criteria

1. THE Demo_Setup_Service SHALL expose a demo setup entry point in the web console that is reachable without an authenticated account.
2. THE Demo_Form SHALL present a required field for the business name and a required field for the Business_Information.
3. THE Demo_Form SHALL present optional fields for demo language, voice, and greeting.
4. WHERE the Guest does not provide an optional field, THE Demo_Setup_Service SHALL apply a documented default value for that field.

### Requirement 2: Input validation

**User Story:** As a prospect, I want clear validation, so that I know exactly what to provide before submitting.

#### Acceptance Criteria

1. IF the business name is empty, THEN THE Demo_Form SHALL block submission and display a message that the business name is required.
2. IF the Business_Information is empty, THEN THE Demo_Form SHALL block submission and display a message that the business information is required.
3. IF a demo creation request omits the business name or the Business_Information, THEN THE Demo_Setup_Service SHALL reject the request with a 400 status and a descriptive error.
4. THE Demo_Setup_Service SHALL limit the business name to 200 characters.
5. THE Demo_Setup_Service SHALL limit the Business_Information to 20000 characters.
6. IF the business name exceeds 200 characters or the Business_Information exceeds 20000 characters, THEN THE Demo_Setup_Service SHALL reject the request with a 400 status and a descriptive error.

### Requirement 3: Provisioning the demo resources

**User Story:** As a prospect, I want submitting the form to build a working agent, so that the demo is ready to use immediately.

#### Acceptance Criteria

1. WHEN the Guest submits a valid Demo_Form, THE Demo_Setup_Service SHALL create a Demo_Session containing an organization, a Demo_Agent, and a Demo_Knowledge_Base.
2. WHEN the Demo_Setup_Service creates a Demo_Agent, THE Demo_Setup_Service SHALL create a live agent version that carries a prompt, voice settings, model settings, enabled tool names, and the Demo_Knowledge_Base reference.
3. WHEN the Demo_Setup_Service creates the live agent version, THE Demo_Setup_Service SHALL set the Demo_Agent's current version to that live agent version so the Voice_Runtime resolves the demo configuration through the existing runtime-config path.
4. THE Demo_Setup_Service SHALL enable the knowledge-lookup capability on the Demo_Agent so the agent can answer questions from the Demo_Knowledge_Base.
5. WHEN provisioning succeeds, THE Demo_Setup_Service SHALL return a demo session identifier and a ready state to the Guest.
6. WHEN the Guest submits a valid Demo_Form using the default Embedding_Provider under nominal load, THE Demo_Setup_Service SHALL return a provisioning result within 15 seconds.

### Requirement 4: Ingesting the provided information as knowledge

**User Story:** As a prospect, I want the details I typed to become the agent's knowledge, so that the agent answers callers accurately.

#### Acceptance Criteria

1. WHEN the Demo_Setup_Service provisions a Demo_Session, THE Demo_Setup_Service SHALL ingest the Business_Information into the Demo_Knowledge_Base as one or more indexed documents.
2. THE Demo_Setup_Service SHALL ingest and index the Demo_Knowledge_Base using the same Embedding_Provider that the Retrieval_Service uses when answering a query for that Demo_Knowledge_Base.
3. FOR ALL Business_Information that produces at least one indexed chunk, THE Retrieval_Service SHALL return at least one chunk when queried with text drawn from that Business_Information (retrievability round-trip).
4. WHEN ingestion of a document completes successfully, THE Demo_Setup_Service SHALL record that document with a ready status and a chunk count greater than zero.
5. IF ingestion produces zero indexed chunks for all provided Business_Information, THEN THE Demo_Setup_Service SHALL mark the Demo_Session as not ready and report the failure to the Guest.

### Requirement 5: Starting the demo call

**User Story:** As a prospect, I want to start a call right after setup, so that I can experience the agent immediately.

#### Acceptance Criteria

1. WHEN provisioning succeeds, THE Demo_Setup_Service SHALL provide the Guest a means to start a demo voice call for the created Demo_Agent.
2. WHEN a demo call is started, THE Demo_Setup_Service SHALL provide the Voice_Runtime with the Demo_Session's organization identifier, Demo_Agent identifier, and Demo_Knowledge_Base identifier.
3. WHEN a demo call connects, THE Voice_Runtime SHALL resolve the Demo_Agent's live configuration and the Demo_Knowledge_Base through the existing signed runtime endpoints.
4. IF the Demo_Session is not in a ready state, THEN THE Demo_Setup_Service SHALL prevent starting a demo call and display the reason to the Guest.

### Requirement 6: Demo agent answers from the provided information

**User Story:** As a prospect, I want the agent to answer from my information, so that the demo reflects my business rather than transferring to a human.

#### Acceptance Criteria

1. WHEN a demo call begins, THE Demo_Agent SHALL play the Disclosure before any other spoken response.
2. WHEN a caller asks a question that is answerable from the Business_Information, THE Demo_Agent SHALL answer using content retrieved from the Demo_Knowledge_Base.
3. WHILE the Demo_Knowledge_Base contains content relevant to a caller's question, THE Demo_Agent SHALL answer from that content rather than transferring the call to a human.
4. WHEN a caller speaks in a language the runtime supports, THE Demo_Agent SHALL respond in that language.
5. WHERE the Guest provided a greeting, THE Demo_Agent SHALL open the demo call with that greeting after the Disclosure.

### Requirement 7: Public-flow security and abuse protection

**User Story:** As the platform operator, I want the public demo endpoint protected, so that it cannot be abused to exhaust resources or costs.

#### Acceptance Criteria

1. WHERE the demo flow is accessible without authentication, THE Demo_Setup_Service SHALL limit demo creation to a configured maximum per client IP address per hour, defaulting to 5.
2. IF a client exceeds the demo creation rate limit, THEN THE Demo_Setup_Service SHALL reject further demo creation requests with a 429 status.
3. THE Demo_Setup_Service SHALL record an audit entry for each demo creation, including the outcome and the source IP address.
4. THE Demo_Setup_Service SHALL reject a demo creation request whose body exceeds the platform maximum request size with a 413 status.

### Requirement 8: Tenant isolation of demo data

**User Story:** As the platform operator, I want demo data isolated per demo, so that no demo can read another tenant's data.

#### Acceptance Criteria

1. THE Demo_Setup_Service SHALL scope every Demo_Session's agent, knowledge base, documents, and chunks to that Demo_Session's own organization identifier.
2. IF a request references a Demo_Session resource belonging to a different organization, THEN THE Demo_Setup_Service SHALL respond with a 404 status.
3. WHEN the Retrieval_Service answers a demo query, THE Retrieval_Service SHALL return only chunks belonging to the requested Demo_Session's organization and Demo_Knowledge_Base.

### Requirement 9: Demo constraints, expiry, and cleanup

**User Story:** As the platform operator, I want demos to be time-limited and cleaned up, so that demo data does not accumulate or run indefinitely.

#### Acceptance Criteria

1. WHEN the Demo_Setup_Service creates a Demo_Session, THE Demo_Setup_Service SHALL assign an expiry time no later than 24 hours after creation.
2. WHILE a demo call is in progress, THE Voice_Runtime SHALL end the call when the call reaches the demo maximum duration of 300 seconds.
3. WHEN a Demo_Session reaches its expiry time, THE Demo_Setup_Service SHALL delete the Demo_Session's agent, knowledge base, documents, and chunks.
4. THE Demo_Setup_Service SHALL exclude demo calls from tenant billing and invoicing.

### Requirement 10: Privacy and data handling for demos

**User Story:** As a prospect, I want my demo data handled responsibly, so that I can try the product without privacy concerns.

#### Acceptance Criteria

1. WHERE call recording is enabled for a demo call, THE Demo_Setup_Service SHALL require explicit Guest consent before recording.
2. THE Demo_Setup_Service SHALL apply the platform data-retention and erasure policy to all Demo_Session data.
3. WHEN a Guest requests deletion of their Demo_Session, THE Demo_Setup_Service SHALL delete the Demo_Session's agent, knowledge base, documents, chunks, and any recordings.

### Requirement 11: Feedback and error handling

**User Story:** As a prospect, I want clear feedback when something goes wrong, so that I know whether the demo is usable.

#### Acceptance Criteria

1. WHILE provisioning is in progress, THE Demo_Form SHALL display a progress indicator to the Guest.
2. IF provisioning fails, THEN THE Demo_Setup_Service SHALL display a descriptive error to the Guest and SHALL NOT present a demo call as ready.
3. IF the Retrieval_Service returns no content for a caller question during a demo call, THEN THE Demo_Agent SHALL offer to take a message or note that the information is unavailable rather than inventing an answer.

### Requirement 12: Optional conversion to a full account

**User Story:** As a prospect, I want to keep my demo, so that I can continue as a paying customer without rebuilding it.

#### Acceptance Criteria

1. WHERE a Guest chooses to keep the demo, THE Demo_Setup_Service SHALL allow associating the Demo_Session with a newly registered account and organization.
2. WHEN a Demo_Session is associated with a registered account, THE Demo_Setup_Service SHALL cancel that Demo_Session's automatic expiry and cleanup.

## Open Questions

1. **Access model (A1):** Should the primary flow be public/guest as assumed, or an authenticated "quick-create demo" action inside an existing workspace? A public flow requires the abuse controls in Requirement 7; an authenticated flow could reuse existing tenant scoping and roles instead.
2. **Call transport (A4):** Which mechanism should "start the demo call" use — in-browser WebRTC with a minted LiveKit token, a dial-in phone number, or guided local console mode? This determines whether the control plane needs new LiveKit room/token minting and agent-dispatch support (none exists today).
3. **Structured vs. free-text information (A3):** Should Business_Information be a single free-text field, or split into categories (hours, services, pricing, insurance, location, policies) matching the existing document categories in the web console?
4. **Identity capture:** For the guest flow, should the demo require a contact email (for follow-up and per-identity rate limiting), or stay fully anonymous?
5. **Numeric limits (A5):** Are the proposed defaults acceptable — 24-hour expiry, 300-second call cap, 5 demos per IP per hour, 20000-character information limit?
