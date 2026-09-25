"""Everything the receptionist says deterministically, in Indian English, Hindi and Telugu.

Short, one idea per sentence, one question per turn. Native script for Hindi and Telugu so the
voice reads them naturally. Every phrase is a template keyed by (language, key).
"""
from __future__ import annotations

import datetime as dt

from voiceops_runtime.conversation.loanwords import to_english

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

# A value may be one string or several. Several means the receptionist has more than one way of
# saying it, which is most of why a person sounds like a person and a script does not: the second
# time you are asked something, a human does not use the identical sentence. Variants rotate rather
# than being picked at random, so a call never repeats itself and a test can predict the order.
PHRASES: dict[str, dict[str, str | tuple[str, ...]]] = {
    EN: {
        "greeting": "Hello! How can I help you today?",
        # Bare questions. The opener is added separately when the turn earned one, so a variant
        # that carried its own would produce "Sure. Of course. What were you looking to book?".
        "ask_service": ("Which service do you need?",
                        "What were you looking to book?",
                        "What do you need booked?"),
        "ask_date": ("What day would you prefer?",
                     "Which day suits you?",
                     "What day were you thinking?"),
        "ask_time": ("What time works best for you?",
                     "And what time suits you?",
                     "Any particular time?"),
        "ask_customer_name": ("May I have your name, please?",
                              "Could I take your name?",
                              "And your name?"),
        "ask_phone_number": ("And a phone number to confirm the booking?",
                             "What number should we reach you on?",
                             "Could I get a contact number?"),
        "ask_booking_id": "Please tell me your booking ID.",
        "ask_need": "What is this regarding?",
        "reask": ("Sorry, I didn't catch that. {question}",
                  "Sorry, could you say that again? {question}",
                  "I missed that, apologies. {question}"),
        "checking": ("Let me check that.", "One moment, let me look.", "Let me pull that up."),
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
        "ask_callback_number": ("Which number should our team call you back on?",
                                "And the best number to call you on?"),
        "before_you_go": "Just before you go - {question}",
        "offer_callback_at_bye": "Before you go - shall our team call you back on {phone} to finish this?",
        "still_here": "Yes, I'm here.",
        "bye_no_number": ("No problem. Without a number our team can't call you back, so do call us "
                          "again anytime. Goodbye!"),
        # There is no live transfer yet: a hand-over is a callback request, said honestly.
        # Offers, not promises: nothing is promised until take_message has saved it.
        "handover_person": "Someone from our team can call you back and help you with this properly.",
        "handover_trouble": "I'm having trouble with this. If you give me your details, our team can call you back.",
        "handover_failed_action": ("I couldn't complete that just now. If you give me your details, our team "
                                   "can sort it out."),
        "handover_person_known": "Sure - someone from our team will call you back.",
        "handover_trouble_known": "I'm having trouble with this.",
        "handover_failed_action_known": "I couldn't complete that just now.",
        "callback_already_taken": "Our team already has your request and will call you back on {phone}.",
        # When the agent cannot answer: honest (no "transfer"), and asking for the name straight away.
        "handover_intro": ("I don't have the full details on that with me. Someone from our team who knows it "
                           "well can call you and explain."),
        "handover_intro_after": "Someone from our team who knows it well can call you and explain.",
        "go_ahead_name": "Sure - your name, please?",
        "handover_later": "No problem - you can call us anytime. Is there anything else I can help with?",
        "reoffer_same_topic": ("I really don't have more on that. Shall I have someone from our team call you and "
                               "explain?"),
        "offer_callback_unanswered": ("Before you go - shall someone from our team call you with the details you "
                                      "asked about?"),
        "offer_booking_goodbye": "Before you go - would you like me to book an appointment for it?",
        "sorry_you_told_me": "Sorry about that - you did tell me.",
        "ask_phone_first": "What's the best number to reach you on?",
        "intro_callback": "Sure, I can have our team call you with the details.",
        "intro_callback_topic": "Sure, I can have our team call you about {topic}.",
        "why_callback": "It's only so our team can call you back about {topic}.",
        "why_booking": "It's only to confirm your appointment and reach you if anything changes.",
        "why_saved": "It's so our team can call you back about {topic}. They'll call you on {phone}.",
        "this_topic": "this",
        "intro_ticket": "Sorry to hear that - I'll raise it with our team.",
        "ask_right_number": "Sorry about that - what's the right number?",
        "sorry_missed": "Sorry, I missed that. {question}",
        "why_contact": "It's only so we can reach you about {topic}.",
        "bye_nothing_saved": "No problem. I haven't saved anything yet, so do call us again anytime. Goodbye!",
        "callback_declined": "No problem, I won't pass anything on. Is there anything else I can help with?",
        "bye_no_callback": "No problem. I haven't passed anything on, so do call us again anytime. Goodbye!",
        "no_info_msg": ("I don't have that information with me. I can take a message and have our team call you "
                        "back. Would you like that?"),
        "no_upcoming_msg": ("I couldn't find an upcoming appointment for this number. I can take a message and "
                            "have our team call you back. Would you like that?"),
        "message_failed": ("I'm sorry, I couldn't save your details just now. Please call us again in a "
                           "little while. Goodbye!"),
        "confirm_callback_number": "Shall our team call you back on the number you're calling from, ending {last4}?",
        # For a number the caller spoke: "the number you're calling from" was said of one they had
        # dictated, and a "no" meaning "that's not my calling number" dropped the hand-off.
        "confirm_callback_given": "Shall our team call you back on {phone}?",
        "lead_taken_anon": "Thank you. Our team will call you back on {phone} shortly.",
        "transfer": "I'll connect you to a team member now. Please hold.",
        "anything_else": ("Is there anything else I can help with?",
                          "Anything else I can do for you?",
                          "Was there anything else?"),
        "offer_booking": "We do {service}. Would you like to book an appointment?",
        "services_are": "We offer {services}. Would you like to book an appointment?",
        "services_list": "We offer {services}.",
        "services_are_which": "We offer {services}. Which one would you like to know about?",
        "offer_booking_callback": "We do {service}. Would you like our team to call you back with the details?",
        # The engine's own offers. Only the engine offers a call back: it waits for the answer and a
        # yes takes the name and number. The model used to promise one and nothing was recorded.
        "offer_callback": "Would you like our team to call you back with the details?",
        "offer_callback_goodbye": "Before you go - shall someone from our team call you with the full details?",
        "we_do": "We do {service}.",
        "offer_booking_plain": "Would you like to book an appointment?",
        "no_info_plain": "I don't have those details with me right now.",
        "offer_callback_promised": "Before you go - shall I have our team call you back about this?",
        # A short receipt before the next question, so the caller hears they were understood
        # rather than being walked down a form. Said only when the turn actually moved forward.
        "got_it": ("Got it.", "Perfect.", "Right.", "Sure.", "Okay."),
        "goodbye": "Thank you for calling. Goodbye!",
        "bye_incomplete": "No problem. Nothing has been booked yet, so do call us back anytime. Goodbye!",
        "repeat": "Sure. {last}",
        "thanks": "You're welcome. Anything else?",
        "what_else": ("Sure, go ahead.", "Of course, what else can I help with?"),
        "hours": "{hours}",
        "address": "{address}",
        "unknown": ("I can help you book, reschedule or cancel an appointment, or answer questions about the "
                    "clinic. What would you like?"),
        "escalate": "I'm having trouble completing this. Let me connect you to a team member.",
        "no_info": ("I don't have that information with me. I can take a message for the team or connect "
                    "you to someone. Which would you like?"),
        "check_with_team": ("I don't have that detail with me right now. Would you like our team to call you back "
                            "about it?"),
        "confirm_phone": "Your number is {phone}, correct?",
        "number_is": "Your number is {phone}.",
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
        # Bare, like the English ones: a built-in "ज़रूर।" plus an added "ठीक है।" is two openers.
        "ask_service": ("आपको कौन सी सर्विस चाहिए?",
                        "क्या बुक करवाना है?",
                        "किस चीज़ के लिए बुकिंग चाहिए?"),
        "ask_date": ("आप किस दिन आना चाहेंगे?",
                     "कौन सा दिन ठीक रहेगा?",
                     "कौन सी डेट सोच रहे हैं?"),
        "ask_time": ("कौन सा समय ठीक रहेगा?",
                     "कितने बजे का टाइम चाहिए?",
                     "कोई टाइम सोचा है?"),
        "ask_customer_name": ("आपका नाम क्या है?",
                              "आपका नाम बता दीजिए?",
                              "और आपका नाम?"),
        "ask_phone_number": ("बुकिंग कन्फ़र्म करने के लिए आपका फ़ोन नंबर बताइए।",
                             "आपका फ़ोन नंबर बता दीजिए?",
                             "किस नंबर पर कॉल करें?"),
        "ask_booking_id": "कृपया अपना बुकिंग आईडी बताइए।",
        "ask_need": "यह किस बारे में है?",
        "reask": ("माफ़ कीजिए, मैं समझ नहीं पाई। {question}",
                  "माफ़ कीजिए, ज़रा दोबारा बताइएगा? {question}",
                  "सुन नहीं पाई, माफ़ कीजिए। {question}"),
        "checking": ("मैं देखती हूँ।", "एक मिनट, चेक करती हूँ।",
                     "ज़रा देखती हूँ।"),
        "available": "{date} {time} उपलब्ध है। बुक कर दूँ?",
        "slot_taken": "{time} पहले से बुक है। {slots} खाली हैं। कौन सा ठीक रहेगा?",
        "no_slots": "{date} कोई स्लॉट खाली नहीं है। कोई और दिन चलेगा?",
        "confirm_details": "तो {name} के लिए {service}, {date} {time}। कन्फ़र्म कर दूँ?",
        "confirm_cancel": "आपका {service} {date} {time} मिला। रद्द कर दूँ?",
        "confirm_move": "आपका {service} {old_date} {old_time} मिला। इसे {date} {time} कर दूँ?",
        "no_upcoming": ("इस नंबर पर कोई आने वाला अपॉइंटमेंट नहीं मिला। मैं टीम के लिए संदेश ले सकती हूँ "
                        "या आपको किसी से जोड़ सकती हूँ। क्या करूँ?"),
        # No booking id: it is "bkg_" and twelve hex characters, kept for the record and never read out
        # (the Hindi voice spelled out Latin letters; English never said it). Review of 2026-09-25.
        "booked": "हो गया। आपका अपॉइंटमेंट {date} {time} कन्फ़र्म है।",
        "booking_failed": "अभी बुकिंग पूरी नहीं हो पाई। मैं आपको हमारी टीम से जोड़ती हूँ।",
        "rescheduled": "हो गया। आपका अपॉइंटमेंट अब {date} {time} है।",
        "cancelled": "आपका {date} {time} का अपॉइंटमेंट रद्द कर दिया गया है।",
        "booking_not_found": "इस आईडी से कोई बुकिंग नहीं मिली। कृपया जाँच कर फिर से बताइए।",
        "lead_taken": "धन्यवाद, {name}। हमारी टीम आपको {phone} पर जल्द कॉल करेगी।",
        "ask_callback_number": ("हमारी टीम आपको किस नंबर पर कॉल करे?", "आपको किस नंबर पर कॉल करें?"),
        "before_you_go": "एक मिनट, {question}",
        "offer_callback_at_bye": "जाने से पहले - क्या हमारी टीम आपको {phone} पर कॉल करके इसे पूरा कर दे?",
        "still_here": "जी, मैं यहीं हूँ।",
        "bye_no_number": "कोई बात नहीं। नंबर के बिना हमारी टीम आपको कॉल नहीं कर पाएगी, जब चाहें फिर कॉल कर लीजिए। नमस्ते!",
        "handover_person": "हमारी टीम से कोई आपको वापस कॉल करके इसमें अच्छे से मदद कर सकता है।",
        "handover_trouble": "मुझे इसमें दिक्कत हो रही है। आप अपनी जानकारी दें तो हमारी टीम आपको कॉल कर सकती है।",
        "handover_failed_action": "अभी यह पूरा नहीं हो पाया। आप अपनी जानकारी दें तो हमारी टीम इसे देख लेगी।",
        "handover_person_known": "ज़रूर - हमारी टीम से कोई आपको वापस कॉल करेगा।",
        "handover_trouble_known": "मुझे इसमें दिक्कत हो रही है।",
        "handover_failed_action_known": "अभी यह पूरा नहीं हो पाया।",
        "callback_already_taken": "हमारी टीम के पास आपकी रिक्वेस्ट है, वे आपको {phone} पर कॉल करेंगे।",
        "handover_intro": ("इसकी पूरी जानकारी अभी मेरे पास नहीं है। हमारी टीम से कोई, जिसे इसकी अच्छी जानकारी है, "
                           "आपको कॉल करके समझा सकता है।"),
        "handover_intro_after": "हमारी टीम से कोई, जिसे इसकी अच्छी जानकारी है, आपको कॉल करके समझा सकता है।",
        "go_ahead_name": "जी, आपका नाम?",
        "handover_later": "कोई बात नहीं, आप जब चाहें हमें कॉल कर सकते हैं। और कुछ मदद चाहिए?",
        "reoffer_same_topic": "इसकी और जानकारी मेरे पास सच में नहीं है। क्या हमारी टीम से किसी को आपको कॉल करके समझाने को कहूँ?",
        "offer_callback_unanswered": "जाने से पहले - आपने जो पूछा था, क्या उसकी पूरी जानकारी के लिए हमारी टीम आपको कॉल करे?",
        "offer_booking_goodbye": "जाने से पहले - क्या मैं आपके लिए अपॉइंटमेंट बुक कर दूँ?",
        "sorry_you_told_me": "माफ़ कीजिए, आपने बताया था।",
        "ask_phone_first": "आपका फ़ोन नंबर क्या है?",
        "intro_callback": "ज़रूर, हमारी टीम आपको पूरी जानकारी के लिए कॉल कर सकती है।",
        "intro_callback_topic": "ज़रूर, हमारी टीम आपको {topic} के बारे में कॉल कर सकती है।",
        "why_callback": "सिर्फ़ इसलिए कि हमारी टीम आपको {topic} के बारे में वापस कॉल कर सके।",
        "why_booking": "सिर्फ़ आपकी अपॉइंटमेंट कन्फ़र्म करने और कोई बदलाव हो तो आपको बताने के लिए।",
        "why_saved": "ताकि हमारी टीम आपको {topic} के बारे में वापस कॉल कर सके। वे आपको {phone} पर कॉल करेंगे।",
        "this_topic": "इसी बात",
        "intro_ticket": "यह सुनकर अफ़सोस हुआ - मैं इसे हमारी टीम तक पहुँचा दूँगी।",
        "ask_right_number": "माफ़ कीजिए - सही नंबर क्या है?",
        "sorry_missed": "माफ़ कीजिए, मुझसे छूट गया। {question}",
        "why_contact": "सिर्फ़ इसलिए कि हम आपसे {topic} के बारे में संपर्क कर सकें।",
        "bye_nothing_saved": "कोई बात नहीं। मैंने अभी कुछ सेव नहीं किया है, जब चाहें फिर कॉल कीजिए। नमस्ते!",
        "callback_declined": "कोई बात नहीं, मैं कुछ आगे नहीं भेजूँगी। और कुछ मदद चाहिए?",
        "bye_no_callback": "कोई बात नहीं। मैंने कुछ आगे नहीं भेजा है, जब चाहें फिर कॉल कीजिए। नमस्ते!",
        "no_info_msg": "यह जानकारी मेरे पास नहीं है। मैं संदेश ले लेती हूँ, हमारी टीम आपको वापस कॉल करेगी। ठीक रहेगा?",
        "no_upcoming_msg": ("इस नंबर पर कोई आने वाला अपॉइंटमेंट नहीं मिला। मैं संदेश ले लेती हूँ, हमारी टीम आपको वापस "
                            "कॉल करेगी। ठीक रहेगा?"),
        "message_failed": "माफ़ कीजिए, अभी आपकी जानकारी सेव नहीं हो पाई। थोड़ी देर बाद फिर कॉल कीजिए। नमस्ते!",
        "confirm_callback_number": "क्या हमारी टीम आपको इसी नंबर पर कॉल करे, जिसके आख़िरी अंक {last4} हैं?",
        "confirm_callback_given": "क्या हमारी टीम आपको {phone} पर कॉल करे?",
        "lead_taken_anon": "धन्यवाद। हमारी टीम आपको {phone} पर जल्द कॉल करेगी।",
        "transfer": "मैं आपको टीम के सदस्य से जोड़ती हूँ। कृपया होल्ड करें।",
        "anything_else": ("और कुछ मदद चाहिए?", "और कुछ?",
                          "कुछ और चाहिए आपको?"),
        "offer_booking": "{service} हमारे यहाँ होता है। क्या अपॉइंटमेंट बुक कर दूँ?",
        "services_are": "हमारे यहाँ {services} होते हैं। क्या अपॉइंटमेंट बुक कर दूँ?",
        "services_list": "हमारे यहाँ {services} होते हैं।",
        "services_are_which": "हमारे यहाँ {services} होते हैं। इनमें से किसके बारे में जानना चाहेंगे?",
        "offer_booking_callback": "{service} हमारे यहाँ है। क्या हमारी टीम आपको कॉल करके पूरी जानकारी दे?",
        "offer_callback": "क्या हमारी टीम आपको कॉल करके इसकी पूरी जानकारी दे?",
        "offer_callback_goodbye": "जाने से पहले - क्या हमारी टीम से कोई आपको कॉल करके पूरी जानकारी दे?",
        "we_do": "{service} हमारे यहाँ है।",
        "offer_booking_plain": "क्या अपॉइंटमेंट बुक कर दूँ?",
        "no_info_plain": "यह जानकारी अभी मेरे पास नहीं है।",
        "offer_callback_promised": "जाने से पहले - क्या हमारी टीम आपको इस बारे में कॉल कर ले?",
        "got_it": ("ठीक है।", "जी।", "बिलकुल।", "अच्छा।"),
        "goodbye": "कॉल करने के लिए धन्यवाद। नमस्ते!",
        "bye_incomplete": "ठीक है। अभी कोई बुकिंग नहीं हुई है, जब चाहें फिर कॉल कर लें। नमस्ते!",
        "repeat": "ज़रूर। {last}",
        "thanks": "आपका स्वागत है। और कुछ?",
        "what_else": ("जी, बताइए।", "जी, और क्या मदद कर सकती हूँ?"),
        "hours": "{hours}",
        "address": "{address}",
        "unknown": "मैं अपॉइंटमेंट बुक, बदलने या रद्द करने में, और क्लिनिक के बारे में सवालों में मदद कर सकती हूँ। बताइए?",
        "escalate": "मुझे यह पूरा करने में दिक्कत हो रही है। मैं आपको टीम के सदस्य से जोड़ती हूँ।",
        "no_info": "यह जानकारी मेरे पास नहीं है। मैं टीम के लिए संदेश ले सकती हूँ या आपको किसी से जोड़ सकती हूँ। क्या करूँ?",
        "check_with_team": "यह जानकारी अभी मेरे पास नहीं है। क्या हमारी टीम आपको इस बारे में कॉल करे?",
        "confirm_phone": "आपका नंबर {phone} है, सही?",
        "number_is": "आपका नंबर {phone} है।",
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
        # Bare: "తప్పకుండా." in front of an added "సరే." is the same doubling as in English.
        "ask_service": ("మీకు ఏ సర్వీస్ కావాలి?",
                        "ఏం బుక్ చేయమంటారు?",
                        "ఏ సర్వీస్ కోసం చూస్తున్నారు?"),
        "ask_date": ("మీకు ఏ రోజు అనుకూలం?",
                     "ఏ రోజు కావాలి?",
                     "ఏ డేట్ అనుకుంటున్నారు?"),
        "ask_time": ("ఏ సమయం సరిపోతుంది?",
                     "ఏ టైం కావాలి?",
                     "ఎన్ని గంటలకు రావాలనుకుంటున్నారు?"),
        "ask_customer_name": ("మీ పేరు చెప్తారా?",
                              "మీ పేరు ఏంటి?",
                              "పేరు చెప్పండి?"),
        "ask_phone_number": ("బుకింగ్ కన్ఫర్మ్ చేయడానికి మీ ఫోన్ నంబర్ చెప్పండి.",
                             "మీ ఫోన్ నంబర్ చెప్తారా?",
                             "ఏ నంబర్కి కాల్ చేయాలి?"),
        "ask_booking_id": "దయచేసి మీ బుకింగ్ ఐడీ చెప్పండి.",
        "ask_need": "ఇది దేని గురించి?",
        "reask": ("క్షమించండి, నాకు అర్థం కాలేదు. {question}",
                  "క్షమించండి, ఇంకొకసారి చెప్తారా? {question}",
                  "సరిగ్గా వినపడలేదు, క్షమించండి. {question}"),
        "checking": ("ఒక్క క్షణం చూస్తాను.", "ఒక్క నిమిషం, చెక్ చేస్తాను.",
                     "చూస్తాను, ఒక్క నిమిషం."),
        "available": "{date} {time} ఖాళీగా ఉంది. బుక్ చేయమంటారా?",
        "slot_taken": "{time} ఇప్పటికే బుక్ అయింది. {slots} ఖాళీగా ఉన్నాయి. ఏది సరిపోతుంది?",
        "no_slots": "{date} ఖాళీ స్లాట్లు లేవు. వేరే రోజు అనుకూలమా?",
        "confirm_details": "అయితే {name} కోసం {service}, {date} {time}. కన్ఫర్మ్ చేయమంటారా?",
        # {time} is speak_time's "సాయంత్రం 4 గంటలకు", which already ends in its postposition: a "కి"
        # after it said "గంటలకుకి" in every Telugu booking line (review of 2026-09-25).
        "confirm_cancel": "మీ {service} {date} {time} ఉంది. రద్దు చేయమంటారా?",
        "confirm_move": "మీ {service} {old_date} {old_time} ఉంది. దాన్ని {date} {time} మార్చమంటారా?",
        "no_upcoming": "ఈ నంబర్‌కి రాబోయే అపాయింట్‌మెంట్ ఏదీ కనబడలేదు. టీమ్ కోసం మెసేజ్ తీసుకోగలను, లేదా ఎవరికైనా కనెక్ట్ చేయగలను. ఏది కావాలి?",
        "booked": "అయిపోయింది. మీ అపాయింట్‌మెంట్ {date} {time} కన్ఫర్మ్ అయింది.",
        "booking_failed": "ఇప్పుడు బుకింగ్ పూర్తి కాలేదు. మా టీమ్‌కి కనెక్ట్ చేస్తాను.",
        "rescheduled": "అయిపోయింది. మీ అపాయింట్‌మెంట్ ఇప్పుడు {date} {time} మార్చబడింది.",
        "cancelled": "{date} {time} ఉన్న మీ అపాయింట్‌మెంట్ రద్దు చేయబడింది.",
        "booking_not_found": "ఆ ఐడీతో బుకింగ్ కనబడలేదు. దయచేసి సరిచూసి మళ్ళీ చెప్పండి.",
        "lead_taken": "ధన్యవాదాలు, {name}. మా టీమ్ త్వరలో {phone}కి కాల్ చేస్తుంది.",
        "ask_callback_number": ("మా టీమ్ మీకు ఏ నంబర్‌కి కాల్ చేయాలి?", "మీకు ఏ నంబర్‌కి కాల్ చేయమంటారు?"),
        "before_you_go": "ఒక్క నిమిషం అండి, {question}",
        "offer_callback_at_bye": "వెళ్ళే ముందు ఒక్క మాట అండి - మా టీమ్ మీకు {phone}కి కాల్ చేసి ఇది పూర్తి చేయమంటారా?",
        "still_here": "ఆ, నేను ఇక్కడే ఉన్నాను.",
        "bye_no_number": "సరే అండి. నంబర్ లేకుండా మా టీమ్ మీకు కాల్ చేయలేదు, ఎప్పుడైనా మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "handover_person": "మా టీమ్‌లో ఒకరు మీకు తిరిగి కాల్ చేసి దీని గురించి సరిగ్గా చెప్పగలరు.",
        "handover_trouble": "ఇది పూర్తి చేయడంలో నాకు ఇబ్బంది అవుతోంది. మీ వివరాలు ఇస్తే మా టీమ్ మీకు కాల్ చేస్తుంది.",
        "handover_failed_action": "ఇప్పుడు అది పూర్తి కాలేదు. మీ వివరాలు ఇస్తే మా టీమ్ చూసుకుంటుంది.",
        "handover_person_known": "సరే అండి - మా టీమ్‌లో ఒకరు మీకు తిరిగి కాల్ చేస్తారు.",
        "handover_trouble_known": "ఇది పూర్తి చేయడంలో నాకు ఇబ్బంది అవుతోంది.",
        "handover_failed_action_known": "ఇప్పుడు అది పూర్తి కాలేదు.",
        "callback_already_taken": "మీ రిక్వెస్ట్ మా టీమ్ దగ్గర ఉంది, వాళ్ళు మీకు {phone}కి కాల్ చేస్తారు.",
        "handover_intro": ("దాని పూర్తి వివరాలు ఇప్పుడు నా దగ్గర లేవు అండి. దీని గురించి బాగా తెలిసిన మా టీమ్ వాళ్ళు "
                           "మీకు కాల్ చేసి వివరంగా చెప్పగలరు."),
        "handover_intro_after": "దీని గురించి బాగా తెలిసిన మా టీమ్ వాళ్ళు మీకు కాల్ చేసి వివరంగా చెప్పగలరు.",
        "go_ahead_name": "సరే అండి, మీ పేరు?",
        "handover_later": "సరే అండి, ఎప్పుడైనా మాకు కాల్ చేయొచ్చు. ఇంకేమైనా సహాయం కావాలా?",
        "reoffer_same_topic": "దీని గురించి నా దగ్గర ఇంకా వివరాలు లేవు అండి. మా టీమ్ వాళ్ళు మీకు కాల్ చేసి చెప్పమంటారా?",
        "offer_callback_unanswered": "వెళ్ళే ముందు ఒక్క మాట అండి - మీరు అడిగిన దాని వివరాలతో మా టీమ్ మీకు కాల్ చేయమంటారా?",
        "offer_booking_goodbye": "వెళ్ళే ముందు ఒక్క మాట అండి - మీకు అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "sorry_you_told_me": "క్షమించండి, మీరు చెప్పారు.",
        "ask_phone_first": "మీ ఫోన్ నంబర్ చెప్పండి?",
        "intro_callback": "తప్పకుండా, మా టీమ్ మీకు పూర్తి వివరాలతో కాల్ చేయగలదు.",
        "intro_callback_topic": "తప్పకుండా, {topic} గురించి మా టీమ్ మీకు కాల్ చేయగలదు.",
        "why_callback": "{topic} గురించి మా టీమ్ మీకు తిరిగి కాల్ చేయడానికి మాత్రమే అండి.",
        "why_booking": "మీ అపాయింట్‌మెంట్ కన్ఫర్మ్ చేయడానికి, ఏదైనా మార్పు ఉంటే చెప్పడానికి మాత్రమే.",
        "why_saved": "{topic} గురించి మా టీమ్ మీకు తిరిగి కాల్ చేయడానికి. వాళ్ళు {phone}కి కాల్ చేస్తారు.",
        "this_topic": "దీని",
        "intro_ticket": "అయ్యో, క్షమించండి - దీన్ని మా టీమ్‌కి తెలియజేస్తాను.",
        "ask_right_number": "క్షమించండి - సరైన నంబర్ ఏంటి?",
        "sorry_missed": "క్షమించండి, నేను మిస్ అయ్యాను. {question}",
        "why_contact": "{topic} గురించి మిమ్మల్ని సంప్రదించడానికి మాత్రమే అండి.",
        "bye_nothing_saved": "సరే అండి. ఇంకా ఏమీ సేవ్ చేయలేదు, ఎప్పుడైనా మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "callback_declined": "సరే అండి, ఏమీ పంపను. ఇంకేమైనా సహాయం కావాలా?",
        "bye_no_callback": "సరే అండి. నేను ఏమీ పంపలేదు, ఎప్పుడైనా మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "no_info_msg": "ఆ సమాచారం నా దగ్గర లేదు. మెసేజ్ తీసుకుంటాను, మా టీమ్ మీకు తిరిగి కాల్ చేస్తుంది. సరేనా?",
        "no_upcoming_msg": "ఈ నంబర్‌కి రాబోయే అపాయింట్‌మెంట్ ఏదీ కనబడలేదు. మెసేజ్ తీసుకుంటాను, మా టీమ్ మీకు తిరిగి కాల్ చేస్తుంది. సరేనా?",
        "message_failed": "క్షమించండి, ఇప్పుడు మీ వివరాలు సేవ్ చేయలేకపోయాను. కొంచెం సేపటి తర్వాత మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "confirm_callback_number": "మీరు ఇప్పుడు కాల్ చేస్తున్న నంబర్‌కే కాల్ చేయమంటారా? చివరి అంకెలు {last4}.",
        "confirm_callback_given": "మా టీమ్ మీకు {phone}కి కాల్ చేయమంటారా?",
        "lead_taken_anon": "ధన్యవాదాలు. మా టీమ్ త్వరలో {phone}కి కాల్ చేస్తుంది.",
        "transfer": "మిమ్మల్ని టీమ్ మెంబర్‌కి కనెక్ట్ చేస్తాను. దయచేసి ఉండండి.",
        "anything_else": ("ఇంకేమైనా సహాయం కావాలా?", "ఇంకేమైనా కావాలా?",
                          "ఇంకేమైనా ఉందా?"),
        "offer_booking": "{service} మా దగ్గర చేస్తాము. అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "services_are": "మేము {services} అందిస్తాము. అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "services_list": "మేము {services} అందిస్తాము.",
        "services_are_which": "మేము {services} అందిస్తాము. వీటిలో దేని గురించి తెలుసుకోవాలనుకుంటున్నారు?",
        "offer_booking_callback": "{service} మా దగ్గర ఉంది. పూర్తి వివరాలతో మా టీమ్ మీకు కాల్ చేయమంటారా?",
        "offer_callback": "దీని పూర్తి వివరాలతో మా టీమ్ మీకు కాల్ చేయమంటారా?",
        "offer_callback_goodbye": "వెళ్ళే ముందు ఒక్క మాట అండి - మా టీమ్ వాళ్ళు మీకు కాల్ చేసి పూర్తి వివరాలు చెప్పమంటారా?",
        "we_do": "{service} మా దగ్గర ఉంది.",
        "offer_booking_plain": "అపాయింట్‌మెంట్ బుక్ చేయమంటారా?",
        "no_info_plain": "ఆ వివరాలు ఇప్పుడు నా దగ్గర లేవు.",
        "offer_callback_promised": "వెళ్ళే ముందు ఒక్క మాట అండి - దీని గురించి మా టీమ్ మీకు కాల్ చేయమంటారా?",
        "got_it": ("సరే.", "అలాగే.", "మంచిది.", "ఓకే."),
        "goodbye": "కాల్ చేసినందుకు ధన్యవాదాలు. నమస్కారం!",
        "bye_incomplete": "సరే. ఇంకా బుకింగ్ ఏమీ అవలేదు, ఎప్పుడైనా మళ్ళీ కాల్ చేయండి. నమస్కారం!",
        "repeat": "తప్పకుండా. {last}",
        "thanks": "పర్వాలేదు. ఇంకేమైనా?",
        "what_else": ("చెప్పండి.", "సరే, ఇంకా ఏమి సహాయం చేయాలి?"),
        "hours": "{hours}",
        "address": "{address}",
        "unknown": "అపాయింట్‌మెంట్ బుక్ చేయడం, మార్చడం, రద్దు చేయడం, లేదా క్లినిక్ గురించి ప్రశ్నలకు నేను సహాయం చేయగలను. ఏం కావాలి?",
        "escalate": "దీన్ని పూర్తి చేయడంలో ఇబ్బంది అవుతోంది. టీమ్ మెంబర్‌కి కనెక్ట్ చేస్తాను.",
        "no_info": "ఆ సమాచారం నా దగ్గర లేదు. టీమ్ కోసం మెసేజ్ తీసుకోగలను, లేదా ఎవరికైనా కనెక్ట్ చేయగలను. ఏది కావాలి?",
        "check_with_team": "ఆ వివరాలు ఇప్పుడు నా దగ్గర లేవు. దీని గురించి మా టీమ్ మీకు కాల్ చేయమంటారా?",
        "confirm_phone": "మీ నంబర్ {phone}, కరెక్టా?",
        "number_is": "మీ నంబర్ {phone}.",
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


# Where each key is in its rotation. Module level, and each call runs in its own job process, so
# one caller's variety does not depend on another's.
_rotation: dict[tuple[str, str], int] = {}


def reset_variation() -> None:
    """Start the rotations over - called at the top of a call, and by tests."""
    _rotation.clear()


def _pick(lang: str, key: str, value: str | tuple[str, ...]) -> str:
    if isinstance(value, str):
        return value
    if not value:
        return key
    index = _rotation.get((lang, key), -1) + 1
    _rotation[(lang, key)] = index
    return value[index % len(value)]


def variants(language: str | None, key: str) -> tuple[str, ...]:
    """Every way this phrase can be said, without advancing the rotation.

    Inspecting what the receptionist *might* say must not change what it says next, so anything
    that only wants to look (tests, analysis) uses this rather than calling phrase().
    """
    lang = lang_key(language)
    value = PHRASES[lang].get(key) or PHRASES[EN].get(key) or key
    return (value,) if isinstance(value, str) else tuple(value)


def phrase(language: str | None, key: str, **kwargs) -> str:
    """A phrase in the language, English fallback; missing template fields are left readable."""
    lang = lang_key(language)
    table = PHRASES[lang]
    value = table.get(key) or PHRASES[EN].get(key) or key
    template = _pick(lang, key, value)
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


def join_list(items: list[str], language: str | None, *, joiner: str = "or") -> str:
    """"A, B or C" for a choice; joiner="and" for a statement ("we offer A, B and C")."""
    lang = lang_key(language)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    words = {"or": {"en-IN": " or ", "hi-IN": " या ", "te-IN": " లేదా "},
             "and": {"en-IN": " and ", "hi-IN": " और ", "te-IN": " మరియు "}}[joiner]
    return ", ".join(items[:-1]) + words[lang] + items[-1]


# --- the caller asking to be spoken to in another language -------------------
# Callers say this in the language they are LEAVING, and Sarvam transcribes spoken English into
# Devanagari when the stream is configured for Hindi ("कैन यू से इट इन इंग्लिश"), so the names of
# each language are matched in every script a caller has actually produced.
_LANGUAGE_NAMES = {
    "en-IN": ("english", "इंग्लिश", "अंग्रेजी", "अंग्रेज़ी", "इंग्लिश्", "ఇంగ్లీష్", "ఆంగ్ల"),
    "hi-IN": ("hindi", "हिंदी", "हिन्दी", "हिंदि", "హిందీ"),
    "te-IN": ("telugu", "तेलुगु", "तेलगु", "తెలుగు"),
}
# A language name on its own is not a request ("do you have English catalogues?"): something must
# ask for it to be SAID that way.
_LANGUAGE_ASKS = ("in ", "me ", "mein ", "में", "లో", "speak", "say", "tell", "बता", "बोल", "कह",
                  "से", "चेंज", "switch", "change", "చెప్ప", "మాట్లాడ")


def language_request(text: str) -> str | None:
    """The language the caller is asking to be answered in, or None.

    Deterministic on purpose: a caller who has already had to repeat themselves is not helped by
    a model that may or may not notice, and this must take effect on the very next sentence.
    """
    low = to_english(text or "").strip().lower()
    if not low or len(low) > 160:
        return None
    if not any(ask in low for ask in _LANGUAGE_ASKS):
        return None
    for code, names in _LANGUAGE_NAMES.items():
        if any(name in low for name in names):
            return code
    return None


# --- replaying something the agent already said ------------------------------
# A re-ask wraps the pending question ("Sorry, I didn't catch that. {question}") and the repeat
# intent wraps the last line ("Sure. {last}"). Feeding an already-wrapped line back in wraps it
# again, and a caller the agent keeps mishearing hears the apology stack up:
#   "Sorry, I didn't catch that. Sorry, I didn't catch that. Sorry, ... So that's X for Y..."
# That is from a real Telugu call. Strip the wrappers before replaying, in whatever language they
# were produced, and take the prefixes from the templates so new languages need no extra work.

def _wrapper_prefixes() -> list[str]:
    out: list[str] = []
    for table in PHRASES.values():
        for key, placeholder in (("reask", "{question}"), ("repeat", "{last}")):
            value = table.get(key) or ""
            # Every variant, not just the first: any of them can end up wrapping a line, and
            # missing one would let the apology stack again through that phrasing alone.
            variants = (value,) if isinstance(value, str) else tuple(value)
            for template in variants:
                head = template.split(placeholder, 1)[0].strip() if placeholder in template else ""
                if head:
                    out.append(head)
        # The short receipt is packaging too: "Got it." in front of a question is not part of the
        # question, and it must never end up nested inside one.
        value = table.get("got_it") or ""
        for ack in ((value,) if isinstance(value, str) else tuple(value)):
            if ack.strip():
                out.append(ack.strip())
    # Longest first, so a prefix that contains another is matched whole.
    return sorted(set(out), key=len, reverse=True)


_WRAPPERS = _wrapper_prefixes()


def undecorate(text: str, *, max_layers: int = 6) -> str:
    """``text`` with any stacked apology/acknowledgement wrappers removed.

    Language-agnostic on purpose: a Telugu call can carry an English wrapper when the caller has
    switched language mid-sentence, so every language's prefixes are stripped, not just the
    current one.
    """
    out = (text or "").strip()
    for _ in range(max_layers):
        for prefix in _WRAPPERS:
            if out.startswith(prefix):
                out = out[len(prefix):].lstrip(" .,;:।!?")
                break
        else:
            return out
    return out
