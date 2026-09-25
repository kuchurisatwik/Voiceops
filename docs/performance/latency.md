# Voice latency: what is actually measured, and where the time goes

Measured on 2026-09-13 against the live stack (LiveKit Cloud India South, Sarvam STT/TTS/LLM)
with `apps/runtime/scripts/latency_probe.py`, which joins a real call as a participant, plays a
WAV of questions and times the agent's audio with its own ears.

## The instrument was wrong, and it mattered

The worker timed each reply from the session's `agent_state_changed -> speaking` event. That event
fires when the **speech task is created**, not when audio exists. On one measured turn the session
announced "speaking" at 16.200 while the synthesiser's first byte did not arrive until 17.210.

The worker therefore reported **556 ms** for a turn the caller waited **2510 ms** on - and the
missing second was, by construction, invisible in every dashboard we had. Any optimisation guided
by that number would have been aimed at the wrong stage.

`TTSMetrics` carries `timestamp` (wall clock when the segment finished), `duration` (how long
synthesis ran) and `ttfb`, so the instant the first byte existed is exactly:

    first_audio_wall = timestamp - duration + ttfb

The turn summary now measures to that instant and reports `ttfa_measured_to: "audio"`. When a turn
has no TTS metrics it falls back to the old estimate and says `"speech_start"`, so an optimistic
number can never be mistaken for a real one. `synthesis_wait_ms` records how long the reply existed
as a task with nothing to play - silence the caller sat through.

## Fully decomposed waterfall (2026-09-13, after the endpointing change)

Every stage is now measured rather than inferred. The worker records the instant the synthesiser
produced its first byte, on the same machine clock the probe uses, so the outbound leg is a
measurement and no longer a remainder.

    inbound transport + VAD onset      ~226 ms   caller's audio -> worker's VAD notices
    end of utterance                    329 ms   endpointing (250 ms configured + ~70 ms overhead)
    knowledge tool                       46 ms
    TTS first byte                      254 ms   Sarvam bulbul:v3
    worker, unattributed                 29 ms
    outbound transport                  305 ms   first byte -> heard (60 ms is the probe's own
                                                 speech-onset threshold)
    ---------------------------------------------
    caller-perceived                   1276 ms

### What this says about where the time is

| Owner | Cost | Share |
|-------|------|-------|
| Transport in + out (WebRTC jitter buffer, SFU) | ~530 ms | 42% |
| Endpointing (tuned; see the changelog) | 329 ms | 26% |
| TTS first byte (provider floor for bulbul:v3) | 254 ms | 20% |
| **Our own code** (tool dispatch + routing) | **~75 ms** | **6%** |

**Our code is 6% of the caller's wait.** Further latency work has to target providers or transport,
not the runtime - and micro-optimising the agent loop would be measuring noise. This is the single
most useful thing the decomposition tells us, and it was invisible while the reply timer was wrong.

Caveat worth keeping in view: the probe is a WebRTC client on the same machine. A real phone call
leaves LiveKit over SIP to a carrier, a different path with its own budget. The transport number
here is representative of the browser demo, **not** of a PSTN call, which has never been measured.

## Corrected waterfall (quiet machine, 3-question FAQ call)

    caller-perceived (probe)          1494 ms
      end of utterance                 607 ms   <- endpointing + transcription
      knowledge tool                    21 ms
      TTS first byte                   260 ms
      unattributed (worker)             22 ms
      -------------------------------------
      worker total (ttfa)              910 ms
      outbound transport + onset       584 ms   <- LiveKit -> listener, plus the probe's own
                                                   speech-onset threshold

Three consecutive turns: 1494 / 1401 / 1541 ms perceived, 910 / 743 ms worker-side.

## Ranked bottlenecks (measured, not assumed)

| # | Stage | Cost | Note |
|---|-------|------|------|
| 1 | ~~End of utterance~~ | ~~401-607 ms~~ | **Addressed 2026-09-13**: 0.4 s -> 0.25 s, p50 402 -> 321 ms. See the changelog |
| 2 | Outbound transport + onset detection | ~580 ms | Partly the probe's own threshold; needs separating |
| 3 | TTS first byte | 260-300 ms typical | Spiked to 1132 ms on one turn - variance, not the mean, is the problem |
| 4 | Silero VAD under CPU contention | up to +1500 ms | See below |

## VAD is the latency-critical CPU consumer

A call run while 25 stray headless Chrome processes were alive logged **40** Silero
"inference is slower than realtime" events, worst delay **2.94 s**. Its effects:

- inbound lag (caller speaks -> worker's VAD notices) rose from ~190 ms to **604-1221 ms**
- the agent's own audio arrived at the listener in fragments, one gap of 6.5 s
- perceived latency rose to 2510-5885 ms

With the machine quiet: **zero** such events, inbound lag 186-218 ms.

CPU was only 17% of 12 cores during the bad run, so this is not simple saturation - VAD inference
is latency-sensitive to scheduling, not just to total load. **Capacity planning must treat VAD as
a realtime workload**, not as background compute, and a worker host that also runs other work will
degrade every call on it. This has not yet been measured against concurrent calls on one worker,
which is the obvious next experiment.

## Benchmarks

`scripts/endpointing_bench.py` is the two-sided end-of-turn benchmark: for each candidate delay it
restarts the worker, runs a fluent call (how fast does it answer?) and a halting call with a
mid-sentence pause injected (does it cut the caller off?), and reports both. A latency-only number
will recommend a setting that talks over people, so the two are never reported apart.

    .venv/Scripts/python.exe scripts/endpointing_bench.py --wav <fluent.wav>         --delays 0.4,0.25 --pause-ms 900 --repeat 2

It leaves the worker on the first delay listed, so a bad candidate is never left running.

## Rejected

- **Sarvam's server-side response cache** (`enable_cached_responses`): would remove the TTS first
  byte for repeated phrases, but the plugin documents it as bulbul:v1/v2 only and we run v3.
- **Trimming leading silence from synthesised audio**: measured first, and there is none worth
  having - speech starts 30-50 ms into each cached clip.

## Measurement quality

Absolute values drift 60-70 ms between runs (end of utterance measured 321, 322 and 388 ms at
identical settings on three occasions). Comparisons must therefore be **paired**: candidates
measured back to back inside one benchmark run, which is what `endpointing_bench.py` does. A number
from one day should not be quoted against a number from another.

## Known measurement gaps

- The outbound ~580 ms is not yet decomposed: LiveKit egress, jitter buffer and the probe's own
  RMS onset threshold (3 frames / 60 ms minimum) are lumped together.
- p95/p99 are not yet computed - the probe reports per-turn values for a handful of turns.
- No measurement yet of concurrent calls on one worker.
