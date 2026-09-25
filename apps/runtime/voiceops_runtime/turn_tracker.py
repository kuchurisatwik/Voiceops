"""Per-call latency bookkeeping for the worker.

Two things the control plane needs to compare one call with another:

* a **config snapshot** (``call.config``): every knob that affects response latency, plus a
  short ``config_key`` hash of them, so turns can be grouped by "what was the worker running".
* one **turn summary** (``turn.summary``) per caller turn: when the caller stopped, when the
  transcript arrived, when the model produced its first token, when the first audio played,
  which tools ran and for how long. LiveKit's fine-grained metrics arrive per stage and out of
  order, so they are collected here and folded into a single record when the turn is over.

Wall-clock stamps come from the worker process; a probe on the same machine can line them up.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable

# The knobs that change response latency. Anything else in the snapshot is descriptive only.
LATENCY_KNOBS = (
    "llm_model", "stt_model", "stt_high_vad_sensitivity", "stt_flush_on_vad", "turn_detection",
    "vad_min_silence", "min_endpointing_delay", "max_endpointing_delay", "preemptive_generation",
    "knowledge_prefetch", "tts_model", "tts_chunking", "tts_min_buffer", "ack_filler",
)


def config_snapshot(**values) -> dict:
    """Build the ``call.config`` payload; ``config_key`` identifies the latency-relevant knobs."""
    knobs = {k: values.get(k) for k in LATENCY_KNOBS}
    extra = {k: v for k, v in values.items() if k not in LATENCY_KNOBS}
    key = hashlib.sha1(json.dumps(knobs, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:8]
    return {"config_key": key, **knobs, **extra}


def _ms(a: float | None, b: float | None) -> int | None:
    if a is None or b is None:
        return None
    return int(round((b - a) * 1000))


class TurnTracker:
    """Assemble one summary per caller turn from the worker's state changes and metrics.

    Call order per turn: ``caller_started`` -> ``caller_stopped`` -> ``transcript_final`` ->
    ``metric`` (any number, any order) -> ``agent_speaking`` -> ``agent_done``. A finished turn is
    returned by the *next* ``caller_stopped`` (or ``flush`` at hangup), because model and
    synthesis metrics land after the agent starts talking, and an acknowledgement filler means
    the agent can speak twice for one caller turn.
    """

    def __init__(self, config_key: str | None = None, clock: Callable[[], float] = time.time) -> None:
        self.config_key = config_key
        self.turn = 0
        self._clock = clock
        self._cur: dict | None = None
        self._caller_start: float | None = None
        # A transcript that lands before the silence detector fires belongs to the turn about
        # to be opened by the next caller_stopped.
        self._pending_transcript: tuple[float, str | None] | None = None
        # Replies already summarised: their late metrics must not land in a later turn. A late
        # synthesis metric of the previous reply, landing in a turn opened by a one-word overlap,
        # produced every negative time-to-first-audio in the database (12 of 305).
        self._closed_speech: set[str] = set()

    def _now(self, wall: float | None) -> float:
        return self._clock() if wall is None else wall

    # ---- caller side ---------------------------------------------------------
    def caller_started(self, wall: float | None = None) -> None:
        self._caller_start = self._now(wall)

    def caller_stopped(self, wall: float | None = None) -> dict | None:
        """The caller fell silent. Returns the previous turn's summary once it has been answered."""
        now = self._now(wall)
        finished = None
        if self._cur is not None and self._cur.get("agent_spoke_wall") is None:
            # The caller paused and continued before the agent replied: same turn, later stop.
            self._cur["caller_stopped_wall"] = now
            return None
        if self._cur is not None:
            finished = self._summarize(self._cur)
            if self._cur.get("speech_id"):
                self._closed_speech.add(self._cur["speech_id"])
        self.turn += 1
        self._cur = {"turn": self.turn, "caller_started_wall": self._caller_start,
                     "caller_stopped_wall": now, "tools": [], "metrics": {}}
        if self._pending_transcript is not None:
            wall_t, text = self._pending_transcript
            self._pending_transcript = None
            self._attach_transcript(wall_t, text)
        return finished

    def transcript_final(self, wall: float | None = None, text: str | None = None) -> None:
        now = self._now(wall)
        if self._cur is None or self._cur.get("agent_spoke_wall") is not None:
            # Fast speech-to-text: the sentence is final before Silero reports the silence.
            self._pending_transcript = (now, text)
            return
        self._attach_transcript(now, text)

    def _attach_transcript(self, wall: float, text: str | None) -> None:
        self._cur["transcript_wall"] = wall
        if text:
            # A sentence said with pauses arrives as several finals; the turn is all of them.
            said = f"{self._cur.get('caller_said') or ''} {text}".strip()
            self._cur["caller_said"] = said[-160:]

    # ---- pipeline metrics ------------------------------------------------------
    def metric(self, summary: dict | None) -> None:
        """Fold a ``turn.metrics`` summary (kind eou / llm / tts / stt / tool) into the current turn."""
        if not summary or self._cur is None:
            return
        kind = summary.get("kind")
        speech = summary.get("speech_id")
        if kind in ("llm", "tts") and speech and (speech in self._closed_speech
                                                   or speech != self._cur.get("speech_id", speech)):
            return                      # another reply's metric: a finished turn's, or an abandoned one's
        if kind == "eou" and speech and speech != self._cur.get("speech_id"):
            # The caller's latest commit is the reply that will play: metrics of the replies to
            # earlier fragments (abandoned unheard) are not this turn's.
            self._cur["speech_id"] = speech
            self._cur["metrics"].pop("llm", None)
            self._cur["metrics"].pop("tts", None)
            self._cur.pop("agent_audio_wall", None)
        if kind == "tool":
            self._cur["tools"].append({"name": summary.get("tool"), "ms": summary.get("duration_ms"),
                                       "error": bool(summary.get("error"))})
        elif kind in ("eou", "llm", "tts", "stt"):
            # The first model/synthesis metric of a turn is the reply itself; a later one is a
            # filler or follow-up. End-of-utterance can legitimately be re-reported, keep the latest.
            if kind in ("llm", "tts") and kind in self._cur["metrics"]:
                return
            self._cur["metrics"][kind] = summary

    def annotate(self, **fields) -> None:
        """Attach routing facts (intent, state, strategy, language...) to the current turn."""
        if self._cur is not None:
            self._cur.setdefault("annotations", {}).update({k: v for k, v in fields.items() if v is not None})

    # ---- agent side ------------------------------------------------------------
    def agent_speaking(self, wall: float | None = None) -> None:
        if self._cur is not None and self._cur.get("agent_spoke_wall") is None:
            self._cur["agent_spoke_wall"] = self._now(wall)

    def agent_first_audio(self, wall: float | None, speech_id: str | None = None) -> None:
        """The instant real audio existed for this turn - what the caller actually waited for.

        The session's "speaking" state fires when the speech task is created, which is before the
        synthesiser has produced anything; on a slow first byte that is a full second early. Timing
        the reply from it understates every turn and points optimisation at the wrong stage.
        """
        if wall is None or self._cur is None:
            return
        if speech_id and (speech_id in self._closed_speech or speech_id != self._cur.get("speech_id", speech_id)):
            return
        if self._cur.get("agent_audio_wall") is None:
            self._cur["agent_audio_wall"] = wall

    def agent_done(self, wall: float | None = None) -> None:
        if self._cur is not None and self._cur.get("agent_spoke_wall") is not None \
                and self._cur.get("agent_done_wall") is None:
            self._cur["agent_done_wall"] = self._now(wall)

    def flush(self) -> dict | None:
        """At hangup: the last turn's summary, if the agent had answered it."""
        cur, self._cur = self._cur, None
        if cur is None or cur.get("agent_spoke_wall") is None:
            return None
        return self._summarize(cur)

    # ---- summary ---------------------------------------------------------------
    def _summarize(self, cur: dict) -> dict:
        stop = cur.get("caller_stopped_wall")
        m = cur["metrics"]
        llm, tts, eou = m.get("llm", {}), m.get("tts", {}), m.get("eou", {})
        tool_ms = sum(int(t["ms"] or 0) for t in cur["tools"])
        out = {
            "turn": cur["turn"],
            "config_key": self.config_key,
            "caller_said": cur.get("caller_said"),
            "caller_stopped_wall": stop,
            "agent_spoke_wall": cur.get("agent_spoke_wall"),
            # Measured to real audio when the synthesiser told us when it produced it, and only
            # otherwise to the speech-task start, which is optimistic by exactly the TTS first byte.
            "ttfa_ms": _ms(stop, cur.get("agent_audio_wall") or cur.get("agent_spoke_wall")),
            "ttfa_measured_to": "audio" if cur.get("agent_audio_wall") else "speech_start",
            # How long the reply existed as a task with nothing to play: the caller hears silence.
            # Clamped: the two clocks are close enough that rounding can put audio a few
            # milliseconds "before" the task that produced it, and a negative wait reads as a bug.
            "synthesis_wait_ms": None if cur.get("agent_audio_wall") is None
            else max(0, _ms(cur.get("agent_spoke_wall"), cur.get("agent_audio_wall")) or 0),
            # 0 when the transcript was already final before the silence detector fired.
            "transcript_delay_ms": None if cur.get("transcript_wall") is None
            else max(0, _ms(stop, cur.get("transcript_wall"))),
            "eou_ms": eou.get("end_of_utterance_delay_ms"),
            "ttft_ms": llm.get("ttft_ms"),
            "llm_total_ms": llm.get("duration_ms"),
            "tokens_per_second": llm.get("tokens_per_second"),
            "prompt_tokens": llm.get("prompt_tokens"),
            "completion_tokens": llm.get("completion_tokens"),
            "tts_ttfb_ms": tts.get("ttfb_ms"),
            "reply_ms": _ms(cur.get("agent_spoke_wall"), cur.get("agent_done_wall")),
            "tools": cur["tools"],
            "tool_ms": tool_ms,
        }
        # Time to first audio not explained by the measured stages: mostly the model writing
        # its first clause, plus playout. It is the number a faster model would shrink.
        known = [v for v in (out["eou_ms"], out["ttft_ms"], out["tts_ttfb_ms"], tool_ms) if v is not None]
        out["unattributed_ms"] = None if out["ttfa_ms"] is None else max(0, out["ttfa_ms"] - sum(known))
        out.update(cur.get("annotations") or {})
        out["stages"] = _stages(out)
        out["bottleneck"] = _bottleneck(out)
        out["cost_inr"] = _turn_cost_inr(out, tts.get("characters"), m.get("stt", {}).get("audio_duration_ms"))
        out["event"] = "voice.turn.completed"
        return out


