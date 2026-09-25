"""Pure helpers inside the LiveKit worker that can be exercised without a call.

The worker module imports the LiveKit stack; these tests skip when it is not installed.
"""
from __future__ import annotations

import asyncio

import pytest

worker = pytest.importorskip("voiceops_runtime.worker")


def _collect(gen):
    async def run():
        return [c async for c in gen]
    return asyncio.run(run())


def test_the_model_path_has_no_one_moment_filler():
    """The filler never played early (synthesis waits for the first sentence); it only delayed the
    answer, and was glued in front of goodbyes."""
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py").read_text(
        encoding="utf-8")
    assert "_with_ack(" not in src and "async for chunk in guarded:" in src


def test_chunk_text_reads_strings_and_chat_chunks():
    class Delta:
        content = "hi"

    class Chunk:
        delta = Delta()

    assert worker._chunk_text("plain") == "plain"
    assert worker._chunk_text(Chunk()) == "hi"
    assert worker._chunk_text(object()) == ""


def test_digits_keeps_the_last_ten():
    assert worker._digits("+91 98480 12345") == "9848012345"
    assert worker._digits(None) == ""


def test_overlapping_stt_fragments_are_deduplicated():
    text = "I want Want to Book a root canal for for tomorrow At At 4 PM"
    assert worker._dedupe_words(text) == "I want to Book a root canal for tomorrow At 4 PM"
    assert worker._dedupe_words("no no that is all") == "no that is all"  # a repeated word is still one word


def test_tool_call_markup_from_the_model_is_never_spoken():
    async def bad():
        yield "\n<tool_call>lookup_clinic_info\n"
        yield "<arg_key>query</arg_key><arg_value>hours</arg_value></tool_call>"

    assert _collect(worker._spoken_model_stream(bad(), "What day would you prefer?")) == ["What day would you prefer?"]


def test_prose_from_the_model_passes_through_once_proven():
    async def good():
        yield "We are "
        yield "open until 7 PM "
        yield "on <b>weekdays</b>."

    out = _collect(worker._spoken_model_stream(good(), "fallback"))
    assert "".join(out) == "We are open until 7 PM on weekdays."


def test_empty_model_answer_becomes_the_fallback():
    async def empty():
        yield ""

    assert _collect(worker._spoken_model_stream(empty(), "How can I help?")) == ["How can I help?"]


def test_legacy_tool_instructions_are_dropped_from_tenant_prompts():
    prompt = ("You are the warm, efficient AI voice receptionist for Satwik Dental Clinic. Reply in the SAME "
              "language the caller speaks. Never invent facts; always use lookup_clinic_info for anything about "
              "hours. Use book_appointment to confirm, then read back the booking ID. Never give medical advice.")
    persona = worker._persona_from_prompt(prompt)
    assert persona.startswith("You are the warm, efficient AI voice receptionist for Satwik Dental Clinic.")
    assert "lookup_clinic_info" not in persona and "booking ID" not in persona
    assert persona.endswith("Never give medical advice.")


def test_profile_combines_config_and_knowledge_without_repeating_itself():
    about = ["Satwik Dental Clinic is on the 2nd floor of Sai Plaza, Kondapur. We are open Monday to Saturday 9 AM "
             "to 8 PM.", "We accept UPI, cards and cash."]
    profile = worker._build_profile("Satwik Dental Clinic", ["general dentistry", "braces"], {"hours": "9 AM to 8 PM"},
                                    about, extra="Family-run since 2010.")
    assert profile.startswith("Business: Satwik Dental Clinic. Services: general dentistry, braces. "
                              "Hours: 9 AM to 8 PM")
    assert "Family-run since 2010." in profile and "We accept UPI" in profile
    assert len(worker._build_profile("X", [], {}, ["word " * 400])) <= 900


# --- the reply timer must stop when audio exists, not when the task starts ---
# Measured on a real call: the session announced "speaking" at 16.200 while the synthesiser's first
# byte did not arrive until 17.210. Timing the reply from the announcement reported 556 ms for a
# turn the caller waited 2510 ms on, which sent optimisation at the wrong stage.

