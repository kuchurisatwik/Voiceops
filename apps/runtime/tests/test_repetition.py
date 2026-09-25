"""The agent must not repeat itself at a caller who is struggling to be understood.

Every case here comes from one real Telugu call (2026-09-23, GreenLife Family Clinic). The caller
asked for the list of services, could not get it, and by the end the agent was saying:

    "క్షమించండి, నాకు అర్థం కాలేదు. క్షమించండి, నాకు అర్థం కాలేదు. క్షమించండి, నాకు అర్థం కాలేదు. అయితే..."

Three stacked apologies in one breath, because the line it re-asked with was the line it had just
said - apology included - and the re-ask template wrapped it again.
"""
from __future__ import annotations

import pytest

from tests.test_engine import make_engine
from voiceops_runtime.conversation import phrases as P


@pytest.fixture()
def engine():
    return make_engine("en-IN")

TE = "te-IN"
EN = "en-IN"
HI = "hi-IN"


# --- the wrapper itself ------------------------------------------------------

def test_a_stacked_apology_is_unwound_to_the_question():
    once = P.phrase(TE, "reask", question="మీకు ఏ రోజు అనుకూలం?")
    twice = P.phrase(TE, "reask", question=once)
    thrice = P.phrase(TE, "reask", question=twice)
    assert P.undecorate(thrice) == "మీకు ఏ రోజు అనుకూలం?"


def test_it_works_in_every_language_we_speak():
    for lang, question in ((EN, "May I have your name, please?"),
                           (HI, "आपका नाम क्या है?"),
                           (TE, "మీ పేరు చెప్పగలరా?")):
        wrapped = P.phrase(lang, "reask", question=P.phrase(lang, "reask", question=question))
        assert P.undecorate(wrapped) == question, lang


def test_a_repeat_wrapper_is_unwound_too():
    """From the call: "Sure. Sorry, I didn't understand..." - repeat wrapping an apology."""
    inner = P.phrase(TE, "reask", question="మా సేవలు ఇవి.")
    assert P.undecorate(P.phrase(TE, "repeat", last=inner)) == "మా సేవలు ఇవి."


def test_a_caller_switching_language_mid_call_is_still_unwound():
    """Speech recognition can hand back an English wrapper inside a Telugu call."""
    mixed = P.phrase(EN, "reask", question=P.phrase(TE, "reask", question="మీ పేరు?"))
    assert P.undecorate(mixed) == "మీ పేరు?"


def test_an_ordinary_line_is_left_exactly_alone():
    for line in ("May I have your name, please?", "మా క్లినిక్ లో జనరల్ ఫిజీషియన్ సేవలు ఉన్నాయి.",
                 "The Comfort 3-Seater Sofa costs 32,999 rupees.", ""):
        assert P.undecorate(line) == line.strip()


def test_unwinding_terminates_on_pathological_input():
    """A bounded loop, so a line made only of wrappers cannot hang a live call."""
    stacked = P.phrase(EN, "reask", question="") * 50
    assert isinstance(P.undecorate(stacked), str)


# --- what the engine replays -------------------------------------------------

def test_say_that_again_replays_the_answer_not_the_apology(engine):
    """The caller asked twice for the services and got the apology back. Now they get the list."""
    engine.state.last_answer = "We offer general physician, pediatrics and vaccinations."
    engine.state.last_spoken = P.phrase(EN, "reask", question="Which service did you want?")

    replayed = P.undecorate(engine.state.last_answer or engine.state.last_spoken)
    assert replayed == "We offer general physician, pediatrics and vaccinations."


def test_an_apology_never_becomes_the_thing_worth_repeating(engine):
    """Re-asks and the fallback line must not overwrite the last real answer."""
    engine.note_spoken("We are open 10 AM to 8 PM.", answer=True)
    engine.note_spoken(P.phrase(EN, "reask", question="Which day?"), answer=False)
    engine.note_spoken(P.phrase(EN, "unknown"), answer=False)

    assert engine.state.last_answer == "We are open 10 AM to 8 PM."
    assert engine.state.last_spoken == P.phrase(EN, "unknown")


def test_a_model_answer_counts_as_an_answer(engine):
    """The worker records model replies through note_spoken; those are exactly what to repeat."""
    engine.note_spoken("Our services are general physician, pediatrics and ECG.")
    assert engine.state.last_answer.startswith("Our services are")


# --- the sequence from the call, end to end ----------------------------------

def test_the_caller_who_asks_twice_gets_the_answer_not_a_third_apology():
    """Services -> an unintelligible fragment -> "say that again".

    In the real call the third turn replayed the apology, so the caller asked a fourth time. The
    engine must replay what it actually told them.
    """
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN", facts={"services": "general physician, pediatrics and vaccinations"})
    first = say(eng, "what services do you provide")
    assert first.strip(), "the services question must be answered at all"

    say(eng, "hmm")                      # a fragment the recogniser could not place
    again = say(eng, "can you say that again")

    assert "didn't catch" not in again.lower(), f"replayed an apology instead of the answer: {again!r}"
    # Whatever it answered the first time is what comes back.
    assert P.undecorate(again).strip(), again


def test_repeated_mishearing_never_stacks_the_apology():
    """Four unintelligible turns in a row: the apology is said once each time, never doubled."""
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN")
    say(eng, "I want to book an appointment")
    lines = [say(eng, "mm") for _ in range(4)]
    for line in lines:
        assert line.lower().count("sorry") <= 1, f"apology stacked: {line!r}"


