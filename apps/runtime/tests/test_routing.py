"""Routing hierarchy + orchestrator (R2, ADR-0004), and session integration."""
from voiceops_runtime.providers import Language, MockLLM, MockSTT, MockTelephony, MockTTS
from voiceops_runtime.routing import (
    DeterministicConfig,
    DeterministicResponder,
    Orchestrator,
    RoutingStrategy,
)
from voiceops_runtime.session import CallSession

CFG = DeterministicConfig(
    business_hours="We're open Monday to Saturday, 9 AM to 6 PM.",
    closing="Happy to help. Goodbye!",
    faqs=[(("parking", "park"), "Yes, free parking is available on site.")],
)


def _orch() -> Orchestrator:
    return Orchestrator([DeterministicResponder(CFG)])


# --- Deterministic responder ------------------------------------------------

def test_hours_answered_deterministically():
    d = _orch().route("what are your opening hours", "en-IN")
    assert d.strategy == RoutingStrategy.DETERMINISTIC.value
    assert "9 AM to 6 PM" in d.response
    assert d.needs_llm is False


def test_hours_answered_across_languages():
    # Hindi ("baje"/"khula") and Telugu ("gantalaku") hours keywords.
    assert _orch().route("clinic kitne baje khula rehta hai", "hi").strategy == "deterministic"
    assert _orch().route("clinic enni gantalaku open avutundi", "te").strategy == "deterministic"


def test_faq_answered_deterministically():
    d = _orch().route("is there parking available", "en-IN")
    assert d.strategy == "deterministic"
    assert "parking" in d.response.lower()


def test_closing_answered_deterministically():
    d = _orch().route("thank you, bye", "en-IN")
    assert d.strategy == "deterministic"
    assert "Goodbye" in d.response


def test_open_turn_falls_through_to_fast_llm():
    d = _orch().route("can you help me choose between two treatments", "en-IN")
    assert d.strategy == RoutingStrategy.FAST_LLM.value
    assert d.needs_llm is True
    assert d.response is None


def test_empty_orchestrator_always_routes_to_llm():
    d = Orchestrator().route("anything at all", "en-IN")
    assert d.strategy == RoutingStrategy.FAST_LLM.value


# --- Session integration: deterministic turns skip the LLM ------------------

class _CapturePublisher:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)
        return {"status": "accepted"}


def _run_with_orchestrator(turns):
    pub = _CapturePublisher()
    session = CallSession(
        organization_id="org-1",
        agent_id="agent-1",
        from_number="+919000000001",
        to_number="+911140000000",
        stt=MockSTT(turns),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=pub,
        greeting_language=Language.INDIAN_ENGLISH.value,
        orchestrator=_orch(),
    )
    session.run()
    return session, pub


def test_session_skips_llm_for_deterministic_turns():
    # Both turns (hours, thanks/bye) are answerable deterministically → no LLM.
    session, pub = _run_with_orchestrator(
        [("what are your opening hours", "en-IN"), ("thanks, bye", "en-IN")]
    )
    types = [e["event_type"] for e in pub.events]
    assert "llm.started" not in types  # LLM never called
    strategies = [e["payload"]["routing_strategy"] for e in pub.events if e["event_type"] == "intent.detected"]
    assert strategies == ["deterministic", "deterministic"]
    # The deterministic hours answer was actually spoken.
    assert any("9 AM to 6 PM" in t["text"] for t in session.history if t["role"] == "agent")


def test_session_uses_llm_only_for_open_turn():
    # Open turn routes to the LLM; the closing turn is deterministic.
    session, pub = _run_with_orchestrator(
        [("can you help me choose", "en-IN"), ("thanks, bye", "en-IN")]
    )
    strategies = [e["payload"]["routing_strategy"] for e in pub.events if e["event_type"] == "intent.detected"]
    assert strategies[0] == "fast_llm"
    assert strategies[1] == "deterministic"
    types = [e["event_type"] for e in pub.events]
    assert types.count("llm.started") == 1  # LLM used exactly once


# --- Tool responder (strategy 3) --------------------------------------------