class _TTSMetrics:
    type = "tts_metrics"

    def __init__(self, timestamp, duration, ttfb):
        self.timestamp, self.duration, self.ttfb = timestamp, duration, ttfb
        self.audio_duration, self.characters_count = 5.0, 100
        self.streamed, self.connection_reused, self.speech_id = True, True, "s1"


def test_the_first_audio_instant_is_derived_from_the_tts_metrics():
    from voiceops_runtime.worker import _turn_metric_summary

    # Segment finished at t=1000.0 after running 3.0 s, first byte 0.25 s in -> audio at 997.25.
    out = _turn_metric_summary(_TTSMetrics(timestamp=1000.0, duration=3.0, ttfb=0.25))
    assert out["kind"] == "tts" and out["ttfb_ms"] == 250
    assert abs(out["first_audio_wall"] - 997.25) < 1e-6


def test_a_metrics_object_missing_timing_does_not_break_the_turn():
    from voiceops_runtime.worker import _turn_metric_summary

    bad = _TTSMetrics(timestamp=None, duration=3.0, ttfb=0.25)
    out = _turn_metric_summary(bad)
    assert out["first_audio_wall"] is None and out["ttfb_ms"] == 250


def test_the_turn_reports_when_it_was_measured_to_real_audio():
    from voiceops_runtime.turn_tracker import TurnTracker

    t = TurnTracker(config_key="k")
    t.caller_started(100.0)
    t.caller_stopped(101.0)
    t.agent_speaking(101.4)          # the task started here ...
    t.agent_first_audio(102.2)       # ... but nothing was audible until here
    t.agent_done(105.0)
    t.caller_started(106.0)
    s = t.caller_stopped(106.5)
    assert s["ttfa_ms"] == 1200 and s["ttfa_measured_to"] == "audio"
    assert s["synthesis_wait_ms"] == 800     # silence the caller sat through


def test_without_tts_timing_the_old_estimate_is_used_and_labelled():
    from voiceops_runtime.turn_tracker import TurnTracker

    t = TurnTracker(config_key="k")
    t.caller_started(100.0)
    t.caller_stopped(101.0)
    t.agent_speaking(101.4)
    t.agent_done(105.0)
    t.caller_started(106.0)
    s = t.caller_stopped(106.5)
    assert s["ttfa_ms"] == 400 and s["ttfa_measured_to"] == "speech_start"
    assert s["synthesis_wait_ms"] is None


# --- when the synthesiser stops producing audio ------------------------------
# Failure injection (TTS timeout forced below its floor) showed the old behaviour: the caller heard
# the cached greeting and then silence for every question, the session never closed, and the call
# was recorded as completed/handled while still billing for the minutes.

def test_every_spoken_language_has_a_voice_lost_line():
    """The apology is said when synthesis is down, so it must exist wherever we greet."""
    from voiceops_runtime.opening import DISCLOSURE
    from voiceops_runtime.worker import VOICE_LOST_MESSAGE

    assert set(VOICE_LOST_MESSAGE) >= set(DISCLOSURE), "a language we greet in but cannot apologise in"
    for lang, text in VOICE_LOST_MESSAGE.items():
        assert text.strip() and len(text) < 200, lang


def test_the_apology_is_written_in_the_script_of_its_own_language():
    """It is played from the cache with that language's voice; wrong script would read as noise."""
    from voiceops_runtime.script_language import language_of_text
    from voiceops_runtime.worker import VOICE_LOST_MESSAGE

    for lang, text in VOICE_LOST_MESSAGE.items():
        assert language_of_text(text, lang) == lang, (lang, text)


def test_a_single_failure_does_not_end_a_good_call():
    """The library retries once on its own; ending on the first error would cut off healthy calls."""
    from voiceops_runtime.worker import MAX_SILENT_TURNS

    assert MAX_SILENT_TURNS >= 2


# --- which language speech recognition listens in -----------------------------
# Measured 2026-09-23 on one Telugu call carrying two English questions: "configured" transcribes
# the agent's own language exactly but mangles the other one and never switches; "auto" gets the
# other language right and follows the caller, at the cost of romanising the agent's own. The right
# answer differs per business, so it is configuration, not a constant.

