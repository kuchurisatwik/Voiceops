# Optimisation changelog

Newest first. Each entry: what was measured, what changed, what it cost or saved, and what was
rejected. An entry only belongs here once the change has been measured, not when it was written.

---

## 2026-09-25 (evening) - Honest hand-off, the voice stutter, three calls fixed, two review waves

**Asked.** When the agent has no information, say someone from the team who knows can call and ask
for the name. Find the "voice gets stuck" glitch. Fix what went wrong in the last three calls (21fd9a
consultancy, 45747a consultancy, aa4ac3 insurer), generally, for every business and language.

**Changed.**
- Hand-off: a reply that says nothing ("we have travel insurance - want more details?") or "I don't have
  that" gets "Someone from our team who knows it well can call you and explain. May I have your name?"
  - honest (no "transfer", no "please hold"), once per topic, declinable, "wait"/"later"/a new question
  handled, parked and offered again before goodbye. The worker judges the model's last sentence whole
  (closer or details offer dropped) and caps replies; the model is told never to offer details it lacks.
- Voice: cached audio paced instead of burst (the stall that emptied the 200 ms audio queue), one
  speech segment per reply, linear16 at 24 kHz, GC frozen after setup, clients built off the loop; the
  closer filter no longer delays the first audio (it had added 470-700 ms).
- Calls: "why do you need my number?" answered; "I already told you" apologises and moves on; number
  read-back waits for yes/no and a corrected number is saved again; lead jobs say what they are for and
  can be declined; a saved request is never recorded twice; goodbye no longer hangs up on a caller
  still talking; fragments talked over within 3 words are heard as one; Telugu/Hindi-script product
  names match the English catalogue; retrieval queries carry the product and the topic; demo service
  lists derive what the business offers (not its intake inputs, prices, policies or negations).
- Words: English keywords match as words ("coffee" is not "fee"), person nouns need a request, "what?"
  and "again" only as a repeat, Telugu "never"/"whenever"/leave-taking ("ఉంటాను"), honorific "okay"s,
  weak and non-names never saved, finished sentences commit fast in the turn detector.

**Reviews.** Two adversarial waves (36 + 67 agents, every finding reproduced by a skeptic): 26 + 56
confirmed, 5 rejected; all confirmed ones fixed with tests (test_review_wave1.py, test_review_wave2_*.py).

**Result.** Runtime suite 1,490+ passing, API suite passing, ruff clean. Replay of 148 stored calls:
13 decisions differ from this morning, each reviewed as intended; errors 0. Live probe: first audio at
683 / 1261 / 745 ms, no stalls inside replies, no false interruptions, no event-loop stalls logged.

**Not done.** Live transfer to a person (needs a number and staff routing). A restaurant is still
offered a call back after an answer. UPI synonyms "google pay"/"phone pe" in roles/templates.json.

---

## 2026-09-25 - The SecureShield call: details taken, fragments heard as one, two adversarial reviews

**Observed.** A test call to the SecureShield Insurance demo: the caller asked about the Gold plan,
said "నా డీటెయిల్స్ తీసుకోండి" (take my details), "మీ వాళ్ళు ... కాంటాక్ట్ అయితే" (your people can contact
me) and "రియర్ పర్సన్ కనెక్టివిటీ" (speech recognition's "real person"). None of it was recognised. The
model promised a call back three times, the plans list was read again and again, and the call was
reported "handled" with nothing recorded. SecureShield had also been set up as a clinic, so callers
were offered appointments.

**Changed.**
- A caller asking to be contacted, for a person, or to stop being called is recognised in the words
  Indian callers use, in English, Hinglish, Hindi and Telugu, including English written in Telugu
  script (`conversation/caller_requests.py`). A request needs a request: "my details" alone, "a
  person" in a price question, "ring me" inside "offering medical" are not one. Refusals are judged
  one clause at a time, and "I didn't get a call back, please call me" is a request.
- What a model reply says about calling back is classified one sentence at a time
  (`conversation/promises.py`): an offer is armed, a request for details is collected, a promise or
  "I don't have that" is followed by the engine's own offer, which it waits for. The model is no
  longer told to offer or promise anything.
- A caller who shows buying interest is offered a call from the team, at most twice a call, and
  once more before they leave if they never turned it down. "I want to buy the Gold plan" at a
  callback business takes the details straight away.
- The plans list is read once, then "which one would you like to know about?".
- Caller fragments said before any reply was heard are one turn: the engine is restored and hears
  them together (unless the turn wrote something). A reply the caller never heard awaits nothing;
  a read-back cut off is read again whole.
- Hesitation ("not sure", "please wait", "టైం కావాలి") is never a yes; a goodbye at any offer is a
  no; "later in the evening" at an offer is a yes with a time; "బై చేయాలి" is buying, not goodbye.
- Business type is scored on whole words with weights: "Star Health Insurance", "Sai Insurance
  Services" and PolicyBazaar are sales lines (next step: a call back), "LV Prasad Eye Institute" is a
  clinic. The console's recommendation now comes from the same function, and choosing a pack saves
  its next step.
- The Overview has a "Callback not saved" outcome, counted as lost, with its own alert. Open leads
  count as callers waiting for a call.
- A cached first line ("let me check") is its own speech segment, so it plays at once while a slow
  tool runs, and turn latency is measured to it.

**Reviews.** Two adversarial reviews (lenses: engine flow, lexicons, worker/turn-taking, control
plane; every finding re-run by a skeptic). The first found 40 defects, the second 26; none were
refuted and all are fixed with tests. The worst: a goodbye at the "before you go" offer started a
callback; "not sure" at "shall I confirm?" booked the appointment; "मुझे कॉल करना बंद करो" (stop
calling me) asked for the caller's name; model output joined with spaces made an unheard offer look
heard.

**Result.** Replay of 145 stored calls against this morning's engine: turns 715 -> 624 (fragments
heard as one), turns handed to the model 206 -> 172, "didn't catch that" re-asks 41 -> 25, proper
goodbyes 26 -> 28, errors 0 -> 0. The SecureShield call replayed: the person request takes the
callback and asks for the name. Live checks: callback_check saves both callbacks and shows them on
Requests; a probe call answered in 775 / 1324 / 745 ms with no false interruptions, a cached line
at 80 ms after the caller stopped. 1162 runtime and 505 API tests pass; ruff clean.

**Not done.** Live transfer to a person needs a phone number, an outbound trunk and the staff's
numbers and hours. A restaurant is still offered a call back after an answer, where "shall I take
your order?" would fit. One-word fragments now commit while the agent is still thinking
(`VOICEOPS_ONE_WORD_WHILE_THINKING`); measure false interruptions on real calls before relying on it.

---

## 2026-09-25 - English words in Telugu and Hindi script, and what three reviews found

