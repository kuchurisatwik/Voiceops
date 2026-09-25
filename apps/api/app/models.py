"""Core data model for Phase 0.

Every customer-owned table carries ``organization_id`` — the tenant boundary.
IDs are opaque UUID strings (never sequential integers exposed to clients).
"""
import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# A call's id is the LiveKit room name the runtime reports ("voiceops-demo-<uuid>-<suffix>" is 57
# characters), not a UUID the API makes up. 36 fitted the UUIDs only: SQLite never checked, and
# Postgres refused every real call (migration 0017).
CALL_ID_LENGTH = 128


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    AGENT_MANAGER = "agent_manager"
    ANALYST = "analyst"
    VIEWER = "viewer"


class OrgStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class AgentStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=OrgStatus.ACTIVE.value, nullable=False)
    # True for self-serve demo tenants: excluded from billing, purged at expiry.
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    members: Mapped[list["OrganizationMember"]] = relationship(back_populates="organization")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=UserStatus.ACTIVE.value, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    memberships: Mapped[list["OrganizationMember"]] = relationship(back_populates="user")


class OrganizationMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", name="uq_org_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), default=Role.VIEWER.value, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    organization: Mapped["Organization"] = relationship(back_populates="members")
    user: Mapped["User"] = relationship(back_populates="memberships")


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_agent_org"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=AgentStatus.DRAFT.value, nullable=False)
    current_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    versions: Mapped[list["AgentVersion"]] = relationship(
        back_populates="agent", cascade="all, delete-orphan"
    )


class AgentVersion(Base):
    """Immutable snapshot of an agent's behavior configuration."""

    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agents.id"), index=True, nullable=False
    )
    # Denormalized tenant key so Row-Level Security can be enforced per-table
    # without a join. Always set from the owning agent's organization_id.
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    voice_config_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    rules_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional conversation workflow (goal, required/optional slots, services, escalation)
    # the runtime's conversation engine drives. NULL = no workflow configured.
    workflow_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    agent: Mapped["Agent"] = relationship(back_populates="versions")


class CallDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class CallStatus(StrEnum):
    QUEUED = "queued"
    RINGING = "ringing"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    TRANSFERRED = "transferred"
    ABANDONED = "abandoned"


class PhoneNumberStatus(StrEnum):
    AVAILABLE = "available"
    ASSIGNED = "assigned"
    RELEASED = "released"


class PhoneNumber(Base):
    __tablename__ = "phone_numbers"
    __table_args__ = (UniqueConstraint("organization_id", "number", name="uq_phone_org_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # twilio | exotel | ...
    number: Mapped[str] = mapped_column(String(32), nullable=False)  # E.164
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agents.id"), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default=PhoneNumberStatus.AVAILABLE.value, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    phone: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attributes_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[str] = mapped_column(String(CALL_ID_LENGTH), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agents.id"), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("customers.id"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=CallStatus.QUEUED.value, nullable=False)
    outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    from_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    disclosure_played: Mapped[bool] = mapped_column(default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_estimate: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class CallEvent(Base):
    __tablename__ = "call_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    call_id: Mapped[str] = mapped_column(String(CALL_ID_LENGTH), ForeignKey("calls.id"), index=True, nullable=False)
    session_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_estimate: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    call_id: Mapped[str] = mapped_column(String(CALL_ID_LENGTH), ForeignKey("calls.id"), index=True, nullable=False)
    segments_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Recording(Base):
    __tablename__ = "recordings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    call_id: Mapped[str] = mapped_column(String(CALL_ID_LENGTH), ForeignKey("calls.id"), index=True, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    """Append-only security/compliance trail (CR-5).

    Written for authentication events, authorization decisions, tenant-scoped
    resource changes, and (from Phase 1) recording/transcript access. The
    application only ever INSERTs; there is no update/delete path in code.
    ``organization_id`` is nullable because some events (e.g. a failed login for
    an unknown email) have no resolved tenant yet.
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)  # success | failure | denied
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ProviderConfig(Base):
    """Provider pricing (and selection) as configuration (ADR-0005).

    Pricing is never hard-coded as a permanent assumption. A row with
    ``organization_id IS NULL`` is a **platform default**, visible to all tenants;
    a row with an ``organization_id`` is a **per-tenant negotiated** override.
    ``effective_from`` / ``effective_to`` give rate history so a historical cost
    record can reference the rate that applied at the time.

    ``pricing_json`` holds the INR rate set (the serialized ``PricingConfig``).
    RLS on this table (Postgres) permits platform-default rows plus the current
    tenant's rows — see migration 0004.
    """

    __tablename__ = "provider_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Nullable: NULL = platform default; set = per-tenant override.
    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    # e.g. "pricing" (full rate bundle), or a specific provider key later.
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    pricing_json: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ToolDefinition(Base):
    """Tenant-scoped registry entry for a tool the agent may invoke.

    The LLM never touches a database; it proposes a tool call and the Tool
    Gateway (app.tools.gateway) validates authorization, input schema,
    idempotency, timeout, and cost before executing (05-ai/tool-specification).
    """

    __tablename__ = "tool_definitions"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_tool_org_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # calendar | human_transfer | webhook
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_schema_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # {"required": [...]}
    output_schema_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # {"properties": {...}}
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    high_risk: Mapped[bool] = mapped_column(default=False, nullable=False)  # requires confirmation/approval
    # Handler deadline enforced by the gateway (status "timeout" past it). 2 s is a realistic
    # default for a calendar/CRM round trip; the historical 300 ms default only suited mocks.
    timeout_ms: Mapped[int] = mapped_column(Integer, default=2000, nullable=False)
    cost_inr: Mapped[float] = mapped_column(default=0.0, nullable=False)     # per-invocation cost (cost_policy)
    config_json: Mapped[str | None] = mapped_column(Text, nullable=True)     # handler config (e.g. webhook url ref)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ToolExecution(Base):
    """Append-only log of every tool invocation (validated server-side)."""

    __tablename__ = "tool_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    tool_id: Mapped[str] = mapped_column(String(36), ForeignKey("tool_definitions.id"), index=True, nullable=False)
    call_id: Mapped[str | None] = mapped_column(String(CALL_ID_LENGTH), index=True, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), index=True, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # succeeded|failed|denied|timeout
    arguments_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # sanitized
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)     # sanitized
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_estimate: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class RequestStatus(StrEnum):
    NEW = "new"
    DONE = "done"