# Default per-component rates (INR), mirrored from apps/api/app/pricing.py, for the per-turn estimate
# shown in the developer log; the control plane re-prices from real usage at call end.
_RATE_LLM_IN_PER_TOKEN = 4.0 / 1_000_000
_RATE_LLM_OUT_PER_TOKEN = 16.0 / 1_000_000
_RATE_TTS_PER_CHAR = 30.0 / 10_000
_RATE_STT_PER_SECOND = 30.0 / 3600
_STAGE_ORDER = (("stt", "transcript_delay_ms"), ("router", "router_ms"), ("tool", "tool_ms"), ("llm", "ttft_ms"),
                ("tts", "tts_ttfb_ms"), ("playout", "unattributed_ms"))


def _stages(out: dict) -> list[dict]:
    """Stage rows on the critical path, laid end to end from the caller's stop."""
    rows, cursor = [], 0
    providers = {"stt": "sarvam", "router": "local", "tool": "gateway", "llm": "sarvam", "tts": "sarvam",
                 "playout": "livekit"}
    for component, key in _STAGE_ORDER:
        ms = out.get(key)
        if ms is None:
            continue
        rows.append({"component": component, "start_ms": cursor, "end_ms": cursor + int(ms), "duration_ms": int(ms),
                     "status": "ok", "provider": providers[component], "critical_path": True})
        cursor += int(ms)
    for tool in out.get("tools") or []:
        rows.append({"component": "tool", "name": tool.get("name"), "duration_ms": tool.get("ms"),
                     "status": "error" if tool.get("error") else "ok", "provider": "gateway", "critical_path": False})
    return rows


