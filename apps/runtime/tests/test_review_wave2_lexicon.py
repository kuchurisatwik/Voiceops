"""The second review of the 2026-09-25 fixes (wave 2), lexicon side: every confirmed defect, as a rule.

A promise to call is a promise in any words and any language; a hold or a transfer claim is one too. "హా"
and "అలాగే" are yes. What a caller says instead of their name - wait, later, I told you, why, don't know,
a question - is never their name, and a name said with the number keeps the name. A product said in
Telugu or Hindi script is found by its own name, never by a word every product shares, a loanword that
only sounds like one, or a native word. "Once more" is not one o'clock. Paying in script is paying.
"""
from __future__ import annotations

import pytest

from tests.test_recent_calls import TODAY, consultancy, say
from voiceops_runtime.conversation import answer_quality as AQ
from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import promises as PR
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation import typed_slots as TS
from voiceops_runtime.conversation.goals import SlotSpec
from voiceops_runtime.conversation.loanwords import to_english


def _name(text: str, language: str = "en-IN", *, asked: bool = True) -> S.SlotHit | None:
    return S.extract_all(text, today=TODAY, language=language,
                         expecting="customer_name" if asked else None).get("customer_name")


def _service(text: str, catalogue: list[str], language: str = "hi-IN") -> str | None:
    hit = S.extract_all(text, today=TODAY, catalogue=catalogue, language=language).get("service")
    return None if hit is None else hit.value


# ---- promises -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Dr. Rao will call you back with your X-ray report today.", "A counsellor will call you back within one hour.",
    "You will get a callback from the clinic today.", "Please hold, I am connecting you to Dr. Rao now.",
    "Connecting you to our manager now.", "Please hold.",
    "मैं आपको डॉक्टर से कनेक्ट कर रही हूँ, कृपया लाइन पर बने रहिए", "हमारे डॉक्टर आपको कॉल करके बताएँगे।",
    "मैं आपको कॉल करूँगी।", "మిమ్మల్ని డాక్టర్ గారికి కనెక్ట్ చేస్తున్నాను, లైన్ లో ఉండండి",
    "మా డాక్టర్ మీకు కాల్ చేసి రిపోర్ట్స్ గురించి చెప్తారు.", "మేము మీకు కాల్ చేస్తాము.", "మేము మీకు తిరిగి కాల్ చేస్తాం.",
    "మేనేజర్ మీకు ఫోన్ చేసి చెప్తారు.", "త్వరలో కాల్ చేస్తారు.",
])
def test_a_call_or_a_transfer_promised_in_any_words_or_language_is_a_promise(sentence):
    assert PR.classify(sentence) == "promise"


@pytest.mark.parametrize("sentence", [
    "Order A101 will reach you in about 40 minutes", "You can call us any time", "I can't put you through right now",
    "I'm not able to transfer calls", "Please hold your receipt", "Please hold on while I check that.",
    "We will not call you without your consent.", "मैं आपको कनेक्ट नहीं कर सकती", "నేను కనెక్ట్ చేయలేను",
    "మీరు మాకు కాల్ చేస్తారు కదా.", "మా టీమ్ మీకు పూర్తి వివరాలతో కాల్ చేయగలదు.", "आप हमें कॉल करके बताइएगा।",
    "When will the doctor call me?",
])
def test_calls_the_caller_makes_deliveries_and_refusals_are_not_promises(sentence):
    assert PR.classify(sentence) != "promise"


# ---- yes --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["హా", "హా అండి", "హాండి", "అలాగే", "అలాగే అండి", "అలాగేనండి", "తప్పకుండా", "alage andi"])
def test_telugu_yes_words_are_a_yes(text):
    hit = S.extract_yes_no(text, language="te-IN")
    assert hit is not None and hit.value == "yes"


@pytest.mark.parametrize("text", ["హా?", "అలాగే నాకు ఇంకో డౌట్ ఉంది", "right?"])
def test_huh_and_also_are_not_a_yes(text):
    hit = S.extract_yes_no(text, language="te-IN")
    assert hit is None or hit.value != "yes"