def _mode(voice: dict) -> str:
    """The resolution the worker performs, in isolation."""
    from voiceops_runtime.worker import STT_LANGUAGE_MODE

    mode = str(voice.get("stt_language") or STT_LANGUAGE_MODE).strip().lower()
    return mode if mode in ("configured", "auto") else STT_LANGUAGE_MODE


def test_the_default_keeps_the_agents_own_language_accurate():
    """Degrading the language the agent was set up for is the worse of the two failures."""
    from voiceops_runtime.worker import STT_LANGUAGE_MODE

    assert STT_LANGUAGE_MODE == "configured"
    assert _mode({}) == "configured"


def test_a_tenant_with_code_switching_callers_can_opt_into_detection():
    assert _mode({"stt_language": "auto"}) == "auto"
    assert _mode({"stt_language": "AUTO"}) == "auto"


def test_an_unrecognised_setting_falls_back_rather_than_breaking_the_call():
    for bad in ("english", "", "true", None, 7):
        assert _mode({"stt_language": bad}) == "configured", bad


def test_the_idempotency_key_fits_the_column_and_carries_no_caller_details():
    from voiceops_runtime.worker import idempotency_key

    call = "voiceops-demo-02ec694b-3306-4d10-8f14-7f868530b2d4-224b5c"
    args = {"caller_name": "Satwik", "phone": "9848012345", "message": "call me back about braces " * 5}
    key = idempotency_key(call, "take_message", args)
    assert key and len(key) <= 100
    assert "9848012345" not in key and "Satwik" not in key
    assert key == idempotency_key(call, "take_message", dict(reversed(list(args.items())))), "order-free"
    assert key != idempotency_key(call + "x", "take_message", args), "another call is another write"
    assert idempotency_key(call, "check_availability", {"date": "2026-09-26"}) is None, "reads are not keyed"
    assert idempotency_key(call, "find_appointment", {"phone": "9848012345"}) is None, "reads are not keyed"


@pytest.mark.parametrize("tool", ["create_lead", "create_order", "create_ticket", "take_message",
                                  "book_appointment", "transfer_to_human"])
def test_a_configured_jobs_tool_is_a_write_unless_it_only_reads(tool):
    """A job's action is whatever tool its template names; only the engine's two reads are exempt."""
    from voiceops_runtime.worker import idempotency_key, ran_a_write

    assert ran_a_write([tool]) and ran_a_write(["check_availability", tool])
    assert idempotency_key("call-1", tool, {"phone": "9848012345"}) is not None
    assert not ran_a_write(["check_availability", "find_appointment"]) and not ran_a_write([])


def test_a_config_the_control_plane_cannot_send_falls_back_to_the_last_one(monkeypatch):
    """A failed fetch used to be cached as {} for the TTL: a nameless receptionist for 30 s."""
    from voiceops_runtime import worker

    replies = [{"prompt": "You are the receptionist at Aarogya Dental Care."}, {}]

    class Client:
        def __init__(self, *a, **k):
            pass

        def fetch(self, agent_id):
            return replies.pop(0)

    monkeypatch.setattr(worker, "AgentConfigClient", Client)
    monkeypatch.setattr(worker, "_config_cache", {})
    first = worker._fetch_config("org-1", "agent-1")
    stamp, cfg = worker._config_cache[("org-1", "agent-1")]
    worker._config_cache[("org-1", "agent-1")] = (stamp - 10_000, cfg)       # past its TTL
    assert worker._fetch_config("org-1", "agent-1") == first, "the last config beats none at all"


def test_a_config_never_fetched_is_empty_not_invented(monkeypatch):
    from voiceops_runtime import worker

    class Client:
        def __init__(self, *a, **k):
            pass

        def fetch(self, agent_id):
            return {}

    monkeypatch.setattr(worker, "AgentConfigClient", Client)
    monkeypatch.setattr(worker, "_config_cache", {})
    assert worker._fetch_config("org-1", "agent-1") == {}
    assert ("org-1", "agent-1") not in worker._config_cache, "a failure is not remembered as a config"


