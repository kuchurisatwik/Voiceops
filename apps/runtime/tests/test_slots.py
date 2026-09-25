"""Deterministic slot extraction (dates, times, phones, services, yes/no, names, booking ids).

Coverage: Indian English, Hindi (Devanagari + romanised) and Telugu (script + romanised),
including code switching and numbers as digits or words.
"""
import datetime

import pytest

from voiceops_runtime.conversation import slots as S

TODAY = datetime.date(2026, 9, 5)  # a Saturday
CATALOGUE = [
    "Teeth Cleaning", "Root Canal Treatment", "Dental Filling", "Braces Consultation", "Dental Implant",
    "General Checkup",
]


def _value(hit):
    return None if hit is None else hit.value


# --- Dates ------------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    # today / tomorrow / day after in three languages, both scripts
    ("today", "2026-09-05"), ("tomorrow", "2026-09-06"), ("day after tomorrow", "2026-09-07"),
    ("aaj", "2026-09-05"), ("kal", "2026-09-06"), ("parso", "2026-09-07"),
    ("आज", "2026-09-05"), ("कल", "2026-09-06"), ("परसों", "2026-09-07"),
    ("ee roju", "2026-09-05"), ("repu", "2026-09-06"), ("ellundi", "2026-09-07"),
    ("ఈరోజు", "2026-09-05"), ("రేపు", "2026-09-06"), ("ఎల్లుండి", "2026-09-07"),
    # weekdays -> next occurrence; "next"/"is" prefixes make no difference; same weekday means next week
    ("monday", "2026-09-07"), ("next Monday", "2026-09-07"), ("is somvar", "2026-09-07"),
    ("saturday", "2026-09-12"), ("friday", "2026-09-11"), ("सोमवार", "2026-09-07"), ("शुक्रवार", "2026-09-11"),
    ("సోమవారం", "2026-09-07"), ("somavaram", "2026-09-07"),
    # explicit dates
    ("5th September", "2026-09-05"), ("5 Sept", "2026-09-05"), ("05/09", "2026-09-05"),
    ("September 5th", "2026-09-05"), ("05/09/2026", "2026-09-05"), ("5 september 2026", "2026-09-05"),
    # day of the month: this month if still ahead, else next month
    ("5 tareekh", "2026-09-05"), ("3 tareekh", "2026-10-03"), ("पाँच तारीख", "2026-09-05"), ("5వ తేదీ", "2026-09-05"),
    # relative
    ("in 2 days", "2026-09-07"), ("2 din baad", "2026-09-07"), ("రెండు రోజుల తర్వాత", "2026-09-07"),
    ("next week", "2026-09-12"),
    # never in the past: rolls to next year
    ("1 september", "2027-09-01"),
    # the last relative mention wins (self-correction)
    ("kal nahi parso", "2026-09-07"),
    # embedded in a longer utterance
    ("kal shaam 4 baje aana hai", "2026-09-06"),
])
def test_extract_date(text, expected):
    hit = S.extract_date(text, today=TODAY)
    assert hit is not None and hit.slot == "date"
    assert hit.value == expected


@pytest.mark.parametrize("text", ["4 pm", "98480 12345", "hello", "cleaning please"])
def test_extract_date_ignores_non_dates(text):
    assert S.extract_date(text, today=TODAY) is None


def test_extract_date_raw_quotes_the_caller():
    hit = S.extract_date("I can come कल शाम", today=TODAY)
    assert hit.raw == "कल"


# --- Times ------------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    ("4 pm", "16:00"), ("4 PM", "16:00"), ("4:30pm", "16:30"), ("16:00", "16:00"), ("4 o'clock", "16:00"),
    ("4:30 in the evening", "16:30"), ("half past four", "16:30"), ("quarter to 5", "16:45"),
    ("4 in the morning", "04:00"),
    # Hindi
    ("shaam 4 baje", "16:00"), ("subah 10 baje", "10:00"), ("dopahar 2", "14:00"), ("raat 8", "20:00"),
    ("सुबह दस बजे", "10:00"), ("कल शाम चार बजे", "16:00"), ("saade chaar", "16:30"),
    # Telugu
    ("శాయంత్రం 4 గంటలకు", "16:00"), ("sayantram 4", "16:00"), ("udayam 10", "10:00"), ("ఉదయం పది", "10:00"),
    ("repu evening 4 ki", "16:00"), ("nalugunnara", "16:30"),
    # no period word: clinic hours (1-7 PM, 8-12 AM)
    ("4 baje", "16:00"), ("10 baje", "10:00"), ("8 ki", "08:00"), ("tomorrow at 4", "16:00"),
])
def test_extract_time(text, expected):
    hit = S.extract_time(text)
    assert hit is not None and hit.slot == "time"
    assert hit.value == expected