# ---- names --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("language, text", [
    ("en-IN", "Wait."), ("en-IN", "Hold on."), ("en-IN", "maybe later"), ("en-IN", "Any discount?"),
    ("en-IN", "Moment please"), ("en-IN", "I will pay by UPI"),
    ("te-IN", "తర్వాత చెప్తా"), ("te-IN", "ఒక్క నిమిషం"), ("te-IN", "ఆగండి"), ("te-IN", "తెలీదు"), ("te-IN", "చెప్పను"),
    ("te-IN", "ఆలోచించి చెప్తా"), ("te-IN", "ఇంకా డిసైడ్ చేయలేదు"), ("te-IN", "వినిపిస్తుందా?"), ("te-IN", "ఎందుకండి"),
    ("te-IN", "హ్మ్"), ("te-IN", "ఇంకో ప్రశ్న"), ("te-IN", "నేను మళ్ళీ కాల్ చేస్తాను"), ("te-IN", "వద్దులే"),
    ("te-IN", "చెప్పాను కదా"), ("te-IN", "ఇంతకుముందే చెప్పాను"), ("te-IN", "చెప్పానుగా"), ("te-IN", "ఫీజు ఎంత?"),
    ("te-IN", "సురేష్ ఉన్నారా?"), ("te-IN", "హా"), ("te-IN", "అలాగే"),
    ("hi-IN", "रुकिए"), ("hi-IN", "हम्म"), ("hi-IN", "धन्यवाद"), ("hi-IN", "फिर से बोलिए?"), ("hi-IN", "रहने दीजिए"),
    ("hi-IN", "बाद में"), ("hi-IN", "सोच के बताऊँगा"), ("hi-IN", "मैंने बताया था"), ("hi-IN", "बता दिया ना"),
    ("hi-IN", "पहले बता दिया"), ("hi-IN", "मैंने बोला था"), ("hi-IN", "maine bataya tha"), ("hi-IN", "मैं बता चुका हूँ"),
    ("hi-IN", "किसलिए?"), ("hi-IN", "किस लिए"), ("hi-IN", "डिस्काउंट मिलेगा?"), ("hi-IN", "यूपीआई"),
])
def test_what_a_caller_says_instead_of_a_name_is_never_the_name(language, text):
    assert _name(text, language) is None


@pytest.mark.parametrize("language, text, name", [
    ("en-IN", "Ravi", "Ravi"), ("en-IN", "ravi", "Ravi"), ("en-IN", "Ravi Kumar", "Ravi Kumar"),
    ("en-IN", "Ravi?", "Ravi"),
    ("te-IN", "రవి కుమార్", "రవి కుమార్"), ("te-IN", "చందు", "చందు"), ("te-IN", "శ్రీను", "శ్రీను"), ("te-IN", "భాను", "భాను"),
    ("te-IN", "బిందు", "బిందు"), ("te-IN", "వేణు", "వేణు"), ("te-IN", "గీత అండి", "గీత"), ("te-IN", "సాయి కిరణ్", "సాయి కిరణ్"),
    ("hi-IN", "प्रिया", "प्रिया"), ("hi-IN", "गंगा", "गंगा"), ("hi-IN", "राजू", "राजू"), ("hi-IN", "अमित शर्मा", "अमित शर्मा"),
])
def test_real_names_are_still_names_when_asked_for(language, text, name):
    hit = _name(text, language)
    assert hit is not None and hit.value == name


