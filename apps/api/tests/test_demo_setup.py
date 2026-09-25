"""Instant demo call setup (instant-demo-call-setup): API, service and property tests.

Property-based tests use Hypothesis with the mock embedding provider (offline, 96-dim)
so 100+ examples stay cheap. Each carries a traceability tag of the form
``# Feature: instant-demo-call-setup, Property N: <text>``.

Ambient-provider drift is simulated with ``gemini`` *without* an API key: if retrieval
ever fell back to the ambient provider it would raise immediately (fail fast) instead of
loading a local model, and the drift is undone right after each check so provisioning in
the next example keeps using the mock provider.
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as h_settings
from hypothesis import strategies as st

from app.config import get_settings
from app.knowledge.retrieve import clear_cache, retrieve
from app.livekit_dispatch import DemoCallGrant, LiveKitDemoDispatcher, demo_room_name, dispatch_metadata
from app.main import build_web_csp
from app.models import (
    Agent,
    AgentVersion,
    AuditLog,
    Call,
    DemoSession,
    Document,
    DocumentChunk,
    DocumentStatus,
    KnowledgeBase,
    Organization,
    ToolDefinition,
    UsageEvent,
)
from app.retention import run_retention
from app.routers import demo as demo_router
from app.services import demo_service
from app.services.demo_service import DemoValidationError, purge_expired_demos, validate_demo_input
from app.webhooks import compute_signature
from scripts import rederive_demo_services
from tests.conftest import auth_header

_ip_counter = itertools.count(1)


def _ip() -> str:
    """A fresh client IP per request so the 5/hour limiter never interferes."""
    n = next(_ip_counter)
    return f"10.{(n >> 16) & 255}.{(n >> 8) & 255}.{n & 255}"


GOOD_INFO = (
    "Apex Dental Clinic is on the 3rd floor, Kondapur Main Road, Hyderabad, next to HDFC Bank. "
    "We are open Monday to Saturday from 9 AM to 8 PM and closed on Sundays. "
    "We offer general dentistry, root canal treatment, dental implants and braces. "
    "A consultation costs 300 rupees and teeth cleaning costs 1500 rupees."
)
CLAIM_PW = "supersecret123"


def _payload(**over) -> dict:
    body = {"business_name": "Apex Dental Clinic", "business_information": GOOD_INFO}
    body.update(over)
    return body


def create_demo(client, ip: str | None = None, expect: int = 201, **over) -> dict:
    resp = client.post("/v1/demos", json=_payload(**over), headers={"X-Forwarded-For": ip or _ip()})
    assert resp.status_code == expect, resp.text
    return resp.json()


def _db(client):
    return client.app.state.session_factory()


def _signed(client, path: str, payload: dict):
    body = json.dumps(payload).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        path, content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


def _search(client, org_id: str, kb_id: str, query: str):
    return _signed(client, "/internal/knowledge/search",
                   {"organization_id": org_id, "knowledge_base_id": kb_id, "query": query, "top_k": 3})


def _runtime_config(client, org_id: str, agent_id: str) -> dict:
    return _signed(client, "/internal/agents/runtime-config", {"organization_id": org_id, "agent_id": agent_id}).json()


def _ids(d: dict) -> tuple[str, str, str]:
    env = d["console_env"]
    return env["VOICEOPS_DEFAULT_ORG"], env["VOICEOPS_DEFAULT_AGENT"], env["VOICEOPS_KB_ID"]


@contextlib.contextmanager
def ambient_provider_drift():
    """Make the ambient embedder differ from the KB's recorded one, and fail fast if used."""
    saved = {k: os.environ.get(k) for k in ("VOICEOPS_EMBED_PROVIDER", "GEMINI_API_KEY")}
    os.environ["VOICEOPS_EMBED_PROVIDER"] = "gemini"
    os.environ.pop("GEMINI_API_KEY", None)
    clear_cache()
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        clear_cache()


