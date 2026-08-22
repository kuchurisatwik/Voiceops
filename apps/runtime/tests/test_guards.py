"""Cost-amplification guards (R2, ADR-0003) and session integration."""
from voiceops_runtime.guards import CostGuard, GuardLimits
from voiceops_runtime.providers import Language, MockLLM, MockSTT, MockTelephony, MockTTS
from voiceops_runtime.session import CallSession

# --- Pure guard -------------------------------------------------------------

def test_guard_allows_up_to_limit_then_trips():
    g = CostGuard(GuardLimits(max_llm_calls=2))
    assert g.try_llm_call() is True   # 1
    assert g.try_llm_call() is True   # 2
    assert g.try_llm_call() is False  # 3 > limit → tripped
    assert "llm_calls" in g.tripped
    assert g.any_tripped is True


def test_guard_tracks_each_dimension_independently():
    g = CostGuard(GuardLimits(max_tool_calls=1, max_fallbacks=1, max_tts_segments=1))
    assert g.try_tool_call() is True
    assert g.try_tool_call() is False
    assert g.try_fallback() is True
    assert g.try_fallback() is False
    assert g.try_tts_segment() is True
    assert g.try_tts_segment() is False
    assert set(g.tripped) == {"tool_calls", "fallbacks", "tts_segments"}


def test_guard_default_limits_are_generous_for_normal_calls():
    g = CostGuard()
    # A normal short call (a handful of LLM turns) never trips.
    for _ in range(6):
        assert g.try_llm_call() is True
    assert g.any_tripped is False


# --- Session integration ----------------------------------------------------

class _CapturePublisher:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)
        return {"status": "accepted"}


def test_session_transfers_when_llm_guard_trips():
    pub = _CapturePublisher()
    session = CallSession(
        organization_id="org-1",
        agent_id="agent-1",
        from_number="+919000000001",
        to_number="+911140000000",
        stt=MockSTT([("open question one", "en-IN"), ("open question two", "en-IN"), ("open question three", "en-IN")]),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=pub,
        greeting_language=Language.INDIAN_ENGLISH.value,
        cost_guard=CostGuard(GuardLimits(max_llm_calls=1)),  # trip after the first LLM turn
    )
    session.run()
    types = [e["event_type"] for e in pub.events]

    assert types.count("llm.started") == 1                 # only one LLM turn allowed
    assert "human.transfer_requested" in types             # degraded, not runaway
    ended = [e for e in pub.events if e["event_type"] == "call.ended"][0]
    assert ended["payload"]["outcome"] == "cost_guard_transfer"
    assert session.cost_guard.any_tripped is True
