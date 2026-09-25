"""The model's reply is judged a sentence at a time before the caller hears its end.

The old closer check looked at each streamed chunk on its own. A model streams a few characters per
chunk, so "Is there anything else I can help with?" never arrived as one chunk and was never
dropped; neither was "Would you like more details?" - an offer of information the model did not
have (2026-09-25: "we have travel insurance - want more details?", twice, and the caller left).
"""
from __future__ import annotations

import asyncio

import pytest

worker = pytest.importorskip("voiceops_runtime.worker")


def _tokens(text: str, size: int = 3) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


async def _stream(pieces):
    for p in pieces:
        yield p


def _run(text: str, *, size: int = 3, max_sentences: int = 3) -> tuple[str, list[str]]:
    dropped: list[str] = []

    async def go():
        return "".join([c async for c in worker._drop_trailing_closer(
            _stream(_tokens(text, size)), dropped, max_sentences=max_sentences)])
    return asyncio.run(go()), dropped


def _spoken(pieces: list[str], fallback: str = "FALLBACK") -> tuple[str, list[str]]:
    """What the caller hears through the worker's whole guard: the markup filter, then the closer."""
    dropped: list[str] = []

    async def go():
        guarded = worker._drop_trailing_closer(worker._spoken_model_stream(_stream(pieces), fallback), dropped)
        return "".join([worker._chunk_text(c) async for c in guarded])
    return asyncio.run(go()), dropped


@pytest.mark.parametrize(("reply", "kept", "closer"), [
    ("We offer travel insurance for students. Would you like more details about it?",
     "We offer travel insurance for students.", "Would you like more details about it?"),
    ("The clinic opens at 9 in the morning. Is there anything else I can help with?",
     "The clinic opens at 9 in the morning.", "Is there anything else I can help with?"),
    ("हमारे पास ट्रैवल इंश्योरेंस है। क्या आप और जानकारी चाहेंगे?",
     "हमारे पास ट्रैवल इंश्योरेंस है।", "क्या आप और जानकारी चाहेंगे?"),
    ("మా దగ్గర ట్రావెల్ ఇన్సూరెన్స్ ఉంది. మీకు ఇంకా వివరాలు కావాలా?",
     "మా దగ్గర ట్రావెల్ ఇన్సూరెన్స్ ఉంది.", "మీకు ఇంకా వివరాలు కావాలా?"),
])
def test_a_closing_offer_streamed_token_by_token_is_dropped_and_reported(reply, kept, closer):
    said, dropped = _run(reply)
    assert said.strip() == kept
    assert dropped == [closer]


@pytest.mark.parametrize("reply", [
    "We have three sizes of sofa. Which room is it for?",
    "Our fees depend on the course. Which country are you planning to study in?",
    "సోఫాలు మూడు సైజుల్లో ఉన్నాయి. మీకు ఏ రూమ్ కోసం కావాలి?",
])
def test_a_question_the_agent_needs_answered_is_kept(reply):
    said, dropped = _run(reply)
    assert said == reply and dropped == []


def test_the_first_sentence_reaches_the_voice_before_the_model_has_finished():
    events: list[str] = []
    text = "We are open until 8 tonight. We also open on Sunday mornings. Parking is free."
    tokens = _tokens(text, 4)

    async def source():
        for i, t in enumerate(tokens):
            events.append(f"sent:{i}")
            yield t

    async def go():
        async for c in worker._drop_trailing_closer(source(), []):
            events.append(f"got:{c}")
    asyncio.run(go())
    first_done = next(i for i, e in enumerate(events)
                      if e.startswith("got:") and "tonight." in "".join(
                          x[4:] for x in events[:i + 1] if x.startswith("got:")))
    assert first_done < events.index(f"sent:{len(tokens) - 1}")


def test_every_sentence_after_the_first_is_released_whole():
    said, _ = _run("One. Two words. Three words here.", size=2)
    assert said == "One. Two words. Three words here."


def test_abbreviations_and_amounts_do_not_end_a_sentence():
    said, dropped = _run("Dr. Rao sees patients at 10 a.m. on Monday. The fee is Rs. 500. Anything else?")
    assert said.strip() == "Dr. Rao sees patients at 10 a.m. on Monday. The fee is Rs. 500."
    assert dropped == ["Anything else?"]