class FakeDispatcher:
    """Stands in for LiveKit: records the identity it was asked to dispatch."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def start_demo_call(self, **kw) -> DemoCallGrant:
        self.calls.append(kw)
        meta = dispatch_metadata(
            organization_id=kw["organization_id"], agent_id=kw["agent_id"],
            knowledge_base_id=kw["knowledge_base_id"], demo_session_id=kw["demo_session_id"],
            max_call_seconds=300,
        )
        return DemoCallGrant(
            ws_url="wss://demo.livekit.example", token="fake-jwt",
            room=demo_room_name(kw["demo_session_id"]), expires_in_seconds=300,
            max_call_seconds=300, metadata=meta,
        )


# --- Provisioning -----------------------------------------------------------

def test_create_demo_provisions_a_ready_runtime_resolvable_agent(client):
    d = create_demo(client, categories={"hours": "We are open 9 AM to 8 PM, Monday to Saturday."})
    assert d["status"] == "ready"
    assert d["business_name"] == "Apex Dental Clinic"
    assert {x["category"] for x in d["documents"]} == {"general", "hours"}
    assert all(x["status"] == "ready" and x["chunk_count"] > 0 for x in d["documents"])
    assert d["call_available"] is False  # LiveKit is not configured under test
    assert d["max_call_seconds"] == 300

    # Property 11: expiry strictly after creation and no later than 24h.
    created = datetime.fromisoformat(d["created_at"])
    expires = datetime.fromisoformat(d["expires_at"])
    assert timedelta(0) < expires - created <= timedelta(hours=24)

    org_id, agent_id, kb_id = _ids(d)
    db = _db(client)
    try:
        org = db.get(Organization, org_id)
        assert org is not None and org.is_demo is True and org.name == "Apex Dental Clinic"
        agent = db.get(Agent, agent_id)
        assert agent.organization_id == org_id and agent.status == "active" and agent.current_version_id
        kb = db.get(KnowledgeBase, kb_id)
        assert kb.organization_id == org_id and kb.agent_id == agent_id
        assert kb.embed_provider == "mock" and kb.embed_dim == 96  # provider recorded at ingest
        tools = {t.name: t for t in db.query(ToolDefinition).filter(ToolDefinition.organization_id == org_id).all()}
        assert sorted(tools) == sorted(demo_service.DEMO_TOOL_NAMES)
        assert all(t.enabled and not t.high_risk and t.timeout_ms == 2000 for t in tools.values())
        assert tools["book_appointment"].kind == "calendar" and tools["transfer_to_human"].kind == "human_transfer"
        assert json.loads(tools["book_appointment"].input_schema_json)["required"] == ["date", "slot", "patient_phone"]
    finally:
        db.close()

    # Property 3: the runtime resolves prompt/voice/model/tools/KB/workflow through the signed path.
    cfg = _runtime_config(client, org_id, agent_id)
    assert "Apex Dental Clinic" in cfg["prompt"]
    assert cfg["voice_settings"]["speaker"] == "ritu" and cfg["voice_settings"]["language"] == "en-IN"
    assert cfg["voice_settings"]["greeting"] is None  # no custom greeting -> the standard question
    assert cfg["model_settings"]["llm_model"] == "sarvam-105b-conversations"
    assert cfg["tool_names"] == demo_service.DEMO_TOOL_NAMES
    assert cfg["knowledge_base_id"] == kb_id
    # The clinic profile is the guest's business information, bounded, for the model's prompt.
    profile = cfg["workflow"].pop("profile")
    assert profile.startswith("Apex Dental Clinic.") and "general dentistry" in profile and len(profile) <= 800
    assert cfg["workflow"] == {
        "goal": "book_appointment",
        "required_slots": ["service", "date", "time", "customer_name", "phone_number"],
        "optional_slots": ["notes"],
        "services": ["general dentistry", "root canal treatment", "dental implants", "braces"],
        "escalation": {"max_failed_attempts": 3},
        "close_after_goal": True,
        "next_step": "book",           # a clinic: the next step after an answer is a booking
    }


def test_derive_services_from_business_information():
    assert demo_service.derive_services({"general": GOOD_INFO}) == [
        "general dentistry", "root canal treatment", "dental implants", "braces"]
    assert demo_service.derive_services({"general": "We are open 9 to 8."}) == []
    bullets = "- Teeth whitening\n- Braces and aligners\n- Root canal treatment\n\nWalk-ins welcome"
    assert demo_service.derive_services({"services": bullets}) == [
        "Teeth whitening", "Braces", "aligners", "Root canal treatment", "Walk-ins welcome"]
    # "offers" is not mistaken for "offer" + a stray "s"; duplicates collapse.
    both = {"general": "Apex offers cleaning, fillings and cleaning.", "services": "Implants"}
    assert demo_service.derive_services(both) == ["cleaning", "fillings"]


CONSULTANCY_INFO = (
    "Northstar Education is an overseas education consultancy helping students plan and apply abroad. "
    "We assist students with university selection, course selection, application preparation and visa "
    "interview preparation. The consultancy provides an initial profile evaluation based on the student's "
    "GPA or percentage, graduation year, work experience, projects and internships. We provide guidance for "
    "IELTS and TOEFL. The voice agent can collect basic student information, provide document checklists "
    "and connect students with a counselor. Scholarship amounts depend on the organization providing the "
    "scholarship."
)
INSURER_INFO = (
    "Harbor Insurance is an insurance company providing health, motor, travel and life insurance products to "
    "individuals and families. We offer four main insurance categories: health insurance, motor insurance, "
    "travel insurance, and term life insurance. The health plans provide coverage for hospitalization and "
    "day-care procedures. To report a claim, they should provide their policy number and vehicle number."
)


def test_derived_services_are_what_the_business_offers_not_what_it_asks_for():
    """45747a (2026-09-25): a consultancy's "services" were its profile evaluation's inputs (GPA,
    graduation year, projects...), and the engine offered to call a caller back about their projects."""
    assert demo_service.derive_services({"general": CONSULTANCY_INFO}) == [
        "university selection", "course selection", "application preparation", "visa interview preparation",
        "initial profile evaluation", "guidance for IELTS", "TOEFL"]


def test_derived_services_skip_a_products_features_and_the_customers_documents():
    assert demo_service.derive_services({"general": INSURER_INFO}) == [
        "health insurance", "motor insurance", "travel insurance", "term life insurance"]


def test_derived_services_read_what_a_shop_sells_without_prices_or_terms():
    info = ("We sell sofas, recliner chairs and beds. Our popular products include the Haven 3-Seater Sofa for "
            "INR 34,999 and the Nordic Queen Bed for INR 29,999. The showroom provides a 10-minute grace period "
            "for late pickups. For orders above INR 75,000, the sales team can provide a discount of up to 5%.")
    assert demo_service.derive_services({"general": info}) == [
        "sofas", "recliner chairs", "beds", "Haven 3-Seater Sofa", "Nordic Queen Bed"]


def test_an_offer_verb_is_a_whole_word_and_its_ing_form_still_reads_a_list():
    # Without a word boundary "offerings include", "provider" and "sellers" gave "ing ..." and "ers of ..."
    assert demo_service.derive_services({"general": "Our offerings include yoga, pilates and zumba."}) == [
        "yoga", "pilates", "zumba"]
    assert demo_service.derive_services({"general": (
        "Apex is a trusted provider of dental care. We are sellers of fine furniture. Services offered vary.")}) == []
    assert demo_service.derive_services({"general": (
        "Apex is a clinic offering general dentistry, root canal treatment, dental implants and braces.")}) == [
        "general dentistry", "root canal treatment", "dental implants", "braces"]
    # ... but an "-ing" about someone else, or a list of kinds of one product sold to people, is not a list.
    assert demo_service.derive_services({"general": (
        "Scholarship amounts depend on the organization providing the scholarship. SecureShield Insurance is a "
        "fictional insurance company providing health, motor, travel, and life insurance products to individuals "
        "and families. We provide routine vaccinations for children and adults.")}) == ["routine vaccinations"]
    secureshield = INSURER_INFO + (
        " Our Silver Health Plan provides individual coverage of up to INR 5 lakh. Our motor insurance products "
        "include third-party liability insurance and comprehensive motor insurance. For health insurance claims, "
        "customers may be asked to provide hospital bills and discharge summaries. The voice agent can provide "
        "general information about insurance products, policy status and renewal dates.")
    assert demo_service.derive_services({"general": secureshield}) == [
        "health insurance", "motor insurance", "travel insurance", "term life insurance",
        "third-party liability insurance", "comprehensive motor insurance"]


def test_such_as_and_including_name_the_list_instead_of_ending_it():
    derive = demo_service.derive_services
    assert derive({"general": "We offer beauty services such as haircuts, hair colouring, facials, waxing and "
                              "bridal makeup."}) == ["haircuts", "hair colouring", "facials", "waxing", "bridal makeup"]
    assert derive({"general": "We offer a wide range of services including haircuts, facials, manicures and "
                              "pedicures."}) == ["haircuts", "facials", "manicures", "pedicures"]
    assert derive({"general": "We provide specialist care including cardiology, orthopaedics, paediatrics and "
                              "gynaecology."}) == ["cardiology", "orthopaedics", "paediatrics", "gynaecology"]
    # Only the umbrella gives way, and a list that turns into inputs is still cut first.
    assert derive({"general": "We offer haircuts, facials and beauty treatments such as waxing."}) == [
        "haircuts", "facials", "waxing"]
    assert derive({"general": "We provide a profile evaluation based on factors such as GPA and projects."}) == [
        "profile evaluation"]


def test_negated_asked_and_help_sentences_and_hours_or_phone_numbers_are_not_services():
    for text in ("We do not offer cosmetic surgery or home visits.", "We don't sell second-hand furniture",
                 "We no longer offer walk-in consultations", "The clinic does not provide emergency ambulance "
                 "services.", "Q: Does the clinic offer home visits? A: No, we don't.",
                 "We are happy to help with any queries.", "For help with billing, call 98480 12345.",
                 "We have a special offer on sofas."):
        assert demo_service.derive_services({"general": text}) == [], text
    assert demo_service.derive_services({"general": "Not only do we offer cleanings, we sell brushes."}) == [
        "cleanings", "brushes"]
    assert demo_service.derive_services({"general": (
        "We offer consultations Monday to Saturday, 9 AM to 6 PM. We provide home visits and a helpline on "
        "98480 12345. The clinic provides same-day appointments when slots are available.")}) == [
        "consultations", "home visits", "same-day appointments"]


def test_words_before_the_verb_do_not_throw_away_the_business_list():
    cases = {
        "Whether you need a quick trim or a full makeover, we offer haircuts, colouring, facials and bridal makeup.":
            ["haircuts", "colouring", "facials", "bridal makeup"],
        "Along with our membership plans, we offer personal training, yoga, zumba and diet consultation.":
            ["personal training", "yoga", "zumba", "diet consultation"],
        "Sunrise Travels, a registered IATA agent, offers flight bookings, visa help and tour packages.":
            ["flight bookings", "visa help", "tour packages"],
        "Trusted by 500+ clients, we provide tax filing, GST registration and audit services.":
            ["tax filing", "GST registration", "audit services"],
        "For our patients' convenience we offer online consultations and home sample collection.":
            ["online consultations", "home sample collection"],
        "For students, we offer IELTS coaching, spoken English and visa counselling.":
            ["IELTS coaching", "spoken English", "visa counselling"],
    }
    for text, services in cases.items():
        assert demo_service.derive_services({"general": text}) == services, text
    # Still someone else's list: the agent's, a product's, the customer's.
    for text in ("The voice agent can provide general information about our services.",
                 "They should provide their policy number and vehicle number.",
                 "The health plans provide coverage for hospitalization and day-care procedures.",
                 "If you have a claim, you should provide the documents."):
        assert demo_service.derive_services({"general": text}) == [], text


def test_prices_and_titles_do_not_end_or_split_a_list():
    derive = demo_service.derive_services
    assert derive({"general": "We sell the Haven Sofa for Rs. 34,999 and the Nordic Bed for Rs. 29,999."}) == [
        "Haven Sofa", "Nordic Bed"]
    assert derive({"general": "We offer haircuts at Rs 300 per person, facials at Rs 800 and threading."}) == [
        "haircuts", "facials", "threading"]
    assert derive({"general": "We offer consultations for Rs 499.50 and follow-ups for Rs 199."}) == [
        "consultations", "follow-ups"]
    assert derive({"general": "We offer consultations with Dr. Rao, cleanings and whitening."}) == [
        "consultations with Dr. Rao", "cleanings", "whitening"]
    assert derive({"general": "We offer consultations (Rs. 500), cleanings and x-rays."}) == [
        "consultations", "cleanings", "x-rays"]
    # A comma inside a price list is the list's, not the price's.
    assert derive({"general": "Our popular products include the Royal Recliner for INR 18,500, the Milano TV Unit "
                              "for ₹14,999/- onwards and the Urban Wardrobe from INR 1,50,000."}) == [
        "Royal Recliner", "Milano TV Unit", "Urban Wardrobe"]


def test_rederiving_demo_services_only_rewrites_the_agents_a_person_picks(client, capsys):
    """scripts/rederive_demo_services.py: a list that only splits the same words differently is left alone
    (one typed a line per item came back as 2 items), the dry run shows both lists, --apply writes only the
    named agents, and notes that now give nothing never wipe a stored list."""
    agent_id, other_id = _ids(create_demo(client))[1], _ids(create_demo(client))[1]
    quiet_id = _ids(create_demo(client, business_information="We are open Monday to Saturday."))[1]
    factory = client.app.state.session_factory
    db = factory()

    def store(aid: str, services: list[str]) -> None:
        version = db.get(AgentVersion, db.get(Agent, aid).current_version_id)
        version.workflow_json = json.dumps({**json.loads(version.workflow_json), "services": services})
        db.commit()

    def stored(aid: str) -> list[str]:
        db.expire_all()
        return json.loads(db.get(AgentVersion, db.get(Agent, aid).current_version_id).workflow_json)["services"]

    try:
        store(agent_id, ["general dentistry root canal treatment", "dental implants", "braces"])
        assert rederive_demo_services.proposals(db) == []
        store(agent_id, ["health", "motor", "families"])
        store(other_id, ["families"])
        store(quiet_id, ["cleaning"])
        with pytest.raises(SystemExit):
            rederive_demo_services.main(["--apply"], session_factory=factory)
        assert rederive_demo_services.main([], session_factory=factory) == 0
        out = capsys.readouterr().out
        assert re.search(r"health\s+general dentistry\n\s+motor\s+root canal treatment\n", out), out
        assert f"WARNING {quiet_id}" in out and "2 demo agent(s) would change" in out
        assert stored(agent_id) == ["health", "motor", "families"]  # the dry run writes nothing

        rederive_demo_services.main(["--apply", "--agent", agent_id, "--agent", quiet_id], session_factory=factory)
        assert stored(agent_id) == ["general dentistry", "root canal treatment", "dental implants", "braces"]
        assert stored(other_id) == ["families"] and stored(quiet_id) == ["cleaning"]
    finally:
        db.close()


def test_demo_calendar_tools_book_real_appointments_in_the_demo_org(client):
    d = create_demo(client)
    org_id, _agent_id, _kb_id = _ids(d)

    def run(tool, **arguments):
        resp = _signed(client, "/internal/tools/execute",
                       {"organization_id": org_id, "tool_name": tool, "arguments": arguments, "call_id": "demo-call"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "succeeded", body
        return body["output"]

    before = run("check_availability", date="2026-09-10")
    assert before["available"] is True and "4:30 PM" in before["slots"]
    booked = run("book_appointment", date="2026-09-10", slot="4:30 PM", patient_phone="+919000000001",
                 patient_name="Ravi", service="cleaning")
    assert booked["confirmed"] is True and booked["booking_id"].startswith("bkg_")
    after = run("check_availability", date="2026-09-10", slot="4:30 PM")
    assert after["available"] is False and "4:30 PM" not in after["slots"]
    assert run("cancel_appointment", booking_id=booked["booking_id"])["ok"] is True

    db = _db(client)
    try:
        from app.models import Appointment
        rows = db.query(Appointment).filter(Appointment.organization_id == org_id).all()
        assert len(rows) == 1 and rows[0].status == "cancelled" and rows[0].call_id == "demo-call"
        # Purging the demo removes its bookings with everything else.
        demo_service.purge_demo_org(db, org_id)
        db.commit()
        assert db.query(Appointment).filter(Appointment.organization_id == org_id).count() == 0
    finally:
        db.close()


def test_every_create_attempt_is_audited_with_source_ip(client):
    # Property 10: one audit row per attempt, carrying the outcome and the source IP.
    ip = _ip()
    d = create_demo(client, ip=ip)
    client.post("/v1/demos", json=_payload(business_name=""), headers={"X-Forwarded-For": ip})
    db = _db(client)
    try:
        rows = db.query(AuditLog).filter(AuditLog.action == "demo.create", AuditLog.source_ip == ip).all()
        assert sorted(r.outcome for r in rows) == ["failure", "success"]
        ok = next(r for r in rows if r.outcome == "success")
        assert ok.resource_id == d["demo_session_id"] and ok.organization_id == _ids(d)[0]
    finally:
        db.close()


def test_validation_rejects_missing_or_over_limit_input_with_400(client):
    cases = {
        "missing name": {"business_name": None},
        "blank name": {"business_name": "   "},
        "name too long": {"business_name": "x" * 201},
        "no information": {"business_information": "", "categories": {}},
        "punctuation only": {"business_information": " ... !!! --- "},
        "information too long": {"business_information": "a " * 10001},
        "unknown category": {"categories": {"menu": "Dosa 40 rupees"}},
        "bad email": {"contact_email": "not-an-email"},
        "bad voice": {"voice": "robot"},
        "bad language": {"language": "fr-FR"},
        "greeting too long": {"greeting": "h" * 301},
    }
    for label, over in cases.items():
        resp = client.post("/v1/demos", json=_payload(**over), headers={"X-Forwarded-For": _ip()})
        assert resp.status_code == 400, (label, resp.status_code, resp.text)
        assert resp.json()["detail"], label
    # Nothing was provisioned for any rejected request.
    db = _db(client)
    try:
        assert db.query(DemoSession).count() == 0
        assert db.query(Organization).filter(Organization.is_demo.is_(True)).count() == 0
    finally:
        db.close()


def test_validate_merges_free_text_into_general_and_orders_categories():
    inp = validate_demo_input({
        "business_name": "  Bright Smiles  ",
        "business_information": "We are a family dental practice.",
        "categories": {"pricing": "Consultation is 300 rupees.", "hours": "  ", "general": "Founded in 2010."},
        "contact_email": "Owner@Example.com",
    })
    assert inp.business_name == "Bright Smiles"
    assert list(inp.categories) == ["general", "pricing"]
    assert inp.categories["general"].startswith("Founded in 2010.")
    assert "family dental" in inp.categories["general"]
    assert inp.language == "en-IN" and inp.voice == "ritu" and inp.greeting is None
    assert inp.contact_email == "owner@example.com"
    try:
        validate_demo_input({"business_name": "X", "business_information": "ok", "categories": ["nope"]})
        raise AssertionError("expected DemoValidationError")
    except DemoValidationError as err:
        assert err.code == "invalid_categories"


def test_oversized_body_is_rejected_before_parsing(client):
    huge = _payload(business_information="a" * (1100 * 1024))
    resp = client.post("/v1/demos", json=huge, headers={"X-Forwarded-For": _ip()})
    assert resp.status_code == 413


def test_zero_indexed_content_marks_session_failed_and_blocks_calls(client, monkeypatch):
    # Property 2 (ingest-failure half): if no chunk is indexed the demo is never "ready".
    def broken_ingest(db, document, raw_text, *, embedder=None):
        document.status = DocumentStatus.ERROR.value
        document.error = "EmbeddingBackendDown: simulated"
        document.chunk_count = 0
        db.commit()
        return document

    monkeypatch.setattr(demo_service, "ingest_document", broken_ingest)
    resp = client.post("/v1/demos", json=_payload(), headers={"X-Forwarded-For": _ip()})
    assert resp.status_code == 200, resp.text  # created, but explicitly not usable
    d = resp.json()
    assert d["status"] == "failed" and "simulated" in d["failure_reason"]
    assert all(x["status"] == "error" for x in d["documents"])

    # Property 16: a non-ready session cannot start a call, and the reason is returned.
    r = client.post(f"/v1/demos/{d['demo_session_id']}/call-token")
    assert r.status_code == 409 and "failed" in r.json()["detail"]


def test_rate_limit_caps_demo_creation_per_ip(client):
    # Property 9: at most 5 demos per IP per hour; the rest are 429 and audited as denied.
    ip = _ip()
    codes = [
        client.post("/v1/demos", json=_payload(), headers={"X-Forwarded-For": ip}).status_code
        for _ in range(7)
    ]
    assert codes == [201] * 5 + [429, 429]
    db = _db(client)
    try:
        denied = db.query(AuditLog).filter(
            AuditLog.action == "demo.create", AuditLog.outcome == "denied", AuditLog.source_ip == ip
        ).count()
        assert denied == 2
    finally:
        db.close()


def test_rate_limit_also_applies_per_contact_email(client):
    email = "prospect@example.com"
    codes = [
        client.post("/v1/demos", json=_payload(contact_email=email),
                    headers={"X-Forwarded-For": _ip()}).status_code
        for _ in range(6)
    ]
    assert codes == [201] * 5 + [429]


# --- Isolation ---------------------------------------------------------------

def test_demos_are_isolated_tenants_and_cross_references_404(client):
    # Property 6 / 7: disjoint tenants; another demo's id (or a random id) is simply not found.
    a = create_demo(client)
    b = create_demo(client, business_name="Bright Smiles Dental")
    assert set(_ids(a)).isdisjoint(_ids(b))
    org_a = _ids(a)[0]
    db = _db(client)
    try:
        for model in (Agent, AgentVersion, KnowledgeBase, Document, DocumentChunk):
            rows = db.query(model).filter(model.organization_id == org_a).all()
            assert rows and all(r.organization_id == org_a for r in rows), model.__tablename__
        assert db.query(DocumentChunk).filter(DocumentChunk.knowledge_base_id == _ids(a)[2]).count() > 0
    finally:
        db.close()
    assert client.get(f"/v1/demos/{a['demo_session_id']}").json()["business_name"] == "Apex Dental Clinic"
    assert client.get(f"/v1/demos/{b['demo_session_id']}").json()["business_name"] == "Bright Smiles Dental"
    assert client.get(f"/v1/demos/{uuid.uuid4()}").status_code == 404
    assert client.post(f"/v1/demos/{uuid.uuid4()}/call-token").status_code == 404
    assert client.delete(f"/v1/demos/{uuid.uuid4()}").status_code == 404


def test_retrieval_is_provider_bound_and_scoped_to_the_demo(client):
    # Property 1 + 8 and the worker's signed search path.
    a = create_demo(client)
    b = create_demo(client, business_name="Other Clinic",
                    business_information="Other Clinic sells spectacles and lenses.")
    org_a, _, kb_a = _ids(a)
    org_b = _ids(b)[0]

    with ambient_provider_drift():  # the KB recorded "mock"; ambient drift must not matter
        db = _db(client)
        try:
            hits = retrieve(db, organization_id=org_a, knowledge_base_id=kb_a,
                            query="What are your opening hours?", use_cache=False)
            assert hits
            doc_ids = {x.id for x in db.query(Document).filter(Document.organization_id == org_a).all()}
            assert all(h.document_id in doc_ids for h in hits)
        finally:
            db.close()
        ok = _search(client, org_a, kb_a, "How much does a consultation cost?")
        assert ok.status_code == 200 and ok.json()["chunks"], ok.text
        assert any("300" in c["content"] for c in ok.json()["chunks"])

    # Another tenant naming this KB gets nothing (Property 8).
    foreign = _search(client, org_b, kb_a, "How much does a consultation cost?")
    assert foreign.status_code == 200 and foreign.json()["chunks"] == []


# --- Calls -------------------------------------------------------------------

def test_call_token_503_when_livekit_is_not_configured(client):
    d = create_demo(client)
    r = client.post(f"/v1/demos/{d['demo_session_id']}/call-token")
    assert r.status_code == 503 and "console" in r.json()["detail"].lower()


def test_call_token_grant_carries_session_identity_and_duration_cap(client, monkeypatch):
    # Property 15: the grant/dispatch carries exactly this session's ids and the 300s cap.
    fake = FakeDispatcher()
    monkeypatch.setattr(demo_router, "get_dispatcher", lambda: fake)
    d = create_demo(client)
    sid = d["demo_session_id"]
    r = client.post(f"/v1/demos/{sid}/call-token", headers={"X-Forwarded-For": _ip()})
    assert r.status_code == 200, r.text
    grant = r.json()
    assert grant["room"] == demo_room_name(sid) and grant["token"] and grant["ws_url"].startswith("wss://")
    assert grant["max_call_seconds"] == 300 and grant["expires_in_seconds"] == 300
    org_id, agent_id, kb_id = _ids(d)
    kw = fake.calls[0]
    assert (kw["organization_id"], kw["agent_id"], kw["knowledge_base_id"]) == (org_id, agent_id, kb_id)
    assert kw["demo_session_id"] == sid
    db = _db(client)
    try:
        rows = db.query(AuditLog).filter(AuditLog.action == "demo.call_token", AuditLog.resource_id == sid)
        assert rows.count() == 1
    finally:
        db.close()


def test_call_token_refused_unless_session_is_ready(client, monkeypatch):
    # Property 16 across the non-ready states.
    monkeypatch.setattr(demo_router, "get_dispatcher", lambda: FakeDispatcher())
    d = create_demo(client)
    sid = d["demo_session_id"]
    db = _db(client)
    try:
        s = db.get(DemoSession, sid)
        s.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        assert client.post(f"/v1/demos/{sid}/call-token").status_code == 410
        assert client.get(f"/v1/demos/{sid}").json()["status"] == "expired"
        s.expires_at = datetime.now(UTC) + timedelta(hours=1)
        s.status = "provisioning"
        db.commit()
        assert client.post(f"/v1/demos/{sid}/call-token").status_code == 409
        s.status = "ready"
        db.commit()
    finally:
        db.close()
    assert client.post(f"/v1/demos/{sid}/call-token").status_code == 200
    assert client.delete(f"/v1/demos/{sid}").status_code == 204
    assert client.post(f"/v1/demos/{sid}/call-token").status_code == 409


def test_real_dispatcher_mints_room_scoped_token_with_agent_dispatch_metadata():
    dispatcher = LiveKitDemoDispatcher(
        url="wss://voiceops-test.livekit.cloud", api_key="APIkey", api_secret="s" * 40,
        agent_name="voiceops-inbound", token_ttl_seconds=120, max_call_seconds=300,
    )
    grant = dispatcher.start_demo_call(
        organization_id="org-1", agent_id="agent-1", knowledge_base_id="kb-1", demo_session_id="sess-123",
    )
    claims = jwt.decode(grant.token, "s" * 40, algorithms=["HS256"], options={"verify_aud": False})
    assert claims["video"]["roomJoin"] is True and claims["video"]["room"].startswith("voiceops-demo-sess-123-")
    # Every call attempt gets its own room (= call id), so a second "Start call" is a second call record.
    second = dispatcher.start_demo_call(organization_id="org-1", agent_id="agent-1", knowledge_base_id="kb-1",
                                        demo_session_id="sess-123")
    second_claims = jwt.decode(second.token, "s" * 40, algorithms=["HS256"], options={"verify_aud": False})
    assert second_claims["video"]["room"] != claims["video"]["room"]
    assert claims["video"].get("roomAdmin") is not True and claims["video"].get("roomCreate") is not True
    dispatch = claims["roomConfig"]["agents"][0]
    assert dispatch["agentName"] == "voiceops-inbound"
    meta = json.loads(dispatch["metadata"])
    assert meta == {"organization_id": "org-1", "agent_id": "agent-1", "knowledge_base_id": "kb-1",
                    "demo_session_id": "sess-123", "demo": True, "max_call_seconds": 300}
    assert claims["exp"] - claims["nbf"] <= 120 + 5


def test_web_csp_widens_connect_src_only_to_the_livekit_host():
    plain = build_web_csp(None)
    assert "connect-src 'self';" in plain and "livekit" not in plain
    widened = build_web_csp("wss://voiceops-xyz.livekit.cloud")
    assert "connect-src 'self' wss://voiceops-xyz.livekit.cloud https://voiceops-xyz.livekit.cloud;" in widened
    assert widened.count("script-src") == 1
    assert ("script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.tailwindcss.com "
            "https://cdn.jsdelivr.net;") in widened


# --- Lifecycle: claim, delete, expiry, billing ---------------------------------

def test_claim_turns_demo_into_a_workspace_and_cancels_expiry(client):
    # Property 13: a claimed demo survives cleanup and its expiry is cleared.
    d = create_demo(client)
    sid = d["demo_session_id"]
    org_id, agent_id, _ = _ids(d)
    r = client.post(f"/v1/demos/{sid}/claim", json={"email": "Owner@NewClinic.example.com", "password": CLAIM_PW})
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    assert r.json()["organization_id"] == org_id
    agents = client.get("/v1/agents", headers=auth_header(token)).json()
    assert [a["id"] for a in agents] == [agent_id]
    assert client.get(f"/v1/demos/{sid}").json()["status"] == "claimed"

    db = _db(client)
    try:
        s = db.get(DemoSession, sid)
        assert s.status == "claimed" and s.expires_at is None and s.claimed_at is not None
        assert db.get(Organization, org_id).is_demo is False
        assert purge_expired_demos(db, now=datetime.now(UTC) + timedelta(days=30)) == 0
        assert db.get(Agent, agent_id) is not None
    finally:
        db.close()
    # A claimed demo cannot be claimed twice or deleted through the public endpoint.
    again = client.post(f"/v1/demos/{sid}/claim", json={"email": "x@example.com", "password": CLAIM_PW})
    assert again.status_code == 409
    assert client.delete(f"/v1/demos/{sid}").status_code == 409
    # Existing email -> 409, and nothing changes.
    e = create_demo(client)
    dup = client.post(f"/v1/demos/{e['demo_session_id']}/claim",
                      json={"email": "owner@newclinic.example.com", "password": CLAIM_PW})
    assert dup.status_code == 409


def test_delete_purges_every_demo_resource(client):
    # Property 12 (on-request deletion half).
    d = create_demo(client, categories={"pricing": "Consultation is 300 rupees."})
    sid = d["demo_session_id"]
    org_id, agent_id, kb_id = _ids(d)
    assert client.delete(f"/v1/demos/{sid}").status_code == 204
    db = _db(client)
    try:
        for model in (Agent, AgentVersion, KnowledgeBase, Document, DocumentChunk, ToolDefinition):
            left = db.query(model).filter(model.organization_id == org_id).count()
            assert left == 0, model.__tablename__
        assert db.get(Organization, org_id) is None
        s = db.get(DemoSession, sid)
        assert s.status == "deleted" and s.organization_id is None and s.agent_id is None
    finally:
        db.close()
    after = client.get(f"/v1/demos/{sid}").json()
    assert after["status"] == "deleted" and after["documents"] == [] and after["console_env"] is None


def test_retention_sweeps_only_expired_demos(client):
    # Property 12 (scheduled expiry half): expired demos are purged, live ones untouched.
    a = create_demo(client)
    b = create_demo(client, business_name="Still Live Clinic")
    org_a, agent_a, _ = _ids(a)
    org_b = _ids(b)[0]
    db = _db(client)
    try:
        s = db.get(DemoSession, a["demo_session_id"])
        s.expires_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        result = run_retention(db)
        assert result["demos_purged"] == 1
        assert db.get(Organization, org_a) is None and db.get(Agent, agent_a) is None
        assert db.get(Organization, org_b) is not None
        assert db.get(DemoSession, a["demo_session_id"]).status == "expired"
        assert run_retention(db)["demos_purged"] == 0  # idempotent
    finally:
        db.close()
    assert client.get(f"/v1/demos/{a['demo_session_id']}").json()["status"] == "expired"
    assert client.get(f"/v1/demos/{b['demo_session_id']}").json()["status"] == "ready"


def test_demo_calls_are_never_metered_for_billing(client):
    # Property 14: a completed demo call produces a Call record but no usage/billing rows.
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    call_id = f"voiceops-demo-{d['demo_session_id']}"
    r1 = _signed(client, "/internal/events", {
        "organization_id": org_id, "call_id": call_id, "event_type": "call.started",
        "agent_id": agent_id, "direction": "inbound", "session_id": "s1",
    })
    assert r1.status_code == 202, r1.text
    r2 = _signed(client, "/internal/events", {
        "organization_id": org_id, "call_id": call_id, "event_type": "call.ended", "agent_id": agent_id,
        "payload": {"status": "completed", "outcome": "handled", "duration_ms": 125000,
                    "usage": {"telephony_minutes": 2.1, "infra_minutes": 2.1, "stt_seconds": 60}},
    })
    assert r2.status_code == 202, r2.text
    db = _db(client)
    try:
        call = db.get(Call, call_id)
        assert call is not None and call.organization_id == org_id and call.status == "completed"
        assert db.query(UsageEvent).filter(UsageEvent.organization_id == org_id).count() == 0
    finally:
        db.close()


# --- Property-based tests (Hypothesis) -------------------------------------------

_HC = [HealthCheck.function_scoped_fixture, HealthCheck.too_slow]
WORDS = ["clinic", "dentist", "monday", "saturday", "consultation", "rupees", "implants", "braces",
         "parking", "hyderabad", "insurance", "emergency", "evening", "children", "whitening",
         "cleaning", "appointment", "doctor", "sharma", "kondapur", "hours", "closed", "sunday"]


# Feature: instant-demo-call-setup, Property 1: Knowledge round-trip with provider-consistent retrieval
@h_settings(max_examples=100, deadline=None, suppress_health_check=_HC)
@given(words=st.lists(st.sampled_from(WORDS), min_size=3, max_size=25))
def test_property_knowledge_round_trip(client, words):
    d = create_demo(client, business_information=" ".join(words) + ".")
    assert d["status"] == "ready"
    org_id, _, kb_id = _ids(d)
    with ambient_provider_drift():
        db = _db(client)
        try:
            assert db.get(KnowledgeBase, kb_id).embed_provider == "mock"
            hits = retrieve(db, organization_id=org_id, knowledge_base_id=kb_id,
                            query="what about " + " ".join(words[:4]) + "?", use_cache=False)
            assert hits
            doc_ids = {x.id for x in db.query(Document).filter(Document.organization_id == org_id).all()}
            assert all(h.document_id in doc_ids for h in hits)
        finally:
            db.close()


# Feature: instant-demo-call-setup, Property 2: Zero-chunk provisioning fails safe
@h_settings(max_examples=100, deadline=None, suppress_health_check=_HC)
@given(junk=st.text(alphabet=" \t\n\r.!?,;:-+*/()[]{}'\"", min_size=0, max_size=80))
def test_property_information_without_content_is_never_ready(client, junk):
    resp = client.post("/v1/demos", json=_payload(business_information=junk),
                       headers={"X-Forwarded-For": _ip()})
    assert resp.status_code == 400
    assert "information" in resp.json()["detail"].lower()


# Feature: instant-demo-call-setup, Property 5: Input validation rejects missing or over-limit inputs
@h_settings(max_examples=100, deadline=None, suppress_health_check=_HC)
@given(name=st.text(min_size=0, max_size=230), info=st.text(min_size=0, max_size=120))
def test_property_validation_boundaries(client, name, info):
    resp = client.post("/v1/demos", json={"business_name": name, "business_information": info},
                       headers={"X-Forwarded-For": _ip()})
    name_ok = 0 < len(name.strip()) <= 200
    info_ok = re.search(r"\w", info.strip()) is not None
    if name_ok and info_ok:
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["business_name"] == name.strip()
        ttl = datetime.fromisoformat(body["expires_at"]) - datetime.fromisoformat(body["created_at"])
        assert timedelta(0) < ttl <= timedelta(hours=24)
    else:
        assert resp.status_code == 400, resp.text


# Feature: instant-demo-call-setup, Property 4: Documented defaults for omitted optional fields
@h_settings(max_examples=60, deadline=None, suppress_health_check=_HC)
@given(
    lang=st.sampled_from([None, "en-IN", "hi-IN", "te-IN"]),
    voice=st.sampled_from([None, "ritu", "priya", "shubh", "rahul"]),
    greeting=st.sampled_from([None, "", "Thanks for calling Apex Dental!"]),
)
def test_property_optional_field_defaults(client, lang, voice, greeting):
    over = {}
    if lang is not None:
        over["language"] = lang
    if voice is not None:
        over["voice"] = voice
    if greeting is not None:
        over["greeting"] = greeting
    d = create_demo(client, **over)
    org_id, agent_id, kb_id = _ids(d)
    cfg = _runtime_config(client, org_id, agent_id)
    assert cfg["voice_settings"]["speaker"] == (voice or "ritu")
    assert cfg["voice_settings"]["language"] == (lang or "en-IN")
    assert cfg["knowledge_base_id"] == kb_id and "transfer_to_human" in cfg["tool_names"]
    if greeting:
        assert greeting in cfg["prompt"]
    else:
        assert "Open the conversation with this greeting" not in cfg["prompt"]


# Feature: instant-demo-call-setup, Property 6/7: Per-session tenant isolation; cross-demo access is 404
@h_settings(max_examples=25, deadline=None, suppress_health_check=_HC)
@given(n=st.integers(min_value=2, max_value=4))
def test_property_sessions_never_share_resources(client, n):
    demos = [create_demo(client, business_name=f"Clinic {i}") for i in range(n)]
    ids = [_ids(d) for d in demos]
    for i, a in enumerate(ids):
        for j, b in enumerate(ids):
            if i != j:
                assert set(a).isdisjoint(b)
    db = _db(client)
    try:
        for org_id, agent_id, kb_id in ids:
            chunks = db.query(DocumentChunk).filter(DocumentChunk.knowledge_base_id == kb_id).all()
            assert chunks and all(c.organization_id == org_id for c in chunks)
            assert db.get(Agent, agent_id).organization_id == org_id
    finally:
        db.close()
    for d in demos:
        assert client.get(f"/v1/demos/{d['demo_session_id']}").json()["business_name"] == d["business_name"]
    assert client.get(f"/v1/demos/{uuid.uuid4()}").status_code == 404


def test_every_bulbul_v3_voice_is_accepted_and_v2_only_voices_are_not(client):
    from app.services.demo_service import ALLOWED_VOICES, FEMALE_VOICES, MALE_VOICES

    assert len(ALLOWED_VOICES) == 28 and set(FEMALE_VOICES).isdisjoint(MALE_VOICES)
    for voice in ("ashutosh", "kavitha", "aditya", "suhani"):
        d = create_demo(client, voice=voice)
        assert d["status"] == "ready", (voice, d)
    # "sophia" and "amelia" were in the plugin's table but Sarvam's server refuses them (2026-09-25).
    for voice in ("anushka", "abhilash", "nobody", "sophia", "amelia"):
        r = client.post("/v1/demos", json=_payload(voice=voice), headers={"X-Forwarded-For": _ip()})
        assert r.status_code == 400, voice  # DemoValidationError
        assert "Voice must be one of" in r.text


def test_demo_language_and_greeting_reach_the_runtime_config(client):
    d = create_demo(client, language="te-IN", voice="ashutosh", greeting="అపెక్స్ డెంటల్‌కి స్వాగతం!")
    cfg = _runtime_config(client, d["console_env"]["VOICEOPS_DEFAULT_ORG"], d["console_env"]["VOICEOPS_DEFAULT_AGENT"])
    vs = cfg["voice_settings"]
    assert vs["language"] == "te-IN" and vs["speaker"] == "ashutosh"
    assert vs["greeting"] == "అపెక్స్ డెంటల్‌కి స్వాగతం!"
    assert "Preferred language: te-IN" in cfg["prompt"]


def test_claimed_demo_can_still_make_test_calls(client, monkeypatch):
    """Keeping a demo turns it into a workspace; the demo page remains the owner's test line."""
    from app.routers import demo as demo_router

    class _Dispatcher:
        def start_demo_call(self, **kw):
            from app.livekit_dispatch import DemoCallGrant
            return DemoCallGrant(ws_url="wss://x", token="t", room="voiceops-demo-x-abc", expires_in_seconds=120,
                                 max_call_seconds=300, metadata={})

    monkeypatch.setattr(demo_router, "get_dispatcher", lambda: _Dispatcher())
    d = create_demo(client)
    sid = d["demo_session_id"]
    claim = client.post(f"/v1/demos/{sid}/claim", json={"email": "keep@clinic.example.com", "password": "keepkeep123"})
    assert claim.status_code == 201, claim.text
    assert client.get(f"/v1/demos/{sid}").json()["status"] == "claimed"
    resp = client.post(f"/v1/demos/{sid}/call-token")
    assert resp.status_code == 200, resp.text
    assert resp.json()["room"].startswith("voiceops-demo-")


