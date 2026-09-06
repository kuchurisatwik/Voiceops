"""Everything the receptionist says deterministically, in Indian English, Hindi and Telugu.

Short, one idea per sentence, one question per turn. Native script for Hindi and Telugu so the
voice reads them naturally. Every phrase is a template keyed by (language, key).
"""
from __future__ import annotations

import datetime as dt

EN, HI, TE = "en-IN", "hi-IN", "te-IN"

_WEEKDAY = {
    EN: ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    HI: ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    TE: ["సోమవారం", "మంగళవారం", "బుధవారం", "గురువారం", "శుక్రవారం", "శనివారం", "ఆదివారం"],
}
_MONTH = {
    EN: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
         "November", "December"],
    HI: ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    TE: ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జూలై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్",
         "నవంబర్", "డిసెంబర్"],
}
_RELATIVE = {
    EN: {0: "today", 1: "tomorrow", 2: "the day after tomorrow"},
    HI: {0: "आज", 1: "कल", 2: "परसों"},
    TE: {0: "ఈరోజు", 1: "రేపు", 2: "ఎల్లుండి"},
}

PHRASES: dict[str, dict[str, str]] = {
    EN: {
        "greeting": "Hello! How can I help you today?",
        "ask_service": "Sure. Which service do you need?",
        "ask_date": "What day would you prefer?",
        "ask_time": "What time works best for you?",
        "ask_customer_name": "May I have your name, please?",
        "ask_phone_number": "And a phone number to confirm the booking?",
        "ask_booking_id": "Please tell me your booking ID.",
        "ask_need": "Sure. What is this regarding?",
        "reask": "Sorry, I didn't catch that. {question}",
        "checking": "Let me check that.",
        "available": "{time} on {date} is available. Shall I book it?",
        "slot_taken": "{time} is already taken. I have {slots}. Which one works for you?",
        "no_slots": "There are no open slots on {date}. Would another day work?",
        "confirm_details": "So that's {service} for {name}, {date} at {time}. Shall I confirm?",
        "confirm_cancel": "I found your {service} on {date} at {time}. Shall I cancel it?",
        "confirm_move": "I found your {service} on {old_date} at {old_time}. Move it to {date} at {time}?",
        "no_upcoming": ("I couldn't find an upcoming appointment for this number. I can take a message for "
                        "the team or connect you to someone. Which would you like?"),
        "booked": "Done. Your appointment is confirmed for {date} at {time}.",
        "booking_failed": "I couldn't complete the booking just now. Let me connect you to our team.",
        "rescheduled": "Done. Your appointment is moved to {date} at {time}.",
        "cancelled": "Your appointment on {date} at {time} is cancelled.",
        "booking_not_found": "I couldn't find a booking with that ID. Could you check it and tell me again?",
        "lead_taken": "Thank you, {name}. Our team will call you back on {phone} shortly.",
        "transfer": "I'll connect you to a team member now. Please hold.",
        "anything_else": "Is there anything else I can help with?",
        "offer_booking": "We do {service}. Would you like to book an appointment?",
        "goodbye": "Thank you for calling. Goodbye!",
        "bye_incomplete": "No problem. Nothing has been booked yet, so do call us back anytime. Goodbye!",
        "repeat": "Sure. {last}",
        "thanks": "You're welcome. Anything else?",
        "hours": "{hours}",
        "address": "{address}",
        "unknown": ("I can help you book, reschedule or cancel an appointment, or answer questions about the "
                    "clinic. What would you like?"),
        "escalate": "I'm having trouble completing this. Let me connect you to a team member.",
        "no_info": ("I don't have that information with me. I can take a message for the team or connect "
                    "you to someone. Which would you like?"),
        "check_with_team": "I'll check that with the team and get back to you. Can I take a message?",
        "confirm_phone": "Your number is {phone}, correct?",
        "phone_incomplete": "I got only part of the number. Could you say all ten digits, please?",
        "resume": "Now, {question}",
        "corrected": "Got it, {value}.",
        "ack_slow": "One moment.",
        "ask_generic": "Could you tell me the {field}?",
        "ask_phone_plain": "And your phone number, please?",
        "confirm_generic": "Let me confirm: {details}. Shall I go ahead?",
        "done_generic": "Done, that is taken care of.",
        "which_detail": "Which detail should I change?",
    },
    HI: {
        "greeting": "नमस्ते! मैं आपकी कैसे मदद कर सकती हूँ?",
        "ask_service": "ज़रूर। आपको कौन सी सेवा चाहिए?",
        "ask_date": "आप किस दिन आना चाहेंगे?",
        "ask_time": "कौन सा समय ठीक रहेगा?",
        "ask_customer_name": "आपका नाम क्या है?",
        "ask_phone_number": "बुकिंग कन्फ़र्म करने के लिए आपका फ़ोन नंबर बताइए।",
        "ask_booking_id": "कृपया अपना बुकिंग आईडी बताइए।",
        "ask_need": "ज़रूर। यह किस बारे में है?",
        "reask": "माफ़ कीजिए, मैं समझ नहीं पाई। {question}",
        "checking": "मैं देखती हूँ।",
        "available": "{date} {time} उपलब्ध है। बुक कर दूँ?",
        "slot_taken": "{time} पहले से बुक है। {slots} खाली हैं। कौन सा ठीक रहेगा?",
        "no_slots": "{date} कोई स्लॉट खाली नहीं है। कोई और दिन चलेगा?",
        "confirm_details": "तो {name} के लिए {service}, {date} {time}। कन्फ़र्म कर दूँ?",
        "confirm_cancel": "आपका {service} {date} {time} मिला। रद्द कर दूँ?",
        "confirm_move": "आपका {service} {old_date} {old_time} मिला। इसे {date} {time} कर दूँ?",
        "no_upcoming": ("इस नंबर पर कोई आने वाला अपॉइंटमेंट नहीं मिला। मैं टीम के लिए संदेश ले सकती हूँ "
                        "या आपको किसी से जोड़ सकती हूँ। क्या करूँ?"),
        "booked": "हो गया। आपका अपॉइंटमेंट {date} {time} कन्फ़र्म है। आपका बुकिंग आईडी {booking_id} है।",
        "booking_failed": "अभी बुकिंग पूरी नहीं हो पाई। मैं आपको हमारी टीम से जोड़ती हूँ।",
        "rescheduled": "हो गया। आपका अपॉइंटमेंट अब {date} {time} है।",
        "cancelled": "आपका {date} {time} का अपॉइंटमेंट रद्द कर दिया गया है।",
        "booking_not_found": "इस आईडी से कोई बुकिंग नहीं मिली। कृपया जाँच कर फिर से बताइए।",
        "lead_taken": "धन्यवाद, {name}। हमारी टीम आपको {phone} पर जल्द कॉल करेगी।",
        "transfer": "मैं आपको टीम के सदस्य से जोड़ती हूँ। कृपया होल्ड करें।",
        "anything_else": "और कुछ मदद चाहिए?",
        "offer_booking": "{service} हमारे यहाँ होता है। क्या अपॉइंटमेंट बुक कर दूँ?",
        "goodbye": "कॉल करने के लिए धन्यवाद। नमस्ते!",
        "bye_incomplete": "ठीक है। अभी कोई बुकिंग नहीं हुई है, जब चाहें फिर कॉल कर लें। नमस्ते!",
        "repeat": "ज़रूर। {last}",
        "thanks": "आपका स्वागत है। और कुछ?",
        "hours": "{hours}",
        "address": "{address}",
        "unknown": "मैं अपॉइंटमेंट बुक, बदलने या रद्द करने में, और क्लिनिक के बारे में सवालों में मदद कर सकती हूँ। बताइए?",
        "escalate": "मुझे यह पूरा करने में दिक्कत हो रही है। मैं आपको टीम के सदस्य से जोड़ती हूँ।",
        "no_info": "यह जानकारी मेरे पास नहीं है। मैं टीम के लिए संदेश ले सकती हूँ या आपको किसी से जोड़ सकती हूँ। क्या करूँ?",
        "check_with_team": "मैं यह टीम से पता करके बताती हूँ। क्या मैं संदेश ले लूँ?",
        "confirm_phone": "आपका नंबर {phone} है, सही?",
        "phone_incomplete": "नंबर पूरा नहीं आया। कृपया पूरे दस अंक बताइए।",
        "resume": "अब, {question}",
        "corrected": "ठीक है, {value}।",
        "ack_slow": "एक मिनट।",
        "ask_generic": "कृपया {field} बताइए।",
        "ask_phone_plain": "और आपका फ़ोन नंबर?",
        "confirm_generic": "मैं कन्फ़र्म कर लूँ: {details}। आगे बढ़ूँ?",
        "done_generic": "हो गया।",
        "which_detail": "कौन सी जानकारी बदलनी है?",
    },
    TE: {
        "greeting": "నమస్కారం! నేను మీకు ఎలా సహాయం చేయగలను?",
        "ask_service": "తప్పకుండా. మీకు ఏ సర్వీస్ కావాలి?",
        "ask_date": "మీకు ఏ రోజు అనుకూలం?",
        "ask_time": "ఏ సమయం సరిపోతుంది?",
        "ask_customer_name": "మీ పేరు చెప్పగలరా?",
        "ask_phone_number": "బుకింగ్ కన్ఫర్మ్ చేయడానికి మీ ఫోన్ నంబర్ చెప్పండి.",
        "ask_booking_id": "దయచేసి మీ బుకింగ్ ఐడీ చెప్పండి.",
        "ask_need": "తప్పకుండా. ఇది దేని గురించి?",
        "reask": "క్షమించండి, నాకు అర్థం కాలేదు. {question}",
        "checking": "ఒక్క క్షణం చూస్తాను.",
        "available": "{date} {time} ఖాళీగా ఉంది. బుక్ చేయమంటారా?",
        "slot_taken": "{time} ఇప్పటికే బుక్ అయింది. {slots} ఖాళీగా ఉన్నాయి. ఏది సరిపోతుంది?",
        "no_slots": "{date} ఖాళీ స్లాట్లు లేవు. వేరే రోజు అనుకూలమా?",
        "confirm_details": "అయితే {name} కోసం {service}, {date} {time}. కన్ఫర్మ్ చేయమంటారా?",
        "confirm_cancel": "మీ {service} {date} {time}కి ఉంది. రద్దు చేయమంటారా?",
        "confirm_move": "మీ {service} {old_date} {old_time}కి ఉంది. దాన్ని {date} {time}కి మార్చమంటారా?",
        "no_upcoming": "ఈ నంబర్‌కి రాబోయే అపాయింట్‌మెంట్ ఏదీ కనబడలేదు. టీమ్ కోసం మెసేజ్ తీసుకోగలను, లేదా ఎవరికైనా కనెక్ట్ చేయగలను. ఏది కావాలి?",
        "booked": "అయిపోయింది. మీ అపాయింట్‌మెంట్ {date} {time}కి కన్ఫర్మ్ అయింది. మీ బుకింగ్ ఐడీ {booking_id}.",
        "booking_failed": "ఇప్పుడు బుకింగ్ పూర్తి కాలేదు. మా టీమ్‌కి కనెక్ట్ చేస్తాను.",
        "rescheduled": "అయిపోయింది. మీ అపాయింట్‌మెంట్ ఇప్పుడు {date} {time}కి మార్చబడింది.",
        "cancelled": "{date} {time}కి ఉన్న మీ అపాయింట్‌మెంట్ రద్దు చేయబడింది.",
        "booking_not_found": "ఆ ఐడీతో బుకింగ్ కనబడలేదు. దయచేసి సరిచూసి మళ్ళీ చెప్పండి.",
        "lead_taken": "ధన్యవాదాలు, {name}. మా టీమ్ త్వరలో {phone}కి కాల్ చేస్తుంది.",
        "transfer": "మిమ్మల్ని టీమ్ మెంబర్‌కి కనెక్ట్ చేస్తాను. దయచేసి ఉండండి.",
        "anything_else": "ఇంకేమైనా సహాయం కావాలా?",
        "offer_booking": "{service} మా దగ్గర చేస్తాము. అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "goodbye": "కాల్ చేసినందుకు ధన్యవాదాలు. నమస్కారం!",
        "bye_incomplete": "సరే. ఇంకా బుకింగ్ ఏమీ అవలేదు, ఎప్పుడైనా మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "repeat": "తప్పకుండా. {last}",
        "thanks": "పర్వాలేదు. ఇంకేమైనా?",
        "hours": "{hours}",
        "address": "{address}",
        "unknown": "అపాయింట్‌మెంట్ బుక్ చేయడం, మార్చడం, రద్దు చేయడం, లేదా క్లినిక్ గురించి ప్రశ్నలకు నేను సహాయం చేయగలను. ఏం కావాలి?",
        "escalate": "దీన్ని పూర్తి చేయడంలో ఇబ్బంది అవుతోంది. టీమ్ మెంబర్‌కి కనెక్ట్ చేస్తాను.",
        "no_info": "ఆ సమాచారం నా దగ్గర లేదు. టీమ్ కోసం మెసేజ్ తీసుకోగలను, లేదా ఎవరికైనా కనెక్ట్ చేయగలను. ఏది కావాలి?",
        "check_with_team": "అది టీమ్‌తో చెక్ చేసి చెబుతాను. మెసేజ్ తీసుకోమంటారా?",
        "confirm_phone": "మీ నంబర్ {phone}, కరెక్టా?",
        "phone_incomplete": "నంబర్ పూర్తిగా రాలేదు. దయచేసి పది అంకెలూ చెప్పండి.",
        "resume": "ఇప్పుడు, {question}",
        "corrected": "సరే, {value}.",
        "ack_slow": "ఒక్క క్షణం.",
        "ask_generic": "దయచేసి {field} చెప్పండి.",
        "ask_phone_plain": "మీ ఫోన్ నంబర్ చెప్పండి?",
        "confirm_generic": "కన్ఫర్మ్ చేస్తాను: {details}. ముందుకు వెళ్ళమంటారా?",
        "done_generic": "అయిపోయింది.",
        "which_detail": "ఏ వివరం మార్చాలి?",
    },
}