@pytest.mark.parametrize(("reply", "expected"), [
    ({"found": True, "organization_id": "o", "agent_id": "a"}, "route"),
    ({"found": False, "reason": "not_found"}, {}),
    (RuntimeError("control plane down"), None),
    ("not json", None),
])
def test_the_number_lookup_tells_not_routed_from_unreachable(monkeypatch, reply, expected):
    from voiceops_runtime import worker

    def post(*a, **k):
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(worker.http_client, "signed_post", post)
    monkeypatch.setattr(worker, "_known_routes", {})
    got = worker._lookup_number("+91 40 4500 1234")
    if expected == "route":
        assert got == reply and worker._known_routes["4045001234"] == reply
    else:
        assert got == expected and not worker._known_routes


def test_the_worker_hangs_up_on_a_call_no_business_can_be_found_for():
    """Source-level: an unrouted phone call gets the apology, not a receptionist, and no tenant."""
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py").read_text(
        encoding="utf-8")
    assert "route_phone_call(looked_up" in src
    assert "if unrouted:\n        opening = VOICE_LOST_MESSAGE" in src
    assert "hanging up: no business could be found" in src
    assert src.count("allow_interruptions=not unrouted") == 2, "the apology is not a conversation"
    assert "elif cfg_task is not None:\n        cfg_task.cancel()" in src, "the default's config fetch is dropped"


@pytest.mark.parametrize(("url", "secret", "refused"), [
    ("http://127.0.0.1:8000", "insecure-dev-event-secret-change-me", False),   # a laptop
    ("http://localhost:8000", "short", False),
    ("https://api.voiceops.in", "insecure-dev-event-secret-change-me", True),
    ("https://api.voiceops.in", "too-short-secret", True),
    ("https://api.voiceops.in", "x" * 40, False),
])
def test_the_worker_will_not_sign_for_a_remote_control_plane_with_a_weak_secret(url, secret, refused):
    from voiceops_runtime.worker import insecure_setup

    assert (insecure_setup(url, secret) is not None) is refused


_STORED_PROMPT = ("You are the receptionist for SecureShield Insurance. Speak warmly and briefly. Answer only from "
                  "the business information; if something is not in it, say you will check with the team and "
                  "offer to take a message. Never give legal advice.")


def test_a_stored_prompt_loses_its_promise_sentence_and_is_never_cut_mid_sentence():
    """156 of 170 stored prompts told the model to offer to take a message; the worker kept it, cut
    mid-word ("...and offer to take"), ahead of the instructions that forbid it."""
    from voiceops_runtime.worker import _persona_from_prompt

    persona = _persona_from_prompt(_STORED_PROMPT)
    assert "take a message" not in persona and "check with the team" not in persona
    assert persona.endswith((".", "!", "?")), "whole sentences only"
    assert "Never give legal advice." in persona


def test_the_model_is_never_told_to_offer_or_promise_a_call_back():
    from voiceops_runtime.worker import AGENT_INSTRUCTIONS

    assert "take a message" not in AGENT_INSTRUCTIONS and "check with the team" not in AGENT_INSTRUCTIONS
    assert "Never promise or offer a call back" in AGENT_INSTRUCTIONS
    # Every tenant, whatever its stored prompt says or however long its persona is.
    assert "Never give medical, legal or financial advice." in AGENT_INSTRUCTIONS


def test_a_long_first_sentence_does_not_drop_the_shorter_ones_after_it():
    from voiceops_runtime.worker import _persona_from_prompt

    long_first = "You are the receptionist for " + "a very long business name " * 14 + "Limited."
    persona = _persona_from_prompt(long_first + " Speak warmly. Never give legal advice.", max_chars=120)
    assert "Speak warmly." in persona and "Never give legal advice." in persona