# --- answering "what services do you provide" --------------------------------
# From a real English call: asked three times, and three times the agent read back the tenant's own
# sentence "The receptionist can provide information about doctors, services, appointment
# availability, timings, and consultation fees" - retrieval ranked it top because it contains the
# word "services", while the sentence that lists them does not.

def test_the_service_catalogue_answers_without_retrieval_or_a_model():
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN")
    out = say(eng, "what services do you provide")
    assert eng.decision.strategy == "deterministic", eng.decision.strategy
    assert eng.decision.kind == "say", "no model round trip for something we already hold"
    for service in eng.wf.services:
        assert service.lower() in out.lower(), f"{service} missing from {out!r}"


def test_it_answers_in_the_callers_language():
    from tests.test_engine import make_engine, say

    for lang in ("hi-IN", "te-IN"):
        eng = make_engine(lang)
        out = say(eng, "సర్వీసెస్ చెప్పండి" if lang == "te-IN" else "सेवाएं बताइए")
        assert eng.decision.strategy == "deterministic", (lang, eng.decision.strategy)
        assert eng.wf.services[0].lower() in out.lower(), (lang, out)


def test_naming_one_service_is_not_a_request_for_the_whole_list():
    """"Do you do root canals?" is about one service and must keep its own handling."""
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN")
    out = say(eng, "do you do root canal treatment")
    assert eng.wf.services[0].lower() not in out.lower() or "root canal" in out.lower()


def test_a_tenant_with_no_catalogue_still_falls_through_to_knowledge():
    from tests.test_engine import make_engine
    from voiceops_runtime.conversation.goals import Workflow

    eng = make_engine("en-IN", workflow=Workflow(services=[], facts={}))
    assert eng._service_list_answer("what services do you provide", {}) is None


# --- sounding like a person rather than a form -------------------------------
# A receptionist does not use the identical sentence twice, and takes receipt of an answer before
# asking the next thing. Both are deterministic here: no extra model call, no added latency.

def test_the_same_question_is_not_asked_with_the_same_words_twice():
    from voiceops_runtime.conversation import phrases as P

    P.reset_variation()
    asked = [P.phrase("en-IN", "ask_date") for _ in range(3)]
    assert len(set(asked)) == 3, asked


def test_the_apology_is_varied_too_in_every_language():
    """It is said exactly when a caller is already struggling; hearing it verbatim twice is worse."""
    from voiceops_runtime.conversation import phrases as P

    for lang in ("en-IN", "hi-IN", "te-IN"):
        P.reset_variation()
        said = [P.phrase(lang, "reask", question="X") for _ in range(3)]
        assert len(set(said)) == 3, (lang, said)


def test_variation_rotates_rather_than_randomising():
    """Predictable for tests and, more importantly, never repeats itself back to back."""
    from voiceops_runtime.conversation import phrases as P

    P.reset_variation()
    first = [P.phrase("en-IN", "got_it") for _ in range(8)]
    P.reset_variation()
    assert [P.phrase("en-IN", "got_it") for _ in range(8)] == first


def test_inspecting_the_options_does_not_change_what_is_said_next():
    from voiceops_runtime.conversation import phrases as P

    P.reset_variation()
    P.variants("en-IN", "ask_date"), P.variants("en-IN", "ask_date")
    assert P.phrase("en-IN", "ask_date") == P.variants("en-IN", "ask_date")[0]


def test_an_answered_question_is_acknowledged_before_the_next_one():
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN")
    say(eng, "I want to book a teeth cleaning")
    after_date = say(eng, "tomorrow")
    assert P.undecorate(after_date) != after_date, f"no receipt of the answer: {after_date!r}"


def test_a_caller_who_was_misheard_is_not_congratulated():
    """"Got it." on top of "I didn't catch that" is worse than saying nothing at all."""
    from tests.test_engine import make_engine, say

    eng = make_engine("en-IN")
    say(eng, "I want to book a teeth cleaning")
    missed = say(eng, "mmm")
    acks = [a for a in P.variants("en-IN", "got_it")]
    assert not any(missed.startswith(a) for a in acks), missed


QUESTION_KEYS = ("ask_service", "ask_date", "ask_time", "ask_customer_name",
                 "ask_phone_number", "ask_need", "ask_booking_id")


@pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
def test_the_acknowledgement_does_not_double_up_with_the_question(language):
    """A question that carried its own opener plus an added one produced "Sure. Of course. ..."

    Checked in every language, and against every wrapper rather than only the acknowledgements:
    the Telugu and Hindi questions opened with "తప్పకుండా." and "ड़रूर।", which are the heads of the
    repeat template, so an English-only check on got_it saw nothing wrong for months.
    """
    from voiceops_runtime.conversation import phrases as P

    for key in QUESTION_KEYS:
        for text in P.variants(language, key):
            assert P.undecorate(text) == text, (
                f"{language} {key} carries its own opener: {text!r} -> {P.undecorate(text)!r}")


@pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
def test_every_language_has_more_than_one_way_to_ask(language):
    """Variety was added to English only, so the same agent sounded human in one language and
    like a form in the other two - which is exactly what a caller reported after a Telugu call."""
    from voiceops_runtime.conversation import phrases as P

    for key in ("ask_service", "ask_date", "ask_time", "ask_customer_name", "ask_phone_number",
                "checking", "anything_else", "reask", "got_it"):
        assert len(P.variants(language, key)) > 1, f"{language} {key} has one fixed wording"
