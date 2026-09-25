r"""Build a production-shaped agent through the real console API, then make it callable in a browser.

The instant demo (`/v1/demos`) builds its agent server-side from a fixed form. That is the right
shape for a stranger on the marketing page, but it means the demo path and the console path are
two different pieces of code, and only one of them is what a paying customer actually uses.

This script builds an agent the *other* way: workspace, agent, knowledge base, documents, tools
and config, each through the same HTTP endpoint the console calls, with nothing created
server-side on the guest's behalf. Then it attaches a browser-callable session so you can talk to
it without buying a phone number.

    python scripts/live_agent_demo.py --profile furniture          # build it and probe retrieval
    python scripts/live_agent_demo.py --profile clinic --language te-IN
    python scripts/live_agent_demo.py --profile clinic --probe-only   # re-probe, no rebuild

Everything except the last step is plain HTTP against a running API, so a failure here is a real
failure of the endpoint a customer uses - that is the point of doing it this way. The last step
writes one `demo_sessions` row directly, because there is no endpoint for "let me call this agent
in the browser": the session is created `claimed` with no expiry, which is the state the product
already uses for "this is a real workspace now, and its page stays the place to make test calls".

Retrieval is probed through `POST /v1/knowledge-bases/{kb}/search` - the same retrieve() the runtime
calls - and each probe names the document that should win, so the output says whether retrieval is
right, not merely that it returned something.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(os.path.dirname(API_DIR), "runtime")
sys.path.insert(0, API_DIR)
# The real conversation engine, imported rather than imitated: it is pure Python, and a harness
# that re-implemented its routing would test the re-implementation.
sys.path.insert(0, RUNTIME_DIR)

DEFAULT_BASE = os.environ.get("VOICEOPS_API_BASE", "http://127.0.0.1:8000")

# The receptionist tools a real agent is given in the console. Same kinds the demo provisions, but
# created here one POST at a time, the way a person would.
TOOLS: list[dict] = [
    {"name": "check_availability", "kind": "calendar_availability", "required": ["date"],
     "description": "List the open appointment slots for a date (optionally check one slot)."},
    {"name": "book_appointment", "kind": "calendar", "required": ["date", "slot", "patient_phone"],
     "description": "Book an appointment slot for the caller and return the booking id."},
    {"name": "find_appointment", "kind": "calendar_lookup", "required": ["phone", "booking_id"],
     "description": "Find the caller's next appointment by phone number, or a booking by id."},
    {"name": "reschedule_appointment", "kind": "calendar_reschedule",
     "required": ["booking_id", "new_date", "new_slot"],
     "description": "Move an existing booking to a new date and slot."},
    {"name": "cancel_appointment", "kind": "calendar_cancel", "required": ["booking_id"],
     "description": "Cancel an existing booking."},
    {"name": "transfer_to_human", "kind": "human_transfer", "required": [],
     "description": "Hand the caller to a person."},
]

# --- What the business actually knows ----------------------------------------
# Written the way a tenant writes it: prose, not a schema, with the facts spread across documents
# so a question has to find the right one rather than the only one. `probes` name the document
# that should win, which is what makes the retrieval report meaningful.

CLINIC_POLICY = """Appointment, cancellation and refund policy

Cancellations made more than 24 hours before the appointment time receive a full refund of
any advance paid. Cancellations made between 4 and 24 hours before the appointment retain 50
percent of the consultation fee. Cancellations made less than 4 hours before the appointment,
and no-shows, retain the full consultation fee.

For surgical procedures, root canal sittings and implant sittings the advance is
non-refundable if cancelled within 72 hours of the scheduled time, because the chair and the
specialist are blocked for you. Rescheduling a surgical procedure once, with more than 72
hours notice, carries no charge.

Walk-ins are seen between appointments but may wait up to an hour.

Patients under the age of 18 must be accompanied by a parent or legal guardian, who signs the
consent form before any procedure. Patients above the age of 60 are offered priority slots
between 10 AM and 12 PM on weekdays.