@pytest.mark.parametrize("text", ["4", "5 tareekh", "98480 12345", "at 5th", "tomorrow"])
def test_extract_time_needs_a_time_phrase(text):
    assert S.extract_time(text) is None


@pytest.mark.parametrize(("text", "expected"), [("4", "16:00"), ("10", "10:00"), ("8", "08:00"), ("12", "12:00")])
def test_bare_hour_when_expecting_time(text, expected):
    hits = S.extract_all(text, today=TODAY, expecting="time")
    assert hits["time"].value == expected
    assert hits["time"].confidence < 0.8  # a guess, not a stated time


# --- Phone numbers ----------------------------------------------------------

@pytest.mark.parametrize("text", [
    "98480 12345", "9848012345", "98480-12345", "+91 98480 12345", "91 98480 12345", "0 98480 12345",
    "my number is 98480 12345",
    "nine eight four eight zero one two three four five",
    "nau aath chaar aath shunya ek do teen chaar paanch",
    "नौ आठ चार आठ शून्य एक दो तीन चार पांच",
    "tommidi enimidi nalugu enimidi sunna okati rendu moodu nalugu aidu",
    "తొమ్మిది ఎనిమిది నాలుగు ఎనిమిది సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు",
    "98480 one two three four five",
])
def test_extract_phone_normalises_to_ten_digits(text):
    hit = S.extract_phone(text)
    assert hit is not None and hit.slot == "phone_number"
    assert hit.value == "9848012345"


def test_extract_phone_double_and_triple():
    assert _value(S.extract_phone("double nine four eight zero one two three four five")) == "9948012345"
    assert _value(S.extract_phone("triple nine 80 12345")) == "9998012345"


@pytest.mark.parametrize("text", ["nine eight four eight zero", "98480", "call me tomorrow at 4", ""])
def test_extract_phone_rejects_short_numbers(text):
    assert S.extract_phone(text) is None


def test_extract_phone_confidence_prefers_mobile_prefixes():
    assert S.extract_phone("98480 12345").confidence > S.extract_phone("12345 67890").confidence


@pytest.mark.parametrize(("text", "expected"), [
    ("nine eight four", "984"), ("nau aath chaar", "984"), ("नौ आठ चार", "984"),
    ("tommidi enimidi nalugu", "984"), ("తొమ్మిది ఎనిమిది నాలుగు", "984"),
    ("double nine", "99"), ("my number is 98480 12345", "9848012345"), ("hello there", ""),
])
def test_digits_from_words(text, expected):
    assert S.digits_from_words(text) == expected


# --- Services ---------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    ("teeth cleaning please", "Teeth Cleaning"), ("cleaning", "Teeth Cleaning"), ("scaling", "Teeth Cleaning"),
    ("safai karwani hai", "Teeth Cleaning"),
    ("root canal", "Root Canal Treatment"), ("I need an RCT", "Root Canal Treatment"),
    ("filling", "Dental Filling"), ("braces", "Braces Consultation"), ("implant", "Dental Implant"),
    ("checkup", "General Checkup"), ("consultation", "General Checkup"), ("general check", "General Checkup"),
    ("dant dard hai", "General Checkup"), ("दांत में दर्द है", "General Checkup"), ("pannu noppi", "General Checkup"),
    ("जांच", "General Checkup"),
])
def test_extract_service(text, expected):
    hit = S.extract_service(text, CATALOGUE)
    assert hit is not None and hit.slot == "service"
    assert hit.value == expected


def test_extract_service_verbatim_entry_scores_highest():
    verbatim = S.extract_service("teeth cleaning", CATALOGUE).confidence
    assert verbatim > S.extract_service("scaling", CATALOGUE).confidence


def test_extract_service_none_when_nothing_matches():
    assert S.extract_service("hello", CATALOGUE) is None
    assert S.extract_service("cleaning", []) is None


# --- Yes / no ---------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "yes", "yeah", "ok", "okay", "sure", "correct",
    "haan", "haanji", "ji", "theek hai", "हाँ", "ठीक है",
    "avunu", "sare", "ఔను", "సరే",
    "yes I want to cancel", "haan ji", "no problem",
])
def test_extract_yes_no_yes(text):
    hit = S.extract_yes_no(text)
    assert hit is not None and hit.slot == "yes_no"
    assert hit.value == "yes"


@pytest.mark.parametrize("text", [
    "no", "nahi", "nahin", "mat", "नहीं", "kaadu", "ledu", "వద్దు", "కాదు", "ji nahi", "nahi chahiye", "no thanks",
])
def test_extract_yes_no_no(text):
    hit = S.extract_yes_no(text)
    assert hit is not None
    assert hit.value == "no"


