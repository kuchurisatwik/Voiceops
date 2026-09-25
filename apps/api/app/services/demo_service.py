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
from app.voices import ALLOWED_VOICES, FEMALE_VOICES, MALE_VOICES  # noqa: F401 - re-exported for tests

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
# Speakers Sarvam's bulbul:v3 service accepts: one list (app.voices) for the demo form and every
# agent config write.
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


# What the business says it offers. Each verb ends at a word boundary: without it "offerings include",
# "provider" and "sellers" gave "ing include ..." and "ers of ..." items. The "-ing" forms count only after
# "a/an <noun>" or "we" ("a clinic offering general dentistry, root canal treatment ..."), because "the
# organization providing the scholarship" is someone else.
_LIST_NOUNS = r"(?:services|treatments|products|courses|programs|programmes|packages|offerings)"
_SERVICE_LEAD_RE = re.compile(
    r"\b(?:(?P<verb>offers|offer|offering|provides|provide|providing|sells|sell|selling|"
    r"speciali[sz](?:es|e|ing)\s+in)\b|" + _LIST_NOUNS + r"\s+includes?\b|"
    r"(?P<help>(?:assists?|helps?)\s+(?:[\w'’]+\s+){0,2}?with)\b)\s*:?\s*",
    re.IGNORECASE,
)
_SERVICE_SPLIT_RE = re.compile(r"\s*(?:,|;|/|\band\b|&|\n|•|\*|-\s)\s*", re.IGNORECASE)
# Whose list it is: the agent's own instructions ("The voice agent can provide ..."), a product's
# features ("The health plans provide coverage for ...") and what the customer is asked for ("They
# should provide their policy number ...") are not what the business offers.
_NOT_THE_BUSINESS_RE = re.compile(
    r"\b(?:agent|assistant|receptionist|bot|chatbot|plans?|polic(?:y|ies)|packages?|products?|models?|"
    r"coverage|covers?|they|you|customers?|clients?|students?|patients?|callers?|users?|applicants?)\b",
    re.IGNORECASE)
# ... but those words anywhere before the verb threw away real lists ("Trusted by 500+ clients, we provide
# tax filing ...", "Sunrise Travels, a registered IATA agent, offers ..."): a "we" right before the verb is
# the business, and an aside between commas is not the subject.
_WE_RE = re.compile(r"\bwe(?:\s+[\w'’]+)?\s*$", re.IGNORECASE)
_ASIDE_RE = re.compile(r",[^,]*,")
_DESCRIBES_ITSELF_RE = re.compile(r"\b(?:a|an)\s+(?:[\w'’&-]+\s+){1,4}$", re.IGNORECASE)
_LISTS_ITSELF_RE = re.compile(r"^" + _LIST_NOUNS + r"\s+include", re.IGNORECASE)
# Not an offer: "We do not offer cosmetic surgery", "We no longer offer walk-in consultations" (unless a
# "we" follows the negation: "not only do we offer"), a question ("Does the clinic offer home visits?"),
# help offered "to"/"for" someone ("happy to help with any queries", "For help with billing, call ...")
# and the noun ("a special offer on sofas").
_NEGATED_RE = re.compile(r"(?:\b(?:not|never|no\s+longer|cannot|nor)|n['’]t)\b(?:(?!\bwe\b)[^,])*$", re.IGNORECASE)
_QUESTION_RE = re.compile(r"^\s*(?:q\s*[:.)-]\s*)?(?:do|does|did|can|could|will|would|is|are)\b", re.IGNORECASE)
_HELP_OFFERED_RE = re.compile(r"\b(?:to|for)\s*$", re.IGNORECASE)
_NOUN_USE_RE = re.compile(r"\b(?:a|an|the|this|any|special)\s+$", re.IGNORECASE)
# Where a list of offerings turns into what they depend on or who they are for: "an initial profile
# evaluation based on the student's GPA, graduation year, projects ..." made the consultancy's services its
# evaluation inputs, and "... insurance products to individuals and families" gave it "families". A new
# clause ("..., but ...", "..., we also sell ...") is not part of the list either.
_PEOPLE = (r"(?:individuals|families|customers|clients|students|patients|people|children|kids|adults|members|"
           r"businesses|companies|corporates|those|anyone|everyone)")
