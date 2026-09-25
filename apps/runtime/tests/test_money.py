"""Money must be said in the language of the sentence carrying it.

From real Telugu calls: the model writes prices the way India writes them down - "INR 5 లక్షల",
"Rs. 29,999" - and a single voice then reads the amount in Telugu and the currency in English.
The caller hears the agent switch language halfway through a price.
"""
from __future__ import annotations

import pytest

from voiceops_runtime.money import localise_currency

TE, HI, EN = "te-IN", "hi-IN", "en-IN"


@pytest.mark.parametrize("text,language,expected", [
    # Straight from the transcripts.
    ("ఇవి INR 5 లక్షల వరకు coverage ఇస్తాయి.", TE, "ఇవి 5 లక్షల రూపాయలు వరకు coverage ఇస్తాయి."),
    ("Nordic Queen Bed ధర Rs. 29,999 మాత్రమే.", TE, "Nordic Queen Bed ధర 29,999 రూపాయలు మాత్రమే."),
    ("कवरेज INR 5 लाख तक है।", HI, "कवरेज 5 लाख रुपये तक है।"),
    ("दाम ₹32,999 है।", HI, "दाम 32,999 रुपये है।"),
])
def test_the_currency_is_said_in_the_sentences_language(text, language, expected):
    assert localise_currency(text, language) == expected


def test_a_scale_word_stays_attached_to_its_amount():
    """"5 లక్షల" is one quantity; splitting it gives "5 రూపాయలు లక్షల", which is nonsense."""
    assert localise_currency("INR 5 లక్షల", TE) == "5 లక్షల రూపాయలు"
    assert localise_currency("INR 2 కోట్ల", TE) == "2 కోట్ల రూపాయలు"
    assert localise_currency("INR 5 लाख", HI) == "5 लाख रुपये"


def test_the_full_stop_that_ends_a_sentence_is_not_eaten():
    """A greedy number match produced "It costs 1,200. rupees"."""
    assert localise_currency("It costs ₹1,200.", EN) == "It costs 1,200 rupees."
    assert localise_currency("The fee is ₹400.50 today.", EN) == "The fee is 400.50 rupees today."


def test_english_written_rupees_inside_an_indic_sentence_is_translated():
    assert "రూపాయలు" in localise_currency("ధర 500 rupees.", TE)
    # ...but left alone in an English sentence, where it is already right.
    assert localise_currency("The consultation costs 400 rupees.", EN) == \
        "The consultation costs 400 rupees."


def test_a_bare_marker_with_no_amount_is_still_translated():
    assert localise_currency("prices are in INR", TE).endswith("రూపాయలు")


def test_text_that_is_already_correct_is_left_exactly_alone():
    for text, lang in (("దాని ధర 29,999 రూపాయలు.", TE), ("दाम 32,999 रुपये है।", HI),
                       ("It costs 1,200.", EN), ("మీ పేరు చెప్పగలరా?", TE), ("", EN)):
        assert localise_currency(text, lang) == text


def test_applying_it_twice_changes_nothing():
    """It runs per streamed piece, so a line can meet it more than once."""
    for text, lang in (("ధర INR 5 లక్షల", TE), ("दाम ₹32,999 है।", HI), ("costs ₹400", EN)):
        once = localise_currency(text, lang)
        assert localise_currency(once, lang) == once


def test_an_unknown_language_is_left_alone_rather_than_guessed():
    assert localise_currency("It costs ₹500.", "ta-IN") == "It costs ₹500."


def test_a_phone_number_is_not_mistaken_for_money():
    """Ten digits with no currency marker are a phone number, not a price."""
    assert localise_currency("మీ నంబర్ 9848012345, కరెక్టా?", TE) == "మీ నంబర్ 9848012345, కరెక్టా?"


# --- streamed piece by piece -------------------------------------------------
# Synthesis is fed clause by clause, so a price routinely straddles two pieces. A real Telugu call
# produced "ధర రూపాయలు32,999": the currency word in front of its amount, with the space gone.

def _stream(pieces, language):
    """Exactly what the worker does: carry a dangling marker into the next piece, then flush."""
    from voiceops_runtime.money import split_trailing_marker

    out, pending = [], ""
    for piece in pieces:
        head, pending = split_trailing_marker(pending + piece)
        out.append(localise_currency(head, language))
    if pending:
        out.append(localise_currency(pending, language))
    return "".join(out)


def test_a_price_split_across_pieces_is_put_back_together():
    assert _stream(["Comfort Sofa ధర ", "INR", " 32,999."], TE) == "Comfort Sofa ధర 32,999 రూపాయలు."


def test_the_spaces_between_pieces_survive():
    """Stripping each piece ran the words together: "Sofaధర", "రూపాయలుఅవుతుంది"."""
    assert _stream(["Nordic Queen Bed ", "ధర ", "Rs. 29,999", " మాత్రమే."], TE) == \
        "Nordic Queen Bed ధర 29,999 రూపాయలు మాత్రమే."


def test_a_marker_left_at_the_very_end_is_still_said():
    """Held back for an amount that never arrives - it must not vanish."""
    assert "రూపాయలు" in _stream(["ధర ", "INR"], TE)


def test_streaming_matches_the_whole_line_at_once():
    for pieces, lang in (
        (["ఇవి ", "INR 5 లక్షల ", "వరకు."], TE),
        (["दाम ", "₹32,999", " है।"], HI),
        (["It costs ", "₹1,200."], EN),
    ):
        assert _stream(pieces, lang) == localise_currency("".join(pieces), lang)


def test_an_amount_split_mid_number_is_put_back_together():
    """From a live Telugu call: "32,99" and "9" arrived in different pieces and the currency word
    landed inside the number - "ధర 32,99 రూపాయలు9"."""
    assert _stream(["Comfort Sofa ధర INR 32,99", "9. మీకు ఇంకేమైనా?"], TE) == \
        "Comfort Sofa ధర 32,999 రూపాయలు. మీకు ఇంకేమైనా?"


def test_a_number_that_is_not_money_is_still_reassembled_untouched():
    """Holding back an unfinished number must not change one that was never a price."""
    assert _stream(["మీ నంబర్ 98480", "12345, కరెక్టా?"], TE) == "మీ నంబర్ 9848012345, కరెక్టా?"


def test_a_finished_amount_is_not_held_back():
    """Ending in a full stop means the number is complete; holding it would reorder the reply."""
    from voiceops_runtime.money import split_trailing_marker

    assert split_trailing_marker("ధర 29,999.") == ("ధర 29,999.", "")
    assert split_trailing_marker("ధర 29,999") == ("ధర ", "29,999")
