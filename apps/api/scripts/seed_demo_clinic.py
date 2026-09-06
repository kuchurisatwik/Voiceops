r"""Seed a fully-featured demo dental clinic agent the LiveKit console worker can use.

Unlike ``seed_demo.py`` (which only fills the dashboard with historical calls), this
script provisions everything a *live* console/telephony call needs end to end:

  - an owner login + organization (reused from seed_demo.py if it already exists)
  - a receptionist Agent with a live AgentVersion carrying the full runtime config
    (prompt, voice settings, LLM model, enabled tool names, knowledge base id)
  - the five gateway ToolDefinitions the worker calls (book/reschedule/cancel/
    check_availability/transfer_to_human) — all backed by built-in mock handlers
  - a KnowledgeBase populated with real clinic facts (hours, services, prices,
    insurance, location, policies) so ``lookup_clinic_info`` (RAG) returns answers
  - a couple of Goals so goal analytics have something to attach to

It prints the org / agent / knowledge-base ids and the exact lines to paste into
``apps/runtime/.env`` (VOICEOPS_DEFAULT_ORG / VOICEOPS_DEFAULT_AGENT / VOICEOPS_KB_ID).

Run from apps/api with the API's SQLite dev db (same db the server uses):

    .\.venv\Scripts\python.exe scripts\seed_demo_clinic.py

Embeddings: this uses the default 'mock' provider (offline, deterministic). The
uvicorn server MUST use the SAME VOICEOPS_EMBED_PROVIDER, or RAG cosine scores are 0
and lookup_clinic_info returns nothing. Leaving it unset on both sides = mock = fine.

Login afterwards at http://localhost:8000/app  (owner@apexdental.example.com / demodemo123)
"""
import json
import os
import pathlib
import sys

# Target the same SQLite dev DB the API server uses. Must be set BEFORE importing
# app.db, because app.db builds the engine/SessionLocal at import time from settings.
_API_DIR = pathlib.Path(__file__).resolve().parents[1]
os.environ.setdefault("APP_DATABASE_URL", f"sqlite:///{(_API_DIR / 'voiceops_dev.db').as_posix()}")
sys.path.insert(0, str(_API_DIR))

from app.db import SessionLocal  # noqa: E402
from app.knowledge.ingest import ingest_document  # noqa: E402
from app.models import (  # noqa: E402
    Agent,
    AgentVersion,
    Document,
    Goal,
    KnowledgeBase,
    Organization,
    OrganizationMember,
    Role,
    ToolDefinition,
    User,
)
from app.security import hash_password  # noqa: E402

EMAIL = "owner@apexdental.example.com"
PASSWORD = "demodemo123"
ORG_NAME = "Apex Dental Clinic"
AGENT_NAME = "Apex Front Desk Receptionist"
KB_NAME = "Apex Dental Knowledge Base"

# --- Agent runtime config (stored on the live AgentVersion) -------------------
PROMPT = (
    "You are the warm, efficient AI voice receptionist for Apex Dental Clinic in Hyderabad. "
    "Reply in the SAME language the caller speaks - English, Hindi, or Telugu - in 1-2 short, "
    "natural sentences. Answer questions about the clinic from the clinic profile you are given; "
    "if something is not in it, say you will check with the team and offer to take a message. "
    "Never give medical advice."
)
# "ritu" is a valid bulbul:v3 speaker; the LiveKit Sarvam plugin rejects "anushka" for v3.
VOICE_SETTINGS = {"speaker": "ritu", "temperature": 0.7, "pace": 1.0, "pitch": 0.0, "sample_rate": 22050}
MODEL_SETTINGS = {"llm_model": "sarvam-105b-conversations"}

# name -> (gateway handler kind, input schema required keys). All handlers are
# built-in mock implementations (app/tools/handlers.py) - no external config.
TOOLS: list[tuple[str, str, list[str]]] = [
    ("book_appointment", "calendar", ["date", "slot", "patient_phone"]),
    ("reschedule_appointment", "calendar_reschedule", ["booking_id", "new_date", "new_slot"]),
    ("cancel_appointment", "calendar_cancel", ["booking_id"]),
    ("check_availability", "calendar_availability", ["date"]),
    ("transfer_to_human", "human_transfer", []),
]
TOOL_NAMES = [name for name, _, _ in TOOLS]
# Gateway deadline per tool: the calendar handlers hit the database, so give them a
# realistic 2 s (the historical 300 ms default only suited pure mocks).
TOOL_TIMEOUT_MS = 2000
# Conversation workflow the runtime engine drives for this agent.
WORKFLOW = {
    "goal": "book_appointment",
    "required_slots": ["service", "date", "time", "customer_name", "phone_number"],
    "optional_slots": ["notes"],
    "services": [
        "general dentistry", "teeth cleaning and scaling", "tooth fillings", "root canal treatment",
        "tooth extraction", "dental crowns and bridges", "braces", "Invisalign clear aligners",
        "teeth whitening", "dental implants", "pediatric dentistry",
    ],
    "escalation": {"max_failed_attempts": 3},
    "close_after_goal": True,
}

