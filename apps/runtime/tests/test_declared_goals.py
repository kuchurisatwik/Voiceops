"""Goals declared in the workflow config run through the same collect -> confirm -> act engine.

A restaurant order-taking role, configured entirely as data: typed slots with per-language
questions, a confirmation template, an action tool with an argument mapping and a success line.
"""
from __future__ import annotations

import asyncio
import datetime as dt

from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import ConversationEngine
from voiceops_runtime.conversation.goals import goal_from_config, workflow_from_config

TODAY = dt.date(2026, 9, 5)

ORDER_WORKFLOW = {
    "goal": "take_order",
    "profile": "Biryani House, Kondapur. Open 11 AM to 11 PM.",
    "goals": [{
        "name": "take_order",
        "intents": ["order", "ऑर्डर", "ఆర్డర్"],
        "slots": [
            {"name": "items", "type": "text",
             "question": {"en-IN": "What would you like to order?", "hi-IN": "आप क्या ऑर्डर करना चाहेंगे?",
                          "te-IN": "మీరు ఏమి ఆర్డర్ చేయాలనుకుంటున్నారు?"}},
            {"name": "quantity", "type": "number", "question": {"en-IN": "How many?"}},
            {"name": "payment", "type": "choice",
             "options": {"cash": ["cash", "नकद"], "UPI": ["upi", "gpay", "phonepe"]},
             "question": {"en-IN": "Cash or UPI?"}},
            {"name": "address", "type": "address", "question": {"en-IN": "Where should we deliver?"}},
            {"name": "phone", "type": "phone"},
            {"name": "notes", "type": "text", "required": False},
        ],
        "confirm": {"en-IN": "So that's {quantity} {items} to {address}, paying by {payment}. Shall I place it?"},
        "action": {"tool": "create_order",
                   "args": {"items": "{items}", "qty": "{quantity}", "deliver_to": "{address}", "pay": "{payment}",
                            "phone": "{phone}"}},
        "success": {"en-IN": "Done. Order {order_id} is on its way in about 40 minutes."},
    }],
}


class Tools:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail = fail

    async def __call__(self, name, args):
        self.calls.append((name, dict(args)))
        if self.fail:
            return {"status": "failed", "error": "boom"}
        if name == "create_order":
            return {"status": "succeeded", "output": {"ok": True, "order_id": "A17"}}
        return {"status": "succeeded", "output": {"ok": True}}


def engine(language="en-IN", tools=None, workflow=None):
    return ConversationEngine(workflow_from_config(workflow or ORDER_WORKFLOW), language=language, today=TODAY,
                              run_tool=tools or Tools(), search=None)


def say(e, text):
    async def run():
        return " ".join([p async for p in e.turn(text)])
    return asyncio.run(run())


def test_declared_goal_is_parsed_from_config():
    wf = workflow_from_config(ORDER_WORKFLOW)
    goal = wf.goals["take_order"]
    assert wf.primary_goal == "take_order" and goal.custom
    assert goal.required_slots == ("items", "quantity", "payment", "address", "phone")
    assert goal.optional_slots == ("notes",)
    assert goal.spec("payment").options == {"cash": ("cash", "नकद"), "UPI": ("upi", "gpay", "phonepe")}
    assert goal.action_tool == "create_order" and goal.action_args["deliver_to"] == "{address}"
    # Built-in receptionist goals are still there for the same agent.
    assert "book_appointment" in wf.goals and "human_transfer" in wf.goals


def test_unusable_goal_definitions_are_ignored():
    assert goal_from_config({"name": ""}) is None
    assert goal_from_config({"name": "x", "slots": [{"name": "?"}]}) is None
    assert goal_from_config("nope") is None
    parsed = goal_from_config({"name": "Take Order", "slots": [{"name": "Items", "type": "banana"}]})
    assert parsed.name == "take_order" and parsed.spec("items").type == "text"