_QUALIFIER_RE = re.compile(
    r"\b(?:based on|depending on|according to|where applicable|so that|in order to|when|whenever|if|unless|we|but|"
    r"subject to|(?:up)?on request|(?:to|for)\s+(?:all\s+|our\s+|both\s+|eligible\s+)?" + _PEOPLE + r"|"
    r"for (?:orders|selected|select|eligible|certain))\b|,\s*(?:which|who)\b",
    re.IGNORECASE)
# An umbrella gives way to what it names: "beauty services such as haircuts, facials ..." and "a wide range
# of services including haircuts ..." are lists of haircuts and facials, not of "beauty services".
_INTRODUCER_RE = re.compile(r"\b(?:such as|including)\b", re.IGNORECASE)
# "health, motor, travel and life insurance products": lone words (not plural nouns like "sofas, beds")
# before a general noun are kinds of that noun, and were the insurer's services "health" and "motor".
_SHARED_HEAD_RE = re.compile(r"\s(?:products|services|solutions|plans|policies|options|categories|insurance|"
                             r"loans)$", re.IGNORECASE)
# A price is not part of a name, and its comma or "Rs." is not a separator or a full stop: "the Haven Sofa
# for Rs. 34,999 and ...", "haircuts at Rs 300 per person, facials ...", "for orders above INR 75,000".
# Taken out of the whole text before anything else reads it.
_AMOUNT = r"\d+(?:,\d{2,3})*(?:\.\d+)?"
_PRICE_RE = re.compile(
    r"\s*(?:(?:\b(?:for|at|above|below|under|over|from|of|to|up\s*to|only|just|around|about|starting(?:\s+at|"
    r"\s+from)?|starts?\s+(?:at|from))\s+|[@–-]\s*))*"
    r"(?:(?:₹|\b(?:inr|rs)\b\.?)\s*" + _AMOUNT + r"|\b" + _AMOUNT + r"\s*(?:rupees\b|/-))"
    r"(?:\s*(?:lakhs?|lacs?|crores?|k)\b)?(?:\s*/-)?"
    r"(?:\s*(?:per\s+|/\s*)[^\W\d_]+|\s+(?:a|an)\s+(?:day|week|month|year|hour|night|session|visit|person|head)\b)?"
    r"(?:\s*onwards\b)?",
    re.IGNORECASE)
_EMPTY_BRACKETS_RE = re.compile(r"\s*\(\s*\)")  # what "consultations (Rs. 500)" leaves
# Terms, not services: "a 10-minute grace period for late arrivals", "a discount of up to 5%", and a phone
# number ("For help with billing, call 98480 12345").
_NOT_A_SERVICE_RE = re.compile(r"%|\bdiscount|\bgrace period\b|\bwarranty\b|\brefund|\d+[- ](?:minutes?|hours?|"
                               r"days?|weeks?|months?|years?)\b|(?:\d[\s-]?){7,}\d", re.IGNORECASE)
# Opening hours end a name: "consultations Monday to Saturday, 9 AM to 6 PM" offers consultations.
_WHEN_RE = re.compile(
    r"\s*\b(?:(?:on|from|every|between|open|daily)\s+)?(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|"
    r"(?:mon|tue|wed|thu|fri|sat|sun)\s*(?:-|–|to)\s*(?:mon|tue|wed|thu|fri|sat|sun)\b|"
    r"\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m|p\.m)\b)", re.IGNORECASE)
_NOT_A_NAME_RE = re.compile(r"^(?:(?:any|on|in|at|to|for|of|from|by|with|about|is|are|was|were|will|can)\s|"
                            r"(?:more|much more|many more|others?|etc|so on)$)", re.IGNORECASE)
# A sentence ends at "!", "?", a newline, or a full stop that is not "Dr.", "Rs.", "a.m.", an initial or a
# decimal point: "consultations with Dr. Rao, cleanings ..." was cut to "consultations with Dr".
_SENTENCE_END_RE = re.compile(r"[!?\n]|\.(?![^\W_]|\s+\d)")
_ABBREVIATION_RE = re.compile(r"(?:\b(?i:dr|mr|mrs|ms|rs|st|prof|sr|jr|pvt|ltd|inc|vs|approx|e\.g|i\.e|a\.m|p\.m)"
                              r"|\b[A-Z])$")