# --- Clinic knowledge (keyword-rich so mock bag-of-words retrieval scores well) --
CLINIC_DOCS: list[tuple[str, str]] = [
    (
        "Hours and Location",
        "Apex Dental Clinic is located on the 3rd floor, Kondapur Main Road, Hyderabad, "
        "Telangana 500084, next to HDFC Bank. Our clinic hours are Monday to Saturday from "
        "9:00 AM to 8:00 PM. We are closed on Sundays and national holidays. Free patient "
        "parking is available and the nearest metro station is Kondapur.",
    ),
    (
        "Services",
        "Apex Dental Clinic offers general dentistry, teeth cleaning and scaling, tooth "
        "fillings, root canal treatment, tooth extraction, dental crowns and bridges, metal "
        "braces and Invisalign clear aligners, teeth whitening, dental implants, and pediatric "
        "dentistry for children. We also handle dental emergencies such as severe tooth pain, "
        "broken teeth, and dental abscess.",
    ),
    (
        "Pricing",
        "Approximate prices in Indian Rupees: a consultation is 300 rupees, teeth cleaning and "
        "scaling is 1500 rupees, a tooth filling starts at 800 rupees, root canal treatment is "
        "4000 to 8000 rupees depending on the tooth, tooth extraction is 1000 to 2500 rupees, "
        "teeth whitening is 6000 rupees, dental implants start at 25000 rupees per tooth, and "
        "metal braces start at 30000 rupees. The final cost is confirmed after an examination.",
    ),
    (
        "Insurance and Payments",
        "We accept cash, UPI, credit cards, and debit cards, and most major dental insurance "
        "plans including Star Health, HDFC Ergo, and ICICI Lombard. We provide a detailed "
        "invoice for insurance reimbursement. No-cost EMI options are available for treatments "
        "above 15000 rupees.",
    ),
    (
        "Appointment Policies",
        "Appointments can be booked by phone or online. We request at least 24 hours notice to "
        "cancel or reschedule an appointment. Please arrive 10 minutes early. A late arrival of "
        "more than 15 minutes may require rescheduling. First-time patients should bring any "
        "previous dental records or X-rays.",
    ),
    (
        "Doctors and Contact",
        "Our lead dentist is Dr. Priya Sharma, a specialist in cosmetic dentistry and implants "
        "with over 12 years of experience. Dr. Rahul Verma handles root canals and orthodontics. "
        "For appointments and queries, call the front desk during clinic hours, or ask the "
        "assistant to book, reschedule, or cancel an appointment for you.",
    ),
]


def _get_or_create_owner(db) -> tuple[str, str]:
    """Return (user_id, organization_id), reusing the seed_demo.py login if present."""
    user = db.query(User).filter(User.email == EMAIL).first()
    if user:
        member = (
            db.query(OrganizationMember)
            .filter(OrganizationMember.user_id == user.id)
            .first()
        )
        return user.id, member.organization_id
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    org = Organization(name=ORG_NAME)
    db.add(user)
    db.add(org)
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=Role.OWNER.value))
    db.flush()
    return user.id, org.id


def _upsert_tools(db, org_id: str) -> None:
    """Ensure the five gateway tools exist, are enabled, and have the right kind."""
    for name, kind, required in TOOLS:
        tool = (
            db.query(ToolDefinition)
            .filter(ToolDefinition.organization_id == org_id, ToolDefinition.name == name)
            .first()
        )
        schema = json.dumps({"required": required}) if required else json.dumps({"required": []})
        if tool is None:
            db.add(
                ToolDefinition(
                    organization_id=org_id,
                    name=name,
                    kind=kind,
                    description=f"Demo clinic tool: {name}",
                    input_schema_json=schema,
                    enabled=True,
                    high_risk=False,
                    timeout_ms=TOOL_TIMEOUT_MS,
                )
            )
        else:
            tool.kind = kind
            tool.input_schema_json = schema
            tool.enabled = True
            tool.high_risk = False
            tool.timeout_ms = max(tool.timeout_ms or 0, TOOL_TIMEOUT_MS)
    db.flush()


