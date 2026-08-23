"""Pydantic request/response schemas."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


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


# --- Phone numbers ----------------------------------------------------------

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
    kind: str = Field(pattern="^(calendar|human_transfer|webhook)$")
    description: str | None = None
    input_schema: dict | None = None
    output_schema: dict | None = None
    high_risk: bool = False
    timeout_ms: int = Field(default=300, ge=1, le=60000)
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


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    knowledge_base_id: str
    title: str
    source: str | None
    language: str | None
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


class MemberInvite(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    role: str = Field(pattern=_MEMBER_ROLES)


class MemberRoleUpdate(BaseModel):
    role: str = Field(pattern=_MEMBER_ROLES)
