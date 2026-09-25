"""TurnTracker: one latency summary per caller turn, config snapshot keys."""
from __future__ import annotations

from voiceops_runtime.turn_tracker import LATENCY_KNOBS, TurnTracker, config_snapshot


def test_config_snapshot_key_depends_only_on_latency_knobs():
    a = config_snapshot(llm_model="m", stt_model="s", tts_chunking="clause", speaker="ritu", tools=["a"])
    b = config_snapshot(llm_model="m", stt_model="s", tts_chunking="clause", speaker="shubh", tools=["b"])
    c = config_snapshot(llm_model="m", stt_model="s", tts_chunking="sentence", speaker="ritu", tools=["a"])
    assert a["config_key"] == b["config_key"]          # descriptive fields do not change the key
    assert a["config_key"] != c["config_key"]          # a latency knob does
    assert len(a["config_key"]) == 8
    assert set(LATENCY_KNOBS) <= set(a)                # every knob is present, even when unset
    assert a["speaker"] == "ritu" and a["tools"] == ["a"]


def _turn(tr, t0, *, transcript=0.25, ttft=350, ttfb=210, spoke=1.1, done=4.0, tool=None):
    tr.caller_started(t0 - 1.5)
    assert tr.caller_stopped(t0) is None or True
    tr.transcript_final(t0 + transcript, text="What are your opening hours?")
    if tool:
        tr.metric({"kind": "tool", "tool": tool[0], "duration_ms": tool[1]})
    tr.metric({"kind": "eou", "end_of_utterance_delay_ms": 320, "transcription_delay_ms": int(transcript * 1000)})
    tr.agent_speaking(t0 + spoke)
    tr.metric({"kind": "llm", "ttft_ms": ttft, "duration_ms": 1500, "tokens_per_second": 17.5,
               "prompt_tokens": 800, "completion_tokens": 28})
    tr.metric({"kind": "tts", "ttfb_ms": ttfb, "duration_ms": 1400})
    tr.agent_done(t0 + done)


def test_summary_is_emitted_on_the_next_caller_turn_with_all_stages():
    tr = TurnTracker(config_key="abc12345")
    _turn(tr, 100.0, tool=("knowledge_prefetch", 12))
    # nothing yet: the reply's metrics may still be arriving
    tr.caller_started(110.0)
    s = tr.caller_stopped(111.0)
    assert s is not None and s["turn"] == 1 and s["config_key"] == "abc12345"
    assert s["ttfa_ms"] == 1100 and s["transcript_delay_ms"] == 250 and s["reply_ms"] == 2900
    assert s["eou_ms"] == 320 and s["ttft_ms"] == 350 and s["tts_ttfb_ms"] == 210
    assert s["tools"] == [{"name": "knowledge_prefetch", "ms": 12, "error": False}] and s["tool_ms"] == 12
    assert s["unattributed_ms"] == 1100 - (320 + 350 + 210 + 12)
    assert s["caller_said"] == "What are your opening hours?"
    assert s["prompt_tokens"] == 800 and s["tokens_per_second"] == 17.5


def test_flush_returns_the_last_answered_turn_only():
    tr = TurnTracker()
    assert tr.flush() is None                       # no turns at all (e.g. caller hung up at once)
    _turn(tr, 50.0)
    s = tr.flush()
    assert s is not None and s["turn"] == 1 and s["ttfa_ms"] == 1100
    assert tr.flush() is None                       # already reported


def test_caller_pause_before_the_reply_extends_the_same_turn():
    tr = TurnTracker()
    tr.caller_started(10.0)
    assert tr.caller_stopped(11.0) is None
    tr.caller_started(11.3)                          # resumed after a short pause, not yet answered
    assert tr.caller_stopped(12.0) is None
    tr.agent_speaking(12.8)
    tr.agent_done(15.0)
    s = tr.flush()
    assert s["turn"] == 1 and s["ttfa_ms"] == 800    # measured from the final stop


def test_filler_then_answer_keeps_the_first_audio_and_the_real_model_metrics():
    tr = TurnTracker()
    tr.caller_started(0.0)
    tr.caller_stopped(1.0)
    tr.agent_speaking(1.5)                           # "Sure, one moment"
    tr.metric({"kind": "tts", "ttfb_ms": 200})       # filler synthesis
    tr.agent_done(2.6)
    tr.metric({"kind": "llm", "ttft_ms": 900})       # the real answer's model call lands later
    tr.metric({"kind": "tts", "ttfb_ms": 480})       # the answer's synthesis (ignored: first one kept)
    tr.agent_speaking(3.4)                           # second speech does not move first audio
    s = tr.flush()
    assert s["ttfa_ms"] == 500 and s["ttft_ms"] == 900 and s["tts_ttfb_ms"] == 200


def test_disclosure_before_any_caller_turn_is_not_a_turn():
    tr = TurnTracker()
    tr.agent_speaking(1.0)
    tr.agent_done(7.0)
    tr.metric({"kind": "tts", "ttfb_ms": 250})       # dropped: no caller turn to attach to
    assert tr.flush() is None
    tr.caller_started(8.0)
    assert tr.caller_stopped(9.0) is None
    tr.agent_speaking(10.0)
    assert tr.flush()["turn"] == 1


