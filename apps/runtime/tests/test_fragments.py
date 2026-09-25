"""One sentence said with pauses is one turn.

LiveKit commits a turn about 0.3 s into a pause. On the 2026-09-25 insurance call one sentence
arrived as "...చెప్పారు.", "దెన్", "మీరు", "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు." - four engine turns,
four model replies started in five seconds, none heard, and the engine decided on the last fragment
alone. The worker now rolls the engine back to before the first unheard fragment and runs it once
on the whole utterance (worker.llm_node); these tests hold the engine side of that.
"""
from __future__ import annotations

from types import SimpleNamespace

from tests.test_callbacks import engine, recorded
from tests.test_engine import make_engine, say
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD


def _heard_as_one(e, fragments: list[str]) -> str:
    snap = e.snapshot()
    for n in range(1, len(fragments)):
        say(e, fragments[n - 1] if n == 1 else " ".join(fragments[:n]))
        e.restore(snap)
    return say(e, " ".join(fragments))


def test_restoring_and_running_the_whole_sentence_decides_as_a_fresh_engine_would():
    cases = [("te-IN", ["మా టీమ్ తో మాట్లాడాలి", "దెన్", "మీరు", "నాకు కాల్ చేయండి."]),
             ("en-IN", ["I want to book", "a cleaning tomorrow at 5 pm"]),
             ("hi-IN", ["मुझे कल", "सुबह 10 बजे अपॉइंटमेंट चाहिए"])]
    for language, fragments in cases:
        merged, fresh = make_engine(language), make_engine(language)
        _heard_as_one(merged, fragments)
        say(fresh, " ".join(fragments))
        for field in ("goal", "awaiting", "slots", "turns"):
            assert getattr(merged.state, field) == getattr(fresh.state, field), (language, field)


def test_a_fragment_is_never_taken_as_the_callers_name_once_the_sentence_is_whole():
    e = make_engine("te-IN")
    _heard_as_one(e, ["మా టీమ్ తో మాట్లాడాలి", "దెన్", "మీరు", "నాకు కాల్ చేయండి."])
    assert "customer_name" not in e.state.slots and e.state.goal == GOAL_LEAD


def test_a_booking_request_split_in_two_is_one_booking_turn():
    e = make_engine("en-IN")
    _heard_as_one(e, ["I want to book", "a cleaning tomorrow at 5 pm"])
    assert e.state.goal == GOAL_BOOK and e.state.turns == 1
    assert e.state.slots.get("date") and e.state.slots.get("time") == "17:00"


def test_a_saved_callback_is_not_rolled_back():
    """The worker does not restore once a write tool ran; the engine's record stands."""
    e, tools = engine("en-IN")
    for text in ("please call me back about braces", "my name is Ravi", "98480 12345"):
        say(e, text)
    assert "take_message" in e.decision.tools_used and len(recorded(tools)) == 1


def _items(*pairs):
    return SimpleNamespace(items=[SimpleNamespace(role=r, text_content=t) for r, t in pairs])


def test_the_unheard_messages_are_those_since_the_agent_was_last_heard():
    from voiceops_runtime.worker import _unheard_user_texts

    assert _unheard_user_texts(_items(("user", "A"), ("assistant", ""), ("user", "B"))) == ["A", "B"]
    assert _unheard_user_texts(_items(("user", "A"), ("assistant", "We are open 9 to 6."), ("user", "B"))) == ["B"]
    assert _unheard_user_texts(_items(("user", "A"), ("user", "B"), ("user", "C"))) == ["A", "B", "C"]
    assert _unheard_user_texts(_items(("assistant", "Hello"), ("user", "hi"))) == ["hi"]