_LEADING_WORDS_RE = re.compile(r"^(?:(?:a|an|the|also|our)\s+)+", re.IGNORECASE)


def _service_items(text: str) -> list[str]:
    items: list[str] = []
    for piece in _SERVICE_SPLIT_RE.split(text):
        item = _LEADING_WORDS_RE.sub("", piece.strip(" .:-\t"))
        item = _WHEN_RE.split(item, maxsplit=1)[0].rstrip(" .:-\t")
        if (2 <= len(item) <= 60 and re.search(r"[^\W\d_]", item) and len(item.split()) <= 6
                and not _NOT_A_SERVICE_RE.search(item) and not _NOT_A_NAME_RE.match(item)):
            items.append(item)
    return items


def _without_prices(text: str) -> str:
    return _EMPTY_BRACKETS_RE.sub("", _PRICE_RE.sub("", text))


def _sentence_ends(text: str) -> list[int]:
    """Where each sentence of ``text`` ends (see ``_SENTENCE_END_RE``)."""
    return [m.start() for m in _SENTENCE_END_RE.finditer(text)
            if m.group() != "." or not _ABBREVIATION_RE.search(text[max(0, m.start() - 8):m.start()])]


def _is_an_offer(lead: re.Match, subject: str) -> bool:
    """Whether "<subject> <lead> ..." says what the business itself offers (see the patterns above)."""
    if _QUESTION_RE.match(subject) or _NEGATED_RE.search(subject):
        return False
    if _LISTS_ITSELF_RE.match(lead.group(0)):
        return True
    if _NOUN_USE_RE.search(subject) or (lead.group("help") and _HELP_OFFERED_RE.search(subject)):
        return False
    if _WE_RE.search(subject):
        return True
    verb = (lead.group("verb") or "").split()
    if verb and verb[0].lower().endswith("ing") and not _DESCRIBES_ITSELF_RE.search(subject):
        return False
    return not _NOT_THE_BUSINESS_RE.search(_ASIDE_RE.sub(" ", subject))


def _list_items(clause: str) -> list[str]:
    """The names in what follows an offer verb, up to where they turn into conditions or recipients."""
    clause = re.split(r":(?!\d)", clause)[-1]
    cut = _QUALIFIER_RE.search(clause)
    if cut:
        clause = clause[:cut.start()]
    while introducer := _INTRODUCER_RE.search(clause):
        # Only the umbrella (the last item before "such as") goes: "haircuts, facials and beauty treatments
        # such as waxing" keeps haircuts and facials.
        umbrella = clause[:introducer.start()].rstrip(" ,;")
        separators = list(_SERVICE_SPLIT_RE.finditer(umbrella))
        kept = umbrella[:separators[-1].end()] if separators else ""
        clause = kept + clause[introducer.end():]
    items = _service_items(clause)
    kinds, last = items[:-1], items[-1] if items else ""
    if kinds and _SHARED_HEAD_RE.search(last) and all(" " not in k and not k.lower().endswith("s") for k in kinds):
        return []
    return items


def _offered_lists(text: str) -> list[list[str]]:
    """Each "we offer / sell / provide / assist with ..." list in ``text`` whose subject is the business."""
    text = _without_prices(text or "")
    ends = _sentence_ends(text)
    lists: list[list[str]] = []
    for lead in _SERVICE_LEAD_RE.finditer(text):
        start = max((end + 1 for end in ends if end < lead.start()), default=0)
        stop = min((end for end in ends if end >= lead.end()), default=len(text))
        if text[stop:stop + 1] == "?" or not _is_an_offer(lead, text[start:lead.start()]):
            continue
        items = _list_items(text[lead.end():stop])
        if items:
            lists.append(items)
    return lists


def derive_services(categories: dict[str, str]) -> list[str]:
    """A cheap, best-effort list of the services the business named in its information.

    Looks for "we offer / provide / assist with / services include ..." sentences whose subject is
    the business and that are not negated or asked, with prices taken out, cut where the list turns
    into what it depends on or who it is for, then falls back to splitting a dedicated services
    section on commas, bullets and newlines. Returns short, de-duplicated phrases (empty when nothing
    usable).
    """
    found: list[str] = []
    for text in categories.values():
        for items in _offered_lists(text or ""):
            found.extend(items)
    if not found and categories.get("services"):
        found = _service_items(_without_prices(categories["services"]))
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
