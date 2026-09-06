"""Unit tests for the speech-path latency helpers (no network, no LiveKit room)."""
from __future__ import annotations

import asyncio
import types

import pytest

from voiceops_runtime.speech_tuning import (
    ClauseTokenizer,
    FlushingSarvamSTT,
    install_tts_chunking,
    split_clauses,
)

REPLY = ("Sunrise Dental Clinic is open Monday to Saturday from 10 AM to 7 PM, and we are "
         "closed on Sundays. A consultation costs 400 rupees. Anything else")


def test_split_clauses_covers_text_contiguously_without_empty_pieces():
    pieces = split_clauses(REPLY)
    assert pieces, "expected at least one piece"
    assert pieces[0][1] == 0 and pieces[-1][2] == len(REPLY)
    for (_, _s, e), (_, s2, _) in zip(pieces, pieces[1:], strict=False):
        assert e == s2, "pieces must be contiguous"
    assert all(p[0].strip() for p in pieces)
    assert "".join(p[0] for p in pieces) == REPLY


def test_split_clauses_breaks_long_runs_at_word_boundaries_and_keeps_spacing():
    pieces = split_clauses(REPLY, min_len=24, max_len=48)
    first = pieces[0][0]
    assert first.endswith(" "), "trailing space must stay with the piece so words do not fuse"
    assert not first.rstrip().endswith("Satur"), "must not cut inside a word"
    assert len(first.rstrip()) <= 48 + 12  # at most one word past the limit


def test_split_clauses_sentence_and_clause_rules():
    assert [p[0] for p in split_clauses("Yes. No.")] == ["Yes. ", "No."]
    # a comma inside a short piece is not a boundary (min_len)
    assert [p[0] for p in split_clauses("Hi there, how can I help you today?")] == [
        "Hi there, how can I help you today?"]
    # a comma after >= min_len characters is a boundary
    text = "We are open Monday to Saturday, and closed on Sunday."
    assert [p[0] for p in split_clauses(text, min_len=10)] == [
        "We are open Monday to Saturday, ", "and closed on Sunday."]
    # a decimal point is not a sentence end
    assert [p[0] for p in split_clauses("It costs 10.50 rupees today")] == ["It costs 10.50 rupees today"]
    # the Devanagari danda ends a sentence
    assert [p[0] for p in split_clauses("\u0928\u092e\u0938\u094d\u0924\u0947\u0964 \u0939\u093e\u0901")] == [
        "\u0928\u092e\u0938\u094d\u0924\u0947\u0964 ", "\u0939\u093e\u0901"]


def test_split_clauses_tail_is_returned_for_streaming():
    pieces = split_clauses("Sunrise Dental Clinic is op")
    assert pieces == [("Sunrise Dental Clinic is op", 0, 27)]
    assert split_clauses("   ") == []


def test_clause_tokenizer_stream_emits_first_piece_before_the_reply_ends():
    async def run():
        stream = ClauseTokenizer(min_len=24, max_len=48).stream()
        emitted = []
        first_emit_after_word = None
        words = REPLY.split(" ")
        # push in LLM-sized deltas and note after which word the first piece came out
        for i, word in enumerate(words):
            stream.push_text(word + (" " if i < len(words) - 1 else ""))
            try:
                tok = await asyncio.wait_for(stream.__anext__(), timeout=0.01)
                emitted.append(tok.token)
                if first_emit_after_word is None:
                    first_emit_after_word = i
            except TimeoutError:
                continue
        stream.end_input()
        rest = [t.token async for t in stream]
        return emitted, rest, first_emit_after_word, len(words)

    emitted, rest, first_after, n_words = asyncio.run(run())
    assert emitted, "the first clause must be emitted while the reply is still streaming"
    assert first_after is not None and first_after < n_words // 2, first_after
    assert emitted[0].startswith("Sunrise Dental Clinic is open")
    assert "".join(emitted + rest) == REPLY


def test_install_tts_chunking_sets_the_plugin_tokenizer_and_degrades_safely():
    tok = ClauseTokenizer()
    fake_tts = types.SimpleNamespace(_opts=types.SimpleNamespace(word_tokenizer=None))
    assert install_tts_chunking(fake_tts, tok) is True
    assert fake_tts._opts.word_tokenizer is tok
    assert install_tts_chunking(object(), tok) is False


def test_flushing_stt_sets_the_stream_flag_only_when_a_socket_is_live():
    stt = FlushingSarvamSTT(model="saarika:v2.5", language="unknown", api_key="test-key")
    assert stt.flush_live() is False  # no stream yet
    live = types.SimpleNamespace(_ws=None, _should_flush=False)
    stt._live_stream = live
    assert stt.flush_live() is False  # socket not connected yet
    live._ws = object()
    assert stt.flush_live() is True
    assert live._should_flush is True
    assert stt.flushes_requested == 1


@pytest.mark.parametrize("min_len,max_len", [(24, 48), (10, 30), (40, 80)])
def test_split_clauses_never_loses_text(min_len, max_len):
    text = "One, two three four five six seven eight nine ten eleven twelve; thirteen fourteen. Fifteen"
    assert "".join(p[0] for p in split_clauses(text, min_len=min_len, max_len=max_len)) == text


def test_whole_reply_is_synthesised_per_sentence_not_per_clause():
    """A ready reply pushed at once must not be cut at commas (that left audible gaps)."""
    import asyncio

    from voiceops_runtime.speech_tuning import ClauseTokenizer

    async def run(pushes):
        stream = ClauseTokenizer().stream()
        for text in pushes:
            stream.push_text(text)
        stream.end_input()
        return [t.token.strip() for t in [tok async for tok in stream]]

    reply = ("We offer teeth cleaning, fillings, root canal treatment, braces and dental implants. "
             "Would you like to book one?")
    whole = asyncio.run(run([reply]))
    # Short sentences are merged into one synthesis: no seam between them at all.
    assert whole == [reply]
    long_reply = ("Sorry, I didn't catch that. " * 4 + "Which service do you need, and what day works for you? " * 4)
    pieces = asyncio.run(run([long_reply.strip()]))
    assert len(pieces) >= 2 and all(len(p) <= 220 for p in pieces)
    # Streamed text (a model writing a few characters at a time) still yields early clause pieces.
    streamed = asyncio.run(run([reply[i:i + 4] for i in range(0, len(reply), 4)]))
    assert len(streamed) > 2 and streamed[0].startswith("We offer teeth cleaning")