def test_extract_yes_no_polite_no_is_confident():
    assert S.extract_yes_no("ji nahi").confidence > 0.8


@pytest.mark.parametrize("text", ["tomorrow", "right now", "doctor ji kal aana hai", "4 pm"])
def test_extract_yes_no_none_when_no_marker(text):
    assert S.extract_yes_no(text) is None


def test_extract_yes_no_mixed_markers_lower_confidence():
    hit = S.extract_yes_no("ok no")
    assert hit.value == "yes" and hit.confidence <= 0.6


# --- Names ------------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    ("my name is Ravi Kumar", "Ravi Kumar"), ("this is Priya", "Priya"), ("I am Ravi", "Ravi"),
    ("naa peru Ravi", "Ravi"), ("nenu Ravi", "Ravi"), ("mera naam Ravi hai", "Ravi"),
    ("main Ravi bol raha hoon", "Ravi"), ("నా పేరు రవి", "రవి"), ("मेरा नाम रवि है", "रवि"),
    ("my name is ravi, I want a cleaning", "Ravi"), ("this is Dr Priya", "Priya"), ("I am ravi", "Ravi"),
    ("Ravi", "Ravi"), ("Ravi Kumar", "Ravi Kumar"),
    # a capitalised proper noun inside a longer utterance
    ("root canal tomorrow 5 pm, Ravi, 9848012345", "Ravi"), ("tomorrow at 4, Priya Sharma", "Priya Sharma"),
])
def test_extract_name(text, expected):
    hit = S.extract_name(text)
    assert hit is not None and hit.slot == "customer_name"
    assert hit.value == expected


@pytest.mark.parametrize("text", [
    "yes", "tomorrow", "Tomorrow", "4", "ravi", "Root Canal", "main kal aaunga", "I am calling to book",
    "it's for my daughter", "I'm interested in braces, can someone call me back", "this is regarding my booking",
    "please take a message", "I want to see Dr Sharma tomorrow",
])
def test_extract_name_rejects_non_names(text):
    assert S.extract_name(text) is None


def test_bare_name_when_expecting_customer_name():
    hits = S.extract_all("ravi", today=TODAY, expecting="customer_name")
    assert hits["customer_name"].value == "Ravi"
    assert "customer_name" not in S.extract_all("yes", today=TODAY, expecting="customer_name")
    assert "customer_name" not in S.extract_all("4", today=TODAY, expecting="customer_name")
    assert "customer_name" not in S.extract_all("tomorrow", today=TODAY, expecting="customer_name")


# --- Booking ids ------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    ("bkg_1a2b3c4d", "bkg_1a2b3c4d"), ("bkg 1a2b3c4d", "bkg_1a2b3c4d"),
    ("cancel booking BKG 1A2B 3C4D please", "bkg_1a2b3c4d"), ("b k g 1 a 2 b 3 c 4 d", "bkg_1a2b3c4d"),
    ("bkg_1a2b3c4d5e6f cancel", "bkg_1a2b3c4d5e6f"), ("reschedule bkg_001 to Monday", "bkg_001"),
])
def test_extract_booking_id(text, expected):
    hit = S.extract_booking_id(text)
    assert hit is not None and hit.slot == "booking_id"
    assert hit.value == expected


def test_extract_booking_id_none():
    assert S.extract_booking_id("bkg") is None
    assert S.extract_booking_id("no booking") is None


# --- extract_all ------------------------------------------------------------

def test_extract_all_multi_slot_utterance():
    hits = S.extract_all("Tomorrow at 4 for a root canal, my number is 98480 12345", today=TODAY, catalogue=CATALOGUE)
    assert hits["date"].value == "2026-09-06"
    assert hits["time"].value == "16:00"
    assert hits["service"].value == "Root Canal Treatment"
    assert hits["phone_number"].value == "9848012345"
    assert set(hits) == {"date", "time", "service", "phone_number"}


def test_extract_all_comma_separated_answer():
    hits = S.extract_all("root canal tomorrow 5 pm, Ravi, 9848012345", today=TODAY, catalogue=CATALOGUE)
    assert {k: v.value for k, v in hits.items()} == {
        "date": "2026-09-06", "time": "17:00", "service": "Root Canal Treatment", "customer_name": "Ravi",
        "phone_number": "9848012345",
    }


def test_extract_all_code_switched_hindi():
    hits = S.extract_all("haan, kal shaam 4 baje cleaning ke liye", today=TODAY, catalogue=CATALOGUE)
    assert (hits["yes_no"].value, hits["date"].value, hits["time"].value) == ("yes", "2026-09-06", "16:00")
    assert hits["service"].value == "Teeth Cleaning"