@pytest.mark.parametrize("language, text, name", [
    ("en-IN", "Ravi, 9848012345", "Ravi"), ("en-IN", "Ravi Kumar 98480 12345", "Ravi Kumar"),
    ("hi-IN", "रवि, 9848012345", "रवि"), ("hi-IN", "रवि कुमार 9848012345", "रवि कुमार"),
    ("te-IN", "రవి, 9848012345", "రవి"), ("te-IN", "రవి కుమార్ 9848012345", "రవి కుమార్"),
])
def test_a_name_said_with_the_number_keeps_the_name(language, text, name):
    hits = S.extract_all(text, today=TODAY, language=language, expecting="customer_name")
    assert hits["customer_name"].value == name and hits["phone_number"].value == "9848012345"


@pytest.mark.parametrize("text", ["9848012345 पर कॉल करो", "9848012345 wait", "mobile 9848012345"])
def test_words_after_the_number_or_its_label_are_never_the_name(text):
    assert _name(text, "hi-IN") is None


@pytest.mark.parametrize("text", ["What about Star Health?", "Is Suresh available?", "Do you have Bajaj Allianz?"])
def test_a_capitalised_word_inside_a_question_is_what_is_asked_about_not_the_callers_name(text):
    assert _name(text) is None


def test_only_a_name_the_caller_introduces_says_so():
    assert _name("My name is Ravi").introduced and _name("मेरा नाम रवि है", "hi-IN").introduced
    assert not _name("Ravi").introduced


def test_a_caseless_name_after_i_am_is_kept_unasked_and_a_lower_case_one_only_when_asked():
    assert _name("నేను రమేష్", "te-IN", asked=False).confidence >= 0.7
    assert _name("i am ravi", asked=False).confidence < 0.7 and _name("i am ravi").confidence >= 0.5


@pytest.mark.parametrize("language, text", [("te-IN", "తర్వాత చెప్తా"), ("te-IN", "చెప్పాను కదా"),
                                            ("hi-IN", "रहने दीजिए"), ("hi-IN", "मैंने बताया था")])
def test_a_lead_jobs_name_question_never_saves_a_put_off_or_a_complaint_as_the_name(language, text):
    e, tools = consultancy(language)
    say(e, "I am interested in data science")
    say(e, text)
    assert e.state.slots.get("customer_name") in (None, "not given")


# ---- products said in Telugu or Hindi script -------------------------------------------------------------

FURNITURE = ["sofas", "recliner chairs", "beds", "wardrobes", "dining tables", "coffee tables", "study tables",
             "mattresses"]
CLINIC = ["general physician consultations", "pediatrics", "womens health", "preventive health checkups",
          "vaccinations", "basic blood tests", "health screenings"]
DENTAL = ["general dentistry", "dental cleanings", "tooth fillings", "root canals", "dental implants", "braces",
          "teeth whitening"]
CONSULTANCY = ["university selection", "course selection", "profile evaluation", "application preparation",
               "resume preparation", "education loan guidance", "visa interview preparation", "guidance for IELTS"]


@pytest.mark.parametrize("catalogue, text, entry", [
    (FURNITURE, "नमस्ते, मुझे सोफा चाहिए", "sofas"), (FURNITURE, "बेड चाहिए", "beds"), (FURNITURE, "సోఫా కావాలి", "sofas"),
    (FURNITURE, "బెడ్ కావాలి", "beds"), (["sofa sets", "custom carpentry"], "सोफ़ा सेट", "sofa sets"),
    (FURNITURE, "కాఫీ టేబుల్", "coffee tables"), (FURNITURE, "మ్యాట్రెస్", "mattresses"),
    (["tooth filling", "root canal"], "ఫిల్లింగ్స్", "tooth filling"), (DENTAL, "రూట్ కెనాల్", "root canals"),
    (CLINIC, "जनरल फिजिशियन", "general physician consultations"), (CLINIC, "వ్యాక్సినేషన్", "vaccinations"),
    (CONSULTANCY, "వీసా ఇంటర్వ్యూ", "visa interview preparation"),
])
def test_a_product_said_in_script_is_found_by_its_own_name_short_or_plural(catalogue, text, entry):
    assert _service(text, catalogue) == entry


