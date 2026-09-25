"""The voice must follow the words, or numbers come out in the wrong language.

From a real call: the agent answered "The price is 32,999 rupees" while the voice was still set to
Hindi, and the caller heard an English sentence with a Hindi number in it - twice asking for the
number in English and twice not getting it.
"""
from __future__ import annotations

from voiceops_runtime.script_language import language_of_text

HINDI_REPLY = "Comfort 3-Seater Sofa का प्राइस 32,999 रुपये है।"
ENGLISH_REPLY = "The Comfort 3-Seater Sofa is priced at 32,999 rupees."
TELUGU_REPLY = "మా క్లినిక్ ఉదయం 10 గంటలకు తెరుస్తుంది."


def test_an_english_sentence_is_spoken_in_english():
    """The bug the caller actually hit: this must not be synthesised by a Hindi voice."""
    assert language_of_text(ENGLISH_REPLY, default="hi-IN") == "en-IN"


def test_a_hindi_reply_stays_hindi_even_though_it_quotes_english_product_names():
    assert language_of_text(HINDI_REPLY, default="en-IN") == "hi-IN"


def test_telugu_is_recognised():
    assert language_of_text(TELUGU_REPLY, default="en-IN") == "te-IN"


def test_a_mostly_english_line_with_one_indic_word_does_not_flip():
    assert language_of_text("Our showroom is open from 10 AM, ठीक है?", default="en-IN") == "en-IN"


def test_a_line_with_no_letters_keeps_the_configured_voice():
    """"32,999" alone carries no script: guessing here would be worse than staying put."""
    assert language_of_text("32,999", default="hi-IN") == "hi-IN"
    assert language_of_text("", default="te-IN") == "te-IN"
    assert language_of_text("   ...  ", default="hi-IN") == "hi-IN"


def test_digits_and_currency_never_decide_the_language():
    assert language_of_text("₹32,999 है।", default="en-IN") == "hi-IN"
    assert language_of_text("It costs ₹32,999.", default="hi-IN") == "en-IN"


def test_the_greeting_of_each_language_is_classified_as_itself():
    assert language_of_text("नमस्ते, मैं UrbanNest Furniture की AI असिस्टेंट हूँ।") == "hi-IN"
    assert language_of_text("Hi, this is the clinic's AI assistant.") == "en-IN"


def test_an_engine_line_with_english_names_keeps_its_telugu_voice():
    """"మేము health insurance, motor insurance ... అందిస్తాము" was voiced in English: by letter count
    it is mostly Latin."""
    from voiceops_runtime.script_language import voice_language

    line = ("మేము health insurance, motor insurance, travel insurance మరియు term life insurance అందిస్తాము. "
            "వీటిలో దేని గురించి తెలుసుకోవాలనుకుంటున్నారు?")
    assert voice_language(line, "te-IN") == "te-IN"
    assert voice_language("Comfort 3-Seater Sofa की कीमत 32,999 रुपये है", "hi-IN") == "hi-IN"
    assert voice_language("We offer health insurance.", "te-IN") == "en-IN"
    assert voice_language("32,999", "te-IN") == "te-IN"
