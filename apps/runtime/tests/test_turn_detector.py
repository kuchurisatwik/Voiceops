"""The rule-based end-of-turn detector: keep listening when the caller is mid-sentence."""
from __future__ import annotations

import asyncio
import datetime

from voiceops_runtime.turn_detector import RuleTurnDetector

TODAY = datetime.date(2026, 9, 5)


def _det(awaiting=None, language="en-IN"):
    return RuleTurnDetector(lambda: awaiting, language=lambda: language, today=TODAY,
                            catalogue=["root canal", "teeth cleaning"])


def test_dangling_words_and_commas_keep_listening():
    d = _det()
    for text in ("I want to book a root canal for", "tomorrow at", "my name is Ravi and", "What are your opening,",
                 "How much does it", "Do you",
                 "मुझे अपॉइंटमेंट चाहिए और", "నాకు అపాయింట్‌మెంట్ కావాలి అండ్"):
        assert d.probability(text) == 0.0, text


def test_complete_sentences_commit_quickly():
    d = _det()
    # Telugu and Hindi end complete sentences with postpositions and pronouns: never wait on those.
    for text in ("What are your opening hours?", "I want to book a root canal for tomorrow at 4 pm",
                 "Do you accept insurance", "మీ సర్వీసెస్ గురించి చెప్పండి", "Friday రోజు Okay అండి నాకు",
                 "5 PM కి", "నాకు అపాయింట్‌మెంట్ కావాలి", "मुझे कल का अपॉइंटमेंट चाहिए", "शाम 5 बजे को"):
        assert d.probability(text) == 1.0, text


def test_short_answers_count_only_when_they_fill_the_pending_slot():
    assert _det("date").probability("tomorrow") == 1.0
    assert _det("service").probability("root canal") == 1.0
    assert _det("customer_name").probability("Ravi Kumar") == 1.0
    assert _det("time").probability("I want") == 0.0          # dangling verb: wait for the rest
    assert _det("time").probability("the appointment") == 0.4  # not an answer to "what time": wait
    assert _det().probability("the appointment") == 0.7        # nothing pending: lean towards waiting
    assert _det("confirm_details").probability("yes") == 1.0  # yes/no is always an answer


def test_partial_phone_number_waits_for_the_rest():
    assert _det("phone_number").probability("98480") == 0.0
    assert _det("phone_number").probability("nine eight four eight zero") == 0.0
    assert _det("phone_number").probability("98480 12345") == 1.0
    assert _det("phone_number").probability("I don't have it with me.") == 1.0


def test_protocol_methods_read_the_last_user_message():
    class Item:
        def __init__(self, role, text):
            self.role, self.text_content = role, text

    class Ctx:
        items = [Item("assistant", "What day?"), Item("user", "tomorrow at")]

    d = _det("date")
    assert asyncio.run(d.predict_end_of_turn(Ctx())) == 0.0
    assert asyncio.run(d.unlikely_threshold("en-IN")) == 0.5
    assert asyncio.run(d.supports_language("te-IN")) is True