**Observed.** Mining the 144 replayed calls for caller turns written in Telugu or Hindi script
that are really English: 58 turns. Sarvam writes a Telugu caller's "no", "okay", "thank you",
"bye" as "నో", "ఓకే", "థాంక్యూ", "బాయ్"; the engine knew the English and the native words, not these.
"ఆ కరెక్ట్." ("yes, correct") to "shall I confirm?" got "sorry, I didn't catch that";
"థాంక్యూ. బాయ్.", "డన్.", "नो थैंक यू।" went to free chat instead of a goodbye; "థర్స్డీ" was not a
day; "మాకు లైక్" ("to us, like") became a caller's name. "ప్రైస్ అంతేనా ఫిక్స్డ్ ఆ?" ("is the price
fixed?") was taken as a goodbye because "అంతే" means "that's all".

**Changed.**
- `conversation/loanwords.py`: a short, whole-word list of script-written English put back into
  English before anything reads the turn (engine, slot extractors, turn detector, language
  requests). Not a transliterator: "నోట్" (note) and "బైక్" (bike) are left alone, and "ఎస్" in a
  spelled-out name (S-A-T-W-I-K) stays the letter S.
- A question is never a goodbye ("?" in the turn, or "అంతేనా").
- "Thank you, bye" to "shall I confirm the booking?" was answered "Thank you for calling.
  Goodbye!" with nothing booked. It now asks once more; a second goodbye is told plainly that
  nothing was booked.
- "హలో?" while a question is open is "are you there?": "ఆ, నేను ఇక్కడే ఉన్నాను." and the question
  again, instead of "sorry, I didn't catch that".
- Script-English weekdays ("థర్స్డీ"), and Telugu fillers never taken as a name.

**Reviews.** Three independent reviews of the Stage 0 changes, each finding reproduced by running
code, every one fixed with a test:
- After "anything else?", a reply starting with "no" hung up even when a question followed ("No, do
  you have parking on Sundays?"). A "no" now ends the call only when nothing else is asked.
- "No thanks" to "the number ending 2345?" cancelled a callback the caller had asked for; there
  only "don't call" cancels, anything else asks for the right number.
- A second booking after the first ("a consultation too") was merged into the finished one and
  handed to free chat: nothing booked. It is now a new booking with the caller's number carried
  over; "you'll get back to me, right?" after a saved callback does not save it twice.
- The Overview could miss a waiting callback when an owner's output schema dropped the reference;
  record tools now always keep it.
- An unrouted phone call left the default business's config fetch running, and its apology could
  be talked over into the engine; both closed.

**Result.** Replay of 144 calls, baseline this morning -> now: pretend transfers 13 -> 0, callbacks
saved 2 -> 12, bookings 8 -> 9, calls ended with a proper goodbye 16 -> 29, turns handed to the
model 201 -> 193, "didn't catch that" re-asks 44 -> 40, errors 0 -> 0. Every call that changed in
this stage was read line by line: 12 better, 1 worse (below). 728 runtime and all API tests pass;
ruff clean.

**Then.** One messy test call used to save a callback under the name "మాకు లైక్"; with the name
rejected, the caller drifted back into a booking the engine could not finish and left with "nothing
has been booked" - having given their number, and never offered a callback. Two changes:
- A caller leaving an unfinished booking after giving their own number is offered once: "Before
  you go - shall our team call you back on 98480 12345 to finish this?" Yes saves a callback with
  what was being booked; no or goodbye closes honestly as before. Replay: 3 calls get the offer,
  including two where speech recognition lost the day, the caller said "yes, that is good" and
  believed it was booked.
- Asked "which service?", a word that names exactly one catalogue entry is the answer ("general"
  -> "General Dentistry"); "dental" naming three is not. The booking is read back before it is
  made, so a wrong pick is corrected there.

---

## 2026-09-25 - Stage 0: no promise without a record, no transfer that is not one

**Observed.** A Telugu caller asked for a person, gave their name, and heard "I'll forward the call
to a real person" - then nothing. Checking where callbacks go: 5 promised on calls, 0 anywhere the
business looks. The worker answered `take_message` itself by publishing a memory event, which the
server keeps only when the caller's number is known, and only inside that call's page. And there is
no live transfer (no SIP REFER): "please hold" ended the call.

**Measured.** A replay safety net first (`apps/runtime/scripts/replay_calls.py`): every stored call
(144) re-run through today's engine with the tools stubbed and the model's recorded replies, first
divergence per call reported. Baseline: 13 calls ended in a pretend transfer with nothing recorded;
2 callbacks taken. `scripts/callback_check.py` drives a phone call (caller ID) and a browser call
(none) end to end against the running stack and looks where the owner looks.

**Changed.**
- `take_message` is a built-in tool: every business has it without setup, it runs through the
  gateway like a booking (audited, idempotent), writes a Callback on the Requests page and returns a
  reference - which the engine needs before it says anyone will call. A business's own
  `take_message`, or one switched off, is left alone.
- Hand-over without live transfer takes a callback instead, offered honestly ("I can't put you
  through right now, but if you give me your details, our team can call you back"); with every
  detail already known it says only the first sentence. A business that can transfer calls
  (`live_transfer`) keeps the old path.
- A number from caller ID is confirmed before it is promised; "no" asks for the right one and the
  rejected number is never reused. A number the caller spoke needs no confirmation.
- Declining is judged by cost: an offered callback can be turned down with "no"; one the caller
  asked for, or after they gave their own number, only by "no thanks" / "don't call" - "no thanks"
  to "and your name?" skips the name, not the callback.
- "Anything else?" answered "okay" asks once more, "yes" gets "Sure, go ahead", "nothing" /
  "I'm good" ends the call. All three used to fall into free chat with no question open, so the
  "no" that followed never ended the call.
- The engine's own confirmation no longer re-arms "shall I take a message?" (one call recorded the
  same callback twice); "call me Ravi" / "reach me on" no longer hijack a booking; "hmm" is not
  consent to a number.
- Server: the Overview's "waiting for a call back" counts open requests (it never went down when the
  owner called back) and links to Requests; the built-in is committed before the handler runs and a
  simultaneous first use shares it; idempotency keys are digests (keys carried the caller's name,
  number and words, up to 242 characters, against a 100-character column); "Tools connected" no
  longer counts the built-in.
- Postgres: `calls.id` and every `call_id` column were VARCHAR(36); call ids are LiveKit room names
  (57 characters measured). SQLite never checked; Postgres would have refused every real call.
  Migration 0017 widens them to 128. `demo.ps1` had not been migrating at all (it ran alembic from
  the repo root, where there is no alembic.ini, and discarded the error); it now runs from apps/api
  and stops the launch if a migration fails.