def test_a_new_demo_arrives_set_up_for_its_business_type(client):
    """A restaurant can take an order on its first call: the matching pack's job is already
    installed and fulfilled inside VoiceOps, with nothing to connect."""
    resp = client.post("/v1/demos", json={
        "business_name": "Spice Route Restaurant",
        "business_information": "Spice Route is a restaurant in Hyderabad. We serve biryani and curries, "
                                "open 11 AM to 11 PM, delivery within 6 km.",
        "language": "en-IN", "voice": "ritu"})
    assert resp.status_code == 201, resp.text
    d = resp.json()
    cfg = _signed(client, "/internal/agents/runtime-config", {
        "organization_id": d["console_env"]["VOICEOPS_DEFAULT_ORG"],
        "agent_id": d["console_env"]["VOICEOPS_DEFAULT_AGENT"]}).json()

    jobs = (cfg["workflow"] or {}).get("goals") or []
    assert [j["name"] for j in jobs] == ["take_order"]
    assert (jobs[0]["action"] or {})["tool"] == "create_order"
    assert "create_order" in cfg["tool_names"]

    session = client.app.state.session_factory()
    try:
        from app.models import ToolDefinition
        tool = (session.query(ToolDefinition)
                .filter(ToolDefinition.name == "create_order",
                        ToolDefinition.organization_id == d["console_env"]["VOICEOPS_DEFAULT_ORG"]).one())
        # Kept in VoiceOps, not pointed at an endpoint nobody has built yet.
        assert tool.kind == "record" and json.loads(tool.config_json)["kind"] == "order"
    finally:
        session.close()