@pytest.mark.parametrize("catalogue, text", [
    (CLINIC, "मेरी हेल्थ ठीक नहीं है"), (CLINIC, "నా హెల్త్ బాగాలేదు"), (CONSULTANCY, "నాకు గైడెన్స్ కావాలి"),
    (DENTAL, "ఈవెనింగ్ ఐదు గంటలకి"), (DENTAL, "इवनिंग में पांच बजे"), (DENTAL, "హలో, నేను అపాయింట్మెంట్ కోసం కాలింగ్ అండి"),
    (DENTAL, "ప్రాసెస్ ఏంటి అండి?"), (CONSULTANCY, "डॉक्टर साहब से बात हो सकती है?"),
    (CONSULTANCY, "మీరు సర్వీసెస్ చెప్పండి. అదే నేను సెలెక్ట్ చేసుకుంటా."), (["custom carpentry"], "कस्टमर केयर नंबर क्या है?"),
    (FURNITURE, "టాబ్లెట్స్ గురించి"), (["health insurance", "motor insurance"], "मैट्रेस"),
    (FURNITURE, "बाद में बताऊँगा"), (FURNITURE, "साफ चाहिए"), (DENTAL, "బ్రష్ చేసేటప్పుడు రక్తం వస్తుంది"),
])
def test_shared_words_loanwords_and_native_words_name_no_product(catalogue, text):
    assert _service(text, catalogue) is None


# ---- why, already told, later, a person to call ------------------------------------------------------------

@pytest.mark.parametrize("text", ["क्यों?", "किसलिए?", "किस लिए", "kyun?", "ఎందుకు?", "దేనికి?", "Why?"])
def test_why_on_its_own_is_asking_why(text):
    assert RQ.asks_why(text)


@pytest.mark.parametrize("text", ["why not", "क्यों नहीं", "Why is the clinic closed on Sunday?"])
def test_why_in_a_question_or_why_not_is_not_why_alone(text):
    assert not RQ.asks_why(text)


@pytest.mark.parametrize("text", ["नंबर का क्या करोगे?", "मेरा नंबर लेकर क्या करेंगे?", "నా నంబర్ తో ఏం చేస్తారు?"])
def test_what_will_you_do_with_my_number_asks_why_it_is_wanted(text):
    assert RQ.asks_why_details(text)


@pytest.mark.parametrize("text", ["बताया तो था", "बता दिया ना", "पहले बता दिया", "मैंने बोला था", "maine bataya tha",
                                  "చెప్పానుగా", "ఇంతకుముందే చెప్పాను"])
def test_hindi_and_telugu_i_already_told_you_is_a_complaint(text):
    assert RQ.complains_already_told(text)


@pytest.mark.parametrize("text", ["अभी बताइए", "मैंने डॉक्टर को बता दिया, अब फीस कितनी है?",
                                  "ఏజెంట్ కి ఇంతకుముందే చెప్పాను, క్లెయిమ్ స్టేటస్ ఏంటి?", "మీరు ఇందాక అడిగారు కదా అది మళ్ళీ చెప్పండి"])
def test_telling_someone_else_asking_to_be_told_or_repeating_is_not_a_complaint(text):
    assert not RQ.complains_already_told(text)


@pytest.mark.parametrize("text", ["I will call back.", "I'll call you back", "నేను మళ్ళీ కాల్ చేస్తాను", "मैं फिर से कॉल करूँगा"])
def test_the_caller_calling_back_themselves_puts_it_off(text):
    assert RQ.defers(text)


@pytest.mark.parametrize("text", ["call me back", "can you call me again", "Please call me back"])
def test_asking_to_be_called_back_is_not_putting_it_off(text):
    assert not RQ.defers(text)


@pytest.mark.parametrize("text", ["Can a staff member call me?", "Can someone from the team call me?",
                                  "Will a representative call me?", "Please have a staff member call me",
                                  "My number is 9848012345, can a staff member call me?", "Can a team member ring me?"])