def _bottleneck(out: dict) -> str | None:
    candidates = {"stt": out.get("transcript_delay_ms"), "tool": out.get("tool_ms"), "llm": out.get("ttft_ms"),
                  "tts": out.get("tts_ttfb_ms"), "model_writing": out.get("unattributed_ms")}
    present = {k: v for k, v in candidates.items() if v}
    return max(present, key=present.get) if present else None


def _turn_cost_inr(out: dict, tts_characters: int | None, stt_audio_ms: int | None) -> float:
    cost = (out.get("prompt_tokens") or 0) * _RATE_LLM_IN_PER_TOKEN
    cost += (out.get("completion_tokens") or 0) * _RATE_LLM_OUT_PER_TOKEN
    cost += (tts_characters or 0) * _RATE_TTS_PER_CHAR
    cost += ((stt_audio_ms or 0) / 1000.0) * _RATE_STT_PER_SECOND
    return round(cost, 4)


def dev_log(summary: dict) -> str:
    """The human-readable block printed after every turn: the slow component is visible at once."""
    ms = lambda k: "   -" if summary.get(k) is None else f"{int(summary[k]):5d}"  # noqa: E731
    head = (f"VOICE TURN {summary.get('turn')}  {summary.get('intent') or '-'} / {summary.get('state') or '-'}"
            f"  via {summary.get('routing_strategy') or '-'}")
    return "\n".join([
        head,
        f"  STT   {ms('transcript_delay_ms')}ms   ROUTER {ms('router_ms')}ms   TOOL   {ms('tool_ms')}ms",
        f"  LLM TTFT {ms('ttft_ms')}ms   TTS TTFB {ms('tts_ttfb_ms')}ms   E2E {ms('ttfa_ms')}ms",
        f"  bottleneck: {summary.get('bottleneck') or '-'}   cost ₹{summary.get('cost_inr', 0):.4f}",
    ])