def test_order_taking_flow_end_to_end():
    tools = Tools()
    e = engine(tools=tools)
    assert P.undecorate(say(e, "I want to place an order")) == "What would you like to order?"
    assert P.undecorate(say(e, "two chicken biryanis and a coke")) == "How many?"  # free text captured as asked
    assert e.state.slots["items"] == "two chicken biryanis and a coke"
    assert P.undecorate(say(e, "make it three")) == "Cash or UPI?"
    assert e.state.slots["quantity"] == "3"
    assert P.undecorate(say(e, "I'll pay by gpay")) == "Where should we deliver?"
    assert e.state.slots["payment"] == "UPI"
    assert P.undecorate(say(e, "Flat 4B, Sai Plaza, Kondapur")) == "And your phone number, please?"
    line = say(e, "98480 12345")
    assert line == ("So that's 3 two chicken biryanis and a coke to Flat 4B, Sai Plaza, Kondapur, paying by UPI. "
                    "Shall I place it?")
    assert tools.calls == []  # nothing written before the caller confirms
    done = say(e, "yes please")
    assert done.startswith("Done. Order A17 is on its way in about 40 minutes.")
    assert tools.calls == [("create_order", {"items": "two chicken biryanis and a coke", "qty": "3",
                                             "deliver_to": "Flat 4B, Sai Plaza, Kondapur", "pay": "UPI",
                                             "phone": "9848012345"})]
    assert e.goal_result() == {"goal_name": "take_order", "achieved": True, "detail": e.goal_result()["detail"]}
    assert e.state.llm_turns == 0


def test_items_named_in_the_opening_request_are_not_asked_again():
    e = engine()
    assert P.undecorate(say(e, "I want to order chicken biryani")) == "How many?"
    assert e.state.slots["items"] == "chicken biryani"
    e = engine()
    # nothing to seed from, so it asks
    assert P.undecorate(say(e, "I'd like to place an order please")) == "What would you like to order?"
    e = engine(language="te-IN")
    assert P.undecorate(say(e, "నాకు ఆర్డర్ చేయాలి")) == "మీరు ఏమి ఆర్డర్ చేయాలనుకుంటున్నారు?"  # verb-final: always ask


def test_saying_no_at_confirmation_lets_the_caller_fix_one_detail():
    e = engine()
    for text in ("order please", "paneer biryani", "2", "cash", "MIG 12, Madhapur", "9848012345"):
        say(e, text)
    assert e.state.awaiting == "confirm_details"
    assert say(e, "no") in P.variants("en-IN", "which_detail")
    line = say(e, "make it UPI")
    assert e.state.slots["payment"] == "UPI" and line.endswith("paying by UPI. Shall I place it?")


def test_questions_follow_the_callers_language_and_fall_back_to_english():
    e = engine(language="te-IN")
    assert P.undecorate(say(e, "నాకు ఆర్డర్ చేయాలి")) == "మీరు ఏమి ఆర్డర్ చేయాలనుకుంటున్నారు?"
    assert P.undecorate(say(e, "chicken biryani")) == "How many?"          # no Telugu question configured -> English
    e = engine(language="hi-IN")
    assert P.undecorate(say(e, "mujhe order karna hai")) == "आप क्या ऑर्डर करना चाहेंगे?"


# Until a business can really transfer a call (live_transfer), a hand-over is a callback request:
# "please hold" followed by the call ending cut 13 of 144 replayed calls off with nothing recorded.
def test_action_failure_still_retries_once_then_hands_over():
    tools = Tools(fail=True)
    e = engine(tools=tools)
    for text in ("order please", "paneer biryani", "2", "cash", "MIG 12, Madhapur", "9848012345"):
        say(e, text)
    line = say(e, "yes")
    assert line.startswith(P.phrase("en-IN", "handover_failed_action"))
    assert [n for n, _ in tools.calls] == ["create_order", "create_order"]
    assert e.state.goal == "lead_qualification" and not e.decision.end_call


def test_action_failure_transfers_when_the_business_can_transfer_calls():
    tools = Tools(fail=True)
    e = engine(tools=tools, workflow={**ORDER_WORKFLOW, "live_transfer": True})
    for text in ("order please", "paneer biryani", "2", "cash", "MIG 12, Madhapur", "9848012345"):
        say(e, text)
    line = say(e, "yes")
    assert "connect you" in line
    assert [n for n, _ in tools.calls] == ["create_order", "create_order", "transfer_to_human"]


def test_goal_without_an_action_tool_just_collects_and_confirms():
    wf = {"goal": "callback_request", "goals": [{
        "name": "callback_request", "intents": ["call me"], "confirm_before_action": False,
        "slots": [{"name": "topic", "type": "text", "question": "What is it about?"},
                  {"name": "pin", "type": "pincode", "question": "And your PIN code?"}],
        "success": "Noted, someone from {topic} will call you.",
    }]}
    e = engine(workflow=wf)
    assert P.undecorate(say(e, "please call me back")) == "What is it about?"
    assert P.undecorate(say(e, "billing")) == "And your PIN code?"
    assert say(e, "five zero zero zero eight one").startswith("Noted, someone from billing will call you.")
    assert e.state.slots["pin"] == "500081" and e.state.completed