def test_a_person_of_the_business_calling_me_is_a_request_to_be_contacted(text):
    assert RQ.asks_to_be_contacted(text)


@pytest.mark.parametrize("text", ["my staff call me Ravi", "please don't have anyone call me",
                                  "Will the courier contact me?"])
def test_nicknames_refusals_and_third_parties_are_not_requests(text):
    assert not RQ.asks_to_be_contacted(text)


# ---- times, payments, answers ---------------------------------------------------------------------------------

@pytest.mark.parametrize("language, text", [("hi-IN", "एक बार फिर से बताना"), ("hi-IN", "ek baar phir se batao na"),
                                            ("hi-IN", "एक बार और बताइए"), ("en-IN", "Can you say that one more time?")])
def test_once_more_is_not_one_oclock(language, text):
    assert "time" not in S.extract_all(text, today=TODAY, language=language, expecting="time")


@pytest.mark.parametrize("text, value", [("एक बजे", "13:00"), ("एक", "13:00"), ("ek baje", "13:00")])
def test_one_oclock_is_still_one_oclock(text, value):
    assert S.extract_all(text, today=TODAY, language="hi-IN", expecting="time")["time"].value == value


PAYMENT = SlotSpec(name="payment", type="choice",
                   options={"cash": ("cash", "नकद", "క్యాష్"), "UPI": ("upi", "gpay", "phonepe", "paytm", "google pay"),
                            "card": ("card", "कार्ड", "కార్డ్")})


@pytest.mark.parametrize("text, value", [("यूपीआई", "UPI"), ("यूपीआई से", "UPI"), ("కార్డు", "card"), ("कैश", "cash"),
                                         ("गूगल पे", "UPI"), ("phone pe", "UPI"), ("పేటీఎం", "UPI"), ("యూపీఐ ద్వారా", "UPI")])
def test_paying_said_in_script_or_apart_chooses_the_payment(text, value):
    hit = TS.extract_custom(to_english(text), PAYMENT, language="hi-IN", awaiting=True)
    assert hit is not None and hit.value == value


def test_how_do_i_pay_chooses_nothing():
    assert TS.extract_custom(to_english("कैसे पेमेंट करूँ?"), PAYMENT, language="hi-IN", awaiting=True) is None


def test_a_hindi_reply_that_only_names_the_product_is_thin_and_one_with_content_is_not():
    catalogue = ["consultation", "teeth cleaning", "root canal", "braces"]
    question = "रूट कैनाल के बारे में बताइए"
    assert AQ.thin(question, "जी, हमारे यहाँ रूट कैनाल होता है। क्या आप इसके बारे में और जानकारी चाहेंगे?",
                   catalogue=catalogue, business="Aarogya Dental Care")
    assert AQ.thin("ब्रेसेस के बारे में बताइए", "ब्रेसेस की सुविधा हमारे क्लिनिक में उपलब्ध है।", catalogue=catalogue)
    assert not AQ.thin(question, "रूट कैनाल में दांत की नस साफ की जाती है और दो से तीन बार आना पड़ता है।",
                       catalogue=catalogue)


# ---- what the agent says ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["booked", "confirm_cancel", "confirm_move", "rescheduled", "cancelled"])
def test_telugu_booking_lines_say_the_time_postposition_once(key):
    time = P.speak_time("17:00", "te-IN")
    line = P.phrase("te-IN", key, service="x", date="రేపు", time=time, old_date="రేపు", old_time=time, booking_id="b")
    assert "గంటలకుకి" not in line and time in line


@pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
def test_a_booking_confirmation_never_reads_out_the_booking_id(language):
    line = P.phrase(language, "booked", date="d", time="t", booking_id="bkg_1a2b3c4d5e6f")
    assert "bkg_" not in line


@pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
def test_a_spoken_callback_number_is_confirmed_as_that_number(language):
    line = P.phrase(language, "confirm_callback_given", phone="98480 12345")
    assert "98480 12345" in line and line.endswith("?") and PR.classify(line) == "offer"