class CustomerRequest(Base):
    """Something a caller asked for, recorded by the ``record`` tool (tenant-scoped).

    A job whose action tool is a ``record`` tool writes what it collected here instead of calling
    the tenant's system: an order, a ticket, a lead, a callback. ``reference`` is the short id the
    agent reads back (unique per organization); ``details_json`` holds the job's arguments as they
    were collected. ``call_id``/``agent_id`` are informational (no FK: the call row can arrive
    after the tool ran and a tool dry-run has no call).
    """

    __tablename__ = "requests"
    __table_args__ = (UniqueConstraint("organization_id", "reference", name="uq_request_org_reference"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    call_id: Mapped[str | None] = mapped_column(String(CALL_ID_LENGTH), index=True, nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reference: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), default="request", nullable=False)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    contact: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=RequestStatus.NEW.value, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    RESCHEDULED = "rescheduled"
    CANCELLED = "cancelled"


class Appointment(Base):
    """A real booking made through the calendar tools (tenant-scoped).

    The calendar handlers read and write this table so availability reflects what
    was actually booked: a slot taken on one call is refused on the next. ``booking_id``
    is the short, speakable id read out to the caller (unique per organization);
    ``call_id`` links the booking to the call that made it (no FK: the call row may
    arrive after the tool ran, and tool dry-runs have no call at all).
    """

    __tablename__ = "appointments"
    __table_args__ = (UniqueConstraint("organization_id", "booking_id", name="uq_appointment_org_booking"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    call_id: Mapped[str | None] = mapped_column(String(CALL_ID_LENGTH), index=True, nullable=True)
    booking_id: Mapped[str] = mapped_column(String(32), nullable=False)
    date: Mapped[str] = mapped_column(String(32), index=True, nullable=False)  # YYYY-MM-DD
    slot: Mapped[str] = mapped_column(String(32), nullable=False)  # e.g. "4:30 PM"
    service: Mapped[str | None] = mapped_column(String(200), nullable=True)
    patient_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    patient_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default=AppointmentStatus.BOOKED.value, nullable=False
    )  # booked | rescheduled | cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Goal(Base):
    """A per-agent objective/outcome (e.g. 'appointment booked', 'FAQ answered')."""

    __tablename__ = "goals"
    __table_args__ = (UniqueConstraint("organization_id", "agent_id", "name", name="uq_goal_org_agent_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class GoalResult(Base):
    """Outcome of a goal for a specific call (append-oriented)."""

    __tablename__ = "goal_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    goal_id: Mapped[str] = mapped_column(String(36), ForeignKey("goals.id"), index=True, nullable=False)
    call_id: Mapped[str] = mapped_column(String(CALL_ID_LENGTH), ForeignKey("calls.id"), index=True, nullable=False)
    achieved: Mapped[bool] = mapped_column(default=False, nullable=False)
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class KnowledgeBase(Base):
    """A container of approved business knowledge, scoped to a tenant (+agent)."""

    __tablename__ = "knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agents.id"), index=True, nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # embed_provider/embed_dim: records which embedding provider (and vector dim) embedded
    # this KB's chunks so retrieval can rebuild the identical provider. Nullable — legacy
    # KBs fall back to the default embedding provider.
    embed_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    embed_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DocumentStatus(StrEnum):
    PENDING = "pending"
    INDEXING = "indexing"
    READY = "ready"
    ERROR = "error"


class Document(Base):
    """An uploaded/connected knowledge source; indexed asynchronously."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_bases.id"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str | None] = mapped_column(String(300), nullable=True)  # upload | url | text
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # category: content type tag (hours, services, pricing, …) — see app.js DOC_TEMPLATES
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=DocumentStatus.PENDING.value, nullable=False)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DocumentChunk(Base):
    """A retrieval unit: chunk text + its embedding + metadata.

    The embedding is stored portably as JSON (a list of floats) so retrieval works
    on both SQLite (tests) and PostgreSQL. On Postgres a ``pgvector`` column +
    ANN index is the production optimization; the logical model is unchanged.
    """

    __tablename__ = "document_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id"), index=True, nullable=False)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_json: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Memory(Base):
    """Durable customer/agent memory (persistent facts and preferences).

    Session memory and live task state are ephemeral (Redis, runtime-side); this
    table holds facts that must survive a call and be reused on future calls,
    tenant-scoped and removable per retention policy (05-ai/memory-architecture).
    """

    __tablename__ = "memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    customer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("customers.id"), index=True, nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. preference | fact | contact
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


# --- Billing (R5) -----------------------------------------------------------


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    CANCELED = "canceled"


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    PAID = "paid"
    VOID = "void"


class Subscription(Base):
    """A tenant's current plan enrollment.

    Plans themselves are configuration (see ``app/plans.py``), not rows — mirroring
    pricing-as-config (ADR-0005). One active subscription per organization.
    """

    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_subscription_org"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    plan_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=SubscriptionStatus.ACTIVE.value, nullable=False
    )
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UsageEvent(Base):
    """A billable usage record, metered from a completed call.

    This is the single source of truth for billing inputs (roadmap R5). Cost is
    the server-derived provider cost (ADR-0005); ``quantity`` is billable minutes.
    ``invoice_id`` is set once the event has been rolled into an invoice.
    """

    __tablename__ = "usage_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    call_id: Mapped[str | None] = mapped_column(
        String(CALL_ID_LENGTH), ForeignKey("calls.id"), index=True, nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), default="call_minutes", nullable=False)
    quantity: Mapped[float] = mapped_column(default=0.0, nullable=False)  # billable minutes
    cost_inr: Mapped[float] = mapped_column(default=0.0, nullable=False)  # provider cost (COGS)
    invoice_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class Invoice(Base):
    """A per-period billing statement: subscription fee + metered overage."""

    __tablename__ = "invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=False
    )
    plan_id: Mapped[str] = mapped_column(String(64), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    included_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    used_minutes: Mapped[float] = mapped_column(default=0.0, nullable=False)
    overage_minutes: Mapped[float] = mapped_column(default=0.0, nullable=False)
    subscription_inr: Mapped[float] = mapped_column(default=0.0, nullable=False)
    overage_inr: Mapped[float] = mapped_column(default=0.0, nullable=False)
    total_inr: Mapped[float] = mapped_column(default=0.0, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=InvoiceStatus.ISSUED.value, nullable=False)
    line_items_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


# --- Instant demos (instant-demo-call-setup) ----------------------------------


class DemoSessionStatus(StrEnum):
    PROVISIONING = "provisioning"
    READY = "ready"
    FAILED = "failed"
    EXPIRED = "expired"
    CLAIMED = "claimed"
    DELETED = "deleted"


class DemoSession(Base):
    """Lifecycle record for one self-serve demo: the opaque handle a guest holds.

    The demo's agent / knowledge base / documents live in the normal tenant tables
    under the demo's own organization (``Organization.is_demo``). The foreign keys
    are nullable because they are cleared when that organization is purged.
    """

    __tablename__ = "demo_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True, nullable=True
    )
    agent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agents.id"), nullable=True)
    knowledge_base_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_bases.id"), nullable=True
    )
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=DemoSessionStatus.PROVISIONING.value, nullable=False
    )
    contact_email: Mapped[str | None] = mapped_column(String(320), index=True, nullable=True)
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # NULL once the demo is claimed as a real workspace (expiry cancelled).
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
