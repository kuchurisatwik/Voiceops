"""English words written in Telugu or Hindi script, from real calls (replay of 2026-09-25).

Sarvam transcribes a Telugu caller's "no", "okay", "thank you", "bye" in Telugu script - "నో",
"ఓకే", "థాంక్యూ", "బాయ్" - and a Hindi caller's in Devanagari. The engine knew the English and the
native words ("లేదు", "सरे") but not these, so a caller confirming a booking with "ఆ కరెక్ట్." was
told "sorry, I didn't catch that", and "థాంక్యూ. బాయ్." was answered by free chat instead of a
goodbye. Every utterance below is a caller turn from a stored call.
"""
from __future__ import annotations

import pytest

from tests.test_engine import make_engine, say
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.engine import INTENT_BYE, INTENT_THANKS, classify_intent


@pytest.mark.parametrize(("text", "value"), [
    ("ఆ కరెక్ట్.", "yes"), ("కరెక్ట్", "yes"), ("ఎస్ ఐ డు", "yes"), ("ఓకే", "yes"), ("ఎస్", "yes"),
    ("నో", "no"), ("నో అండి", "no"), ("నో థాంక్స్", "no"), ("ఆ నో అండి. ఓకే థాంక్యూ.", "no"),
    ("यस", "yes"), ("ओके", "yes"), ("करेक्ट", "yes"), ("नो", "no"), ("नो थैंक यू।", "no"),
])
def test_yes_and_no_written_in_telugu_or_hindi_script(text, value):
    hit = S.extract_yes_no(text)
    assert hit is not None and hit.value == value


@pytest.mark.parametrize("text", ["ఎస్ ఏ టి డబ్ల్యూ ఐ కే"])
def test_a_script_english_word_inside_other_speech_is_not_an_answer(text):
    """"ఎస్" spelling out a name (S A T W I K) is the letter S, not yes."""
    assert S.extract_yes_no(text) is None


@pytest.mark.parametrize(("text", "intent"), [
    ("థాంక్యూ బాయ్.", INTENT_BYE), ("బాయ్", INTENT_BYE), ("బాయ్ నో అండి థాంక్యూ బాయ్", INTENT_BYE),
    ("चलो बाय", INTENT_BYE), ("థాంక్యూ.", INTENT_THANKS), ("థ్యాంక్ యూ", INTENT_THANKS),
    ("थैंक यू", INTENT_THANKS), ("थैंक्यू जी", INTENT_THANKS),
])
def test_thanks_and_bye_written_in_script(text, intent):
    assert classify_intent(text)[0] == intent


@pytest.mark.parametrize("text", ["అంతేనా?", "అంతేనా అండి", "is that all?", "bye bye? no wait, one more thing?"])
def test_a_question_is_never_taken_as_goodbye(text):
    assert classify_intent(text)[0] != INTENT_BYE


@pytest.mark.parametrize(("language", "reply"), [
    ("te-IN", "డన్."), ("te-IN", "ఆ నో అండి. ఓకే థాంక్యూ. బైక్."), ("te-IN", "చూడండి. థాంక్యూ."),
    ("te-IN", "బాయ్"), ("hi-IN", "नो थैंक यू।"),
])
def test_anything_else_answered_in_script_ends_the_call(language, reply):
    e = make_engine(language=language, facts={"hours": "We are open 10 AM to 7 PM."})
    say(e, "what are your timings")
    e.state.awaiting = "anything_else"
    assert say(e, reply) == P.phrase(language, "goodbye") and e.state.closed


def _at_booking_confirmation(language: str = "te-IN"):
    e = make_engine(language=language)
    for text in ("book a root canal tomorrow at 5 pm", "my name is Satwik", "98480 12345"):
        say(e, text)
    assert e.state.awaiting == "confirm_details"
    return e


def test_correct_in_telugu_script_confirms_the_booking():
    e = _at_booking_confirmation()
    say(e, "ఆ కరెక్ట్.")
    assert e.state.completed, "a confirmation must not be met with 'sorry, I didn't catch that'"