def test_the_worker_follows_the_model_with_the_engines_offer_and_reports_what_was_heard():
    """Source-level: the llm_node lives inside the LiveKit entrypoint."""
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py").read_text(
        encoding="utf-8")
    assert "engine.model_follow_up(" in src
    assert "engine.note_heard(text, interrupted=" in src
    # The fallback for a model reply with nothing speakable is a statement; the offer that follows
    # it is the engine's, counted and armed. "check_with_team" was an offer nobody counted.
    assert '"check_with_team"' not in src
    # A cached first line plays at once and the rest of the reply is synthesised in the same segment
    # (two segments made LiveKit push the second one's audio in a burst: a hole in the voice).
    assert "cached_then_synthesised(" in src and "FlushSentinel" not in src
    assert "_voice_follows_text" not in src, "the voice is chosen once per reply"
    assert src.count("_reply_voice(") >= 3


# ---- review of 2026-09-25, second pass ------------------------------------------------------------

def test_what_was_said_is_the_pieces_joined_exactly_so_an_unheard_offer_is_cleared():
    """Model deltas joined with spaces ("SecureShield 's") never matched what LiveKit reported."""
    from tests.test_review_refinements import insurance
    from voiceops_runtime.worker import _said_text

    e, _ = insurance()
    e.state.last_question = "What does the gold plan cover?"
    pieces = ["Yes, SecureShield", "'s", " Gold", " plan covers", " up to 10 lakh.",
              " Shall I have our team call you back?"]
    reply = _said_text(pieces)
    e.note_spoken(reply)
    assert e.state.awaiting == "offer_message"
    e.note_heard("Yes, SecureShield's Gold plan covers", interrupted=True, said=reply)
    assert e.state.awaiting is None and e.state.unheard[1] == "Shall I have our team call you back?"


def test_a_telugu_reply_split_mid_word_is_compared_as_one_text():
    from tests.test_review_refinements import insurance
    from voiceops_runtime.worker import _said_text

    e, _ = insurance("te-IN")
    pieces = ["గోల్డ్ ప్లాన్ ప్రీమి", "యం 12,000 రూపాయలు.", " దీని పూర్తి వివరాలతో మా టీమ్ మీకు కాల్ చేయమంటారా?"]
    reply = _said_text(pieces)
    e.note_spoken(reply)
    assert e.state.awaiting == "offer_message"
    e.note_heard("గోల్డ్ ప్లాన్ ప్రీమియం 12,000", interrupted=True, said=reply)
    assert e.state.awaiting is None
    assert e.state.unheard[1] == "దీని పూర్తి వివరాలతో మా టీమ్ మీకు కాల్ చేయమంటారా?"


def test_the_merge_joins_only_the_fragments_since_the_snapshot():
    from voiceops_runtime.worker import _merge_plan

    assert _merge_plan(["yes", "hold on", "no"], 1) == ["hold on", "no"]
    assert _merge_plan(["take my", "details"], 0) == ["take my", "details"]
    assert _merge_plan(["a"], 5) == []


def test_a_reply_that_never_played_is_not_awaited_and_its_news_is_said_again():
    """After a booking, "no wait" over the unplayed confirmation got "Goodbye" and a hang-up."""
    from tests.test_engine import FakeTools, make_engine, say

    tools = FakeTools()
    e = make_engine("en-IN", tools=tools)
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    confirmation = say(e, "yes")
    assert e.state.awaiting == "anything_else"
    e.note_heard("", interrupted=True, said=confirmation)
    assert e.state.awaiting is None
    say(e, "no wait")
    assert not e.decision.end_call and not e.state.closed

    e = make_engine("en-IN", tools=FakeTools())
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    confirmation = say(e, "yes")
    e.note_heard("", interrupted=True, said=confirmation)
    again = say(e, "okay")
    assert "confirmed" in again.lower(), "the booking news the caller never heard is said again"


def test_the_worker_cancels_a_pending_hang_up_when_a_merge_reopens_the_call():
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py").read_text(
        encoding="utf-8")
    assert '_current["hangup"] = asyncio.create_task(_hang_up_after_playout())' in src
    assert "hangup.cancel()" in src
    assert '_merge["wrote"] = _merge["wrote"] or ran_a_write(decision.tools_used)' in src
    assert "if _can_merge(_merge, pending, now):" in src
    # One word commits while the reply is still being prepared, so the merge can hear it.
    assert 'session.options.interruption["min_words"]' in src


_RULE = "Refunds are given within 7 days."
_WHOLE_RULE = _RULE + " After 7 days a 20 percent fee applies, unless the product arrived damaged."


