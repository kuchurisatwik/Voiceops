"""Speech-path latency tuning: early STT flushing and clause-level TTS chunking.

Measured on the demo call path (Sarvam saarika:v2.5 + sarvam-105b-conversations + bulbul:v3):

* The Sarvam STT plugin only asks the server for the final transcript when Sarvam's own
  server-side VAD reports end of speech, 0.7-0.9 s after the caller stopped talking. The
  worker's Silero VAD hears the stop ~0.4 s after the last word. ``FlushingSarvamSTT``
  lets the worker request the transcript the moment Silero reports silence.
* The Sarvam TTS plugin hands text to the synthesizer one *sentence* at a time, and the
  server then waits for ``min_buffer_size`` characters. So the first audio waits for the
  LLM to finish its whole first sentence (1-1.5 s at 15-20 tokens/s). ``ClauseTokenizer``
  releases text at clause boundaries, and at a word boundary once a piece is long enough,
  so synthesis starts on the first few words instead.
"""
from __future__ import annotations

import functools

from livekit.agents import tokenize
from livekit.plugins import sarvam

SENTENCE_END = ".!?\u0964"  # . ! ? and the Devanagari danda
CLAUSE_END = ",;:"


def split_clauses(text: str, *, min_len: int = 24, max_len: int = 48) -> list[tuple[str, int, int]]:
    """Split ``text`` into speakable pieces with their ``[start, end)`` offsets.

    A piece ends at sentence punctuation, at clause punctuation once the piece is at least
    ``min_len`` characters, or at the next whitespace once it has reached ``max_len``.
    Whitespace after a boundary stays with the piece so the synthesizer sees proper word
    spacing when it concatenates the pieces. The tail is always returned as the last piece;
    the streaming buffer holds it back until more text arrives or the stream is flushed.
    """
    pieces: list[tuple[str, int, int]] = []
    start = 0
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        at_gap = i + 1 == n or text[i + 1].isspace()
        cut = None
        if ch in SENTENCE_END and at_gap:
            cut = i + 1
        elif ch in CLAUSE_END and at_gap and i + 1 - start >= min_len:
            cut = i + 1
        elif ch.isspace() and i - start >= max_len:
            cut = i
        if cut is None:
            i += 1
            continue
        end = cut
        while end < n and text[end].isspace():
            end += 1
        piece = text[start:end]
        if piece.strip():
            pieces.append((piece, start, end))
        start = end
        i = end
    if start < n and text[start:].strip():
        pieces.append((text[start:], start, n))
    return pieces


# A first push at least this long is a complete reply (the engine hands the voice whole sentences);
# streamed model text arrives a few characters at a time.
WHOLE_TEXT_CHARS = 60
# Whole replies are synthesised in as few pieces as possible (sentences merged up to this many
# characters): every extra piece is a seam where the next synthesis may not be ready in time
# (measured 0.4-1.0 s of silence between two Telugu sentences).
WHOLE_PIECE_MAX = 220


def split_whole(text: str, *, max_len: int = WHOLE_PIECE_MAX) -> list[tuple[str, int, int]]:
    """Merge a ready reply's sentences into pieces of at most ``max_len`` characters."""
    sentences = split_clauses(text, min_len=max_len, max_len=max_len * 4)
    pieces: list[tuple[str, int, int]] = []
    for sentence, start, end in sentences:
        if pieces and (end - pieces[-1][1]) <= max_len:
            prev = pieces[-1]
            pieces[-1] = (text[prev[1]:end], prev[1], end)
        else:
            pieces.append((sentence, start, end))
    return pieces


# After the first piece, a streamed reply is cut at sentence ends only (and at a space past this
# length when a sentence runs on).
_NEVER = 10**9