- Worker: a phone call whose number the control plane cannot look up uses the last route it gave for
  that number, else apologises and hangs up - it no longer answers as the default business (another
  business's callers, booked into the wrong workspace). A failed config fetch reuses the last config
  instead of caching the failure. The worker refuses to start against a remote control plane with
  the development signing secret. Runtime tests now run in CI.

**Result.** Replay of 144 calls, baseline -> now: pretend transfers 13 -> 0, callbacks saved 2 -> 12,
calls ended with a proper goodbye 16 -> 24, errors 0 -> 0. No call outside these changed its
decisions. `callback_check.py`: both calls saved (CAL-NYMLK with caller ID confirmed, CAL-CEUXH
browser); the Overview count rose by 2, and fell by 2 when both were marked done. Migration 0017
renders the expected `ALTER ... TYPE VARCHAR(128)` for Postgres offline and applies on the dev
SQLite. 656 runtime and 475 API tests pass; ruff clean.

**Rejected.** Widening `idempotency_key` instead of hashing (the key would still carry caller
details). Falling back to the default business when the number lookup fails (the documented
behaviour) - kept only for a number the control plane says is not routed, where it is the
operator's choice.

**Not verified.** Heard on a real phone call (PSTN is not live yet); the migration on a real
Postgres (Docker was not running); the worker's unrouted-call path end to end (unit-tested and
checked at source level).

---

## 2026-09-24 - A callback the agent promised and never took

**Observed.** A real Telugu call to the SecureShield Insurance demo. The caller asked about term
life plans (the knowledge base has none - "I'll check with the team" was honest), then said "get
your team to call me". The agent asked for name and number in one breath, took the name, said
"I'll send your details to the team", and closed on "that's all". The caller's last words - "you
didn't take my number" - arrived after the hang-up. Nothing was recorded.

**Measured.** Replayed through the real engine with that agent's real config (the caller's lines,
and the model's actual replies where the engine handed it the turn): the same six decisions, and no
tool called. "ఒకసారి మీ టీమ్ తో కాల్ చెప్పండి" matched no callback keyword, so the engine's
message-taking goal never started and the model improvised it. The engine even caught the name as
a slot - with no goal to put it in.

**Changed.**
- Callback requests in the forms callers use - "కాల్ చెప్పండి", "కాల్ చేయమని", "call me", "get back to
  me", "कॉल करवा दीजिए" - start the message-taking goal (need -> name -> number -> `take_message`).
- An offer to take a message, by the engine or by the model, is followed: "yes" / "సరే" / "हाँ" to it
  starts taking one. Those words were treated as a caller just listening and met with silence -
  the same silence hit "would you like to book?", now fixed too.
- If the model asks for the caller's name or number anyway, the engine takes over and records the
  answers. The model is told never to ask for details itself or claim it noted, sent or arranged
  anything.