def test_a_clinic_demo_is_left_with_the_built_in_jobs_only(client):
    """Appointments, questions and messages already cover a clinic: nothing extra is installed."""
    d = create_demo(client)  # the Apex Dental fixture text
    cfg = _signed(client, "/internal/agents/runtime-config", {
        "organization_id": d["console_env"]["VOICEOPS_DEFAULT_ORG"],
        "agent_id": d["console_env"]["VOICEOPS_DEFAULT_AGENT"]}).json()
    assert "goals" not in (cfg["workflow"] or {})
    assert "create_order" not in cfg["tool_names"]


# --- Delivery: pace and expressiveness --------------------------------------

def test_delivery_defaults_to_normal_and_balanced(client):
    """A guest who touches neither control gets the settings tuned for a phone line."""
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    voice = _runtime_config(client, org_id, agent_id)["voice_settings"]
    assert voice["pace"] == demo_service.PACE_LEVELS[demo_service.DEFAULT_PACE]
    assert voice["temperature"] == demo_service.EXPRESSIVENESS_LEVELS[demo_service.DEFAULT_EXPRESSIVENESS]


def test_delivery_choices_reach_the_voice_the_worker_builds(client):
    """The named level the guest picked becomes the number the TTS is constructed with."""
    d = create_demo(client, pace="slow", expressiveness="lively")
    org_id, agent_id, _ = _ids(d)
    voice = _runtime_config(client, org_id, agent_id)["voice_settings"]
    assert voice["pace"] == demo_service.PACE_LEVELS["slow"] == 0.8
    assert voice["temperature"] == demo_service.EXPRESSIVENESS_LEVELS["lively"] == 1.0
    # The rest of the voice is untouched by these two controls.
    assert voice["speaker"] == "ritu" and voice["language"] == "en-IN"