def test_a_long_reply_is_cut_after_the_sentence_limit():
    said, dropped = _run("One is here. Two is here. Three is here. Four is here. Five is here.")
    assert said.strip() == "One is here. Two is here. Three is here."
    assert dropped == []


@pytest.mark.parametrize(("reply", "kept", "closer"), [
    ("We are open from 10 a.m. to 7 p.m. Is there anything else I can help you with?",
     "We are open from 10 a.m. to 7 p.m.", "Is there anything else I can help you with?"),
    ("We sell sofas, beds, dining tables etc. Would you like more details?",
     "We sell sofas, beds, dining tables etc.", "Would you like more details?"),
    ("The fee is approx. Rs. 500. Anything else?", "The fee is approx. Rs. 500.", "Anything else?"),
])
def test_a_closer_after_a_time_or_a_list_is_still_dropped(reply, kept, closer):
    """"p.m." and "etc." never ended a sentence, so the closer after them was part of the answer."""
    said, dropped = _run(reply)
    assert said.strip() == kept and dropped == [closer]


@pytest.mark.parametrize("sentence", [
    "Dr. Rao sees patients at 10 a.m. on Monday.",
    "The fee is Rs. 500 for the first visit.",
    "Please come to Room No. 5 on the first floor.",
    "डॉक्टर सुबह 10 a.m. पर आते हैं।",
    "The large sofa is 7 ft. wide.",
    "Sai Furnitures Pvt. Ltd. is on MG Road.",
    "Prof. Rao takes the evening batch.",
    "डॉ. शर्मा सुबह आते हैं।",
    "డా. రావు ఉదయం ఉంటారు.",
])
def test_a_title_a_unit_or_a_time_inside_a_sentence_does_not_end_it(sentence):
    assert worker._split_sentences(sentence + " We are open daily.") == [sentence + " ", "We are open daily."]


@pytest.mark.parametrize(("reply", "said"), [
    ("హాస్పిటల్ ఉదయం తెరుస్తాం. మా దగ్గర ఇద్దరు డాక్టర్లు ఉన్నారు. డా. రావు ఉదయం ఉంటారు. డా. శర్మ సాయంత్రం.",
     "హాస్పిటల్ ఉదయం తెరుస్తాం. మా దగ్గర ఇద్దరు డాక్టర్లు ఉన్నారు. డా. రావు ఉదయం ఉంటారు."),
    ("Our clinic is open daily. डॉ. शर्मा सुबह आते हैं। फीस 500 रुपये है। डॉ. राव शाम को आते हैं।",
     "Our clinic is open daily. डॉ. शर्मा सुबह आते हैं। फीस 500 रुपये है।"),
    ("We teach maths. Classes are daily. Prof. Rao takes the evening batch. Fees are 500.",
     "We teach maths. Classes are daily. Prof. Rao takes the evening batch."),
    # An abbreviation nobody listed is one short piece: not counted, so its sentence is not cut off.
    ("One is here. Two is here. Mt. Abu is close by. Four is here.",
     "One is here. Two is here. Mt. Abu is close by."),
])
def test_the_sentence_cap_never_stops_on_an_abbreviation(reply, said):
    """The cap counted "డా." as a sentence and the reply ended "... ఉన్నారు. డా." (review, 2026-09-25)."""
    got, dropped = _run(reply)
    assert got.strip() == said and dropped == []