- A caller leaving a callback without a number is asked for it once ("ఒక్క నిమిషం అండి, ఏ నంబర్‌కి
  కాల్ చేయమంటారు?"); a second goodbye closes honestly - "without a number our team can't call you
  back" - instead of implying a call is coming.
- The callback number is asked for as one, not "to confirm the booking".
- The saved message includes the question the agent could not answer, so the team knows what the
  call is about ("term life policies / get your team to call"), not just that one was requested.
- "Tell me about X" forms ("చెప్పండి", "बताइए") count as questions and go to the knowledge base;
  turn 3 of this call went to the model with no documents.

**Result.** The same call replayed: name asked, number asked, "that's all" answered with one more
ask for the number, message saved with name, number and topic, number read back in the
confirmation. Knowledge probes unchanged (10/10, 12/12, 8/9; policy 8/8, 4/4, 3/3).

**Also found.** The runtime tests depended on the order they ran in: phrase rotation is module
state, and adding `test_callbacks.py` moved a later test from "What day would you prefer?" to
"Which day suits you?". A `conftest.py` now resets the rotation per test, as the worker does per
call; two assertions pinned to one wording were loosened to what they meant. 588 runtime tests,
green together and file by file.

**Not verified.** Heard on a call. The fix is exercised on the replay of the real call, not a new one.

---

## 2026-09-24 - Policy questions: find the whole rule, ask which case applies, then answer

**Asked for.** A clinic uploads a policy document; the receptionist must answer from it accurately
and never mislead - asking the caller a question from the document where the answer depends on
their case. The user chose "ask, then answer" over "state every condition inline", with the
proviso (raised before building) that asking first is only safe once retrieval hands the model
every branch of the rule.

**Instrument first.** `apps/api/scripts/live_agent_demo.py` now builds an agent through the
console API and measures it the way a live call works: config through the signed runtime
endpoint, retrieval through `/internal/knowledge/search` at the runtime's own `search_query` and
`KNOWLEDGE_TOP_K`, and policy questions driven through the real `ConversationEngine`. No Sarvam
credits. The old probe used the console endpoint with the raw question at top_k=3 - more generous
than any call, which is why it never saw most of what follows.

**Measured baseline: 2 of 8 policy questions handled safely** (clinic profile, hard-wrapped
policy document with a heading, as PDF text arrives). The failures, in the order the harness
peeled them back:

| Layer | What happened | Evidence |
|---|---|---|
| Intent | `cancel` was checked before any question, so "what is your cancellation policy" **started a cancellation** and asked for a phone number - in English, Hindi and Telugu | "And a phone number to confirm the booking?" |
| Engine routing | a question with no FAQ keyword and no `?` (STT emits none) went to the model **with no passages** | "is rescheduling free" -> chat |
| API gate | yes/no questions were dropped before retrieval | "can my 15 year old come alone" -> 0 passages |
| Verbatim path | read the **document heading**, a **half line** from a PDF wrap, or **one branch** of the rule as the answer | "Appointment, cancellation and refund policy" |
| Chunking | sentences packed across paragraphs; the surgical exception shared a vector with the minors' rule and never said "cancellation" | surgical rule ranked **4th**, behind opening hours |
| Follow-up | the caller's reply to a clarifying question went wherever its own words pointed | "it is a root canal" -> "We do root canal. Would you like to book?" |

**Changed.**
- Intent: a cancel/reschedule word together with a word about the rules (policy, refund, money
  back, charge, "what happens", "చేస్తే", "करने पर"...) is a question. "Cancel my appointment" is
  still a request.
- Routing: any question-shaped utterance - including spoken yes/no questions - goes to the
  knowledge base, never to the model alone. Wanting a service ("can I get a root canal") is still
  an offer to book; asking about one ("can I return a sofa") is a question.
- Gate: yes/no openers pass; the seven filler words of the contract still do not.
- Chunking (`ingest.chunk_sections`): a paragraph is the unit; line wraps are joined; a heading is
  kept in the text and carried with every passage under it.
- Contextual embedding (`ingest.embedding_text`): each passage is embedded with its document
  title and heading; the stored text is unchanged (profile and catalogue read it).
- Small-to-big (`retrieve(whole_rules=True)`, used by the runtime and the console search): a
  match is widened to its whole document when that is <= 1,200 characters, otherwise to the
  paragraph before and after. Two matches in one document become one passage and the next
  document takes the freed place. The worker's per-passage cut moved from 600 to 1,500
  characters (`grounding.MAX_PASSAGE_CHARS`) so it does not cut the rule back in half.
- Conditional rules (`grounding.is_conditional`): two conditional sentences about the same subject
  in the top passage are branches of one rule. Checked on 8 passages: flags the cancellation
  tiers, the surgical exception and the age rules; leaves hours, prices, delivery ("free above
  15,000, otherwise 600" states both sides), warranty and waiting periods alone.
- Verbatim path: never reads a heading, a fragment, or any single branch of a rule, and reads only
  from the passage retrieval ranked first (it used to read "claim assistance is free" from the
  price list for "how do I make a claim", with the claims procedure ranked above it).
- Ask, then answer: a conditional answer tells the model to ask the one question that decides it
  (`grounding.knowledge_rules`); the next caller line - a reply, "yes", "it's a regular
  appointment" - is taken back to the same rules with the retrieval re-run on question + reply, and
  the model is told to answer for that case and not ask again. One question, one turn. A new
  question, "hmm", or "book me for tomorrow" are not treated as replies.
- `search_query`: "how long / कितना समय / ఎంత సమయం" no longer adds the price and opening-hours topic
  words - "डिलीवरी में कितना समय लगता है" was sent to retrieval as a price question on every call.

**Result.**

| Profile | Policy questions safe | Retrieval, right document first (runtime's own query, top_k=2) |
|---|---|---|
| Clinic | 2/8 -> **8/8** | 10/10 |
| Furniture | 2/4 -> **4/4** | 11/12 -> **12/12** |
| Insurance | 2/3 -> **3/3** | **8/9** |

Plain questions are still read out with no model call ("A root canal starts at 6,000 rupees") and
are never marked conditional, so no caller is asked a question for nothing. Tests: 572 runtime
(new `test_policy_answers.py`), API suite green (new `test_knowledge_rules.py`). The preservation
baseline was rescored for the title-aware vectors: order unchanged on all three queries, scores
moved by at most 0.027.

**Cost.** A whole short policy is ~300 tokens of model input instead of ~120: at Rs 29.28 per
million input tokens, about half a paisa more on the turns that retrieve. Asking first costs the
caller one turn, only when the rule really branches.

**Not verified, and why.** The model's phrasing of the clarifying question is a prompt; the user
chose the no-credit harness over a live call, so it is correct by construction but unheard.
Existing knowledge bases keep their old chunks until re-indexed (`scripts/reindex_knowledge.py`);
the original text is not stored, so a re-index can only recover the old chunk boundaries - it
still gains title-aware vectors and small-to-big applies at retrieval time regardless.

**Known limit.** Telugu "మీరు ఏ కంపెనీలతో పని చేస్తారు" still misses: MiniLM matches Telugu questions
against English documents weakly (scores bunch around 0.18-0.22). It also reads only 128 tokens -
a 500-character English passage is 98, a Hindi one 141, so a Hindi passage's last tenth is never
embedded. Both point at a stronger multilingual embedder, not at more rules.

**Rejected.** Raising top_k alone (a third passage does not guarantee the exception, it only makes
it likelier); re-ranking with a second model call (latency on every knowledge turn, for what
small-to-big gives for free on short documents); detecting conditionality from the question
alone (Telugu and Hindi questions share no words with English documents).

---

## 2026-09-23 - The same agent was warm in English and stiff in Telugu

**Observed.** From a call on a real phone: "when I speak in Telugu it's just like a professional,
like an AI agent. When I switch to English it's more casual, more engaging. When I say 'bro' the
agent says it back." One agent, one prompt, two registers.

**Measured.** Two separate causes, both self-inflicted, found by printing the three phrase tables
side by side rather than by listening again:

1. The system prompt carried `"Reply entirely in {lang} ... never mix languages within a
   sentence"`. I added that line while fixing the currency bug. In English it constrains nothing.
   In Telugu and Hindi it forbids the English words those languages actually use on a phone -
   "service", "booking", "time" - so the model reached for literary equivalents nobody says aloud.
2. Variants were added to English only. Of the questions a caller hears most, English had three
   wordings each and Telugu and Hindi had **one**:

   | key | en-IN | hi-IN | te-IN |
   |---|---|---|---|
   | `ask_service` | 3 | 1 | 1 |
   | `ask_date` | 3 | 1 | 1 |
   | `ask_time` | 3 | 1 | 1 |
   | `ask_customer_name` | 3 | 1 | 1 |
   | `ask_phone_number` | 3 | 1 | 1 |
   | `checking` | 3 | 1 | 1 |
   | `anything_else` | 3 | 1 | 1 |

   A caller who is asked twice hears the identical sentence twice. That is the tell that the thing
   on the line is a form, and it was only ever fixed in English.

   Worse, `ask_service` was `"తప్పకుండా. మీకు ఏ సర్వీస్ కావాలి?"` / `"ज़रूर। आपको ..."` - carrying its own
   opener. With the acknowledgement in front it says two openers in a row, the exact
   `"Sure. Of course. ..."` bug fixed for English a week ago and never checked elsewhere.

**Changed.**
- Replaced the language rule with register guidance: reply in the language *as it is spoken on a
  phone*, keep the English words a speaker of that language would normally use, and mirror the
  caller's register - brisk for brisk, warm for warm - without copying slang they did not use.
  `money.py` now handles currency deterministically, so the constraint that caused this was
  obsolete anyway.
- Three spoken-register variants for all seven questions in Hindi and Telugu, and the built-in
  openers stripped from `ask_service` and `ask_need` in all three languages (English `ask_need`
  was `"Sure. What is this regarding?"` - the same bug, still live in English too).

**Result.** All three languages now have three wordings for every question a caller hears
repeatedly, and no question carries packaging. 537 runtime tests pass; ruff clean.

**Guarded.** The doubling test asserted English only, and only against `got_it`. It could never
have caught this: `"తప్పకుండా."` and `"ज़रूर।"` are heads of the *repeat* template, not acknowledgements.
It is now parametrised over all three languages and asserts `undecorate(text) == text`, which
covers every wrapper the phrase table defines. A second test asserts every language has more than
one way to ask - the asymmetry itself is now a failure, not something to notice on a call.

**Cost.** None. No extra tokens, no extra synthesis; the phrase table is deterministic.

**Not yet verified.** Both changes are correct by inspection and by test, but nobody has heard
them. The register change in particular is a prompt change, and a prompt change is only proven on
a live call.

---

## 2026-09-23 - Retrieval was running on a test stand-in, and could not read Indian languages

**Asked: is the knowledge base any good, and how fast is it?** Traced rather than assumed, and the
answer to the first was no.

**What was running.** Three embedding providers exist - `mock`, `gemini`, `local` - selected by
`VOICEOPS_EMBED_PROVIDER`, defaulting to `mock`. All **152 knowledge bases in the database were on
`mock`**, a deterministic hashed bag-of-words meant for tests: "sufficient for tenant-scoped
retrieval tests without any credentials", as its own docstring says.

**Why that is worse than it sounds.** Its tokeniser is `[a-z0-9]+`. ASCII only. Measured:

    english  nonzero dimensions =  9
    telugu   nonzero dimensions =  0      <- an empty vector
    hindi    nonzero dimensions =  0

Indic text embeds to all zeros, so it scores 0.00 against everything, and `min_score = 0.05` means
**nothing is ever returned**. On the real database, `సర్వీసెస్ ఏమిటి?` retrieved 0 chunks. For an
India-first product, retrieval was not degraded for Hindi and Telugu - it was absent, and the
caller was told we had no information however well the knowledge base covered it.

For English it is word overlap, which is why "what services do you provide" kept returning the
tenant's sentence about what a receptionist *can tell you* - it contains the word "services",
while the sentence that lists them does not.

**Benchmarked** with `scripts/retrieval_bench.py` - 12 questions over 6 passages, 6 of them not in
English, scored against the production threshold:

| provider | right passage first | in top 3 | returned nothing | per query |
|----------|--------------------|----------|------------------|-----------|
| mock     | 3/12               | 4/12     | **6/12**         | 0.0 ms    |
| local    | 8/12               | **12/12**| **0/12**         | 13.2 ms   |

Every one of mock's six empty answers was a non-English question.

**Changed.** `VOICEOPS_EMBED_PROVIDER=local` - `paraphrase-multilingual-MiniLM-L12-v2`, offline, no
API key, already installed. `.env` is now loaded into the process environment so one file
configures the whole thing, and the model is warmed in a background thread at startup because it
takes ~11 s to load and that wait would otherwise land on whoever asked the first question
mid-call. `scripts/reindex_knowledge.py` re-embeds existing knowledge bases; 154 re-indexed from
`mock/96` to `local/384`, 0 failed. The test suite is pinned to `mock` on purpose: deterministic,
instant, and independent of model weights.

**Answering the speed question, measured on a live call:**

    turn latency      1011 / 980 / 1120 ms     unchanged
    knowledge_search    29 /  34 /   35 ms     was 25-46 ms on mock

Retrieval itself is 16 ms on the real database, most of it the embedding. **Retrieval was never the
latency problem** - it was 1.1 ms before and returned the wrong passage, or none at all.

**Honest limits.** `local` still puts the "receptionist can provide information" passage first for
"what services do you provide" - but the right passage is now in the top 3, so the model sees it,
and that specific question is already answered deterministically from the catalogue. Gemini
(`text-embedding-004`, 768 dimensions) is likely better again and needs a free API key; the
benchmark takes `--providers mock,gemini,local` when one is available. And 154 knowledge bases were
re-indexed against chunks reassembled from storage, which is the only copy of the text we keep -
worth knowing before anyone edits the ingest pipeline.

---

## 2026-09-23 - Demo and real agents had drifted apart

**The question asked:** are these improvements tuned for the demo only? Checked rather than
assumed, and the answer was partly yes.

**What was already shared.** Everything in the runtime - the repetition fix, the currency fix,
phrase variation and acknowledgements, the failure handling, endpointing, cost metering - runs in
the worker, which does not know or care whether a call is a demo. Pace and expressiveness were
already in the console for real agents; adding them to the demo form brought the demo up to the
console, not the other way round.

**What had drifted.** Inspected every real agent in the database:

    agent built in the console   services: EMPTY   profile: EMPTY
    agent claimed from a demo    services: set     profile: set

A demo is built from a form, so its catalogue and profile are derived at creation. An agent built
in the console - a name, a knowledge base, some jobs - never had them derived by anything. So the
services fix could not fire for a real agent: it fell straight through to retrieval, which is the
bug that started all this.

**Fixed where every agent passes**, not in the creation paths: the signed runtime-config endpoint
now derives `services` and `profile` from the agent's knowledge base, reusing the demo's own
`derive_services` and `profile_text` so the two cannot drift again. Anything stored explicitly on
the workflow still wins. No migration, and nothing to keep in sync.

Measured against the real database afterwards:

| agent | services before | services after |
|-------|-----------------|----------------|
| Apex Dental Clinic | none | 12, from its knowledge base |
| Sunrise Dental Clinic | none | 5 |
| Biryani House (claimed demo) | 4 | 4, untouched |

**Two smaller gaps closed at the same time.**

- A real call that failed showed an operator only "failed". The reason was already on the
  `call.ended` event, so it is now on the call record and rendered in the console with a sentence
  saying what it means - "the account is out of credits, every call will fail until it is topped
  up" - rather than making someone read the event timeline. The demo page already did this for the
  caller; the console did not do it for the operator.
- `stt_language`, the setting the language benchmark produced, existed only as an environment
  variable. It is now in the agent editor with the measurement written beside it, so a tenant can
  choose by who actually calls them.

**Still not shared, deliberately:** the demo form derives its catalogue from what the guest types
in one box, while a real agent derives it from an indexed knowledge base. Same functions, different
inputs - that difference is the product working as intended.

---

## 2026-09-23 - Money said half in one language and half in another

**Reported and confirmed in the transcripts.** A Telugu reply carrying a price:

    ఇవి INR 5 లక్షల నుండి INR 10 లక్షల వరకు coverage ఇస్తాయి

The model writes prices the way India writes them down, one voice reads the whole line, and the
caller hears the amount in Telugu and the currency in English.

**Changed.** Currency markers (`₹`, `INR`, `Rs.`) are rewritten into the language of the sentence
carrying them, in all three. The **amount stays as digits** on purpose - the synthesiser reads
those correctly in whatever language it is set to, better than a hand-written number speller.

**Four bugs found by reading the output rather than trusting the code**, all mine, all before
shipping: a scale word split from its amount ("5 రూపాయలు లక్షల"); alternation order leaving a
stranded letter because "లక్ష" was listed before "లక్షల"; a greedy number match eating the full
stop ("1,200. rupees"); and stripping each streamed piece, which ran the words together
("Sofaధర", "రూపాయలుఅవుతుంది").

**A fifth only a live call could show.** Synthesis is fed clause by clause, so a price straddles
pieces. First "INR" | "32,999" put the currency in front of its amount - "ధర రూపాయలు32,999". Then,
after fixing that, "32,99" | "9" split the number itself - "ధర 32,99 రూపాయలు9". An unfinished money
expression is now held back to meet the rest of itself, and flushed at the end of the turn so it
can never vanish.

**Verified live:** `Comfort 3-Seater Sofa ధర 32,999 రూపాయలు.` and
`Nordic Queen Bed ధర 29,999 రూపాయలు.`

---

## 2026-09-23 - Following the caller's language: measured, then made a setting

**The question.** Should speech recognition be pinned to the agent's language, or detect per
utterance so the agent can follow a caller who switches?

**Measured**, one Telugu call carrying two English questions, same audio through both modes:

| | the Telugu question | the English questions | does the agent follow? |
|---|---|---|---|
| `configured` | exact - `సోఫా ధర ఎంత?` | mangled into Telugu-script nonsense (`నువ్వు కొట్టాలి కదా`) | no |
| `auto` | degraded to romanised `Sofa Dharayanta` | exact | yes |

So detection is not free: it buys real mid-call switching and pays for it by degrading the
language the agent was set up for. The September finding that auto-detect hurts still holds - but
it is a trade, not a defect, and which side is right depends on who calls.

**Changed.** `stt_language` is now a per-agent voice setting rather than a worker-wide environment
variable. A clinic whose callers all speak Telugu keeps `configured`; a showroom whose callers
code-switch sets `auto`. The default stays `configured`, because degrading the agent's own language
is the worse failure, and an unrecognised value falls back rather than breaking the call.

**Still true:** a caller who *asks* - "say that in English" - is followed immediately and the choice
sticks for the rest of the call, in either mode.

---

## 2026-09-23 - Making it sound like a receptionist rather than a form

**What was wrong.** All 47 phrase keys held exactly one fixed string, so the agent said the
identical sentence every single time, and it never took receipt of an answer before asking the
next thing. That combination is most of what "sounds like an instructed guide" actually is.

Two changes, both deterministic - no extra model call, no added latency.

**Variation.** A phrase value may now be several strings. They rotate rather than being picked at
random, so a call never repeats itself back to back and a test can still predict the order. The
rotation resets at the start of each call, so the second caller of the day is not met mid-cycle.
Varied so far: the five slot questions, the apology, "let me check", and the closing question, in
all three languages.

**Acknowledgement.** A short receipt - "Got it.", "Perfect.", "Right." - goes in front of the next
question, but *only when the turn actually moved forward*. The research is explicit that
backchannels ring hollow when someone is struggling, and "Got it." on top of "I didn't catch that"
would be worse than silence, so a turn that filled nothing gets no receipt.

**Before / after**, same booking, live:

    before                              after
    Which service do you need?          Which service do you need?
    What day would you prefer?          Got it. What day would you prefer?
    What time works best for you?       Perfect. What time works best for you?
    May I have your name, please?       Right. May I have your name, please?
    And a phone number...?              Sure. And a phone number...?

Turn latency on that call: 964 / 1090 / 1012 / 1010 ms. Unchanged - the phrasing is chosen from a
tuple, not generated.

**Two real bugs this surfaced.**

- `ask_service` variants carried their own opener ("Sure. Which service...") and the new receipt
  stacked on top: *"Sure. Of course. What were you looking to book?"*. The openers belong to the
  acknowledgement, not to the question; the variants are now bare questions, and a test asserts no
  question variant may begin with an opener.
- `phrase()` advances the rotation, so **inspecting** what the agent might say changed what it said
  next. Test helpers were doing exactly that. Added `variants()`, which reads without advancing.

**Test fallout, and what it means.** Eighteen tests failed, every one of them pinned to a single
exact sentence. They were rewritten to assert *what was asked* rather than *which words were used*
(`asks(line, "ask_date")`, `is_reask(line)`, `P.undecorate(...)`). Tests that pin prosody prevent
exactly this kind of change, which is worth knowing before the next one.

**Not done.** Adapting to the caller's own register - short answers to clipped questions, warmer
ones to chatty callers - is the harder half of sounding natural and is untouched. Domain wording
is partly handled: declarative goals already carry their own per-language questions, so a furniture
or insurance agent asks its own things, but the shared phrases are only domain-neutral, not
domain-aware.

---

## 2026-09-23 - The agent repeated itself, and searched for something it already knew

Both faults came out of one real Telugu call and one real English call, not from reasoning.

### The apology stacked, one layer per turn

By the end of the Telugu call the agent was saying:

    "క్షమించండి, నాకు అర్థం కాలేదు. క్షమించండి, నాకు అర్థం కాలేదు. క్షమించండి, నాకు అర్థం కాలేదు. అయితే..."

`last_spoken` holds what was **said** - apology included - and the re-ask template wraps it again:
`"Sorry, I didn't catch that. {question}"`. Feed the output back in and it nests. The repeat intent
did the same through `"Sure. {last}"`, which is why one turn began *"Sure. Sorry, I didn't
understand..."*.

Fixed by unwrapping before replaying. The prefixes are derived from the templates themselves, so a
new language needs no extra work, and every language's prefixes are stripped rather than only the
current one - speech recognition hands back an English wrapper inside a Telugu call often enough.

### "Say that again" replayed the apology instead of the answer

The caller asked for the services, got them, then asked twice more and got the apology read back
each time - because the most recent utterance was the apology. The engine now tracks the last line
that actually told the caller something, separately from the last line spoken, and replays that.
Re-asks and the fallback line are explicitly marked as non-answers.

### The services question was answered by searching for something we already hold

On the English call the agent said this three times before finally listing anything:

> "The receptionist can provide information about doctors, services, appointment availability,
> timings, and consultation fees."

That sentence is in the tenant's own business text, and it contains the word **services** - so
lexical retrieval ranked it above the sentence that lists the services, which does not use the
word. The catalogue is structured configuration the engine already has. It is now answered
deterministically from `workflow.services`: no retrieval, no model, right the first time.

Narrow on purpose - naming one service ("do you do root canals?") still goes to the catalogue
matcher, and a tenant with no catalogue still falls through to retrieval.

### Verified live, after

    user       What services do you provide?
    assistant  We offer teeth cleaning, fillings, root canal treatment, braces
               or dental implants. Would you like to book an appointment?      1043 ms
    user       Hmm                                            (silence - correct, the caller is listening)
    user       Can you tell me the services again?
    assistant  We offer teeth cleaning, fillings, root canal treatment...      1058 ms

No apology anywhere in the call. Telugu verified separately: "మళ్ళీ ఒకసారి చెప్పండి" now replays the
service list rather than the apology.

Regression tests are built from the real transcripts, and four of them were confirmed to fail when
the fix is neutralised. Two of the engine-level tests pass either way and are weaker than they
look - noted rather than dressed up.

### Still open, from the same transcripts

- **The wrong service reaches the confirmation.** The caller asked for a preventive health checkup
  and was read back "general physician consultations". Two causes: a service named in Telugu script
  does not match a Latin catalogue entry, and when a concept matches several entries the tie goes
  to the earliest in the catalogue rather than the closest.
- **Dates cost several turns.** "Thursday" was acknowledged and then followed by "which date?", and
  "24" was not understood until repeated as "24th".

---

## 2026-09-13 - Cost: the model was priced 7x low and tools were billed for nothing

**Checked every rate against the providers' published pricing**, not against what the code said.

| Rate | Was | Published | Verdict |
|------|-----|-----------|---------|
| Speech to text | INR 30/hour | INR 30/hour, per second | correct |
| Text to speech (bulbul:v3) | INR 30/10k chars | INR 30/10k chars | correct |
| Model input (Sarvam 105B) | INR 4/1M | **INR 29.28/1M** | **7.3x low** |
| Model output (Sarvam 105B) | INR 16/1M | **INR 73.2/1M** | **4.6x low** |
| Tool invocation | INR 0.20 | nobody charges this | **imaginary** |

Speech was already right. The model figures predated Sarvam's current price list. The per-tool fee
was a placeholder that had become a number on a dashboard: the built-in tools write to our own
database and a webhook calls the tenant's own endpoint, so nothing is billed to us. It was adding
roughly INR 0.06/min of cost that does not exist.

**Changed.** Corrected rates; tool cost defaults to zero with the per-tenant override kept for
anyone whose tool calls a metered API. The dashboard now reports **each service separately** -
transcription and synthesis were merged into one "speech" row, and since they are priced in
different units and move independently, the merged figure could not say which one to attack.

**History.** Stored per-call estimates were written at the old rates. `scripts/reprice_calls.py`
recomputes them from recorded usage: 74 repriced, 63 already correct, 40 skipped for having no
usage. Individual calls moved up to 24%; the total moved -0.44 INR of 552, because the model
correction and the tool correction pull opposite ways - which is exactly why the netting-out was
worth checking rather than assuming the total told the story.

**Measured after, on a real Hindi call (per minute):** transcription 0.11, voice 1.34, model 0.28,
tools 0.00 - **INR 1.73 for the services we actually buy**. Telephony (1.00) and platform (0.85)
remain per-deployment estimates and are labelled as such on the dashboard.

**Not modelled, deliberately.** Sarvam publishes a 25-65% cached-input discount; claiming it
without confirming we receive it would understate cost again.

---

## 2026-09-13 - Concurrency: the worker is fine, the provider is not

**Measured.** `scripts/concurrency_bench.py` runs N real calls at once against one worker.

| calls | answer wait | reply p50 | reply p90 | eou p50 | VAD lag | cut off |
|-------|-------------|-----------|-----------|---------|---------|---------|
| 1     | 3 s         | 2573 ms   | 2620 ms   | 321 ms  | 0       | 0/3     |
| 2     | 2 s         | 4338 ms   | 8494 ms   | 321 ms  | 0       | 0/6     |
| 3     | 3 s         | 2511 ms   | 12589 ms  | 322 ms  | 0       | 2/9     |

**Hypothesis refuted.** `num_idle_processes=1` suggested the second concurrent call would pay a
cold start. It does not: answer wait is flat, end of utterance never moves off 321 ms, and Silero
never fell behind realtime once. **Our worker is not the constraint at three concurrent calls.**

**What is.** Synthesis first-byte by level: 1 call p50 274 / max 562 ms; 2 calls p50 300 / max 365;
3 calls p50 267 / **max 8159 ms**. One request went quiet for 8.2 s. Ruled out first: no 429s or
quota errors anywhere in the log, and the stall happened on an already-open, reused connection
while fresh connections that run took 341-355 ms. It is the provider going quiet mid-stream.

**Changed.** `tts_conn_options` was never set, so synthesis ran on the library default of 10 s -
the LLM was bounded and TTS was not. Now 3 s with one retry. Checked before setting it: the plugin
applies this per received websocket message, not per request, so it bounds a stall without
truncating a long reply.

**Honest result.** Two further 3-call runs came back at p90 2636 ms and 2386 ms with 0/9 cut off -
but **no synthesis exceeded 3 s in either run** (max 364 ms), so the timeout never fired and the
improvement cannot be credited to it. The 8.2 s stall is intermittent: once in 10 requests, then
absent in the next 18. The bound is correct on its own terms; its effect is unproven.

### REVERTED 2026-09-23 - the bound broke real calls

The change was wrong and is out. It was checked against one of the plugin's three uses of that
value and shipped on that reading.

`conn_options.timeout` is spent three ways by the Sarvam plugin: `ws.receive()` per message (the
one that was checked), the REST call's `ClientTimeout(total=...)`, and the timeout for **opening**
a websocket. Three seconds is generous for receiving a message and too tight for a handshake, so
live calls started failing with `Failed to connect to Sarvam TTS WebSocket` - five times in one
session, during a real demo. The retry storm that followed inflated latency in **both** directions:
inbound lag 882/752/1922 ms and outbound 951/874/2266 ms, against ~175/230 ms when healthy.

Sarvam was measured healthy at the time (TCP+TLS 69-180 ms, full REST synthesis 724-881 ms), which
is what ruled the provider out and pointed back at the change.

After reverting, the same probe on the same machine:

| | with the 3 s bound | reverted |
|---|---|---|
| perceived | 2527 / 2402 / 8667 ms | **1058 / 1166 / 1137 ms** |
| inbound lag | 882 / 752 / 1922 ms | **175 / 196 / 157 ms** |
| outbound lag | 951 / 874 / 2266 ms | **230 / 426 / 367 ms** |
| synthesis failures | 5 | **0** |

`VOICEOPS_TTS_TIMEOUT_S` remains, defaulting to 0 (unset), so the failure path can still be
exercised deliberately in a drill. **The 8 s stall is real and still unhandled**: catching it needs
a mechanism that can tell a slow handshake from a silent stream, which this knob cannot express.

**Lesson worth keeping:** the benchmark that "proved" the bound safe ran two clean rounds in which
the timeout never fired. A guard whose code path never executes has not been tested, and saying so
at the time was right - but it should have blocked the change, not merely qualified it.

---

## 2026-09-13 - A failed synthesiser left the caller in silence, billing

**Found by failure injection**, not by waiting: forcing the TTS timeout to 0.15 s (below the
measured 220 ms floor) reproduces a provider that has stopped answering.

**Old behaviour.** The caller heard the greeting - which plays because it comes from the cache and
needs no synthesis - and then **silence for every question after it**. LiveKit treats a synthesis
failure as a per-turn error, so the session never closed, our failure classifier never fired, and
the call was recorded `completed / handled` while still billing for the minutes. A call that looks
connected, answers nothing, and reports success is the worst of the available failure modes.

**Changed.** Synthesis failures are counted per call; after two the call says so and ends. The
apology is pre-synthesised with the openings, because the one thing that cannot be relied on at
that moment is the synthesiser - it is spoken from the cache, in the caller's language.

**Verified by re-injection.** `synthesis failed (1/2)`, `(2/2)`, 5.1 s of apology audio played from
cache, room disconnected, call recorded `failed / error` with `speech_synthesis_unavailable` and
the caller-safe message. The demo page renders that as "The call could not continue" rather than
thanking the caller.

---

## 2026-09-13 - Fixed a flaky test rather than re-noting it

`test_the_console_lists_what_came_in_and_can_close_it` asserted a listing order the endpoint does
not promise: both requests land inside one timestamp tick and the tie-break is a random uuid, so
the assertion tested the uuid. It failed twice in this session. Now asserts what is actually
guaranteed - this tenant's two requests and nobody else's - and selects rows by identity rather
than position. 6 consecutive runs, 0 failures.

---

## 2026-09-13 - Rejected: tuning end of turn any further

Two more candidates were benchmarked after the 0.25 s change and both were rejected. Recording
them so nobody re-runs the experiment.

**Lower endpointing still (0.20 s, 0.15 s).** No gain and a worse tail:

| min delay | eou p50 | eou p90 | cut off |
|-----------|---------|---------|---------|
| 0.25 s    | 322 ms  | 326 ms  | 0/6     |
| 0.20 s    | 321 ms  | 327 ms  | 0/6     |
| 0.15 s    | 321 ms  | 804 ms  | 0/6     |

p50 does not move below 0.25 s, so the configured delay has stopped being the binding constraint,
and at 0.15 s the p90 more than doubles.

**Shorter VAD silence (0.3 s -> 0.2 s).** Actively worse:

| vad silence | eou p50 | eou p90 | cut off |
|-------------|---------|---------|---------|
| 0.3 s       | 388 ms  | 441 ms  | 0/6     |
| 0.2 s       | 603 ms  | 752 ms  | 0/6     |

Same mechanism in both: a shorter silence window splits one utterance into several, the rule
detector correctly judges the fragments unfinished, and the turn waits for
`max_endpointing_delay` instead of the short one. Cutting the wait shorter makes it longer.

**Conclusion.** End of turn is at its floor for this design, around 320-390 ms. Moving it further
needs a different mechanism - semantic end-of-turn prediction, or STT that signals finality - not
another value in the same two knobs.

**Measurement caveat, which applies to everything above.** Absolute values drift about 60-70 ms
between runs: end of utterance at the same settings measured 321, 322 and 388 ms on three separate
occasions. Every comparison here is therefore *paired* - candidates are measured in one run,
back to back, which controls for that drift. Single-run absolute numbers should not be quoted
against numbers from another day.

---

## 2026-09-13 - End of utterance: 0.4 s -> 0.25 s, on evidence that the old reason expired

**Observed.** With the reply timer fixed (below), end of utterance was the largest controllable
stage: p50 456 ms, p90 480 ms across 46 turns, against a transcription delay of only 210 ms.
Transcription was the binding constraint on 7 of 46 turns, so 85% of turns were waiting on the
configured delay and nothing else.

**The old decision.** On 2026-09-05 this was raised from 0.25 s to 0.4 s because a 0.6 s
mid-sentence pause split 3/3 questions into two turns. That reasoning was sound at the time and
was recorded in the code.

**Hypothesis.** The rule turn detector, added after that measurement, extends an unfinished
sentence to `max_endpointing_delay`. If it is doing its job the 0.15 s tax on every turn is paying
for protection that already exists elsewhere.

**Measured.** `scripts/endpointing_bench.py` - a two-sided benchmark, because endpointing trades
latency against cutting callers off and a latency-only number will happily recommend a setting
that talks over people. Six turns per setting, 0.9 s pause stressor:

| min delay | eou p50 | eou p90 | perceived p50 | perceived p90 | cut off |
|-----------|---------|---------|---------------|---------------|---------|
| 0.40 s    | 402 ms  | 414 ms  | 1385 ms       | 1433 ms       | 0/6     |
| 0.25 s    | 321 ms  | 342 ms  | 1308 ms       | 1387 ms       | 0/6     |

**Control.** With `VOICEOPS_RULE_TURN_DETECTION=0` at 0.25 s the same audio produced 1/3 false
interruptions, an 11.2 s turn and one question never answered at all. The detector is demonstrably
what makes the shorter delay safe - not luck, and not the stressor failing to bite (halting
questions measured exactly 0.9 s longer than fluent ones).

**Result.** Adopted 0.25 s. End of utterance p50 -81 ms (-20%), perceived p50 -77 ms. Confirmed on
the shipped default: 1152 / 1276 / 1574 ms, 0/3 false interruptions.

**Caveat.** The stressor is synthetic speech with a pause in a known place. Real callers pause
where they like, and 0/6 here is encouraging rather than proof. `VOICEOPS_MIN_ENDPOINTING_DELAY`
rolls it back without a deploy. Going below 0.25 s looks unpromising: eou floored at ~321 ms for
both 0.30 s and 0.25 s, so something else binds under it - worth finding before tuning further.

---

## 2026-09-13 - Time the reply to real audio, not to the speech task

**Observed.** The worker reported per-turn latency of 556-790 ms while the caller-side probe
measured 2245-2668 ms on the same turns. The gap was reproducible and had previously been
hand-waved as "network".

**Measured.** TCP/TLS RTT to the LiveKit edge is 70-160 ms, so the network could not account for
1.5-1.9 s. Reading the session timeline turn by turn showed `agent_state_changed -> speaking`
firing at 16.200 with the TTS first byte at 17.210 - the reply was "speaking" a full second before
any audio existed.

**Changed.** `TurnTracker.agent_first_audio()` records the instant derived from the TTS metrics
(`timestamp - duration + ttfb`). `ttfa_ms` measures to that instant; `ttfa_measured_to` says
whether it is real audio or the old estimate; `synthesis_wait_ms` reports the silence between the
task starting and audio existing.

**Result.** Latency numbers are now consistent with the caller's experience: worker 910 ms against
1494 ms perceived, the difference being outbound transport and the probe's own onset threshold.
No runtime behaviour changed - this is an instrument fix, and it moved the top bottleneck from
"unknown/network" to "end of utterance, 401-607 ms".

**Rejected.** Timing from the first audio frame at the room output would be more direct, but it
means wrapping LiveKit's audio sink; the TTS metrics already carry the exact instant and cost
nothing.

---

## 2026-09-13 - Speak each line in the language it is written in

**Observed.** A caller on a Hindi agent asked three times for a price in English. The agent
complied in words - "The price is 32,999 rupees" - but the number was still spoken in Hindi.

**Measured.** The reply text was English while the synthesiser was still configured `hi-IN`;
Sarvam renders digits in the voice's language, not the text's.

**Changed.** `script_language.language_of_text()` picks the synthesis language from the script of
each line. Explicit requests ("say it in English", and the Devanagari transliterations Sarvam
produces for spoken English) switch the conversation deterministically and stick for the rest of
the call, so the transcriber's configured language cannot undo the caller's choice.

**Result.** Same audio, before: turn 3 reverted to Hindi. After: stayed English, number included.

**Rejected.** Sarvam STT auto-detect would allow implicit switching, but an earlier measurement
showed it corrupting sub-second utterances. Not taken without a benchmark.

---

## 2026-09-13 - Report failed calls as failed

**Observed.** A call that died mid-sentence when the speech provider refused us was recorded as
`status: completed, outcome: handled`, and the demo page thanked the caller for trying.

**Changed.** The session's closing error is classified (`provider_quota`,
`speech_recognition_unavailable`, ...) and reported as a failed call; the page distinguishes a
finished call, a failed one, and an unreachable server.

**Result.** Verified by killing the control plane under a live page: the guest is told the server
is unreachable instead of seeing a silent dead call.