We do not give medical advice or diagnosis over the phone."""

# A policy question has several true answers; which one applies depends on something the caller
# has not said yet. Each probe lists what the model must be handed to answer without misleading:
#   "ask"   - the rules are conditional: every branch in `needs` must reach the model, nothing may
#             be read out verbatim, and the engine must mark the answer as conditional so the model
#             asks which applies. A second line in `say` is the caller's reply to that question,
#             which must come back to the same knowledge with `after` in hand.
#   "plain" - one answer: it must reach the model or be read out, and must NOT be marked
#             conditional - asking when nothing depends on it costs the caller a turn for nothing.
CLINIC_POLICY_PROBES: list[dict] = [
    {"say": ["what is your cancellation policy"], "needs": ["24 hours", "72 hours"], "expect": "ask"},
    {"say": ["what happens if I cancel", "it is a root canal"],
     "needs": ["24 hours", "72 hours"], "after": ["72 hours"], "expect": "ask"},
    {"say": ["do I get my money back if I cancel"], "needs": ["full refund", "72 hours"],
     "expect": "ask"},
    {"say": ["is rescheduling free"], "needs": ["Rescheduling a surgical procedure"], "expect": "ask"},
    {"say": ["can my 15 year old come alone"], "needs": ["under the age of 18"], "expect": "ask"},
    {"say": ["what are your timings"], "needs": ["10 AM"], "expect": "plain"},
    {"say": ["how much does a root canal cost"], "needs": ["6,000"], "expect": "plain"},
    {"say": ["రద్దు చేస్తే డబ్బులు తిరిగి వస్తాయా"], "needs": ["24 hours", "72 hours"],
     "expect": "ask", "language": "te-IN"},
]

PROFILES: dict[str, dict] = {
    "furniture": {
        "business": "Sree Lakshmi Furniture",
        "services": ["sofa sets", "dining tables", "beds and mattresses", "wardrobes",
                     "office chairs", "custom carpentry"],
        "documents": [
            ("services", "What we sell",
             "We make and sell sofa sets, dining tables, beds and mattresses, wardrobes, office "
             "chairs and custom carpentry. Custom carpentry is measured at your home and takes "
             "three to four weeks. We do not sell curtains, lighting or kitchen appliances."),
            ("prices", "Prices",
             "A three-seater sofa starts at 24,999 rupees and a five-seater at 38,999 rupees. "
             "Dining tables start at 15,500 rupees for four seats and 27,000 rupees for six. "
             "Queen beds start at 18,000 rupees, king beds at 23,500 rupees. Mattresses are "
             "priced separately from 7,200 rupees. Office chairs start at 4,800 rupees. "
             "Custom carpentry is quoted per project after measurement."),
            ("hours", "Opening hours",
             "The showroom is open Monday to Saturday from 10 AM to 8:30 PM. On Sunday we open "
             "at 11 AM and close at 6 PM. We are closed on Ugadi and Diwali."),
            ("location", "Where we are",
             "The showroom is at 42 Kondapur Main Road, Hyderabad, next to the HDFC Bank and "
             "about 400 metres from Kondapur bus stop. Parking is available behind the building."),
            ("delivery", "Delivery and assembly",
             "Delivery inside Hyderabad is free above 15,000 rupees, otherwise 600 rupees. "
             "Outside the city we charge 12 rupees per kilometre. Delivery takes two to five "
             "working days for stock items. Assembly is included at no cost and is done by our "
             "own carpenters, not a third party."),
            ("warranty", "Warranty and returns",
             "All wooden furniture carries a three-year warranty against manufacturing defects. "
             "Mattresses carry a seven-year warranty from the manufacturer. Fabric and upholstery "
             "are covered for one year. Returns are accepted within seven days if the item is "
             "unused and in its original packing; custom-made items cannot be returned."),
            ("payment", "Payment and EMI",
             "We accept UPI, cash, credit and debit cards, and bank transfer. No-cost EMI is "
             "available over three, six and nine months on orders above 20,000 rupees with HDFC, "
             "ICICI and Axis credit cards. We do not accept cheques."),
        ],
        "probes": [
            ("how much is a three seater sofa", "prices"),
            ("what time do you close on sunday", "hours"),
            ("do you deliver outside hyderabad", "delivery"),
            ("is there a warranty on mattresses", "warranty"),
            ("can I pay in instalments", "payment"),
            ("where is your showroom", "location"),
            ("do you sell curtains", "services"),
            ("can I return a custom made table", "warranty"),
            # The same questions a caller would actually ask in Telugu and Hindi. These are the
            # ones the ASCII-only embedder used to return nothing at all for.
            ("సోఫా ధర ఎంత", "prices"),
            ("మీరు ఎన్ని గంటలకు తెరుస్తారు", "hours"),
            ("डिलीवरी में कितना समय लगता है", "delivery"),
            ("क्या ईएमआई मिलती है", "payment"),
        ],
        "policy_probes": [
            {"say": ["can I return a sofa"], "needs": ["seven days"], "expect": "plain"},
            {"say": ["how much is delivery"], "needs": ["15,000"], "expect": "plain"},
            {"say": ["is there a warranty on mattresses"], "needs": ["seven-year"], "expect": "plain"},
            {"say": ["can I pay in instalments"], "needs": ["20,000"], "expect": "plain"},
        ],
    },
    "clinic": {
        "business": "Aarogya Dental Care",
        "services": ["consultation", "teeth cleaning", "tooth filling", "root canal",
                     "braces", "dental implants", "teeth whitening"],
        "documents": [
            ("services", "Treatments we offer",
             "We offer general consultation, teeth cleaning, tooth fillings, root canal "
             "treatment, braces, dental implants and teeth whitening. We do not do "
             "maxillofacial surgery; those cases are referred to Apollo."),
            ("prices", "Consultation and treatment fees",
             "A consultation costs 400 rupees and is waived if you go ahead with treatment the "
             "same day. Teeth cleaning is 1,200 rupees. A filling is 1,800 to 2,500 rupees "
             "depending on the material. A root canal starts at 6,000 rupees. Braces start at "
             "45,000 rupees for metal and 85,000 rupees for ceramic. Implants are 32,000 rupees "
             "per tooth. Whitening is 8,000 rupees."),
            ("hours", "Clinic timings",
             "We are open Monday to Saturday, 10 AM to 1 PM and 4 PM to 8 PM. We are closed on "
             "Sunday. Dr Meera sees patients only in the morning session."),
            ("location", "Getting to the clinic",
             "The clinic is at 12 Jubilee Hills Road No. 36, Hyderabad, opposite the Apollo "
             "pharmacy and above Karachi Bakery. There is lift access and parking for four cars."),
            ("doctors", "Our dentists",
             "Dr Meera Reddy is our senior dentist with eighteen years of experience in "
             "restorative dentistry and implants. Dr Arun Kumar handles orthodontics and braces "
             "and is available in the evening session. Both are available Monday to Saturday."),
            ("insurance", "Payment and insurance",
             "We accept UPI, cards and cash. We are empanelled with Star Health and Care Health "
             "Insurance for cashless treatment; please bring your policy card and a photo ID. "
             "For other insurers we give a detailed bill for reimbursement."),
            # Hard-wrapped with blank lines between sections, the way text comes out of a PDF or
            # a pasted email: that shape is what a tenant uploads, and it is the shape that broke.
            ("policy", "Appointment, cancellation and refund policy", CLINIC_POLICY),
        ],
        "probes": [
            ("how much does a root canal cost", "prices"),
            ("what are your timings", "hours"),
            ("which doctor does braces", "doctors"),
            ("do you take star health insurance", "insurance"),
            ("where is the clinic", "location"),
            ("what treatments do you offer", "services"),
            ("can I come without an appointment", "policy"),
            ("मूल्य कितना है सफाई का", "prices"),
            ("మీ క్లినిక్ ఎక్కడ ఉంది", "location"),
            ("రూట్ కెనాల్ ధర ఎంత", "prices"),
        ],
        "policy_probes": CLINIC_POLICY_PROBES,
    },
    "insurance": {
        "business": "Suraksha Insurance Advisors",
        "services": ["health insurance", "term life insurance", "motor insurance",
                     "travel insurance", "claim assistance", "policy renewal"],
        "documents": [
            ("services", "What we help with",
             "We are an insurance advisory. We help you compare and buy health insurance, term "
             "life insurance, motor insurance and travel insurance, and we assist with claims "
             "and renewals. We are not an insurer ourselves; we place policies with HDFC Ergo, "
             "Star Health, ICICI Lombard and Niva Bupa."),
            ("prices", "What our advice costs",
             "Advice, comparison and claim assistance are free to you; we are paid a commission "
             "by the insurer. A standalone policy review for an existing policy you did not buy "
             "through us costs 1,500 rupees."),
            ("hours", "When we are available",
             "Our office is open Monday to Friday 9:30 AM to 6:30 PM and Saturday 10 AM to 2 PM. "
             "Claim emergencies are handled on the helpline at any hour."),
            ("location", "Our office",
             "We are at 3rd floor, Amrutha Business Centre, Somajiguda, Hyderabad, above the "
             "Federal Bank branch."),
            ("claims", "How a claim works",
             "For cashless treatment, inform us before admission and we raise the pre-auth with "
             "the insurer, usually approved within four hours. For reimbursement, send the "
             "discharge summary, the final bill, all payment receipts and the investigation "
             "reports within thirty days of discharge. We follow up with the insurer and tell "
             "you every time the status changes."),
            ("documents", "What we need from you",
             "To buy health insurance we need a PAN card, Aadhaar, a recent photograph, and a "
             "medical history declaration. Over the age of 45 most insurers ask for a health "
             "check-up, which they pay for. For motor insurance we need the RC book and the "
             "previous policy."),
            ("waiting", "Waiting periods",
             "Most health policies have a thirty-day initial waiting period, two to four years "
             "for named pre-existing diseases, and nine months to two years for maternity. "
             "Accidents are covered from day one. We tell you the exact waiting period of the "
             "policy we recommend before you buy."),
        ],
        "probes": [
            ("how long is the waiting period for pre existing disease", "waiting"),
            ("what papers do I need to buy health insurance", "documents"),
            ("do you charge for your advice", "prices"),
            ("how do I claim cashless", "claims"),
            ("are you open on saturday", "hours"),
            ("which companies do you work with", "services"),
            ("where is your office", "location"),
            ("क्लेम कैसे करें", "claims"),
            ("మీరు ఏ కంపెనీలతో పని చేస్తారు", "services"),
        ],
        "policy_probes": [
            {"say": ["what is the waiting period"], "needs": ["thirty-day", "pre-existing", "maternity"],
             "expect": "plain"},
            {"say": ["how do I make a claim"], "needs": ["cashless", "reimbursement"], "expect": "plain"},
            {"say": ["do you charge for advice"], "needs": ["free"], "expect": "plain"},
        ],
    },
}

GREETING = {
    "en-IN": "Thank you for calling {business}. How can I help you?",
    "hi-IN": "{business} में आपका स्वागत है। मैं आपकी कैसे मदद कर सकती हूँ?",
    "te-IN": "{business}కి కాల్ చేసినందుకు ధన్యవాదాలు. నేను మీకు ఎలా సహాయం చేయగలను?",
}


class ApiError(RuntimeError):
    def __init__(self, method: str, path: str, code: int, body: str):
        super().__init__(f"{method} {path} -> {code}: {body[:400]}")
        self.code = code
        self.body = body


class Api:
    """The console's own HTTP surface. Nothing here is a shortcut through the service layer."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token: str | None = None

    def __call__(self, method: str, path: str, payload: dict | None = None) -> object:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("content-type", "application/json")
        if self.token:
            req.add_header("authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as err:
            raise ApiError(method, path, err.code, err.read().decode(errors="replace")) from None
        except urllib.error.URLError as err:
            raise RuntimeError(
                f"cannot reach the API at {self.base} ({err.reason}). Start it with .\\demo.ps1"
            ) from None


def sign_in(api: Api, email: str, password: str, business: str) -> str:
    """A workspace owner, signed up if new. Same two endpoints the console login page uses."""
    try:
        out = api("POST", "/v1/auth/signup",
                  {"email": email, "password": password, "organization_name": business})
        print(f"  signed up {email}")
    except ApiError as err:
        if err.code != 409:        # 409 = this owner already exists; anything else is a real fault
            raise
        out = api("POST", "/v1/auth/login", {"email": email, "password": password})
        print(f"  signed in {email}")
    api.token = out["access_token"]
    return out["organization_id"]


def build(api: Api, profile: dict, *, language: str, voice: str) -> dict:
    """Create the agent the way the console creates one, and return what was made."""
    business = profile["business"]

    agent = api("POST", "/v1/agents", {
        "name": f"{business} Receptionist",
        "description": "Answers the phone, books appointments and answers questions from the "
                       "knowledge base.",
    })
    print(f"  agent          {agent['id']}  {agent['name']}")

    kb = api("POST", "/v1/knowledge-bases", {"name": f"{business} Knowledge Base", "agent_id": agent["id"]})
    print(f"  knowledge base {kb['id']}")

    chunks = 0
    for category, title, text in profile["documents"]:
        doc = api("POST", f"/v1/knowledge-bases/{kb['id']}/documents", {
            "title": title, "text": text, "source": "console", "language": language,
            "category": category,
        })
        state = doc.get("status")
        chunks += doc.get("chunk_count") or 0
        flag = "" if state == "ready" else f"  <- {state} {doc.get('error') or ''}"
        print(f"    document     {category:<10} {doc.get('chunk_count') or 0} chunk(s){flag}")
    print(f"  {chunks} chunk(s) indexed across {len(profile['documents'])} document(s)")

    names: list[str] = []
    for spec in TOOLS:
        try:
            api("POST", "/v1/tools", {
                "name": spec["name"], "kind": spec["kind"], "description": spec["description"],
                "input_schema": {"required": spec["required"]}, "timeout_ms": 2000,
            })
        except ApiError as err:
            if err.code not in (400, 409):
                raise      # already defined for this workspace is fine; anything else is not
        names.append(spec["name"])
    print(f"  tools          {', '.join(names)}")

    greeting = GREETING.get(language, GREETING["en-IN"]).format(business=business)
    config = api("PUT", f"/v1/agents/{agent['id']}/config", {
        "prompt": (
            f"You are the receptionist for {business}. Answer the caller's questions from what "
            f"you know about the business, and book, move or cancel appointments when asked. "
            f"Keep replies short, like a person on a phone."
        ),
        "voice_settings": {"speaker": voice, "language": language, "greeting": greeting,
                           "temperature": 0.7, "pace": 1.0, "pitch": 0.0, "sample_rate": 22050},
        "model_settings": {"llm_model": "sarvam-105b-conversations"},
        "tool_names": names,
        "knowledge_base_id": kb["id"],
        "workflow": {
            "goal": "book_appointment",
            "required_slots": ["service", "date", "time", "customer_name", "phone_number"],
            "optional_slots": ["notes"],
            "services": profile["services"],
            "escalation": {"max_failed_attempts": 3},
            "close_after_goal": True,
        },
    })
    print(f"  config         version {config['version']}, {len(config['tool_names'])} tool(s), "
          f"kb {'linked' if config['knowledge_base_id'] else 'MISSING'}")
    return {"agent": agent, "kb": kb, "config": config}


class Internal:
    """The runtime's own signed channel to the control plane - what a live call actually uses.

    The console's search endpoint runs the same retrieve(), but the runtime does not send the
    caller's words: the engine rewrites them (``search_query``) and asks for ``KNOWLEDGE_TOP_K``
    passages. Measuring anything else grades a call nobody makes.
    """

    def __init__(self, base: str):
        try:
            from dotenv import load_dotenv
            load_dotenv(os.path.join(API_DIR, ".env"), override=False)
        except ImportError:
            pass
        from app.config import get_settings
        self.base = base.rstrip("/")
        self._secret = get_settings().internal_event_secret

    def __call__(self, path: str, payload: dict) -> dict:
        from app.webhooks import compute_signature
        body = json.dumps(payload).encode()
        stamp = f"{time.time():.6f}"          # unique per request: the endpoint refuses replays
        req = urllib.request.Request(self.base + path, data=body, method="POST")
        req.add_header("content-type", "application/json")
        req.add_header("x-timestamp", stamp)
        req.add_header("x-signature", compute_signature(self._secret, stamp, body))
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as err:
            raise ApiError("POST", path, err.code, err.read().decode(errors="replace")) from None


def runtime_search(internal: Internal, organization_id: str, kb_id: str):
    """The engine's ``search`` hook, exactly as the worker wires it (worker.search_knowledge)."""
    from voiceops_runtime.conversation import grounding as G

    async def search(query: str) -> list[str]:
        out = await asyncio.to_thread(internal, "/internal/knowledge/search", {
            "organization_id": organization_id, "knowledge_base_id": kb_id,
            "query": query, "top_k": G.KNOWLEDGE_TOP_K})
        return [str(c.get("content", ""))[:G.MAX_PASSAGE_CHARS] for c in out.get("chunks", [])]
    return search


def probe_retrieval(internal: Internal, organization_id: str, kb_id: str,
                    probes: list[tuple[str, str]]) -> dict:
    """Ask the questions a caller asks, and check the right document reaches the model.

    Sent the way the runtime sends them: through ``search_query`` and the signed internal
    endpoint, at the runtime's depth - including the relevance gate, so a question the gate
    rejects shows up as "nothing returned" exactly as the caller would experience it.
    """
    from voiceops_runtime.conversation import grounding as G
    from voiceops_runtime.conversation.engine import search_query

    search = runtime_search(internal, organization_id, kb_id)
    first = given = empty = 0
    rows: list[tuple[str, str, str, str]] = []
    latency: list[float] = []
    for question, expected in probes:
        t0 = time.perf_counter()
        got = asyncio.run(search(search_query(question)))
        latency.append((time.perf_counter() - t0) * 1000)
        if not got:
            empty += 1
            rows.append((question, expected, "(nothing)", "EMPTY"))
            continue
        ranks = [_category_of(c, expected) for c in got]
        verdict = "ok" if ranks[0] else ("given" if any(ranks) else "WRONG")
        first += ranks[0]
        given += any(ranks)
        rows.append((question, expected, got[0][:60], verdict))
    return {"first": first, "given": given, "empty": empty, "n": len(probes), "rows": rows,
            "top_k": G.KNOWLEDGE_TOP_K,
            "p50_ms": sorted(latency)[len(latency) // 2] if latency else 0.0}


async def _no_tools(name: str, args: dict) -> dict:
    """No calendar behind the harness: a policy question must never need one."""
    return {"status": "failed", "error": f"harness has no tools ({name})"}


def _turn(engine, text: str) -> str:
    async def run() -> str:
        return " ".join([piece async for piece in engine.turn(text)])
    return asyncio.run(run())


def _route(engine, spoken: str) -> str:
    """Where the engine sent this turn, in words a person can check against the transcript."""
    d, st = engine.decision, engine.state
    if d.kind == "llm" and d.llm_task == "faq_answer":
        return "knowledge -> model"
    if d.kind == "say" and d.strategy == "knowledge":
        return "knowledge -> read out"
    if st.goal and st.active:
        return f"{st.goal} workflow"
    if d.kind == "llm":
        return "model, no knowledge"
    if spoken:
        return f"{d.strategy} line"
    return d.strategy or "nothing"


def probe_policies(internal: Internal, organization_id: str, kb_id: str, workflow_cfg: dict | None,
                   probes: list[dict]) -> dict:
    """Drive the real engine through each policy question and check what reaches the model."""
    from voiceops_runtime.conversation import phrases as P
    from voiceops_runtime.conversation.engine import ConversationEngine
    from voiceops_runtime.conversation.goals import workflow_from_config

    search = runtime_search(internal, organization_id, kb_id)
    passed = 0
    report: list[dict] = []
    for probe in probes:
        P.reset_variation()
        engine = ConversationEngine(workflow_from_config(workflow_cfg),
                                    language=probe.get("language", "en-IN"), today=dt.date.today(),
                                    run_tool=_no_tools, search=search, ack_after_ms=400)
        turns: list[dict] = []
        ok = True
        for i, text in enumerate(probe["say"]):
            spoken = _turn(engine, text)
            d = engine.decision
            route = _route(engine, spoken)
            source = " ".join(d.knowledge) if route == "knowledge -> model" else spoken
            want = probe["needs"] if i == 0 else probe.get("after", [])
            held = {w: (w.lower() in source.lower()) for w in want}
            conditional = bool(getattr(d, "conditional", False))
            problems: list[str] = []
            if not route.startswith("knowledge"):
                problems.append("never reached the knowledge base")
            missing = [w for w, has in held.items() if not has]
            if missing and route.startswith("knowledge"):
                problems.append("model not given: " + ", ".join(missing))
            if i == 0 and probe["expect"] == "ask":
                if route == "knowledge -> read out":
                    problems.append("read one rule out as the whole answer")
                elif route.startswith("knowledge") and not conditional:
                    problems.append("not marked conditional, so the model is not told to ask")
            if i == 0 and probe["expect"] == "plain" and conditional:
                problems.append("marked conditional: the caller would be asked for nothing")
            if i > 0 and route.startswith("knowledge") and not getattr(d, "followup", False):
                problems.append("reply not tied back to the question it answers")
            ok = ok and not problems
            turns.append({"text": text, "route": route, "spoken": spoken, "held": held,
                          "passages": len(d.knowledge), "conditional": conditional,
                          "problems": problems})
            if d.kind == "llm":
                # What the worker records after the model speaks; the harness has no model, and
                # the engine's decisions must not depend on the exact wording of that reply.
                engine.note_spoken("(model reply)")
        passed += ok
        report.append({"probe": probe, "turns": turns, "ok": ok})
    return {"passed": passed, "n": len(probes), "report": report}


_EXPECTED_WORDS: dict[str, tuple[str, ...]] = {}


def _category_of(content: str, expected: str) -> bool:
    """Did this chunk come from the document we expected? Matched on the document's own words."""
    words = _EXPECTED_WORDS.get(expected, ())
    return any(w in content.lower() for w in words)


def _use_the_same_database_as_the_server() -> None:
    """Point this process at the database the running API uses, and say which one.

    `demo.ps1` exports `APP_DATABASE_URL` for the server it starts, so a script run in a separate
    shell inherits nothing and `config.py` falls back to Postgres. Writing the session row into a
    different database than the one serving the call page is the kind of failure that looks like
    "the demo page says not found" an hour later, so the choice is made explicitly and printed.
    """
    url = os.environ.get("APP_DATABASE_URL")
    if not url:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        url = "sqlite:///" + here.replace("\\", "/") + "/voiceops_dev.db"
        os.environ["APP_DATABASE_URL"] = url
    print(f"  database       {url}")


def attach_call_page(organization_id: str, agent_id: str, kb_id: str, business: str) -> str:
    """One `demo_sessions` row so the browser can call this agent. No endpoint exists for this.

    Created `claimed` with no expiry, which is what the product already means by "this is a real
    workspace, and its page stays the place to make test calls": the call-token endpoint accepts
    it, and neither `session_status` nor the retention sweep will ever expire or purge it. That
    last part matters - `purge_demo_org` deletes every row for whatever organization the session
    names, and this one names a real workspace.
    """
    _use_the_same_database_as_the_server()
    from app.db import SessionLocal
    from app.models import DemoSession, DemoSessionStatus

    db = SessionLocal()
    try:
        existing = (
            db.query(DemoSession)
            .filter(DemoSession.agent_id == agent_id,
                    DemoSession.status == DemoSessionStatus.CLAIMED.value)
            .first()
        )
        if existing is not None:
            return existing.id
        session = DemoSession(
            organization_id=organization_id,
            agent_id=agent_id,
            knowledge_base_id=kb_id,
            business_name=business,
            status=DemoSessionStatus.CLAIMED.value,
            expires_at=None,
        )
        db.add(session)
        db.commit()
        return session.id
    finally:
        db.close()


def newest_agent(api: Api, business: str) -> dict | None:
    """The most recently built agent for this business in the signed-in workspace."""
    agents = [a for a in api("GET", "/v1/agents") or [] if a.get("name") == f"{business} Receptionist"]
    agents.sort(key=lambda a: a.get("created_at") or "", reverse=True)
    return agents[0] if agents else None


def print_retrieval(report: dict) -> None:
    print(f"  {'question':<46} {'wants':<10} result")
    print("  " + "-" * 76)
    for question, expected, _top, verdict in report["rows"]:
        mark = {"ok": "ok", "given": "given, not first", "WRONG": "WRONG",
                "EMPTY": "NOTHING RETURNED"}[verdict]
        print(f"  {question[:44]:<46} {expected:<10} {mark}")
    n = report["n"]
    print("  " + "-" * 76)
    print(f"  right document first: {report['first']}/{n}    handed to the model: {report['given']}/{n}"
          f"    nothing returned: {report['empty']}/{n}    p50 {report['p50_ms']:.0f} ms")


def print_policies(result: dict) -> None:
    for item in result["report"]:
        probe = item["probe"]
        print(f"  [{'ok' if item['ok'] else 'FAIL':>4}] expects {probe['expect']}"
              + (f" ({probe['language']})" if probe.get("language") else ""))
        for turn in item["turns"]:
            held = "  ".join(f"{w} {'yes' if ok else 'NO'}" for w, ok in turn["held"].items())
            print(f"         caller: {turn['text']}")
            print(f"           -> {turn['route']}, {turn['passages']} passage(s)"
                  + (", conditional" if turn["conditional"] else "")
                  + (f" | holds: {held}" if held else ""))
            if turn["route"] != "knowledge -> model" and turn["spoken"]:
                print(f'              says: "{turn["spoken"][:96]}"')
            for problem in turn["problems"]:
                print(f"              ! {problem}")
    print(f"\n  {result['passed']}/{result['n']} policy questions handled without risk of misleading")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="furniture", choices=sorted(PROFILES))
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--language", default="en-IN", choices=["en-IN", "hi-IN", "te-IN"])
    ap.add_argument("--voice", default="ritu")
    ap.add_argument("--email", default="", help="workspace owner (default: <profile>@voiceopsdemo.com)")
    ap.add_argument("--password", default="demo-password-123")
    ap.add_argument("--probe-only", action="store_true",
                    help="skip creation and re-probe the newest agent built for this profile")
    args = ap.parse_args()

    profile = PROFILES[args.profile]
    business = profile["business"]
    email = args.email or f"{args.profile}@voiceopsdemo.com"

    # Each probe names a document; match a returned chunk back to it on that document's own
    # distinctive words, so the check cannot pass on a lucky word the question shared.
    for category, _title, text in profile["documents"]:
        _EXPECTED_WORDS[category] = tuple(
            w for w in {x.strip(".,;").lower() for x in text.split()} if len(w) > 6
        )

    api = Api(args.base)
    print(f"\n{business} - built through the console API at {api.base}\n")

    page = ""
    if args.probe_only:
        organization_id = sign_in(api, email, args.password, business)
        agent = newest_agent(api, business)
        if agent is None:
            print(f"  no agent built for {business} yet: run without --probe-only first")
            return 2
    else:
        print("creating, as the console does:")
        organization_id = sign_in(api, email, args.password, business)
        made = build(api, profile, language=args.language, voice=args.voice)
        agent = made["agent"]
        session_id = attach_call_page(organization_id, agent["id"], made["kb"]["id"], business)
        page = f"{api.base}/app/#/demo/{session_id}"

    # What a live call is configured with - read through the runtime's own endpoint, so the
    # service catalogue and profile derived for console-built agents are included.
    internal = Internal(args.base)
    cfg = internal("/internal/agents/runtime-config",
                   {"organization_id": organization_id, "agent_id": agent["id"]})
    kb_id = cfg.get("knowledge_base_id")
    if not kb_id:
        print("  the agent has no knowledge base linked")
        return 1

    retrieval = probe_retrieval(internal, organization_id, kb_id, profile["probes"])
    print(f"\nretrieval, sent the way the runtime sends it (search_query, top_k={retrieval['top_k']}):\n")
    print_retrieval(retrieval)

    policies = None
    if profile.get("policy_probes"):
        print("\npolicy questions, driven through the real engine against this knowledge base:\n")
        policies = probe_policies(internal, organization_id, kb_id, cfg.get("workflow"),
                                  profile["policy_probes"])
        print_policies(policies)

    if page:
        print(f"\ncall it in the browser (no phone number needed):\n\n    {page}\n")
        print("The worker must be running: .\\demo.ps1 status")
    healthy = retrieval["empty"] == 0 and retrieval["first"] >= retrieval["n"] * 0.7
    if policies is not None:
        healthy = healthy and policies["passed"] == policies["n"]
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