def test_the_first_sentence_reaches_the_synthesiser_before_the_second_is_written():
    """The voice's tokenizer hands a sentence to the synthesiser only once text follows it. Holding the
    whole second sentence for judgement held the first audio until the model had finished: 378 ms
    became 847 ms with a paced token stream."""
    from voiceops_runtime.speech_tuning import ClauseTokenizer

    events: list[str] = []
    text = "We are open until 8 tonight. We also open on Sunday mornings from ten."
    tokens = _tokens(text, 4)

    async def model():
        for i, t in enumerate(tokens):
            events.append(f"sent:{i}")
            yield t

    async def go():
        voice = ClauseTokenizer(min_len=worker.TTS_CLAUSE_MIN, max_len=worker.TTS_CLAUSE_MAX).stream()

        async def synthesiser():
            async for ev in voice:
                events.append(f"tts:{ev.token}")

        reader = asyncio.create_task(synthesiser())
        async for c in worker._drop_trailing_closer(model(), []):
            voice.push_text(c)
            await asyncio.sleep(0)          # the synthesiser takes whatever the tokenizer released
        voice.end_input()
        await reader
    asyncio.run(go())
    first = next(i for i, e in enumerate(events) if e.startswith("tts:"))
    assert events[first] == "tts:We are open until 8 tonight. "
    assert first < events.index(f"sent:{tokens.index(' Sun')}"), "within the second sentence's first words"


def test_a_second_sentence_that_opens_like_a_closer_is_still_held_and_judged():
    said, dropped = _run("Yes, we have it. Would you like to know more about it?", size=1)
    assert said.strip() == "Yes, we have it." and dropped == ["Would you like to know more about it?"]
    said, dropped = _run("Yes. So, do you want more details?", size=2)
    assert said.strip() == "Yes." and dropped == ["So, do you want more details?"]


def test_a_one_sentence_reply_streams_whole():
    said, dropped = _run("We are open on Sundays from 10 to 2.", size=5)
    assert said == "We are open on Sundays from 10 to 2." and dropped == []


@pytest.mark.parametrize(("reply", "said", "offer"), [
    # The offer spliced onto the second sentence, whose opening ("If you are") is held for judgement.
    ("Yes. If you are above 60, the premium is about 30 percent higher, would you like more details?",
     "Yes. If you are above 60, the premium is about 30 percent higher.", "would you like more details?"),
    # ... and onto the third, which is never released early.
    ("Sure. The Gold plan covers dental. We are open Monday to Saturday from 10 to 7, would you like more "
     "details about our services?",
     "Sure. The Gold plan covers dental. We are open Monday to Saturday from 10 to 7.",
     "would you like more details about our services?"),
    ("जी। गोल्ड प्लान में डेंटल कवर है। हमारा ऑफिस सुबह 10 से शाम 7 बजे तक खुला रहता है, क्या आप और जानकारी चाहते हैं?",
     "जी। गोल्ड प्लान में डेंटल कवर है। हमारा ऑफिस सुबह 10 से शाम 7 बजे तक खुला रहता है।",
     "क्या आप और जानकारी चाहते हैं?"),
    ("जी। क्या आपको पता है, हमारा ऑफिस सुबह 10 बजे खुलता है, क्या आप और जानकारी चाहते हैं?",
     "जी। क्या आपको पता है, हमारा ऑफिस सुबह 10 बजे खुलता है।", "क्या आप और जानकारी चाहते हैं?"),
    ("సరే. మీకు Gold plan లో dental cover 50,000 వరకు ఉంటుంది, ఇంకా వివరాలు కావాలా?",
     "సరే. మీకు Gold plan లో dental cover 50,000 వరకు ఉంటుంది.", "ఇంకా వివరాలు కావాలా?"),
    ("సరే. మా దగ్గర మూడు ప్లాన్లు ఉన్నాయి. మీకు Gold plan లో dental cover 50,000 వరకు ఉంటుంది, ఇంకా వివరాలు కావాలా?",
     "సరే. మా దగ్గర మూడు ప్లాన్లు ఉన్నాయి. మీకు Gold plan లో dental cover 50,000 వరకు ఉంటుంది.",
     "ఇంకా వివరాలు కావాలా?"),
    # A sentence end with no space after it is a boundary too.
    ("जी। हमारे पास दो प्लान हैं। हमारी OPD सुबह 10 बजे से शाम 7 बजे तक खुली है।क्या आप और जानकारी चाहते हैं?",
     "जी। हमारे पास दो प्लान हैं। हमारी OPD सुबह 10 बजे से शाम 7 बजे तक खुली है।", "क्या आप और जानकारी चाहते हैं?"),
    # A stock closer spliced onto the answer goes the same way.
    ("The sofa is 32,999 rupees. It comes in grey. We deliver across Hyderabad, is there anything else I can help "
     "you with?", "The sofa is 32,999 rupees. It comes in grey. We deliver across Hyderabad.",
     "is there anything else I can help you with?"),
])
def test_an_offer_spliced_onto_the_answer_drops_only_the_offer(reply, said, offer):
    """The whole last sentence was dropped, and the caller heard only "Yes." (review, 2026-09-25)."""
    got, dropped = _run(reply)
    assert got.strip() == said and dropped == [offer]


