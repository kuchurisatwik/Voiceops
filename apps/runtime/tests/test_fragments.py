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


def test_a_reply_talked_over_within_its_first_words_was_not_heard():
    """aa4ac3: "ఏం ప్లాన్స్ ప్రొవైడ్ చేస్తారు?" then "ట్రావెల్ లో" - the caller went on over "మేము health, motor,"."""
    from voiceops_runtime.worker import _unheard_user_texts

    def item(role, text, interrupted=False):
        return SimpleNamespace(role=role, text_content=text, interrupted=interrupted)

    cut = SimpleNamespace(items=[item("assistant", "Hello"), item("user", "ఏం ప్లాన్స్ ప్రొవైడ్ చేస్తారు?"),
                                 item("assistant", "మేము health, motor,", True), item("user", "ట్రావెల్ లో")])
    assert _unheard_user_texts(cut) == ["ఏం ప్లాన్స్ ప్రొవైడ్ చేస్తారు?", "ట్రావెల్ లో"]
    heard = SimpleNamespace(items=[item("user", "A"), item("assistant", "We have health, motor and travel", True),
                                   item("user", "B")])
    assert _unheard_user_texts(heard) == ["B"]
    short = SimpleNamespace(items=[item("user", "A"), item("assistant", "Sure, go ahead."), item("user", "B")])
    assert _unheard_user_texts(short) == ["B"]


# The "Capture a lead" template (apps/api/app/roles/templates.json): a configured job whose action is
# the business's own tool, not one of the built-in bookings or callbacks.
LEAD_JOB = {"goal": "capture_lead", "goals": [{
    "name": "capture_lead", "intents": ["interested in", "enquiry"], "confirm_before_action": False,
    "slots": [{"name": "interest", "type": "text", "question": {"en-IN": "What are you interested in?"}},
              {"name": "customer_name", "type": "name"}, {"name": "phone", "type": "phone"}],
    "action": {"tool": "create_lead",
               "args": {"name": "{customer_name}", "phone": "{phone}", "interest": "{interest}"}},
    "success": {"en-IN": "Thank you {customer_name}. Someone from the team will call you on {phone} shortly."}}]}


def test_a_configured_jobs_write_is_not_run_again_when_its_success_line_is_talked_over():
    """create_lead was not on the list of writes: "one more thing" over "Thank you Ravi." counted as
    a fragment of the same sentence, the engine went back to before the write, and filed the lead twice."""
    import datetime as dt

    from voiceops_runtime.conversation.engine import ConversationEngine
    from voiceops_runtime.conversation.goals import workflow_from_config
    from voiceops_runtime.worker import _can_merge, _merge_plan, _unheard_user_texts, idempotency_key, ran_a_write

    written: list[str] = []

    async def tools(name, args):
        written.append(name)
        return {"status": "succeeded", "output": {"lead_id": "L-204"}}

    e = ConversationEngine(workflow_from_config(LEAD_JOB), language="en-IN", today=dt.date(2026, 9, 25),
                           run_tool=tools, search=None)
    say(e, "I'm interested in a sofa set")
    say(e, "Ravi")
    # What llm_node does for the turn that writes: snapshot first, then note whether it wrote.
    merge = {"snap": e.snapshot(), "wrote": False, "since": 0.0, "base": 0}
    say(e, "98480 12345")
    assert written == ["create_lead"]
    merge["wrote"] = merge["wrote"] or ran_a_write(e.decision.tools_used)

    def item(role, text, interrupted=False):
        return SimpleNamespace(role=role, text_content=text, interrupted=interrupted)

    heard = SimpleNamespace(items=[item("assistant", "And your phone number, please?"), item("user", "98480 12345"),
                                   item("assistant", "Thank you Ravi.", True), item("user", "one more thing")])
    pending = _merge_plan(_unheard_user_texts(heard), merge["base"])
    assert pending == ["98480 12345", "one more thing"], "the success line was cut off within three words"
    assert not _can_merge(merge, pending, now=1.0), "the lead is filed; the engine does not go back before it"
    assert idempotency_key("call-1", "create_lead", {"phone": "9848012345"}) is not None, "a retry is done once"
    # Reads can still be heard again: the slot check and the booking lookup change nothing.
    assert not ran_a_write(["check_availability", "find_appointment"])
    assert _can_merge({"snap": e.snapshot(), "wrote": False, "since": 0.0}, pending, now=1.0)
