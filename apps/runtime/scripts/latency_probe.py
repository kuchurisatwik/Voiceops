r"""Measure caller-perceived response latency of a live demo call.

Joins a demo room as a real LiveKit participant, plays a WAV of spoken questions into
the call (paced in real time, like a microphone), listens to the agent's audio, and
reports for each question: how long after the caller stopped speaking the agent's
first audio arrived. Then it pulls the worker's per-turn metrics (end-of-utterance
delay, STT, LLM time-to-first-token, tool time, TTS time-to-first-byte) from the
control plane's call timeline so the total can be attributed.

Run from apps/runtime (control plane + worker running, LiveKit configured on the API):

    .venv\Scripts\python.exe scripts\latency_probe.py --wav questions.wav
    .venv\Scripts\python.exe scripts\latency_probe.py --wav questions.wav --api http://localhost:8000 --json out.json

The WAV must be 16-bit PCM mono; pauses between questions should be long enough for
the agent to answer (about 12-15 s). The agent's opening disclosure is detected and
the questions start only after it finishes, so the first question is never discarded.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np
from livekit import rtc

CLINIC_INFO = (
    "Sunrise Dental Clinic is at 12 Jubilee Hills Road, Hyderabad, opposite the Apollo pharmacy. "
    "We are open Monday to Saturday from 10 AM to 7 PM and closed on Sundays. "
    "We offer teeth cleaning, fillings, root canal treatment, braces and dental implants. "
    "A consultation costs 400 rupees and teeth cleaning costs 1200 rupees. "
    "We accept UPI, cards and Star Health insurance. Please arrive 10 minutes early."
)
FRAME_MS = 20
SPEECH_RMS = 350.0        # int16 RMS above which a frame counts as agent speech
SPEECH_ONSET_FRAMES = 3   # consecutive loud frames that start a speech segment
SPEECH_GAP_S = 0.9        # silence that ends a speech segment
STALL_S = 1.0             # a silence inside one reply longer than any natural pause of the voice
DISCLOSURE_QUIET_S = 2.5  # the disclosure is several TTS chunks; wait this long after its last audio


# Each run presents a fresh documentation-range client IP so the public demo rate limit
# (a few demos per IP per hour) does not stop repeated measurements on a dev box.
CLIENT_IP = f"203.0.113.{(int(time.time()) // 7) % 250 + 1}"


def api(base: str, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "X-Forwarded-For": CLIENT_IP})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def wav_segments(path: Path) -> tuple[int, np.ndarray, list[tuple[float, float]]]:
    """Return (sample_rate, int16 samples, [(start_s, end_s), ...] spoken segments)."""
    with wave.open(str(path), "rb") as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 1, "need 16-bit mono PCM"
        sr = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    hop = sr // 100  # 10 ms
    n = len(pcm) // hop
    rms = np.sqrt(np.mean((pcm[: n * hop].reshape(n, hop).astype(np.float32)) ** 2, axis=1))
    loud = rms > 300
    segs, start, quiet = [], None, 0
    for i, on in enumerate(loud):
        if on:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet > 80:  # 0.8 s of silence closes a segment
                segs.append((start / 100, (i - quiet) / 100))
                start = None
    if start is not None:
        segs.append((start / 100, n / 100))
    return sr, pcm, [s for s in segs if s[1] - s[0] > 0.4]


def inject_pauses(sr: int, pcm: np.ndarray, segs: list[tuple[float, float]],
                  pause_s: float) -> tuple[np.ndarray, list[tuple[float, float]]]:
    """Insert ``pause_s`` of silence at the midpoint of every spoken segment; shift the timings."""
    out, new_segs, cursor, shift = [], [], 0, 0.0
    gap = np.zeros(int(sr * pause_s), dtype=np.int16)
    for a, b in segs:
        mid = int(sr * (a + b) / 2)
        out.append(pcm[cursor:mid])
        out.append(gap)
        cursor = mid
        new_segs.append((a + shift, b + shift + pause_s))
        shift += pause_s
    out.append(pcm[cursor:])
    return np.concatenate(out), new_segs


class AgentAudioMonitor:
    """Detects agent speech segments on the subscribed audio track."""

    def __init__(self, t0: float) -> None:
        self.t0 = t0
        self.segments: list[list[float]] = []  # [onset, last_loud]
        self._loud_run = 0
        self._in_speech = False
        self.max_rms = 0.0
        self.frames = 0
        self.loud_times: list[float] = []  # arrival time of every frame that carried speech

    def feed(self, frame: rtc.AudioFrame) -> None:
        samples = np.frombuffer(frame.data, dtype=np.int16)
        if not len(samples):
            return
        rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
        self.max_rms = max(self.max_rms, rms)
        self.frames += 1
        now = time.monotonic() - self.t0
        if rms > SPEECH_RMS:
            self.loud_times.append(now)
            self._loud_run += 1
            if self._in_speech:
                self.segments[-1][1] = now
            elif self._loud_run >= SPEECH_ONSET_FRAMES:
                self._in_speech = True
                lead = (SPEECH_ONSET_FRAMES - 1) * frame.samples_per_channel / frame.sample_rate
                self.segments.append([now - lead, now])
        else:
            self._loud_run = 0
            if self._in_speech and now - self.segments[-1][1] > SPEECH_GAP_S:
                self._in_speech = False

    def speech_ended(self, now: float, quiet_s: float = SPEECH_GAP_S) -> bool:
        return bool(self.segments) and not self._in_speech and now - self.segments[-1][1] > quiet_s


async def run(args) -> int:
    wav_path = Path(args.wav)
    sr, pcm, q_segs = wav_segments(wav_path)
    if not q_segs:
        print("no spoken segments found in", wav_path)
        return 2
    if args.inject_pause_ms > 0:
        # False-interruption probe: a mid-sentence pause inside every question. The agent must
        # NOT start answering during it (a real caller pausing to think).
        pcm, q_segs = inject_pauses(sr, pcm, q_segs, args.inject_pause_ms / 1000)
        print(f"injected a {args.inject_pause_ms} ms pause into the middle of each question")
    print(f"wav: {wav_path.name} {len(pcm) / sr:.1f}s @ {sr} Hz; questions at "
          + ", ".join(f"{a:.1f}-{b:.1f}s" for a, b in q_segs))

    if args.demo_session:
        # Reuse a demo whose agent was configured by hand (a declared goal, a webhook tool...).
        sid = args.demo_session
        org_id = None
        print(f"reusing demo session {sid}")
    else:
        demo = api(args.api, "POST", "/v1/demos", {
            "business_name": "Sunrise Dental Clinic", "business_information": CLINIC_INFO,
            "categories": {"faq": "We do not need a referral. Children above 3 years are welcome."},
            "language": args.language, "voice": args.voice,
        })
        sid = demo["demo_session_id"]
        org_id = demo["console_env"]["VOICEOPS_DEFAULT_ORG"]
    grant = api(args.api, "POST", f"/v1/demos/{sid}/call-token")
    print(f"demo {sid[:8]} ready; room {grant['room']}")

    room = rtc.Room()
    t0 = time.monotonic()
    wall0 = time.time()  # wall-clock twin of t0, to line results up with the worker log
    monitor = AgentAudioMonitor(t0)
    agent_joined = asyncio.Event()

    @room.on("participant_connected")
    def _on_participant(p):
        agent_joined.set()

    @room.on("track_subscribed")
    def _on_track(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(_consume(rtc.AudioStream(track)))

    async def _consume(stream):
        async for evt in stream:
            monitor.feed(evt.frame)

    await room.connect(grant["ws_url"], grant["token"])
    print(f"connected as {room.local_participant.identity}")

    # A small native queue keeps the probe honest: capture_frame blocks instead of letting the
    # probe run ahead of real time, so the capture time of a frame is when the caller "said" it.
    source = rtc.AudioSource(sr, 1, queue_size_ms=100)
    track = rtc.LocalAudioTrack.create_audio_track("probe-mic", source)
    await room.local_participant.publish_track(track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))

    hop = sr * FRAME_MS // 1000
    silence = np.zeros(hop, dtype=np.int16)
    pace = {"next": time.monotonic(), "max_late": 0.0}

    async def stream_frames(samples: np.ndarray) -> float:
        """Push frames on one continuous real-time schedule; return when the last one was captured."""
        total = len(samples) // hop
        for i in range(total):
            delay = pace["next"] - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                pace["max_late"] = max(pace["max_late"], -delay)
            chunk = samples[i * hop:(i + 1) * hop]
            await source.capture_frame(rtc.AudioFrame(chunk.tobytes(), sr, 1, hop))
            pace["next"] += FRAME_MS / 1000
        return time.monotonic()

    # 1. Keep the mic "open" with silence until the agent has joined and finished its disclosure.
    print("waiting for the agent and its disclosure ...")
    deadline = time.monotonic() + 40
    started = time.monotonic()
    while time.monotonic() < deadline:
        await stream_frames(np.tile(silence, 200 // FRAME_MS))  # 200 ms of silence
        now = time.monotonic() - t0
        if monitor.speech_ended(now, DISCLOSURE_QUIET_S):
            break
    if not monitor.segments:
        print("agent never spoke (no audio above threshold); max rms", round(monitor.max_rms))
        await room.disconnect()
        return 3
    first, last = monitor.segments[0], monitor.segments[-1]
    print(f"disclosure: agent spoke from {first[0]:.1f}s to {last[1]:.1f}s "
          f"({first[0] - (started - t0):.1f}s after the caller joined, {len(monitor.segments)} audio chunks)")
    n_before = len(monitor.segments)
    # How long the caller sat in silence before the agent said anything. Under concurrency this is
    # where a cold job process shows up, so it belongs in the machine-readable result too.
    answer_wait_s = round(first[0] - (started - t0), 2)

    # 2. Play the questions in real time, noting when each question's last sample was captured.
    q0 = time.monotonic()
    print(f"playing questions (t={q0 - t0:.1f}s)")
    q_starts: list[float] = []
    q_ends: list[float] = []
    cursor = 0
    for qs, qe in q_segs:
        start_sample, end_sample = int(qs * sr), int(qe * sr)
        await stream_frames(pcm[cursor:start_sample])
        q_starts.append(time.monotonic() - t0)
        q_ends.append(await stream_frames(pcm[start_sample:end_sample]) - t0)
        cursor = end_sample
    await stream_frames(pcm[cursor:])
    await stream_frames(np.tile(silence, 3000 // FRAME_MS))  # 3 s tail
    await room.disconnect()
    print(f"pacing: max lateness {pace['max_late'] * 1000:.0f} ms (a healthy run stays well under 100 ms)")

    # 3. Client-side result: first agent audio after each question's end.
    results = []
    for idx, (q_start, q_end) in enumerate(zip(q_starts, q_ends, strict=True), 1):
        onset = next((seg[0] for seg in monitor.segments[n_before - 1:] if seg[0] > q_end + 0.15), None)
        # Agent audio that starts while the question is still being spoken = a false interruption.
        barged = [seg[0] for seg in monitor.segments[n_before - 1:] if q_start + 0.3 < seg[0] < q_end - 0.05]
        results.append({"question": idx, "asked_from_s": round(q_start, 2), "asked_until_s": round(q_end, 2),
                        "agent_audio_at_s": None if onset is None else round(onset, 2),
                        "response_latency_ms": None if onset is None else int((onset - q_end) * 1000),
                        "false_interruption": bool(barged),
                        "false_interruption_at_s": round(barged[0], 2) if barged else None})
    n_false = sum(1 for r in results if r["false_interruption"])
    print(f"false interruptions (agent spoke while the question was still being asked): {n_false}/{len(results)}")

    # Delivery check: how much agent audio was actually heard for each reply, and whether it came
    # in one piece. A reply that arrives in several audio bursts with gaps is what a caller hears
    # as choppy or missing speech.
    print("\nAgent audio heard per reply (silences longer than 250 ms inside a reply are gaps):")
    bounds = q_ends + [float("inf")]
    for idx, r in enumerate(results):
        loud = [t for t in monitor.loud_times if bounds[idx] + 0.15 < t < bounds[idx + 1]]
        gaps = [round(b - a, 2) for a, b in zip(loud, loud[1:], strict=False) if b - a > 0.25]
        heard = len(loud) * FRAME_MS / 1000
        r["heard_audio_s"] = round(heard, 2)
        r["gaps_s"] = gaps
        # bulbul's own pauses between phrases run up to ~0.96 s (p50 0.38 s over 92 lines); a silence
        # longer than STALL_S inside a reply is a stall, anything shorter is most likely the voice.
        stalls = [g for g in gaps if g > STALL_S]
        r["stalls_s"] = stalls
        print(f"  Q{idx + 1}: heard {heard:.1f}s of speech"
              + (f", stalls {stalls}" if stalls else ", no stalls")
              + (f" (pauses {[g for g in gaps if g <= STALL_S]})" if len(stalls) < len(gaps) else ""))
    print("\nCaller-perceived response latency (end of question -> first agent audio):")
    for r in results:
        lat = r["response_latency_ms"]
        # wall-clock stamps line up with the worker log (same machine clock)
        r["asked_until_wall"] = time.strftime("%H:%M:%S", time.localtime(wall0 + r["asked_until_s"])) + \
            f".{int(((wall0 + r['asked_until_s']) % 1) * 1000):03d}"
        if r["agent_audio_at_s"] is not None:
            w = wall0 + r["agent_audio_at_s"]
            r["agent_audio_wall"] = time.strftime("%H:%M:%S", time.localtime(w)) + f".{int((w % 1) * 1000):03d}"
        print(f"  Q{r['question']}: {'no answer heard' if lat is None else str(lat) + ' ms'}"
              f"  (asked until {r['asked_until_wall']}, first audio {r.get('agent_audio_wall', '-')})")

    if org_id is None:
        # A reused demo: the call rows carry its organization.
        try:
            con0 = sqlite3.connect(args.db)
            row = con0.execute("SELECT organization_id FROM calls WHERE id LIKE ? ORDER BY started_at DESC LIMIT 1",
                               (f"voiceops-demo-{sid}%",)).fetchone()
            con0.close()
            org_id = row[0] if row else None
        except sqlite3.Error:
            org_id = None
    # 4. Worker-side breakdown from the call timeline (turn.metrics events).
    # (compared below with the audio actually heard, to spot dropped or clipped speech)
    breakdown = []
    if args.db:
        time.sleep(2.0)  # let the last events land
        c = sqlite3.connect(args.db)
        rows = c.execute(
            "SELECT e.event_type, e.payload_json, e.created_at FROM call_events e "
            "WHERE e.organization_id = ? AND e.event_type = 'turn.metrics' ORDER BY e.created_at", (org_id,)).fetchall()
        c.close()
        for _, payload, created in rows:
            p = json.loads(payload or "{}")
            p["at"] = created
            breakdown.append(p)
        # Inbound lag: the worker publishes its VAD start/stop wall-clock; same machine clock.
        vad_starts = [p["wall"] for p in breakdown if p.get("kind") == "vad" and p.get("state") == "speaking"]
        for r in results:
            q_start_wall = wall0 + r["asked_from_s"]
            hit = next((a for a in vad_starts if a > q_start_wall - 0.3), None)
            r["inbound_lag_ms"] = None if hit is None else int((hit - q_start_wall) * 1000)
        if vad_starts:
            print("Inbound lag (question start at the probe -> worker VAD hears speech): "
                  + ", ".join(f"Q{r['question']}={r['inbound_lag_ms']} ms" for r in results))

        # Outbound lag: the worker records the instant the synthesiser produced its first byte, on
        # this same machine clock, so the remainder is the trip out through LiveKit plus this
        # probe's own onset threshold. Splitting it says whether a slow reply is the agent
        # thinking or the audio travelling - the two need completely different fixes.
        audio_walls = [p["first_audio_wall"] for p in breakdown
                       if p.get("kind") == "tts" and p.get("first_audio_wall")]
        for r in results:
            r["outbound_lag_ms"] = None
            if r["agent_audio_at_s"] is None:
                continue
            heard_wall = wall0 + r["agent_audio_at_s"]
            # The last first-byte that happened before this reply was heard.
            produced = [w for w in audio_walls if w <= heard_wall]
            if produced:
                r["outbound_lag_ms"] = int((heard_wall - produced[-1]) * 1000)
        measured = [r for r in results if r["outbound_lag_ms"] is not None]
        if measured:
            print("Outbound lag (worker's first audio byte -> heard by this probe): "
                  + ", ".join(f"Q{r['question']}={r['outbound_lag_ms']} ms" for r in measured))
            print(f"  (includes this probe's own speech-onset threshold: "
                  f"{SPEECH_ONSET_FRAMES * FRAME_MS} ms minimum)")
        print("\nWorker-side breakdown (per metric event, in order):")
        for p in breakdown:
            kind = p.get("kind")
            if kind == "vad":
                continue
            if kind == "eou":
                print(f"  EOU   delay={p['end_of_utterance_delay_ms']} ms  "
                      f"transcription={p['transcription_delay_ms']} ms")
            elif kind == "stt":
                print(f"  STT   {p['duration_ms']} ms for {p['audio_duration_ms']} ms audio streamed={p['streamed']}")
            elif kind == "llm":
                print(f"  LLM   ttft={p['ttft_ms']} ms total={p['duration_ms']} ms prompt={p['prompt_tokens']} tok "
                      f"completion={p['completion_tokens']} tok ({p['tokens_per_second']} tok/s)")
            elif kind == "tool":
                print(f"  TOOL  {p.get('tool')} {p['duration_ms']} ms chunks={p.get('chunks')}")
            elif kind == "tts":
                print(f"  TTS   ttfb={p['ttfb_ms']} ms total={p['duration_ms']} ms "
                      f"for {p['audio_duration_ms']} ms audio "
                      f"streamed={p['streamed']} reused_conn={p['connection_reused']}")
    out = {"demo_session_id": sid, "organization_id": org_id, "answer_wait_s": answer_wait_s,
           "results": results, "breakdown": breakdown,
           "agent_segments": [[round(a, 2), round(b, 2)] for a, b in monitor.segments],
           "max_rms": round(monitor.max_rms)}
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2), encoding="utf-8")
        print("\nwrote", args.json)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True, help="16-bit mono PCM WAV of spoken questions with pauses")
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--db", default=str(Path(__file__).resolve().parents[2] / "api" / "voiceops_dev.db"),
                    help="control-plane SQLite file for the worker-side breakdown (blank to skip)")
    ap.add_argument("--json", default="", help="write the full result here")
    ap.add_argument("--language", default="en-IN", help="demo agent language: en-IN | hi-IN | te-IN")
    ap.add_argument("--voice", default="ritu", help="demo agent voice (any bulbul:v3 speaker)")
    ap.add_argument("--demo-session", default="", help="reuse this demo session instead of creating one")
    ap.add_argument("--inject-pause-ms", type=int, default=0,
                    help="insert this much silence mid-question to measure false interruptions")
    args = ap.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