@pytest.mark.parametrize(("reply", "said"), [
    ("We have recliners. Sure, would you like more details?", "We have recliners."),
    ("Yes, we do. Would you like more details, sir?", "Yes, we do."),
])
def test_an_offer_with_nothing_before_it_is_dropped_whole(reply, said):
    got, dropped = _run(reply)
    assert got.strip() == said and dropped == [reply[len(said):].strip()]


@pytest.mark.parametrize("reply", [
    "Sure. We have three plans. Silver, Gold and Platinum. Which plan would you like?",
    "जी। हमारे पास तीन प्लान हैं। सिल्वर, गोल्ड और प्लैटिनम। आपको कौन सा प्लान चाहिए?",
    "ठीक है। हमारे पास तीन प्लान हैं। सिल्वर, गोल्ड और प्लैटिनम। आपको कौन सा प्लान चाहिए?",
])
def test_a_short_acknowledgement_is_not_a_sentence_in_any_language(reply):
    """"Sure." was a fragment and "जी।" a sentence, so only the Hindi reply lost its question."""
    said, dropped = _run(reply)
    assert said == reply and dropped == []


@pytest.mark.parametrize(("reply", "said"), [
    ("We have sofas. We have beds. We have tables. We have chairs. Which one would you like?",
     "We have sofas. We have beds. We have tables. Which one would you like?"),
    ("మా దగ్గర Silver, Gold, Platinum Health Plans ఉన్నాయి. Premiums మీ వయసు మీద ఆధారపడతాయి. మీరు ముందు quotation "
     "అడిగి తెలుసుకోండి. మీకు ఏ plan గురించి details కావాలి?",
     "మా దగ్గర Silver, Gold, Platinum Health Plans ఉన్నాయి. Premiums మీ వయసు మీద ఆధారపడతాయి. మీరు ముందు quotation "
     "అడిగి తెలుసుకోండి. మీకు ఏ plan గురించి details కావాలి?"),
])
def test_the_cap_never_cuts_the_question_the_caller_must_answer(reply, said):
    """Cut, the engine put a callback offer in its place (review, 2026-09-25)."""
    got, dropped = _run(reply)
    assert got.strip() == said and dropped == []


@pytest.mark.parametrize(("reply", "dropped_closer"), [
    ("Premiums depend on age. Cover starts at 3 lakh. Please ask for a quotation first. Which plan are you "
     "interested in? Is there anything else I can help you with?", ["Is there anything else I can help you with?"]),
    ("Premiums depend on age. Cover starts at 3 lakh. Please ask for a quotation first. Which plan are you "
     "interested in? We also have a family floater.", []),
])
def test_the_cap_keeps_a_question_even_when_something_follows_it(reply, dropped_closer):
    said, dropped = _run(reply)
    assert said.strip() == ("Premiums depend on age. Cover starts at 3 lakh. Please ask for a quotation first. "
                            "Which plan are you interested in?")
    assert dropped == dropped_closer


@pytest.mark.parametrize(("reply", "closer"), [
    ("One is here. Two is here. Three is here. Four is here. Anything else?", "Anything else?"),
    ("One is here. Two is here. Three is here. Four is here, would you like more details?",
     "would you like more details?"),
])
def test_past_the_cap_a_closer_is_still_dropped_and_reported(reply, closer):
    said, dropped = _run(reply)
    assert said.strip() == "One is here. Two is here. Three is here." and dropped == [closer]