@pytest.mark.parametrize("chunks", [
    [_RULE, "Delivery is free in Hyderabad.", _WHOLE_RULE],
    [_RULE, _WHOLE_RULE, "Delivery is free in Hyderabad."],
])
def test_the_whole_rule_replaces_its_opening_sentence_in_the_passage_slots(chunks):
    """The fuller passage was dropped as a repeat of the sentence it begins with, exceptions and all."""
    from voiceops_runtime.conversation import grounding as G

    assert G.distinct_passages(chunks, 2) == [_WHOLE_RULE, "Delivery is free in Hyderabad."]


def test_a_passage_inside_one_already_kept_adds_nothing():
    from voiceops_runtime.conversation import grounding as G

    assert G.distinct_passages([_WHOLE_RULE, _RULE, "Delivery is free."], 2) == [_WHOLE_RULE, "Delivery is free."]
    both = "Delivery is free. " + _RULE
    assert G.distinct_passages(["Delivery is free.", _RULE, both, "Open daily."], 2) == [both, "Open daily."], \
        "one passage holding two kept ones takes the first's place and frees the other's slot"


# ---- words said over the goodbye (review of 2026-09-25, third pass) --------------------------------

def _listen_over_goodbye(speaking_for: float, *, late_at: float | None = None, **limits) -> tuple[str, float]:
    """Run the hang-up's wait against a caller who talks for ``speaking_for`` seconds."""
    import time

    async def run():
        late = asyncio.Event()
        start = time.monotonic()
        if late_at is not None:
            asyncio.get_running_loop().call_later(late_at, late.set)
        why = await worker._await_late_words(late, lambda: time.monotonic() - start < speaking_for,
                                             poll_s=0.01, **limits)
        return why, time.monotonic() - start
    return asyncio.run(run())


def test_the_room_stays_open_while_the_caller_is_still_talking_over_the_goodbye():
    """A fixed listen window closed the room on a caller mid-sentence: their turn commits only after they stop."""
    why, took = _listen_over_goodbye(0.4, listen_s=0.1, grace_s=0.1, max_s=3.0)
    assert why == "quiet" and took >= 0.48, "past the listen window: until they stop, and a moment for the turn"


def test_a_quiet_caller_gets_only_the_listen_window():
    why, took = _listen_over_goodbye(0.0, listen_s=0.2, grace_s=0.05, max_s=3.0)
    assert why == "quiet" and 0.18 <= took < 1.0


def test_a_caller_who_never_stops_is_not_listened_to_for_ever():
    why, took = _listen_over_goodbye(99.0, listen_s=0.05, grace_s=0.05, max_s=0.3)
    assert why == "cap" and 0.28 <= took < 1.5


def test_a_goodbye_the_callers_turn_confirmed_closes_the_room_at_once():
    why, took = _listen_over_goodbye(99.0, late_at=0.05, listen_s=2.0, grace_s=2.0, max_s=5.0)
    assert why == "heard" and took < 1.0


def test_the_late_turn_signal_exists_before_the_goodbye_has_played():
    """Made after playout, a "bye" committed while the goodbye drained found nothing to mark: 4 s of silence."""
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py").read_text(
        encoding="utf-8")
    made = src.index('_current["late_turn"] = asyncio.Event()')
    assert made < src.index('_current["hangup"] = asyncio.create_task(_hang_up_after_playout())')
    assert 'late = _current.get("late_turn") or asyncio.Event()' in src
    assert "if not late.is_set() and" in src, "a goodbye already confirmed does not wait again"
    assert src.count("_cancel_hangup()") >= 2, "a merge and a reopen both drop the hang-up and its signal"


def test_cached_audio_counts_as_the_replys_first_audio():
    from voiceops_runtime.turn_tracker import TurnTracker

    t = TurnTracker()
    t.caller_stopped(100.0)
    t.eou({"speech_id": "s1"}) if hasattr(t, "eou") else None
    t.agent_first_audio(100.55)
    t.agent_first_audio(102.30, "s1")
    assert t._cur is None or t._cur.get("agent_audio_wall") == 100.55
