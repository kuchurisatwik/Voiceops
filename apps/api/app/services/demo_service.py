"""Instant demo provisioning (instant-demo-call-setup, §2 / §7).

A demo is "just another tenant": every demo gets its own ``Organization`` flagged
``is_demo``, so the agent, knowledge base, documents, chunks, calls and audit rows it
creates inherit the platform's tenant isolation for free, and cleanup is a scoped
delete by ``organization_id``. This module is the seed script
(``scripts/seed_demo_clinic.py``) generalized into a service that runs **without a
principal**: the public router calls it with validated form input.

Knowledge is ingested through the normal pipeline (``ingest_document``), which records
the embedding provider on the knowledge base, so retrieval always embeds the query
with the same provider that embedded the chunks - the retrievability round-trip holds
regardless of the ambient ``VOICEOPS_EMBED_PROVIDER``.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import set_tenant_context
from app.knowledge.embeddings import EmbeddingProvider
from app.knowledge.ingest import ingest_document
from app.models import (
    Agent,
    AgentStatus,
    AgentVersion,
    Appointment,
    Call,
    CallEvent,
    Customer,
    DemoSession,
    DemoSessionStatus,
    Document,
    DocumentChunk,
    DocumentStatus,
    Goal,
    GoalResult,
    Invoice,
    KnowledgeBase,
    Memory,
    Organization,
    OrganizationMember,
    PhoneNumber,
    ProviderConfig,
    Recording,
    Role,
    Subscription,
    ToolDefinition,
    ToolExecution,
    Transcript,
    UsageEvent,
    User,
    UserStatus,
)
from app.role_templates import get_pack, get_template, suggest_pack
from app.security import hash_password

logger = logging.getLogger(__name__)

# Information categories a guest can fill in. "general" is the free-text field on the
# form; the rest mirror the console's DOC_TEMPLATES so a demo looks like a real KB.
DEMO_CATEGORIES: dict[str, str] = {
    "general": "About the business",
    "hours": "Opening hours & schedule",
    "services": "Services & treatments",
    "pricing": "Pricing & fees",
    "insurance": "Insurance & payments",
    "policies": "Appointment policies",
    "staff": "Doctors & staff",
    "location": "Location & directions",
    "emergency": "After-hours & emergencies",
    "faq": "FAQ",
}
MAX_NAME_CHARS = 200
MAX_INFO_CHARS = 20000
MAX_GREETING_CHARS = 300
DEFAULT_LANGUAGE = "en-IN"
DEFAULT_VOICE = "ritu"
ALLOWED_LANGUAGES = ("en-IN", "hi-IN", "te-IN")
# Speakers Sarvam's bulbul:v3 service accepts (its own list, 2026-09-25). The LiveKit plugin's table
# still had "amelia" and "sophia", which the service refuses: a demo made with either failed on its
# first word. Voices that only exist on bulbul:v2 (anushka, abhilash, ...) are absent too.
FEMALE_VOICES = ("ritu", "pooja", "simran", "kavya", "ishita", "shreya", "priya", "neha", "roopa",
                 "suhani", "rupali", "tanya", "shruti", "kavitha")
MALE_VOICES = ("shubh", "rahul", "amit", "ratan", "rohan", "dev", "manan", "sumit", "aditya", "kabir",
               "varun", "aayan", "ashutosh", "advait")
ALLOWED_VOICES = FEMALE_VOICES + MALE_VOICES
# How the voice delivers the words. Offered as named levels because the underlying TTS floats mean
# nothing to someone filling in a form, and an out-of-range number degrades a call rather than
# failing loudly. Pace is the synthesiser's speaking rate; expressiveness is its temperature, which
# governs how much the delivery varies - flat reads steady and clerical, lively reads animated.
PACE_LEVELS = {"slow": 0.8, "normal": 1.0, "fast": 1.2}
EXPRESSIVENESS_LEVELS = {"flat": 0.3, "balanced": 0.7, "lively": 1.0}
DEFAULT_PACE = "normal"
DEFAULT_EXPRESSIVENESS = "balanced"
# The gateway tools every demo agent gets: (name, handler kind, required arguments,
# description). The calendar tools are backed by the demo org's own ``appointments``
# rows, so a booking made on one demo call is honoured on the next.
DEMO_TOOLS: list[tuple[str, str, list[str], str]] = [
    ("check_availability", "calendar_availability", ["date"],
     "List the open appointment slots for a date (optionally check one slot)."),
    ("book_appointment", "calendar", ["date", "slot", "patient_phone"],
     "Book an appointment slot for the caller and return the booking id."),
    ("find_appointment", "calendar_lookup", ["phone", "booking_id"],
     "Find the caller's next appointment by phone number, or a booking by id."),
    ("reschedule_appointment", "calendar_reschedule", ["booking_id", "new_date", "new_slot"],
     "Move an existing booking to a new date and slot."),
    ("cancel_appointment", "calendar_cancel", ["booking_id"],
     "Cancel an existing booking."),
    ("transfer_to_human", "human_transfer", [],
     "Hand the caller to a person (demo: acknowledges the request)."),
]
DEMO_TOOL_NAMES = [name for name, *_ in DEMO_TOOLS]
DEMO_TOOL_TIMEOUT_MS = 2000
# The default conversation workflow: collect what a booking needs, then book it.
WORKFLOW_GOAL = "book_appointment"
WORKFLOW_REQUIRED_SLOTS = ["service", "date", "time", "customer_name", "phone_number"]
WORKFLOW_OPTIONAL_SLOTS = ["notes"]
WORKFLOW_MAX_FAILED_ATTEMPTS = 3
MAX_WORKFLOW_SERVICES = 12
MODEL_SETTINGS = {"llm_model": "sarvam-105b-conversations"}
VOICE_SETTINGS = {"temperature": 0.7, "pace": 1.0, "pitch": 0.0, "sample_rate": 22050}
SYSTEM_USER_EMAIL = "demo-system@voiceops.internal"

_ACTIVE_STATUSES = (
    DemoSessionStatus.PROVISIONING.value,
    DemoSessionStatus.READY.value,
    DemoSessionStatus.FAILED.value,
)


class DemoValidationError(ValueError):
    """A rejected demo form; ``code`` is stable for audit, ``message`` is for the guest."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DemoClaimError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class DemoInput:
    business_name: str
    categories: dict[str, str] = field(default_factory=dict)  # category -> non-empty text
    language: str = DEFAULT_LANGUAGE
    voice: str = DEFAULT_VOICE
    pace: str = DEFAULT_PACE
    expressiveness: str = DEFAULT_EXPRESSIVENESS
    greeting: str | None = None
    contact_email: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _clean(value) -> str:
    """Strip; treat text with no letters or digits (any script) as empty."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if re.search(r"\w", text) else ""


def validate_demo_input(payload: dict) -> DemoInput:
    """Turn the raw form payload into a ``DemoInput`` or raise ``DemoValidationError``.

    Validation is done here (not in pydantic) so every rejection is a descriptive 400
    that the router can audit with the guest's source IP (Req 2, 7.3).
    """
    name = (payload.get("business_name") or "").strip() if isinstance(payload.get("business_name"), str) else ""
    if not name:
        raise DemoValidationError("business_name_required", "Please enter your business or clinic name.")
    if len(name) > MAX_NAME_CHARS:
        raise DemoValidationError(
            "business_name_too_long", f"Business name must be {MAX_NAME_CHARS} characters or fewer."
        )

    raw_cats = payload.get("categories") or {}
    if not isinstance(raw_cats, dict):
        raise DemoValidationError("invalid_categories", "Business information must be an object of categories.")
    cats: dict[str, str] = {}
    for key, value in raw_cats.items():
        if key not in DEMO_CATEGORIES:
            raise DemoValidationError("unknown_category", f"Unknown information category: {key}")
        text = _clean(value)
        if text:
            cats[key] = text
    general = _clean(payload.get("business_information"))
    if general:
        cats["general"] = (cats["general"] + "\n\n" + general) if cats.get("general") else general
    if not cats:
        raise DemoValidationError(
            "business_information_required",
            "Please add some information about your business - hours, services, prices, location.",
        )
    total = sum(len(v) for v in cats.values())
    if total > MAX_INFO_CHARS:
        raise DemoValidationError(
            "business_information_too_long",
            f"Business information must be {MAX_INFO_CHARS:,} characters or fewer in total (you have {total:,}).",
        )
    ordered = {k: cats[k] for k in DEMO_CATEGORIES if k in cats}

    language = (payload.get("language") or DEFAULT_LANGUAGE)
    language = language.strip() if isinstance(language, str) else ""
    if language not in ALLOWED_LANGUAGES:
        raise DemoValidationError("unsupported_language", f"Language must be one of: {', '.join(ALLOWED_LANGUAGES)}.")
    voice = (payload.get("voice") or DEFAULT_VOICE)
    voice = voice.strip().lower() if isinstance(voice, str) else ""
    if voice not in ALLOWED_VOICES:
        raise DemoValidationError("unsupported_voice", f"Voice must be one of: {', '.join(ALLOWED_VOICES)}.")
    pace = payload.get("pace") or DEFAULT_PACE
    pace = pace.strip().lower() if isinstance(pace, str) else ""
    if pace not in PACE_LEVELS:
        raise DemoValidationError("unsupported_pace", f"Pace must be one of: {', '.join(PACE_LEVELS)}.")
    expressiveness = payload.get("expressiveness") or DEFAULT_EXPRESSIVENESS
    expressiveness = expressiveness.strip().lower() if isinstance(expressiveness, str) else ""
    if expressiveness not in EXPRESSIVENESS_LEVELS:
        raise DemoValidationError(
            "unsupported_expressiveness",
            f"Expressiveness must be one of: {', '.join(EXPRESSIVENESS_LEVELS)}.",
        )
    greeting = payload.get("greeting")
    greeting = greeting.strip() if isinstance(greeting, str) else ""
    if len(greeting) > MAX_GREETING_CHARS:
        raise DemoValidationError("greeting_too_long", f"Greeting must be {MAX_GREETING_CHARS} characters or fewer.")
    email = payload.get("contact_email")
    email = email.strip().lower() if isinstance(email, str) else ""
    if email:
        try:
            TypeAdapter(EmailStr).validate_python(email)
        except ValidationError as err:
            raise DemoValidationError("invalid_email", "Please enter a valid contact email address.") from err

    return DemoInput(
        business_name=name,
        categories=ordered,
        language=language,
        voice=voice,
        pace=pace,
        expressiveness=expressiveness,
        greeting=greeting or None,
        contact_email=email or None,
    )


def build_prompt(business_name: str, greeting: str | None, language: str) -> str:
    """The demo agent's system prompt - the seed script's prompt with the business name."""
    # Persona only: the conversation engine runs the workflow and the tools; the model answers
    # questions from the clinic profile it is given on every turn.
    prompt = (
        f"You are the warm, efficient AI voice receptionist for {business_name}. "
        "Reply in the SAME language the caller speaks - English, Hindi, or Telugu - in 1-2 short, "
        "natural sentences. Never give medical, legal or financial advice. "
        "This is a short demo call, so keep answers concise."
    )
    if greeting:
        prompt += f' Open the conversation with this greeting: "{greeting}"'
    prompt += f" Preferred language: {language}."
    return prompt


_SERVICE_LEAD_RE = re.compile(
    r"\b(?:offering|offers|offer|providing|provides|provide|specialises? in|specializes? in|"
    r"services\s+include|treatments\s+include)\s*:?\s*([^.\n]+)",
    re.IGNORECASE,
)
_SERVICE_SPLIT_RE = re.compile(r"\s*(?:,|;|/|\band\b|&|\n|•|\*|-\s)\s*", re.IGNORECASE)


def _service_items(text: str) -> list[str]:
    items: list[str] = []
    for piece in _SERVICE_SPLIT_RE.split(text):
        item = piece.strip(" .:-\t")
        if 2 <= len(item) <= 60 and re.search(r"[^\W\d_]", item) and len(item.split()) <= 6:
            items.append(item)
    return items


def derive_services(categories: dict[str, str]) -> list[str]:
    """A cheap, best-effort list of the services the business named in its information.

    Looks for "we offer / provide / services include ..." sentences in any category,
    then falls back to splitting a dedicated services section on commas, bullets
    and newlines. Returns short, de-duplicated phrases (empty when nothing usable).
    """
    found: list[str] = []
    for text in categories.values():
        for match in _SERVICE_LEAD_RE.finditer(text or ""):
            found.extend(_service_items(match.group(1)))
    if not found and categories.get("services"):
        found = _service_items(categories["services"])
    seen: set[str] = set()
    services: list[str] = []
    for item in found:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            services.append(item)
        if len(services) >= MAX_WORKFLOW_SERVICES:
            break
    return services


MAX_PROFILE_CHARS = 800


def profile_text(business_name: str, categories: dict[str, str]) -> str:
    """What the receptionist knows about the business, as one bounded paragraph for the model."""
    parts = [f"{business_name}."] if business_name else []
    for key, text in categories.items():
        clean = " ".join(str(text or "").split())
        if clean:
            label = DEMO_CATEGORIES.get(key, key.replace("_", " ").title())
            parts.append(f"{label}: {clean}")
    profile = " ".join(parts)
    if len(profile) > MAX_PROFILE_CHARS:
        profile = profile[:MAX_PROFILE_CHARS].rsplit(" ", 1)[0]
    return profile


def pack_jobs(business_name: str, categories: dict[str, str]) -> tuple[list[dict], list[tuple[str, str]]]:
    """The jobs a business of this type should already be able to do, and the tools they need.

    The pack is guessed from what the guest wrote (a restaurant gets order taking, a repair shop
    gets tickets). Every job a pack names is fulfilled by a ``record`` tool, so it works on the
    first call with nothing to connect; the console can point it at their own system later.
    Returns ``([goal, ...], [(tool_name, record_kind), ...])`` and is silent when nothing matches.
    """
    key = suggest_pack(" ".join(categories.values()), name=business_name)
    pack = get_pack(key) if key else None
    if pack is None:
        return [], []
    goals, tools = [], []
    for template_key in pack.get("jobs", []):
        template = get_template(template_key)
        if template is None or template.get("needs_integration"):
            continue
        goals.append(template["goal"])
        tool_name = (template["goal"].get("action") or {}).get("tool")
        if tool_name:
            tools.append((tool_name, template.get("record_kind") or template_key))
    return goals, tools


def default_workflow(services: list[str] | None = None, profile: str = "") -> dict:
    """The booking workflow a demo agent starts with (the runtime's conversation engine reads it)."""
    return {
        "goal": WORKFLOW_GOAL,
        "required_slots": list(WORKFLOW_REQUIRED_SLOTS),
        "optional_slots": list(WORKFLOW_OPTIONAL_SLOTS),
        "services": list(services or []),
        "profile": (profile or "")[:MAX_PROFILE_CHARS],
        "escalation": {"max_failed_attempts": WORKFLOW_MAX_FAILED_ATTEMPTS},
        "close_after_goal": True,
    }


def get_or_create_system_user(db: Session) -> User:
    """A disabled platform user that owns demo agents (Agent.created_by is required).

    It has a random password and no memberships, so it can never authenticate.
    """
    user = db.query(User).filter(User.email == SYSTEM_USER_EMAIL).first()
    if user is None:
        user = User(
            email=SYSTEM_USER_EMAIL,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            status=UserStatus.DISABLED.value,
        )
        db.add(user)
        db.flush()
    return user


def provision_demo(
    db: Session,
    inp: DemoInput,
    *,
    source_ip: str | None,
    now: datetime | None = None,
    ttl_hours: int | None = None,
    embedder: EmbeddingProvider | None = None,
) -> DemoSession:
    """Create org + agent (live version) + knowledge base, ingest the info, return the session.

    The provisioned rows are committed before ingestion (``ingest_document`` commits per
    document anyway). If anything unexpected fails, everything created for the demo's
    organization is purged so a half-built demo is never left behind.
    """
    now = now or _now()
    ttl = get_settings().demo_ttl_hours if ttl_hours is None else ttl_hours
    sys_user = get_or_create_system_user(db)

    org = Organization(name=inp.business_name, is_demo=True)
    db.add(org)
    db.flush()
    org_id = org.id
    try:
        set_tenant_context(db, org_id)
        agent = Agent(
            organization_id=org_id,
            name=f"{inp.business_name} Demo Receptionist",
            description="Instant demo receptionist built from the information you provided.",
            status=AgentStatus.ACTIVE.value,
            created_by=sys_user.id,
        )
        db.add(agent)
        db.flush()
        kb = KnowledgeBase(organization_id=org_id, agent_id=agent.id, name=f"{inp.business_name} Demo Knowledge Base")
        db.add(kb)
        db.flush()
        # The receptionist tools every demo gets, plus the ones this business type needs.
        jobs, job_tools = pack_jobs(inp.business_name, inp.categories)
        tool_specs = [(name, kind, required, description) for name, kind, required, description in DEMO_TOOLS]
        tool_specs += [(name, "record", [], f"Keeps what the caller asked for ({record_kind}) in VoiceOps.")
                       for name, record_kind in job_tools]
        record_kinds = dict(job_tools)
        for name, kind, required, description in tool_specs:
            db.add(
                ToolDefinition(
                    organization_id=org_id,
                    name=name,
                    kind=kind,
                    description=description,
                    input_schema_json=json.dumps({"required": required}),
                    config_json=json.dumps({"kind": record_kinds[name]}) if kind == "record" else None,
                    enabled=True,
                    high_risk=False,
                    timeout_ms=DEMO_TOOL_TIMEOUT_MS,
                )
            )
        version = AgentVersion(
            agent_id=agent.id,
            organization_id=org_id,
            version=1,
            prompt=build_prompt(inp.business_name, inp.greeting, inp.language),
            model_config_json=json.dumps(MODEL_SETTINGS),
            voice_config_json=json.dumps({**VOICE_SETTINGS, "speaker": inp.voice, "language": inp.language,
                                          "pace": PACE_LEVELS[inp.pace],
                                          "temperature": EXPRESSIVENESS_LEVELS[inp.expressiveness],
                                          "greeting": inp.greeting}),
            rules_json=json.dumps({"tool_names": [name for name, *_ in tool_specs], "knowledge_base_id": kb.id}),
            workflow_json=json.dumps({
                **default_workflow(derive_services(inp.categories),
                                   profile=profile_text(inp.business_name, inp.categories)),
                **({"goals": jobs} if jobs else {}),
            }),
            created_by=sys_user.id,
        )
        db.add(version)
        db.flush()
        agent.current_version_id = version.id  # the runtime reads this version (Req 3.3)

        session = DemoSession(
            organization_id=org_id,
            agent_id=agent.id,
            knowledge_base_id=kb.id,
            business_name=inp.business_name,
            status=DemoSessionStatus.PROVISIONING.value,
            contact_email=inp.contact_email,
            source_ip=source_ip,
            expires_at=now + timedelta(hours=ttl),
            created_at=now,
        )
        db.add(session)
        db.flush()
        db.commit()

        indexed = 0
        problems: list[str] = []
        for cat, text in inp.categories.items():
            doc = Document(
                organization_id=org_id,
                knowledge_base_id=kb.id,
                title=DEMO_CATEGORIES[cat],
                source="demo",
                language=inp.language,
                category=cat,
                status=DocumentStatus.PENDING.value,
            )
            db.add(doc)
            db.flush()
            ingest_document(db, doc, text, embedder=embedder)  # commits; records the KB's provider
            if doc.status == DocumentStatus.READY.value and doc.chunk_count > 0:
                indexed += doc.chunk_count
            else:
                problems.append(f"{DEMO_CATEGORIES[cat]}: {doc.error or doc.status}")

        if indexed == 0:  # Req 4.5: never present an empty demo as ready
            session.status = DemoSessionStatus.FAILED.value
            session.failure_reason = ("No usable content could be indexed. " + "; ".join(problems))[:500]
        else:
            session.status = DemoSessionStatus.READY.value
        db.commit()
        return session
    except Exception:
        db.rollback()
        try:
            purge_demo_org(db, org_id)
            db.commit()
        except Exception:  # noqa: BLE001 - cleanup is best-effort; the original error matters more
            db.rollback()
            logger.exception("demo cleanup failed for organization %s", org_id)
        raise


def session_status(session: DemoSession, now: datetime | None = None) -> str:
    """The guest-facing status; an active session past its expiry reads as ``expired``."""
    now = now or _now()
    exp = _aware(session.expires_at)
    if session.status in _ACTIVE_STATUSES and exp is not None and exp < now:
        return DemoSessionStatus.EXPIRED.value
    return session.status


def documents_for(db: Session, session: DemoSession) -> list[Document]:
    if not session.knowledge_base_id or not session.organization_id:
        return []
    return (
        db.query(Document)
        .filter(
            Document.knowledge_base_id == session.knowledge_base_id,
            Document.organization_id == session.organization_id,
        )
        .order_by(Document.created_at.asc(), Document.id.asc())
        .all()
    )


# --- Cleanup ------------------------------------------------------------------

# Children before parents so the delete never trips a foreign key on Postgres.
_ORG_SCOPED = (
    DocumentChunk,
    Document,
    KnowledgeBase,
    Appointment,
    ToolExecution,
    ToolDefinition,
    GoalResult,
    Goal,
    Recording,
    Transcript,
    CallEvent,
    UsageEvent,
    Memory,
    Call,
    Customer,
    AgentVersion,
    Agent,
    PhoneNumber,
    Invoice,
    Subscription,
    ProviderConfig,
    OrganizationMember,
)


def purge_demo_org(db: Session, organization_id: str) -> dict[str, int]:
    """Delete every tenant-scoped row for a demo organization, then the organization.

    Idempotent: a partially purged organization is safely swept again. Audit logs are
    intentionally kept (append-only compliance trail; they hold no business content).
    """
    counts: dict[str, int] = {}
    for model in _ORG_SCOPED:
        counts[model.__tablename__] = (
            db.query(model).filter(model.organization_id == organization_id).delete(synchronize_session=False)
        )
    counts["organizations"] = (
        db.query(Organization).filter(Organization.id == organization_id).delete(synchronize_session=False)
    )
    return counts


def purge_session(db: Session, session: DemoSession, new_status: str) -> dict[str, int]:
    """Purge a session's organization and mark the session (expired / deleted)."""
    counts: dict[str, int] = {}
    if session.organization_id:
        counts = purge_demo_org(db, session.organization_id)
    session.organization_id = None
    session.agent_id = None
    session.knowledge_base_id = None
    session.status = new_status
    db.commit()
    return counts


def purge_expired_demos(db: Session, now: datetime | None = None) -> int:
    """Retention sweep: purge active sessions whose expiry has passed. Claimed ones are skipped."""
    now = now or _now()
    candidates = (
        db.query(DemoSession)
        .filter(DemoSession.expires_at.isnot(None), DemoSession.status.in_(_ACTIVE_STATUSES))
        .all()
    )
    purged = 0
    for session in candidates:
        exp = _aware(session.expires_at)
        if exp is None or exp >= now:
            continue
        try:
            purge_session(db, session, DemoSessionStatus.EXPIRED.value)
            purged += 1
        except Exception:  # noqa: BLE001 - one bad session must not abort the sweep
            db.rollback()
            logger.exception("failed to purge expired demo session %s", session.id)
    return purged


def claim_demo(db: Session, session: DemoSession, *, email: str, password: str) -> tuple[User, Organization]:
    """Convert a demo into a real workspace: new owner account, expiry cancelled (Req 12)."""
    email = email.lower()
    if db.query(User).filter(User.email == email).first() is not None:
        raise DemoClaimError("email_exists", "Email already registered. Sign in and create a workspace instead.")
    org = db.get(Organization, session.organization_id) if session.organization_id else None
    if org is None:
        raise DemoClaimError("no_organization", "This demo no longer has any data to keep.")
    user = User(email=email, password_hash=hash_password(password))
    db.add(user)
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=Role.OWNER.value))
    org.is_demo = False  # a claimed demo is a normal, billable workspace from here on
    session.status = DemoSessionStatus.CLAIMED.value
    session.expires_at = None
    session.claimed_at = _now()
    db.commit()
    return user, org