def test_delivery_levels_are_case_insensitive(client):
    d = create_demo(client, pace="FAST", expressiveness="Flat")
    org_id, agent_id, _ = _ids(d)
    voice = _runtime_config(client, org_id, agent_id)["voice_settings"]
    assert voice["pace"] == 1.2 and voice["temperature"] == 0.3


def test_an_unknown_delivery_level_is_refused_with_an_explanation(client):
    """A number or a made-up level must not reach the synthesiser as-is."""
    for field, bad in (("pace", "turbo"), ("expressiveness", "0.9")):
        body = create_demo(client, expect=400, **{field: bad})
        assert field in body["detail"].lower()


# --- telling the guest a call failed ----------------------------------------

def _end_call(client, d, org_id, agent_id, suffix, payload):
    call_id = f"voiceops-demo-{d['demo_session_id']}-{suffix}"
    assert _signed(client, "/internal/events", {
        "organization_id": org_id, "call_id": call_id, "event_type": "call.started",
        "agent_id": agent_id, "direction": "inbound", "session_id": suffix,
    }).status_code == 202
    assert _signed(client, "/internal/events", {
        "organization_id": org_id, "call_id": call_id, "event_type": "call.ended",
        "agent_id": agent_id, "payload": payload,
    }).status_code == 202
    return call_id