@pytest.mark.parametrize("reply", [
    "గోల్డ్ ప్లాన్ ఫ్యామిలీ ఫ్లోటర్ గా కూడా వస్తుంది. మీకు ఇంకా ఎంత మంది సభ్యులను కవర్ చేయాలి?",
    "गोल्ड प्लान फैमिली फ्लोटर में भी आता है। क्या आपको कुछ और सदस्यों को भी जोड़ना है?",
    "The Gold plan also comes as a family floater. Let me know if you want to add your parents to it.",
    "We have it in grey and blue. Can I help you book a visit for Saturday, or something else?",
])
def test_a_content_question_that_starts_like_a_closer_is_said(reply):
    """Live for the first time through this guard, the closer patterns dropped these (review, 2026-09-25)."""
    said, dropped = _run(reply)
    assert said == reply and dropped == []


@pytest.mark.parametrize("closer", [
    "Is there anything else I can help you with? 😊",
    "**Is there anything else I can help you with?**",
])
def test_a_closer_with_an_emoji_or_emphasis_is_still_dropped(closer):
    said, dropped = _spoken(_tokens("Sure, we deliver across Hyderabad. " + closer))
    assert said.strip() == "Sure, we deliver across Hyderabad."
    assert dropped == ["Is there anything else I can help you with?"]


TOOL_MARKUP = "<tool_call>lookup_clinic_info\n<arg_key>query</arg_key>\n<arg_value>Ravi root canal</arg_value>"


@pytest.mark.parametrize("pieces", [
    # Token by token, the way the model streams it.
    ["Sure", ",", " let", " me", " check", " that", " for", " you", ".", "\n", "<", "tool", "_call", ">", "lookup",
     "_clinic", "_info", "\n", "<", "arg", "_key", ">", "query", "</", "arg", "_key", ">", "\n", "<", "arg",
     "_value", ">", "Ravi", " root", " canal", "</", "arg", "_value", ">"],
    # A whole tag per chunk: the tags went, and the tool's name and arguments were read out.
    ["Sure, let me check that for you.", "\n", "<tool_call>", "lookup_clinic_info", "\n", "<arg_key>", "query",
     "</arg_key>", "\n", "<arg_value>", "Ravi root canal", "</arg_value>"],
    # All of it in one chunk.
    ["Sure, let me check that for you.\n" + TOOL_MARKUP],
])
def test_tool_markup_after_the_hold_ends_the_reply_where_it_begins(pieces):
    said, dropped = _spoken(pieces)
    assert said == "Sure, let me check that for you.\n" and dropped == []


def test_markup_before_anything_speakable_becomes_the_fallback():
    said, _ = _spoken(["<", "tool", "_call", ">", "lookup", "_clinic", "_info"], fallback="Let me note that.")
    assert said == "Let me note that."


@pytest.mark.parametrize(("pieces", "said"), [
    (["We are open until 7 PM on ", "<", "b", ">", "weekdays", "</", "b", ">", "."],
     "We are open until 7 PM on weekdays."),
    (["The price is under 5 ", "<", " 10 lakh", " for this plan."], "The price is under 5 < 10 lakh for this plan."),
    (["We deliver across Hyderabad ", "🚚", ". The **Comfort** sofa ships free."],
     "We deliver across Hyderabad . The Comfort sofa ships free."),
])
def test_prose_around_a_tag_a_sign_or_an_emoji_is_spoken(pieces, said):
    got, _ = _spoken(pieces)
    assert got == said


def test_the_model_is_told_not_to_offer_details_or_interview_the_caller():
    from voiceops_runtime.worker import AGENT_INSTRUCTIONS

    assert "Never ask whether the caller wants more details" in AGENT_INSTRUCTIONS
    assert "Do not interview the caller" in AGENT_INSTRUCTIONS
    assert "clinic" not in AGENT_INSTRUCTIONS, "one set of instructions for every kind of business"


def test_the_task_state_carries_what_the_caller_has_told_us():
    from voiceops_runtime.conversation.engine import TaskState

    st = TaskState()
    st.caller_said = ["I finished my B.Tech in 2025", "my CGPA is 6.6"]
    summary = st.summary("te-IN")
    assert "never ask for these again" in summary
    assert "B.Tech in 2025" in summary and "CGPA is 6.6" in summary