def test_extract_all_code_switched_telugu():
    hits = S.extract_all("repu udayam 10 ki naa peru Ravi", today=TODAY, catalogue=CATALOGUE)
    assert (hits["date"].value, hits["time"].value, hits["customer_name"].value) == ("2026-09-06", "10:00", "Ravi")


def test_extract_all_expecting_boosts_confidence():
    plain = S.extract_all("tomorrow", today=TODAY)["date"].confidence
    boosted = S.extract_all("tomorrow", today=TODAY, expecting="date")["date"].confidence
    assert boosted > plain
    assert S.extract_all("5", today=TODAY, expecting="date")["date"].value == "2026-09-05"


def test_extract_all_capitalised_keyword_is_not_a_name():
    hits = S.extract_all("Tomorrow", today=TODAY)
    assert "customer_name" not in hits and hits["date"].value == "2026-09-06"


def test_extract_all_no_bare_answers_without_expecting():
    assert "time" not in S.extract_all("4", today=TODAY)
    assert "date" not in S.extract_all("5", today=TODAY)
    assert "customer_name" not in S.extract_all("ravi", today=TODAY)


def test_slot_hit_shape():
    hit = S.extract_time("kal shaam 4 baje")
    assert (hit.slot, hit.value) == ("time", "16:00")
    assert 0.0 <= hit.confidence <= 1.0
    assert hit.raw == "shaam 4 baje"


def test_english_digit_names_in_telugu_or_devanagari_script_are_digits():
    """Live call: "ఎయిట్ టూ ఫోర్ డబల్ సెవెన్ టూ వన్ ఫోర్ జీరో ఫోర్" is the caller's phone number."""
    from voiceops_runtime.conversation.slots import digits_from_words, extract_phone

    assert digits_from_words("ఎయిట్ టూ ఫోర్ డబల్ సెవెన్ టూ వన్ ఫోర్ జీరో ఫోర్", "te-IN") == "8247721404"
    hit = extract_phone("ఎయిట్ టూ ఫోర్ డబల్ సెవెన్ టూ వన్ ఫోర్ జీరో ఫోర్", language="te-IN")
    assert hit is not None and hit.value == "8247721404"
    assert digits_from_words("नाइन एट फोर एट ज़ीरो वन टू थ्री फोर फाइव", "hi-IN") == "9848012345"


def test_english_day_names_in_telugu_or_devanagari_script():
    """Live: the Telugu voice wrote "ఫ్రైడే రోజు" for "Friday", which must be next Friday."""
    import datetime

    from voiceops_runtime.conversation.slots import extract_date

    today = datetime.date(2026, 9, 5)  # Saturday
    assert extract_date("ఫ్రైడే రోజు.", today=today, language="te-IN").value == "2026-09-11"
    assert extract_date("फ्राइडे को", today=today, language="hi-IN").value == "2026-09-11"
    assert extract_date("టుమారో", today=today, language="te-IN").value == "2026-09-06"


def test_english_service_names_in_telugu_or_devanagari_script():
    """Live: the transcriber wrote "రూట్ కేస్ కనాల్" for "root canal"; it must still book a root canal."""
    from voiceops_runtime.conversation.slots import extract_service

    cat = ["root canal treatment", "teeth cleaning", "dental implants", "braces"]
    assert extract_service("నాకు రూట్ కేస్ కనాల్ అపాయింట్మెంట్", cat, language="te-IN").value == "root canal treatment"
    assert extract_service("క్లీనింగ్ కావాలి", cat, language="te-IN").value == "teeth cleaning"
    assert extract_service("मुझे रूट कनाल करवाना है", cat, language="hi-IN").value == "root canal treatment"
    assert extract_service("ఇంప్లాంట్స్ గురించి", cat, language="te-IN").value == "dental implants"


_DENTAL = ["general dentistry", "dental cleanings", "root canals", "dental implants", "braces"]


@pytest.mark.parametrize(("text", "service"), [
    ("general", "general dentistry"), ("general please", "general dentistry"),
    ("It's a dental clinic, so I want to Like it's general. service బాబు", "general dentistry"),
])
def test_one_word_that_names_exactly_one_service_answers_which_service(text, service):
    """Replayed console call: asked "which service?" four times; "general" was the answer."""
    hits = S.extract_all(text, today=None, catalogue=_DENTAL, language="en-IN", expecting="service")
    assert hits.get("service") is not None and hits["service"].value == service


@pytest.mark.parametrize(("text", "expecting"), [("dental", "service"), ("general", None),
                                                 ("a general question about fees", None)])
def test_a_generic_word_is_not_a_service_when_ambiguous_or_unasked(text, expecting):
    """"dental" names three services; "general" when nobody asked which service is just a word."""
    hits = S.extract_all(text, today=None, catalogue=_DENTAL, language="en-IN", expecting=expecting)
    assert "service" not in hits