class AdaptiveClauseStream(tokenize.token_stream.BufferedSentenceStream):
    """A clause-sized first piece, then whole sentences, for text that streams in; sentence pieces
    for text that arrives whole.

    Measured 2026-09-05: synthesising a ready reply clause by clause left 0.3-0.8 s of silence
    between clauses ("We offer teeth cleaning," ... "fillings,"), which callers hear as choppy or
    missing speech. Clause pieces only pay off while a model is still writing the first sentence;
    for the rest of a streamed reply they cut mid-phrase ("your Masters application | for the US",
    12 of 31 seams in the 2026-09-25 calls), and each piece is synthesised as its own utterance.
    """

    def __init__(self, *, min_len: int, max_len: int, context_len: int) -> None:
        self._first_piece = functools.partial(split_clauses, min_len=min_len, max_len=max_len)
        self._started = False
        super().__init__(
            tokenizer=self._split,
            min_token_len=1,  # emit every completed piece immediately
            min_ctx_len=context_len,
        )
        self._first_push = True

    def _split(self, text: str) -> list[tuple[str, int, int]]:
        if self._started:
            return split_clauses(text, min_len=_NEVER, max_len=WHOLE_PIECE_MAX)
        pieces = self._first_piece(text)
        if len(pieces) >= 2:
            self._started = True     # the stream emits pieces[0] now; whole sentences after it
        return pieces

    def push_text(self, text: str) -> None:
        if self._first_push and text:
            self._first_push = False
            if len(text) >= WHOLE_TEXT_CHARS:
                self._tokenize_fnc = split_whole
        super().push_text(text)

    def flush(self) -> None:
        super().flush()
        self._started = False        # a new segment starts with its own early first piece


class ClauseTokenizer(tokenize.tokenizer.SentenceTokenizer):
    """Sentence tokenizer for TTS that also breaks at clauses and long word runs."""

    def __init__(self, *, min_len: int = 24, max_len: int = 48, context_len: int = 6) -> None:
        self._min_len = min_len
        self._max_len = max_len
        self._context_len = context_len

    def tokenize(self, text: str, *, language: str | None = None) -> list[str]:
        return [p[0].strip() for p in split_clauses(text, min_len=self._min_len, max_len=self._max_len)]

    def stream(self, *, language: str | None = None) -> tokenize.tokenizer.SentenceStream:
        return AdaptiveClauseStream(min_len=self._min_len, max_len=self._max_len, context_len=self._context_len)


def install_tts_chunking(tts, tokenizer: tokenize.tokenizer.SentenceTokenizer) -> bool:
    """Make a Sarvam TTS instance feed the synthesizer through ``tokenizer``.

    The plugin exposes no public setter for its tokenizer, so this reaches into its
    options; it degrades to the plugin's sentence tokenizer if that ever changes.
    """
    opts = getattr(tts, "_opts", None)
    if opts is None or not hasattr(opts, "word_tokenizer"):
        return False
    opts.word_tokenizer = tokenizer
    return True


class FlushingSarvamSTT(sarvam.STT):
    """Sarvam STT whose live stream can be flushed from the worker's own VAD.

    The plugin sets the stream's ``_should_flush`` flag when Sarvam's server-side VAD
    reports end of speech, and its audio loop then sends ``{"type": "flush"}`` so the
    server returns the final transcript. ``flush_live`` sets the same flag from outside,
    on Silero's end-of-speech, which arrives several hundred milliseconds earlier. A
    transcript the server returns before its own end-of-speech is emitted as a final
    transcript straight away; the later server-side flush yields an empty transcript,
    which the plugin ignores.
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._live_stream = None
        self.flushes_requested = 0

    def stream(self, **kwargs):
        live = super().stream(**kwargs)
        self._live_stream = live
        return live

    def flush_live(self) -> bool:
        """Ask the current stream for its transcript now. Returns False if nothing is live."""
        live = self._live_stream
        if live is None or getattr(live, "_ws", None) is None or not hasattr(live, "_should_flush"):
            return False
        live._should_flush = True
        self.flushes_requested += 1
        return True