def lang_key(language: str | None) -> str:
    code = (language or EN).lower()
    if code.startswith("hi"):
        return HI
    if code.startswith("te"):
        return TE
    return EN


def phrase(language: str | None, key: str, **kwargs) -> str:
    """A phrase in the language, English fallback; missing template fields are left readable."""
    table = PHRASES[lang_key(language)]
    template = table.get(key) or PHRASES[EN].get(key) or key
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        return template


def speak_date(date_iso: str, language: str | None, today: dt.date | None = None) -> str:
    """'tomorrow' / 'Monday 8 September' in the caller's language."""
    lang = lang_key(language)
    try:
        d = dt.date.fromisoformat(date_iso)
    except (TypeError, ValueError):
        return str(date_iso)
    if today is not None:
        delta = (d - today).days
        if delta in _RELATIVE[lang]:
            return _RELATIVE[lang][delta]
    weekday = _WEEKDAY[lang][d.weekday()]
    month = _MONTH[lang][d.month - 1]
    return f"{weekday} {d.day} {month}"


def speak_time(time_hhmm: str, language: str | None) -> str:
    """'4 PM' / '4:30 PM' style, in the caller's language."""
    try:
        hh, mm = time_hhmm.split(":")
        h, m = int(hh), int(mm)
    except (AttributeError, ValueError):
        return str(time_hhmm)
    lang = lang_key(language)
    h12 = h % 12 or 12
    minutes = "" if m == 0 else f":{m:02d}"
    if lang == EN:
        return f"{h12}{minutes} {'AM' if h < 12 else 'PM'}"
    if lang == HI:
        period = "सुबह" if h < 12 else ("दोपहर" if h < 16 else ("शाम" if h < 20 else "रात"))
        return f"{period} {h12}{minutes} बजे"
    period = "ఉదయం" if h < 12 else ("మధ్యాహ్నం" if h < 16 else ("సాయంత్రం" if h < 20 else "రాత్రి"))
    return f"{period} {h12}{minutes} గంటలకు"


def speak_phone(phone: str) -> str:
    """Group digits so the voice reads them clearly: 98480 12345."""
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if len(digits) == 10:
        return digits[:5] + " " + digits[5:]
    return " ".join(digits)


def join_list(items: list[str], language: str | None) -> str:
    lang = lang_key(language)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    joiner = {"en-IN": " or ", "hi-IN": " या ", "te-IN": " లేదా "}[lang]
    return ", ".join(items[:-1]) + joiner + items[-1]