def test_goodbye_at_the_booking_confirmation_asks_once_and_never_implies_it_was_booked():
    """"Thank you, bye" to "shall I confirm?" was answered "Thank you for calling. Goodbye!" with
    nothing booked. Ask once more; a second goodbye is told plainly that nothing was booked."""
    e = _at_booking_confirmation()
    line = say(e, "థాంక్యూ. బాయ్.")
    assert not e.state.closed and e.state.awaiting == "confirm_details"
    assert line.startswith(P.phrase("te-IN", "before_you_go", question="").strip()[:12])
    line = say(e, "బాయ్")
    assert e.state.closed and not e.state.completed
    assert line == P.phrase("te-IN", "bye_incomplete")


@pytest.mark.parametrize("text", ["స్పీక్ ఇన్ ఇంగ్లీష్ బ్రో.", "प्लीज स्पीक इन इंग्लिश"])
def test_asking_for_english_in_script(text):
    assert P.language_request(text) == "en-IN"


@pytest.mark.parametrize(("text", "weekday"), [("నాకు థర్స్డీ రోజు ఓకే.", 3), ("ఫ్రైడే రోజు", 4)])
def test_english_weekdays_in_telugu_script(text, weekday):
    import datetime as dt

    today = dt.date(2026, 9, 25)
    hit = S.extract_all(text, today=today, catalogue=[], language="te-IN").get("date")
    assert hit is not None and dt.date.fromisoformat(hit.value).weekday() == weekday


@pytest.mark.parametrize("text", ["నో", "నో అండి", "ఓకే", "థాంక్యూ", "బాయ్", "హలో", "మాకు లైక్", "సారీ మీ"])
def test_script_english_and_fillers_are_never_a_name(text):
    assert "customer_name" not in S.extract_all(text, today=None, catalogue=[], language="te-IN",
                                                expecting="customer_name")


def test_hello_while_a_question_is_open_is_are_you_there():
    """"హలో." after "what time suits you?" means "are you there?" - answer that and ask again."""
    e = make_engine(language="te-IN")
    say(e, "book a root canal tomorrow")
    pending = e.state.awaiting
    line = say(e, "హలో.")
    assert e.state.awaiting == pending and line.startswith(P.phrase("te-IN", "still_here"))


@pytest.mark.parametrize(("text", "english"), [
    ("ఆ కరెక్ట్.", "ఆ correct."), ("థాంక్యూ. బాయ్.", "thank you. bye."), ("नो थैंक यू।", "no thank यू।"),
    ("ఎస్ ఐ డు", "yes ఐ డు"), ("बाय बाय", "bye bye"),
])
def test_script_english_is_put_back_into_english(text, english):
    from voiceops_runtime.conversation.loanwords import to_english

    assert to_english(text) == english


@pytest.mark.parametrize("text", ["నోట్ చేయండి", "నా పేరు సాత్విక్", "బైక్ సర్వీస్", "ఎస్ ఏ టి డబ్ల్యూ ఐ కే", "बायोडाटा"])
def test_native_words_and_spelled_letters_are_left_alone(text):
    """Whole words only: "నోట్" (note) is not "no", "బైక్" (bike) is not "bye", and "ఎస్" spelling S is
    a letter."""
    from voiceops_runtime.conversation.loanwords import to_english

    assert to_english(text) == text


@pytest.mark.parametrize(("language", "refusal"), [("te-IN", "లేదు థాంక్యూ"), ("te-IN", "నో థాంక్యూ అండి"),
                                                   ("hi-IN", "नहीं थैंक यू")])
def test_no_thank_you_in_script_to_the_name_question_skips_the_name(language, refusal):
    """Replayed call ...704ed2: the decline words were written in script and stopped matching once
    the script English was put back into English."""
    from tests.test_callbacks import engine

    e, tools = engine(language)
    say(e, "please call me back about braces")
    assert e.state.awaiting == "customer_name"
    say(e, refusal)
    assert e.state.awaiting == "phone_number"

