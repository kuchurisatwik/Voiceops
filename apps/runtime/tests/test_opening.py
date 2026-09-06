"""Opening language: disclosure, greeting and model instruction follow the configured language."""
from __future__ import annotations

from voiceops_runtime.opening import (
    DISCLOSURE,
    QUESTION,
    language_instruction,
    normalize_language,
    opening_line,
)


def test_language_tags_from_config_and_stt_normalize_to_the_voice_tag():
    assert normalize_language("te-IN") == "te-IN" and normalize_language("te") == "te-IN"
    assert normalize_language("hi") == "hi-IN" and normalize_language("HI-in") == "hi-IN"
    assert normalize_language("en") == "en-IN" and normalize_language("en-IN") == "en-IN"
    assert normalize_language(None) == "en-IN" and normalize_language("fr") == "en-IN"
    assert normalize_language("", default="te-IN") == "te-IN"


def test_opening_is_disclosure_plus_greeting_in_the_configured_language():
    telugu = opening_line("te-IN")
    assert telugu.startswith(DISCLOSURE["te-IN"]) and telugu.endswith(QUESTION["te-IN"])
    assert "నమస్కారం" in telugu  # native script, not romanised
    custom = opening_line("te", "అపెక్స్ డెంటల్‌కి స్వాగతం!")
    assert custom == DISCLOSURE["te-IN"] + " అపెక్స్ డెంటల్‌కి స్వాగతం!"
    assert opening_line("en-IN", "   ") == DISCLOSURE["en-IN"] + " " + QUESTION["en-IN"]
    assert "record" in opening_line("en-IN").lower()  # compliance sentence always present


def test_language_instruction_names_the_language():
    assert "Start the conversation in Telugu" in language_instruction("te")
    assert "reply in the caller's language" in language_instruction("te")
    assert "Hindi" in language_instruction("hi-IN") and "English" in language_instruction(None)


def test_opening_names_the_business_when_known():
    line = opening_line("en-IN", business_name="Biryani House")
    assert line == "Hi, this is Biryani House's AI assistant on a recorded line. How can I help?"
    assert opening_line("te-IN", business_name="Biryani House").startswith("నమస్కారం, నేను Biryani House AI")
    assert "clinic" in opening_line("en-IN", business_name="  ").lower()  # blank name -> generic line
