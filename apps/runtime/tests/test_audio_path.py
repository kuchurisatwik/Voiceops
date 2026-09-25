"""The audio path must never leave a hole in the agent's voice.

2026-09-25: callers heard the agent's voice "get stuck and then pass through". Two causes were
reproduced offline with LiveKit's own classes: a recorded line handed over in one burst (LiveKit then
analysed its whole speaking rate in one run and the room's 200 ms audio queue ran dry right after the
first syllable), and model replies synthesised in 30-48 character pieces cut mid-phrase.
"""
from __future__ import annotations

import asyncio

import pytest

from voiceops_runtime.audio_cache import YIELD_EVERY_FRAMES, frames_from_pcm
from voiceops_runtime.speech_tuning import AdaptiveClauseStream, split_clauses
from voiceops_runtime.worker import cached_then_synthesised


def test_a_recording_hands_the_loop_back_every_100_ms():
    async def run():
        ticks = 0
        stop = False

        async def heartbeat():
            nonlocal ticks
            while not stop:
                ticks += 1
                await asyncio.sleep(0)

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0)
        frames = 0
        async for _ in frames_from_pcm(24000, b"\x01\x00" * 24000 * 2):      # 2 s of audio
            frames += 1
        stop = True
        await beat
        return frames, ticks

    frames, ticks = asyncio.run(run())
    assert frames == 100
    assert ticks >= frames // YIELD_EVERY_FRAMES, "the loop ran between every 100 ms of recorded audio"


async def _stream(*chunks):
    for chunk in chunks:
        await asyncio.sleep(0)
        yield chunk


async def _cached():
    for i in range(3):
        yield f"cached-{i}"


def _collect(expect, text, *, fail=False):
    calls: list[str] = []
    hits: list[int] = []

    async def synthesise(stream):
        words = "".join([c async for c in stream])
        calls.append(words)
        if fail:
            raise RuntimeError("tts down")
        for word in words.split():
            yield f"tts-{word}"

    async def run():
        return [f async for f in cached_then_synthesised(expect, _cached(), text, synthesise,
                                                         on_hit=lambda: hits.append(1))]

    return asyncio.run(run()), calls, hits


def test_a_recording_and_the_reply_after_it_play_as_one_segment():
    frames, calls, hits = _collect("Let me check.", _stream("Let me check. ", "Tuesday at 5 is free. "))
    assert frames[:3] == ["cached-0", "cached-1", "cached-2"], "the recording plays first"
    assert frames[3:] == ["tts-Tuesday", "tts-at", "tts-5", "tts-is", "tts-free."]
    assert calls == ["Tuesday at 5 is free. "] and hits == [1]


def test_a_recording_with_nothing_after_it_synthesises_nothing():
    frames, calls, _ = _collect("Our hours are 10 to 7.", _stream("Our hours ", "are 10 to 7. "))
    assert frames == ["cached-0", "cached-1", "cached-2"] and calls == []


def test_text_that_is_not_the_planned_line_is_synthesised_whole():
    frames, calls, hits = _collect("Let me check.", _stream("Let me check what we have. "))
    assert "cached-0" not in frames and calls == ["Let me check what we have. "] and hits == []


def test_a_failure_after_the_recording_is_still_reported():
    with pytest.raises(RuntimeError):
        _collect("Let me check.", _stream("Let me check. ", "Tuesday is free. "), fail=True)


def _pieces(chunks):
    async def run():
        stream = AdaptiveClauseStream(min_len=24, max_len=48, context_len=6)
        out: list[str] = []

        async def reader():
            async for data in stream:
                out.append(data.token)

        task = asyncio.create_task(reader())
        firsts = []
        for chunk in chunks:
            stream.push_text(chunk)
            await asyncio.sleep(0)
            firsts.append(len(out))
        stream.end_input()
        await task
        return out, firsts

    return asyncio.run(run())


REPLY = ("We can definitely help you with your Masters application for the US, including course selection. "
         "Could you share which stage you're at right now, like profile evaluation or choosing universities?")


def test_a_streamed_reply_starts_early_then_is_cut_only_at_sentence_ends():
    chunks = [REPLY[i:i + 5] for i in range(0, len(REPLY), 5)]
    pieces, emitted_after_push = _pieces(chunks)
    assert "".join(p.replace(" ", "") for p in pieces) == REPLY.replace(" ", ""), "no text lost"
    assert emitted_after_push[len(chunks) // 3] >= 1, "the first piece goes out while the model still writes"
    for piece in pieces[1:-1]:
        assert piece.rstrip().endswith((".", "?", "!", "।")), piece
    assert len(pieces) <= 4


def test_a_reply_that_arrives_whole_is_still_sentence_pieces():
    pieces, _ = _pieces([REPLY])
    assert len(pieces) <= 2 and pieces[0].startswith("We can definitely")


def test_clause_splitting_itself_is_unchanged():
    assert split_clauses("Yes, we are open today, from ten to seven.", min_len=10, max_len=48)[0][0] == \
        "Yes, we are open today, "
