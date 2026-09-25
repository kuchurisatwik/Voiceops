"""Pydantic request/response schemas."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _validate_workflow(workflow: dict | None) -> dict | None:
    """Light shape check for an agent workflow: ``goal`` is a string and the slot
    lists hold strings. Unknown keys pass through — the runtime owns the full shape."""
    if workflow is None:
        return None
    goal = workflow.get("goal")
    if goal is not None and not isinstance(goal, str):
        raise ValueError("workflow.goal must be a string")
    for key in ("required_slots", "optional_slots", "services"):
        value = workflow.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"workflow.{key} must be a list of strings")
    escalation = workflow.get("escalation")
    if escalation is not None and not isinstance(escalation, dict):
        raise ValueError("workflow.escalation must be an object")
    return workflow


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    organization_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    organization_id: str
    # Lets the console tailor itself by role without decoding the token.
    role: str | None = None
    organization_name: str | None = None
    expires_in_seconds: int | None = None


class AgentCreate(BaseModel):
    # NOTE: no organization_id here — it is derived from the auth token, never the client.
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None


class AgentUpdate(BaseModel):
    """Partial update of an agent's editable fields (name, purpose, lifecycle)."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    status: str | None = Field(default=None, pattern="^(draft|active|paused)$")


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    name: str
    description: str | None
    status: str
    current_version_id: str | None
    created_at: datetime


class AgentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    version: int
    created_at: datetime


# --- Agent configuration (configurable agents) ------------------------------

class AgentConfigIn(BaseModel):
    """Editable per-agent behavior config, persisted onto the live AgentVersion.

    Version columns: prompt -> ``prompt``, voice_settings -> ``voice_config_json``,
    model_settings -> ``model_config_json``, {tool_names, knowledge_base_id} ->
    ``rules_json`` and workflow -> ``workflow_json``.
    """

    prompt: str | None = None
    voice_settings: dict = Field(default_factory=dict)

    @field_validator("voice_settings")
    @classmethod
    def _speaker_is_a_voice(cls, value: dict) -> dict:
        """A voice the speech service speaks, or none. "sophia" was saved, played nothing, and every
        call to the agent failed on its first word; a number or a list broke the console page too."""
        speaker = value.get("speaker")
        if speaker is None or speaker == "":
            return value
        from app.voices import ALLOWED_VOICES
        if not isinstance(speaker, str) or speaker.strip().lower() not in ALLOWED_VOICES:
            raise ValueError("unsupported_voice: choose one of " + ", ".join(ALLOWED_VOICES))
        return {**value, "speaker": speaker.strip().lower()}

    # NOTE: named ``model_settings`` (NOT ``model_config``): ``model_config`` is a
    # reserved pydantic attribute (ConfigDict) and naming a field that would clobber
    # it. This maps to the ``model_config_json`` DB column.
    model_settings: dict = Field(default_factory=dict)
    tool_names: list[str] = Field(default_factory=list)
    knowledge_base_id: str | None = None
    # Conversation workflow the runtime drives, e.g. {"goal": "book_appointment",
    # "required_slots": [...], "optional_slots": [...], "services": [...],
    # "escalation": {"max_failed_attempts": 3}, "close_after_goal": true}. None = unset.
    workflow: dict | None = None

    @field_validator("workflow")
    @classmethod
    def _check_workflow(cls, value: dict | None) -> dict | None:
        return _validate_workflow(value)


class AgentConfigOut(BaseModel):
    """Resolved per-agent config plus the version it was read from / written to.

    Built explicitly from the version row (not ORM attribute mapping).
    """

    prompt: str | None = None
    voice_settings: dict = Field(default_factory=dict)
    model_settings: dict = Field(default_factory=dict)
    tool_names: list[str] = Field(default_factory=list)
    knowledge_base_id: str | None = None
    workflow: dict | None = None
    version: int


class InternalAgentConfig(BaseModel):
    """Signed internal request: the runtime fetches an agent's live config.

    organization_id is trusted only because the request body is HMAC-signed
    (verified before processing), mirroring the other internal endpoints.
    """

    organization_id: str
    agent_id: str


# --- Phone numbers ----------------------------------------------------------

class InternalNumberLookup(BaseModel):
    """Who should answer a call that arrived on this number (signed internal channel)."""

    number: str = Field(min_length=3, max_length=32)


class PhoneNumberCreate(BaseModel):
    provider: str = Field(min_length=1, max_length=32)
    number: str = Field(min_length=3, max_length=32)


class PhoneNumberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    provider: str
    number: str
    agent_id: str | None
    status: str
    created_at: datetime


# --- Agent deploy -----------------------------------------------------------

class AgentDeployRequest(BaseModel):
    phone_number_id: str
    idempotency_key: str | None = None


class AgentDeployResponse(BaseModel):
    agent_id: str
    version: int
    status: str
    phone_number_id: str


# --- Calls ------------------------------------------------------------------

class CallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    agent_id: str | None
    customer_id: str | None
    session_id: str | None
    direction: str
    status: str
    outcome: str | None
    language: str | None
    from_number: str | None
    to_number: str | None
    disclosure_played: bool
    duration_ms: int | None
    cost_estimate: float | None
    created_at: datetime
    # Why a failed call failed. A call that says only "failed" tells an operator nothing at 2am,
    # and the reason is already recorded on the call.ended event.
    failure_code: str | None = None
    failure_reason: str | None = None


class CallEventOut(BaseModel):
    """One lifecycle/timeline event for a call (stt.*, llm.*, tts.*, etc.)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    call_id: str
    session_id: str | None
    event_type: str
    payload_json: str | None
    latency_ms: int | None
    cost_estimate: float | None
    created_at: datetime


class TranscriptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    call_id: str
    language: str | None
    status: str
    segments_json: str | None


class RecordingUrlOut(BaseModel):
    recording_id: str
    url: str
    expires_in_seconds: int


# --- Runtime event ingress --------------------------------------------------

class RuntimeEvent(BaseModel):
    """A durable call event published by the realtime runtime.

    organization_id is trusted here because the request body is HMAC-signed by
    the runtime with a shared secret (verified before this is processed).
    """

    organization_id: str
    call_id: str
    event_type: str
    agent_id: str | None = None
    session_id: str | None = None
    from_number: str | None = None
    to_number: str | None = None
    direction: str = "inbound"
    payload: dict | None = None
    latency_ms: int | None = None
    cost_estimate: float | None = None


# --- Tools ------------------------------------------------------------------

class ToolCreate(BaseModel):
    # NOTE: no organization_id — derived from the auth token, never the client.
    name: str = Field(min_length=1, max_length=100)
    kind: str = Field(
        pattern="^(calendar|calendar_reschedule|calendar_cancel|calendar_availability|calendar_lookup"
                "|human_transfer|webhook|record)$"
    )
    description: str | None = None
    input_schema: dict | None = None
    output_schema: dict | None = None
    high_risk: bool = False
    # Gateway deadline; a handler past it yields status "timeout" (2 s suits a real integration).
    timeout_ms: int = Field(default=2000, ge=1, le=60000)
    cost_inr: float = Field(default=0.0, ge=0)
    config: dict | None = None


class ToolUpdate(BaseModel):
    """Partial update: toggle enabled, change description/config/cost/timeout."""

    description: str | None = None
    enabled: bool | None = None
    high_risk: bool | None = None
    timeout_ms: int | None = Field(default=None, ge=1, le=60000)
    cost_inr: float | None = Field(default=None, ge=0)
    config: dict | None = None


class ToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    name: str
    kind: str
    description: str | None
    enabled: bool
    high_risk: bool
    timeout_ms: int
    cost_inr: float
    created_at: datetime


class ToolTestRequest(BaseModel):
    arguments: dict = Field(default_factory=dict)
    confirmed: bool = False
    idempotency_key: str | None = None


class ToolExecutionOut(BaseModel):
    status: str
    output: dict | None
    latency_ms: int
    cost_estimate: float
    error: str | None = None
    execution_id: str | None = None
    idempotent_replay: bool = False


class InternalToolExecute(BaseModel):
    """Signed internal request from the runtime to run a tool via the gateway.

    organization_id is trusted only because the request body is HMAC-signed
    (verified before processing), mirroring the runtime event ingress.
    """

    organization_id: str
    tool_name: str
    arguments: dict = Field(default_factory=dict)
    call_id: str | None = None
    idempotency_key: str | None = None
    confirmed: bool = False


# --- Goals ------------------------------------------------------------------

class GoalCreate(BaseModel):
    # organization_id derived from the token; agent_id is validated for ownership.
    agent_id: str
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None


class GoalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    agent_id: str
    name: str
    description: str | None
    created_at: datetime


class GoalResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    goal_id: str
    call_id: str
    achieved: bool
    detail_json: str | None
    created_at: datetime


# --- Knowledge --------------------------------------------------------------

class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    agent_id: str | None = None


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    agent_id: str | None
    name: str
    created_at: datetime


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1)
    source: str | None = None
    language: str | None = None
    category: str | None = Field(default=None, max_length=64)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    knowledge_base_id: str
    title: str
    source: str | None
    language: str | None
    category: str | None
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)


class RetrievedChunkOut(BaseModel):
    chunk_id: str
    document_id: str
    content: str
    score: float


# --- Memory -----------------------------------------------------------------

class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_id: str | None
    kind: str
    content: str
    created_at: datetime


class InternalKnowledgeSearch(BaseModel):
    """Signed internal request from the runtime to retrieve knowledge chunks."""

    organization_id: str
    knowledge_base_id: str
    query: str
    top_k: int = Field(default=3, ge=1, le=10)


class InternalCustomerLookup(BaseModel):
    """Signed internal request: who is calling, and what do we remember about them.

    organization_id is trusted only because the body is HMAC-signed (verified before
    processing), like every other internal endpoint. Unknown extra fields (e.g. a
    ``nonce`` the runtime adds to make each signed body unique) are ignored.
    """

    organization_id: str
    phone: str = Field(min_length=1, max_length=32)


class InternalCustomerOut(BaseModel):
    customer_id: str | None = None
    name: str | None = None
    facts: list[str] = Field(default_factory=list)


# --- Billing (R5) -----------------------------------------------------------

class PlanOut(BaseModel):
    id: str
    name: str
    monthly_inr: float
    included_minutes: int
    overage_inr_per_minute: float


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    plan_id: str
    status: str
    current_period_start: datetime
    current_period_end: datetime | None


class SubscriptionUpdate(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)


class UsageSummaryOut(BaseModel):
    unbilled_minutes: float
    unbilled_cost_inr: float
    unbilled_events: int


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    plan_id: str
    period_start: datetime
    period_end: datetime
    included_minutes: int
    used_minutes: float
    overage_minutes: float
    subscription_inr: float
    overage_inr: float
    total_inr: float
    currency: str
    status: str
    line_items_json: str | None
    created_at: datetime


class InvoiceGenerateRequest(BaseModel):
    """Optional explicit period; defaults to the last 30 days when omitted."""

    period_start: datetime | None = None
    period_end: datetime | None = None


# --- Compliance / retention (R5) --------------------------------------------

class RetentionRunOut(BaseModel):
    recordings_deleted: int
    transcripts_deleted: int
    demos_purged: int = 0


class CustomerDeletionOut(BaseModel):
    customer_id: str
    memories_deleted: int


# --- Members / workspace roles (R5) -----------------------------------------

_MEMBER_ROLES = "^(owner|admin|agent_manager|analyst|viewer)$"


class MemberOut(BaseModel):
    id: str
    user_id: str
    email: str
    role: str
    created_at: datetime
    is_you: bool = False
    # Whether the caller may remove / re-role this member (app.rbac.can_manage).
    manageable: bool = False


class MemberInvite(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    role: str = Field(pattern=_MEMBER_ROLES)


class MemberRoleUpdate(BaseModel):
    role: str = Field(pattern=_MEMBER_ROLES)


# --- Instant demo (public) --------------------------------------------------

class DemoCreateRequest(BaseModel):
    """The demo form. Fields are loosely typed on purpose: the service validates them
    and the router answers with a descriptive, audited 400 instead of a bare 422."""

    business_name: str | None = None
    # Free-text "about your business" field (becomes the "general" category).
    business_information: str | None = None
    # Optional per-topic text keyed by the console's document categories.
    categories: dict[str, str | None] | None = None
    language: str | None = None
    voice: str | None = None
    # How the voice delivers the words; named levels, validated by the service.
    pace: str | None = None
    expressiveness: str | None = None
    greeting: str | None = None
    contact_email: str | None = None


class DemoDocumentOut(BaseModel):
    category: str
    title: str
    status: str
    chunk_count: int
    error: str | None = None


class DemoConsoleEnv(BaseModel):
    """What to paste into apps/runtime/.env to talk to this demo from console mode."""

    VOICEOPS_DEFAULT_ORG: str | None = None
    VOICEOPS_DEFAULT_AGENT: str | None = None
    VOICEOPS_KB_ID: str | None = None


class DemoSessionOut(BaseModel):
    demo_session_id: str
    business_name: str
    status: str
    expires_at: datetime | None
    created_at: datetime
    failure_reason: str | None = None
    documents: list[DemoDocumentOut] = Field(default_factory=list)
    max_call_seconds: int
    call_available: bool
    console_env: DemoConsoleEnv | None = None


class DemoLastCallOut(BaseModel):
    """How the guest's last call ended, so the page can explain a call that failed."""

    status: str                      # none | in_progress | completed | transferred | failed
    code: str | None = None          # provider_quota, speech_recognition_unavailable, ...
    message: str | None = None       # caller-safe sentence; never the provider's own words


class DemoCallTokenOut(BaseModel):
    ws_url: str
    token: str
    room: str
    expires_in_seconds: int
    max_call_seconds: int


class DemoClaimRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


# --- Session identity & access control ----------------------------------------

class MembershipOut(BaseModel):
    organization_id: str
    organization_name: str
    role: str
    is_demo: bool = False
    current: bool = False


class MeOut(BaseModel):
    """The current session: who, where, which role, and where else they can go."""

    user_id: str
    email: str
    organization_id: str
    organization_name: str
    role: str
    role_rank: int
    assignable_roles: list[str] = Field(default_factory=list)
    memberships: list[MembershipOut] = Field(default_factory=list)
    member_count: int = 0
    token_expires_at: datetime | None = None


class SwitchWorkspaceRequest(BaseModel):
    organization_id: str = Field(min_length=1, max_length=64)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class AuditEntryOut(BaseModel):
    id: str
    actor_id: str | None
    actor_email: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    source_ip: str | None
    metadata: dict | None = None
    created_at: datetime