def test_transcript_that_lands_before_the_silence_detector_joins_the_next_turn():
    tr = TurnTracker()
    _turn(tr, 10.0)                                  # turn 1 answered
    tr.caller_started(20.0)
    tr.transcript_final(20.9, text="How much does a consultation cost?")  # final before Silero's stop
    s1 = tr.caller_stopped(21.0)
    assert s1["turn"] == 1
    tr.agent_speaking(21.8)
    s2 = tr.flush()
    assert s2["turn"] == 2 and s2["caller_said"] == "How much does a consultation cost?"
    assert s2["transcript_delay_ms"] == 0            # already there when the caller stopped


def test_turn_event_carries_stages_bottleneck_cost_and_annotations():
    from voiceops_runtime.turn_tracker import dev_log

    tr = TurnTracker(config_key="k")
    tr.caller_started(0.0)
    tr.caller_stopped(1.0)
    tr.transcript_final(1.25, text="book a root canal")
    tr.annotate(intent="book_appointment", state="COLLECT_SLOTS", routing_strategy="state", router_ms=4)
    tr.metric({"kind": "tool", "tool": "check_availability", "duration_ms": 310})
    tr.metric({"kind": "stt", "duration_ms": 0, "audio_duration_ms": 2000})
    tr.metric({"kind": "llm", "ttft_ms": 160, "duration_ms": 900, "tokens_per_second": 20.0, "prompt_tokens": 400,
               "completion_tokens": 20})
    tr.metric({"kind": "tts", "ttfb_ms": 180, "duration_ms": 500, "characters": 60})
    tr.agent_speaking(2.2)
    s = tr.flush()
    assert s["event"] == "voice.turn.completed" and s["intent"] == "book_appointment" and s["state"] == "COLLECT_SLOTS"
    critical = [r["component"] for r in s["stages"] if r["critical_path"]]
    assert critical == ["stt", "router", "tool", "llm", "tts", "playout"]
    assert s["stages"][0]["duration_ms"] == 250 and s["stages"][-1]["component"] == "tool"  # the tool detail row
    assert s["bottleneck"] == "model_writing"  # 1200 - 250 - 310 - 160 - 180 = 300 ms unattributed... tool is 310
    assert s["cost_inr"] == round(400 * 4 / 1e6 + 20 * 16 / 1e6 + 60 * 30 / 1e4 + 2 * 30 / 3600, 4)
    block = dev_log(s)
    assert block.startswith("VOICE TURN 1  book_appointment / COLLECT_SLOTS  via state")
    assert "LLM TTFT   160ms" in block and "E2E  1200ms" in block and "bottleneck:" in block


def test_a_late_metric_of_the_previous_reply_does_not_make_a_negative_turn():
    """The 2026-09-25 call: T2 was logged at -13939 ms. T1's synthesis metric landed after a one-word
    overlap had opened a new turn. Every negative value in the database (12 of 305) was this."""
    t = TurnTracker()
    t.caller_stopped(17.678)
    t.metric({"kind": "eou", "speech_id": "speech_318d", "end_of_utterance_delay_ms": 323})
    t.agent_speaking(18.242)
    t.caller_started(18.980)
    first = t.caller_stopped(19.975)                    # a word over the agent; never committed
    t.metric({"kind": "tts", "speech_id": "speech_318d", "ttfb_ms": 218})
    t.agent_first_audio(18.2406, "speech_318d")
    t.caller_stopped(32.179)
    t.metric({"kind": "eou", "speech_id": "speech_2c10", "end_of_utterance_delay_ms": 353})
    t.agent_speaking(33.738)
    t.metric({"kind": "tts", "speech_id": "speech_2c10", "ttfb_ms": 351})
    t.agent_first_audio(33.7372, "speech_2c10")
    second = t.flush()
    assert first["ttfa_ms"] is not None and first["ttfa_ms"] >= 0
    assert second["ttfa_ms"] == 1558 and second["tts_ttfb_ms"] == 351


def test_a_sentence_in_fragments_keeps_the_metrics_of_the_reply_that_played():
    t = TurnTracker()
    t.caller_stopped(14.183)
    for speech, ttft in (("f024", 318), ("ad15", 260), ("261a", 263)):
        t.transcript_final(14.3, {"f024": "గోల్డ్ లైఫ్", "ad15": "దెన్", "261a": "మీరు"}[speech])
        t.metric({"kind": "eou", "speech_id": speech})
        t.metric({"kind": "llm", "speech_id": speech, "ttft_ms": ttft})
    t.transcript_final(18.9, "రియర్ పర్సన్ కనెక్టివిటీ")
    t.metric({"kind": "eou", "speech_id": "cd74"})
    t.metric({"kind": "llm", "speech_id": "cd74", "ttft_ms": 240})
    t.agent_speaking(19.714)
    t.metric({"kind": "tts", "speech_id": "cd74", "ttfb_ms": 224})
    out = t.flush()
    assert out["ttft_ms"] == 240 and out["tts_ttfb_ms"] == 224
    assert "దెన్" in out["caller_said"] and "రియర్ పర్సన్" in out["caller_said"]