def test_receptionist_goals_keep_working_alongside_a_declared_goal():
    tools = Tools()
    e = engine(tools=tools)
    # Any of the phrasings: the receptionist does not ask the same way every time.
    assert say(e, "I want to book an appointment") in P.variants("en-IN", "ask_service")
    assert e.state.goal == "book_appointment"


def test_quantity_survives_speech_to_text_homophones_and_ignores_unit_numbers():
    e = engine()
    say(e, "I want to order chicken biryani")          # asks "How many?"
    assert P.undecorate(say(e, "To")) == "Cash or UPI?"              # "Two" heard as "To"
    assert e.state.slots["quantity"] == "2"
    e = engine()
    say(e, "I want to order chicken biryani")
    # not a quantity: it re-asks, in whichever of its phrasings comes next
    assert P.undecorate(say(e, "Flat 4B Sai Plaza")) == "How many?"
    assert "quantity" not in e.state.slots


STATUS_WORKFLOW = {
    "goals": [
        {"name": "take_order", "intents": ["order"],
         "slots": [{"name": "items", "type": "text", "question": "What would you like?"}],
         "action": {"tool": "create_order"}, "success": "Order placed."},
        {"name": "order_status", "intents": ["where is my order", "order status"],
         "confirm_before_action": False,
         "slots": [{"name": "phone", "type": "phone", "question": "Your phone number?"}],
         "action": {"tool": "order_status", "args": {"phone": "{phone}"}},
         "success": "Your order is {status}. It arrives in about {eta_min} minutes."},
    ],
}


def test_the_longest_trigger_wins_between_two_declared_goals():
    class StatusTools(Tools):
        async def __call__(self, name, args):
            self.calls.append((name, dict(args)))
            if name == "order_status":
                return {"status": "succeeded", "output": {"ok": True, "status": "out for delivery"}}
            return {"status": "succeeded", "output": {"ok": True}}

    tools = StatusTools()
    e = engine(tools=tools, workflow=STATUS_WORKFLOW)
    assert P.undecorate(say(e, "where is my order?")) == "Your phone number?"     # not the order-taking goal
    assert e.state.goal == "order_status"
    line = say(e, "9848012345")
    # The tool answered with a status but no eta: that sentence is left unsaid, not read with a gap.
    assert line.startswith("Your order is out for delivery.")
    assert "minutes" not in line
    assert ("order_status", {"phone": "9848012345"}) in tools.calls


def test_a_success_template_with_no_usable_field_falls_back_to_a_plain_confirmation():
    class BlankTools(Tools):
        async def __call__(self, name, args):
            self.calls.append((name, dict(args)))
            return {"status": "succeeded", "output": {"ok": True}}

    e = engine(tools=BlankTools(), workflow=STATUS_WORKFLOW)
    say(e, "where is my order")
    line = say(e, "9848012345")
    assert any(line.startswith(v) for v in P.variants("en-IN", "done_generic"))


# --- the caller asking to be answered in another language --------------------
# From a real Hindi call: the caller asked three times for the price in English, got an English
# sentence read out by a Hindi voice (so the number was still Hindi), and gave up.

def test_asking_for_english_switches_the_conversation(engine_factory=None):
    from voiceops_runtime.conversation.phrases import language_request

    # Spoken English transcribed into Devanagari, which is what a Hindi-configured stream produces.
    assert language_request("कैन यू प्लीज से द नंबर इन इंग्लिश?") == "en-IN"
    assert language_request("आप English में बता पे करो।") == "en-IN"
    assert language_request("can you say that in English") == "en-IN"
    assert language_request("हिंदी में बताइए") == "hi-IN"
    assert language_request("తెలుగులో చెప్పండి") == "te-IN"


def test_merely_mentioning_a_language_is_not_a_request():
    from voiceops_runtime.conversation.phrases import language_request

    assert language_request("do you have english catalogues") is None
    assert language_request("what is the price of the sofa") is None
    assert language_request("") is None
    assert language_request("x" * 400) is None