def _upsert_agent(db, org_id: str, user_id: str) -> Agent:
    agent = (
        db.query(Agent)
        .filter(Agent.organization_id == org_id, Agent.name == AGENT_NAME)
        .first()
    )
    if agent is None:
        agent = Agent(
            organization_id=org_id,
            name=AGENT_NAME,
            description="Multilingual AI front-desk receptionist for a dental clinic.",
            status="active",
            created_by=user_id,
        )
        db.add(agent)
        db.flush()
    else:
        agent.status = "active"
    return agent


def _upsert_kb(db, org_id: str, agent_id: str) -> KnowledgeBase:
    kb = (
        db.query(KnowledgeBase)
        .filter(KnowledgeBase.organization_id == org_id, KnowledgeBase.name == KB_NAME)
        .first()
    )
    if kb is None:
        kb = KnowledgeBase(organization_id=org_id, agent_id=agent_id, name=KB_NAME)
        db.add(kb)
        db.flush()
    return kb


def _ingest_docs(db, org_id: str, kb_id: str) -> int:
    """Create/refresh the clinic documents and index them into retrievable chunks."""
    total_chunks = 0
    for title, body in CLINIC_DOCS:
        doc = (
            db.query(Document)
            .filter(
                Document.organization_id == org_id,
                Document.knowledge_base_id == kb_id,
                Document.title == title,
            )
            .first()
        )
        if doc is None:
            doc = Document(
                organization_id=org_id,
                knowledge_base_id=kb_id,
                title=title,
                source="text",
                language="en-IN",
            )
            db.add(doc)
            db.flush()
        ingest_document(db, doc, body)  # commits; replaces any existing chunks
        total_chunks += doc.chunk_count
    return total_chunks


def _upsert_version(db, agent: Agent, org_id: str, user_id: str, kb_id: str) -> AgentVersion:
    """Create or update the agent's live version with the full runtime config."""
    version = (
        db.query(AgentVersion)
        .filter(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.version.desc())
        .first()
    )
    rules = {"tool_names": TOOL_NAMES, "knowledge_base_id": kb_id}
    if version is None:
        version = AgentVersion(
            agent_id=agent.id,
            organization_id=org_id,
            version=1,
            prompt=PROMPT,
            model_config_json=json.dumps(MODEL_SETTINGS),
            voice_config_json=json.dumps(VOICE_SETTINGS),
            rules_json=json.dumps(rules),
            workflow_json=json.dumps(WORKFLOW),
            created_by=user_id,
        )
        db.add(version)
        db.flush()
    else:
        version.prompt = PROMPT
        version.model_config_json = json.dumps(MODEL_SETTINGS)
        version.voice_config_json = json.dumps(VOICE_SETTINGS)
        version.rules_json = json.dumps(rules)
        version.workflow_json = json.dumps(WORKFLOW)
    agent.current_version_id = version.id
    db.flush()
    return version


def _upsert_goals(db, org_id: str, agent_id: str) -> None:
    for gname in ("appointment_booking", "faq_resolution"):
        exists = (
            db.query(Goal)
            .filter(Goal.organization_id == org_id, Goal.agent_id == agent_id, Goal.name == gname)
            .first()
        )
        if exists is None:
            db.add(Goal(organization_id=org_id, agent_id=agent_id, name=gname))
    db.flush()


def main() -> int:
    db = SessionLocal()
    try:
        user_id, org_id = _get_or_create_owner(db)
        _upsert_tools(db, org_id)
        agent = _upsert_agent(db, org_id, user_id)
        kb = _upsert_kb(db, org_id, agent.id)
        chunks = _ingest_docs(db, org_id, kb.id)
        _upsert_version(db, agent, org_id, user_id, kb.id)
        _upsert_goals(db, org_id, agent.id)
        db.commit()

        print("\nDemo clinic agent seeded successfully.")
        print(f"  organization : {org_id}  ({ORG_NAME})")
        print(f"  agent        : {agent.id}  ({AGENT_NAME})")
        print(f"  knowledge_base: {kb.id}  ({KB_NAME}, {chunks} chunks)")
        print(f"  tools        : {', '.join(TOOL_NAMES)}")
        print(f"  login        : {EMAIL} / {PASSWORD}  at http://localhost:8000/app")
        print("\nPaste these into apps/runtime/.env:")
        print(f"  VOICEOPS_DEFAULT_ORG={org_id}")
        print(f"  VOICEOPS_DEFAULT_AGENT={agent.id}")
        print(f"  VOICEOPS_KB_ID={kb.id}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