from voiceops_runtime.routing import ToolIntent, ToolResponder  # noqa: E402

_BOOKING_INTENT = ToolIntent(
    keywords=("book", "appointment"),
    tool_name="book_appointment",
    build_args=lambda text: {"date": "tomorrow", "slot": "11:30"},
    on_success=lambda out: f"Booked. Your confirmation is {out.get('booking_id')}.",
)


def test_tool_responder_speaks_confirmation_on_success():
    def fake_exec(name, args):
        assert name == "book_appointment"
        return {"status": "succeeded", "output": {"booking_id": "bkg_abc", "confirmed": True}}

    r = ToolResponder(fake_exec, [_BOOKING_INTENT])
    ans = r.try_answer("i want to book an appointment", "en-IN")
    assert ans == "Booked. Your confirmation is bkg_abc."


def test_tool_responder_falls_through_on_failure():
    r = ToolResponder(lambda n, a: {"status": "failed", "error": "x"}, [_BOOKING_INTENT])
    assert r.try_answer("book an appointment", "en-IN") is None  # → LLM/human


def test_tool_responder_ignores_unrelated_turns():
    called = []
    r = ToolResponder(lambda n, a: called.append(n) or {"status": "succeeded", "output": {}}, [_BOOKING_INTENT])
    assert r.try_answer("what are your hours", "en-IN") is None
    assert called == []  # executor not invoked for non-matching turns


def test_hierarchy_prefers_tool_over_llm_in_orchestrator():
    orch = Orchestrator([
        DeterministicResponder(CFG),
        ToolResponder(lambda n, a: {"status": "succeeded", "output": {"booking_id": "bkg_1"}}, [_BOOKING_INTENT]),
    ])
    d = orch.route("please book an appointment for tomorrow", "en-IN")
    assert d.strategy == "tool"
    assert "bkg_1" in d.response


# --- RAG responder (strategy 4) ---------------------------------------------

from voiceops_runtime.routing import RagResponder  # noqa: E402


def test_rag_responder_returns_grounded_answer():
    r = RagResponder(lambda q: "Refunds are processed within five business days." if "refund" in q else None)
    assert "Refunds" in r.try_answer("what is your refund policy", "en-IN")


def test_rag_responder_falls_through_when_no_hit():
    r = RagResponder(lambda q: None)
    assert r.try_answer("tell me a joke", "en-IN") is None


def test_full_hierarchy_priority_deterministic_then_rag_then_tool_then_llm():
    # Deterministic wins for hours; RAG answers a policy question; tool books;
    # anything else falls to the LLM.
    orch = Orchestrator([
        DeterministicResponder(CFG),
        ToolResponder(lambda n, a: {"status": "succeeded", "output": {"booking_id": "bkg_9"}}, [_BOOKING_INTENT]),
        RagResponder(lambda q: "Free cancellation up to 24 hours before." if "cancel" in q else None),
    ])
    assert orch.route("what are your opening hours", "en-IN").strategy == "deterministic"
    assert orch.route("please book an appointment", "en-IN").strategy == "tool"
    assert orch.route("what is your cancellation policy", "en-IN").strategy == "rag"
    assert orch.route("help me decide which treatment", "en-IN").strategy == "fast_llm"


# --- Grounded RAG responder -------------------------------------------------

from voiceops_runtime.routing import GroundedRagResponder  # noqa: E402


def test_grounded_rag_answers_from_retrieved_chunks():
    chunks = ["Free cancellation up to 24 hours before the appointment."]
    calls = {}

    def retriever(q):
        return chunks if "cancel" in q else []

    def answerer(q, cs):
        calls["chunks"] = cs
        return "You can cancel free up to 24 hours before."

    r = GroundedRagResponder(retriever, answerer)
    ans = r.try_answer("what is your cancellation policy", "en-IN")
    assert "cancel free" in ans
    assert calls["chunks"] == chunks  # answerer grounded in the retrieved chunks


def test_grounded_rag_falls_through_when_nothing_retrieved():
    r = GroundedRagResponder(lambda q: [], lambda q, cs: "should not be called")
    assert r.try_answer("tell me a story", "en-IN") is None