def test_a_call_that_never_happened_reports_nothing(client):
    d = create_demo(client)
    body = client.get(f"/v1/demos/{d['demo_session_id']}/last-call").json()
    assert body == {"status": "none", "code": None, "message": None}


def test_a_good_call_is_not_dressed_up_as_a_failure(client):
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    _end_call(client, d, org_id, agent_id, "ok", {"status": "completed", "outcome": "handled", "duration_ms": 9000})
    body = client.get(f"/v1/demos/{d['demo_session_id']}/last-call").json()
    assert body["status"] == "completed" and body["code"] is None


def test_a_failed_call_explains_itself_without_naming_the_provider(client):
    """What the guest is shown after a call that died mid-sentence."""
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    _end_call(client, d, org_id, agent_id, "bad", {
        "status": "failed", "outcome": "error", "duration_ms": 4000,
        "failure": {"code": "provider_quota",
                    "message": "The voice service is temporarily unavailable. Please try again in a few minutes.",
                    "detail": "sarvam: Credits exhausted. Add credits in the console"},
    })
    body = client.get(f"/v1/demos/{d['demo_session_id']}/last-call").json()
    assert body["status"] == "failed" and body["code"] == "provider_quota"
    assert "unavailable" in body["message"]
    # The operator's detail stays on the call record; the guest never sees it.
    assert "sarvam" not in body["message"].lower() and "credits" not in body["message"].lower()


def test_a_failure_with_no_reason_still_gets_a_sentence(client):
    """An older worker, or a crash before the cause was known, must not render an empty card."""
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    _end_call(client, d, org_id, agent_id, "bare", {"status": "failed", "outcome": "error", "duration_ms": 1000})
    body = client.get(f"/v1/demos/{d['demo_session_id']}/last-call").json()
    assert body["status"] == "failed" and body["code"] == "voice_service_error"
    assert body["message"] and "unavailable" in body["message"]


def test_the_last_call_is_the_one_reported(client):
    d = create_demo(client)
    org_id, agent_id, _ = _ids(d)
    _end_call(client, d, org_id, agent_id, "one", {
        "status": "failed", "outcome": "error", "duration_ms": 1000,
        "failure": {"code": "provider_quota", "message": "unavailable"}})
    _end_call(client, d, org_id, agent_id, "two", {"status": "completed", "outcome": "handled", "duration_ms": 8000})
    assert client.get(f"/v1/demos/{d['demo_session_id']}/last-call").json()["status"] == "completed"


def test_an_unknown_demo_is_not_confirmed_to_exist(client):
    assert client.get("/v1/demos/does-not-exist/last-call").status_code == 404
