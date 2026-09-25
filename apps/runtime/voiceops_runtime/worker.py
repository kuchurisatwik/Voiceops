"""VoiceOps LiveKit telephony agent worker (Option A: Exotel -> SIP -> LiveKit).

Real-time worker that answers live inbound phone calls and acts as a clinic receptionist.
Separate service from the control-plane API and from the synchronous simulator in session.py.

Pipeline (LiveKit Agents 1.7 + Sarvam):

    caller audio -> Silero VAD -> Sarvam STT (saarika, in the agent's configured language)
                 -> ConversationEngine (deterministic state machine, slot filling, typed tools)
                 -> language model only for open questions / phrasing knowledge answers
                 -> Sarvam TTS (bulbul:v3, clause streaming) -> caller

The engine (voiceops_runtime/conversation) owns the workflow: it asks one question per turn,
never re-asks a filled slot, confirms before every booking write, bounds retries and hands over
to a person when stuck. The model never decides workflow steps and is called with a bounded
prompt (short system text + task state + the last few turns), never the whole transcript.

Also: the opening line is played from a pre-synthesised cache; the model has a deadline and an
optional fallback provider; endpointing is tuned per language and relaxed while a phone number
is being dictated; every turn publishes one ``voice.turn.completed`` event with stage timings,
the bottleneck and an estimated cost, and prints a VOICE TURN block to the log.

Run (from apps/runtime):
    .venv/Scripts/python.exe -m voiceops_runtime.worker console   # local mic test
    .venv/Scripts/python.exe -m voiceops_runtime.worker dev       # dev (browser/telephony)
    .venv/Scripts/python.exe -m voiceops_runtime.worker start     # production

Requires .env with SARVAM_API_KEY, LIVEKIT_URL/KEY/SECRET, and (for tools + dashboard)
VOICEOPS_DEFAULT_ORG / VOICEOPS_DEFAULT_AGENT / VOICEOPS_KB_ID + a running control plane.
"""
from __future__ import annotations

import asyncio
import datetime
import gc
import hashlib
import json
import os
import pathlib
import re
import threading
import time
import urllib.parse
import uuid
from dataclasses import replace

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentSession,
    APIConnectOptions,
    JobContext,
    JobProcess,
    RoomInputOptions,
    WorkerOptions,
    cli,
    inference,
    metrics,
)
from livekit.agents import llm as lk_llm
from livekit.agents.types import NOT_GIVEN
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.plugins import openai, sarvam, silero

from voiceops_runtime import http_client
from voiceops_runtime.agent_config_client import AgentConfigClient
from voiceops_runtime.audio_cache import SpeechCache, cache_dir_from_env, frames_from_pcm
from voiceops_runtime.closers import EMOJI, is_stock_closer, undecorated
from voiceops_runtime.conversation import answer_quality as AQ
from voiceops_runtime.conversation import grounding as G
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import ConversationEngine
from voiceops_runtime.conversation.goals import workflow_from_config
from voiceops_runtime.failures import classify_session_error
from voiceops_runtime.identity import parse_job_metadata, resolve_identity, route_phone_call
from voiceops_runtime.money import localise_currency, split_trailing_marker
from voiceops_runtime.opening import DISCLOSURE, language_instruction, normalize_language, opening_line
from voiceops_runtime.publisher import EventPublisher
from voiceops_runtime.rag_client import RagClient
from voiceops_runtime.recording import CallRecorder
from voiceops_runtime.script_language import voice_language
from voiceops_runtime.speech_tuning import ClauseTokenizer, FlushingSarvamSTT, install_tts_chunking
from voiceops_runtime.tool_client import ToolClient
from voiceops_runtime.turn_detector import RuleTurnDetector
from voiceops_runtime.turn_tracker import TurnTracker, config_snapshot, dev_log
from voiceops_runtime.voices import DEFAULT_VOICE_MAP, supported_speaker

try:  # provided by the keep-alive transport; older clients raise plain exceptions
    from voiceops_runtime.tool_client import ToolTimeout
except ImportError:  # pragma: no cover
    class ToolTimeout(Exception):
        """Tool call exceeded its deadline."""

# Load apps/runtime/.env so the worker has SARVAM_API_KEY + LIVEKIT_* + secrets.
_RUNTIME_DIR = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(_RUNTIME_DIR / ".env")

# 127.0.0.1, not "localhost": Windows resolves localhost to ::1 first and each request to an
# IPv4-only API then waits ~2 s for the IPv6 connect to fail (measured 2085 ms vs 15 ms).
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://127.0.0.1:8000")
_DEV_SECRET = "insecure-dev-event-secret-change-me"
INTERNAL_SECRET = os.environ.get("APP_INTERNAL_EVENT_SECRET", _DEV_SECRET)
# The shortest signing secret accepted for a control plane that is not on this machine (the API
# refuses the same outside local: HMAC-SHA256 wants at least 32 bytes).
_MIN_SECRET_LENGTH = 32
_LOCAL_HOSTS = frozenset(("127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"))
SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY")

# LLM: routed via the OpenAI-compatible plugin against Sarvam's /v1 endpoint (NOT
# sarvam.LLM, whose client-side whitelist blocks sarvam-105b-conversations). The
# live API is authoritative. sarvam-105b-conversations = fast; sarvam-105b = reasoning.
SARVAM_LLM_MODEL = os.environ.get("SARVAM_LIVEKIT_LLM_MODEL", "sarvam-105b-conversations")
SARVAM_LLM_BASE_URL = os.environ.get("SARVAM_LLM_BASE_URL", "https://api.sarvam.ai/v1")
# Any OpenAI-compatible provider can be trialled by pointing the three LLM variables at it.
LLM_API_KEY = os.environ.get("VOICEOPS_LLM_API_KEY") or SARVAM_API_KEY


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "no", "")


# Model deadline + optional second provider (P0.3): a stalled provider must not become a dead turn.
LLM_TIMEOUT_S = float(os.environ.get("VOICEOPS_LLM_TIMEOUT_S", "4.0"))
# A stalled first token is retried on a fresh connection after this long (measured: one Telugu
# turn waited 4.3 s for its first token while the median is 0.35 s).
LLM_ATTEMPT_TIMEOUT_S = float(os.environ.get("VOICEOPS_LLM_ATTEMPT_TIMEOUT_S", "2.5"))
LLM_MAX_TOKENS = int(os.environ.get("VOICEOPS_LLM_MAX_TOKENS", "90"))
# Hindi and Telugu script cost two to three tokens per syllable; the same two sentences need more.
LLM_MAX_TOKENS_INDIC = int(os.environ.get("VOICEOPS_LLM_MAX_TOKENS_INDIC", "150"))
LLM_FALLBACK_MODEL = os.environ.get("VOICEOPS_LLM_FALLBACK_MODEL", "").strip()
LLM_FALLBACK_BASE_URL = os.environ.get("VOICEOPS_LLM_FALLBACK_BASE_URL", SARVAM_LLM_BASE_URL)
LLM_FALLBACK_API_KEY = os.environ.get("VOICEOPS_LLM_FALLBACK_API_KEY") or LLM_API_KEY

# TTS voice + character. Human-like tone = temperature/pace/pitch, NOT sample rate.
SARVAM_TTS_SPEAKER = supported_speaker(os.environ.get("SARVAM_TTS_SPEAKER") or DEFAULT_VOICE_MAP.resolve("en-IN").voice)
# Known-good bulbul:v3 speaker used when the configured one is rejected by the plugin.
SAFE_SPEAKER = "shubh"
SARVAM_TTS_TEMPERATURE = float(os.environ.get("SARVAM_TTS_TEMPERATURE", "0.7"))
SARVAM_TTS_PACE = float(os.environ.get("SARVAM_TTS_PACE", "1.0"))
SARVAM_TTS_PITCH = float(os.environ.get("SARVAM_TTS_PITCH", "0.0"))
SARVAM_TTS_SAMPLE_RATE = int(os.environ.get("SARVAM_TTS_SAMPLE_RATE", "22050"))
# How synthesised speech is delivered. Raw PCM at the room's 24 kHz (Sarvam's own recommendation for
# LiveKit): the MP3 default held back 14-100 ms of each chunk inside the decoder until the next one
# arrived, and every frame was resampled 22.05 -> 24 kHz on the audio loop. "mp3" restores it.
TTS_CODEC = os.environ.get("VOICEOPS_TTS_CODEC", "linear16").strip().lower() or "linear16"
TTS_STREAM_SAMPLE_RATE = 24000
# A caller talking over the goodbye is heard before the room closes: this long for their words, longer
# while they are still talking and until this long after they stop (end of speech to committed turn
# is 0.5-1.4 s), but never past the cap - a television in the room is not a caller.
HANGUP_LISTEN_S = float(os.environ.get("VOICEOPS_HANGUP_LISTEN_S", "4.0"))
HANGUP_COMMIT_GRACE_S = float(os.environ.get("VOICEOPS_HANGUP_COMMIT_GRACE_S", "1.5"))
HANGUP_MAX_LISTEN_S = float(os.environ.get("VOICEOPS_HANGUP_MAX_LISTEN_S", "20.0"))
_HANGUP_POLL_S = 0.1
# How much of the call the model sees (the caller's own statements are also in the task state).
CONTEXT_MAX_CHARS = int(os.environ.get("VOICEOPS_CONTEXT_MAX_CHARS", "1500"))
CONTEXT_MAX_MESSAGES = int(os.environ.get("VOICEOPS_CONTEXT_MAX_MESSAGES", "12"))
# The audio loop is checked every 50 ms; a stall this long is logged (Windows timers tick every ~16 ms).
LOOP_WATCH_S = 0.05
LOOP_STALL_MS = float(os.environ.get("VOICEOPS_LOOP_STALL_MS", "100"))
# Opt-in only, and empty by default: see the note where conn_options is built. Setting this bounds
# websocket setup as well as streaming, so a value that looks generous for synthesis can still fail
# connections. Left here so the failure path can be exercised deliberately (tests, drills).
TTS_TIMEOUT_S = float(os.environ.get("VOICEOPS_TTS_TIMEOUT_S", "0") or 0)

# End-of-turn tuning (measured: the turn was committed 0.7-1.3 s after the caller stopped; with the
# settings below and the STT tuning further down it is 0.32 s on most turns).
VAD_MIN_SILENCE = float(os.environ.get("VOICEOPS_VAD_MIN_SILENCE", "0.3"))
# 0.25 s. It was raised to 0.4 s on 2026-09-05 because a 0.6 s mid-sentence pause split 3/3
# questions into two turns - but that was before the rule turn detector existed, and the detector
# is what protects an unfinished sentence now. Re-benchmarked 2026-09-13 with
# scripts/endpointing_bench.py (6 turns per setting, 0.9 s pause stressor):
#
#     0.40 s  eou p50 402  p90 414   heard p50 1385   cut off 0/6
#     0.25 s  eou p50 321  p90 342   heard p50 1308   cut off 0/6
#
# The control run proves the detector is what makes it safe - with RULE_TURN_DETECTION=0 at 0.25 s
# the same audio produced 1/3 false interruptions, an 11 s turn and one question never answered.
# So: do not lower this while the rule detector is off, and re-run the benchmark if either changes.
MIN_ENDPOINTING_DELAY = float(os.environ.get("VOICEOPS_MIN_ENDPOINTING_DELAY", "0.25"))
# The long wait used only when the rule detector says the caller is mid-sentence.
MAX_ENDPOINTING_DELAY = float(os.environ.get("VOICEOPS_MAX_ENDPOINTING_DELAY", "1.4"))
# Per-language endpointing delay (seconds after the silence detector fires). Hindi and Telugu
# speakers pause slightly longer mid-sentence in our recordings; tenants override via
# voice_settings.endpointing = {"delay_ms": ...}. NOT yet benchmarked per language (P0.6).
ENDPOINTING_BY_LANGUAGE = {"en-IN": MIN_ENDPOINTING_DELAY, "hi-IN": MIN_ENDPOINTING_DELAY + 0.05,
                           "te-IN": MIN_ENDPOINTING_DELAY + 0.05}
# While the caller dictates a phone number the agent must not jump in between digit groups.
DIGITS_ENDPOINTING_DELAY = float(os.environ.get("VOICEOPS_DIGITS_ENDPOINTING_DELAY", "0.7"))
# Interruptions (measured 2026-09-05 on real calls: replies were cut when the caller carried on
# after a pause, and a paused reply resumed only after LiveKit's default 2 s). The agent yields to
# real speech of at least this length carrying at least one transcribed word; a burst of noise or
# echo that produces no words is treated as false and the reply resumes after the timeout.
INTERRUPTION_MIN_DURATION = float(os.environ.get("VOICEOPS_INTERRUPTION_MIN_DURATION", "0.6"))
# Two words: a caller's "okay" or "hmm" while the agent speaks is listening, not interrupting
# (a real call lost half an answer to a single "ఓకే"); "wait, stop" or "no no" still interrupts.
INTERRUPTION_MIN_WORDS = int(os.environ.get("VOICEOPS_INTERRUPTION_MIN_WORDS", "2"))
# One word is enough to commit a turn while the reply has produced no audio yet (see _on_agent_state).
ONE_WORD_WHILE_THINKING = os.environ.get("VOICEOPS_ONE_WORD_WHILE_THINKING", "1") != "0"
FALSE_INTERRUPTION_TIMEOUT = float(os.environ.get("VOICEOPS_FALSE_INTERRUPTION_TIMEOUT", "1.0"))
# Rule-based end-of-turn detection (turn_detector.py): a dangling "and"/"for"/"కి", a comma or a
# half-dictated phone number keeps listening for MAX_ENDPOINTING_DELAY instead of answering the
# fragment. Off = plain VAD endpointing.
RULE_TURN_DETECTION = _flag("VOICEOPS_RULE_TURN_DETECTION", "1")
# Preemptive generation is off: the engine decides what to say and the model is not always called.
PREEMPTIVE_GENERATION = os.environ.get("VOICEOPS_PREEMPTIVE_GENERATION", "0") not in ("0", "false", "no")
# Knowledge is retrieved only for question intents (routing level 5), never on every turn. The depth
# lives in conversation.grounding so the retrieval harness measures what a call is actually given.
KNOWLEDGE_TOP_K = G.KNOWLEDGE_TOP_K
# Asked once per call to pull the "about the business" passages into the clinic profile.
PROFILE_QUERY = "about the business services products offered provide opening hours address location"
# Turn detection: "vad" commits the turn on Silero end-of-speech plus the endpointing delay;
# "stt" waits for the STT provider end-of-speech; "model" adds LiveKit's on-device end-of-turn
# model (v1-mini, English + Hindi). Measured 2026-09-05: the model did merge questions split by a
# 0.6 s pause, but it rated every Sarvam transcript as unfinished (probability 0.17-0.35 against
# its 0.36 threshold), so every turn waited MAX_ENDPOINTING_DELAY and answers came at ~3.0 s.
# Not the default until its threshold is tuned on our transcripts (VOICEOPS_EOT_THRESHOLD).
TURN_DETECTION = os.environ.get("VOICEOPS_TURN_DETECTION", "vad").strip().lower()
# Ask Sarvam for the final transcript as soon as Silero hears the caller stop, instead of
# waiting for the Sarvam server-side end-of-speech (measured 0.7-0.9 s after the last word).
STT_FLUSH_ON_VAD = _flag("VOICEOPS_STT_FLUSH_ON_VAD", "1")
# Measured: with this on, Sarvam reports end of speech 0.2-0.3 s after the last word on most turns
# (0.5-0.6 s without it); the price is a higher chance of jumping in on a caller's mid-sentence pause,
# which VAD_MIN_SILENCE / MIN_ENDPOINTING_DELAY bound.
STT_HIGH_VAD_SENSITIVITY = _flag("VOICEOPS_STT_HIGH_VAD_SENSITIVITY", "1")
STT_MODEL = os.environ.get("VOICEOPS_STT_MODEL", "saarika:v2.5")
# "configured" transcribes in the agent's language (en-IN / hi-IN / te-IN); "auto" lets Sarvam detect
# the language per utterance. Measured 2026-09-05: with high VAD sensitivity the stream is finalised
# in sub-second fragments and auto-detect mislabelled "for tomorrow" as Hindi/Bengali script on
# every booking run (batch transcription of the same audio was perfect), so the date never
# reached the engine. The price of "configured" is that a caller switching language mid-call is
# transcribed in the configured language.
STT_LANGUAGE_MODE = os.environ.get("VOICEOPS_STT_LANGUAGE", "configured").strip().lower()
# Server-side end-of-speech tuning; only saaras:v3 accepts these (the plugin drops them otherwise).
STT_NEGATIVE_FRAMES_COUNT = os.environ.get("VOICEOPS_STT_NEGATIVE_FRAMES_COUNT", "").strip()
STT_NEGATIVE_FRAMES_WINDOW = os.environ.get("VOICEOPS_STT_NEGATIVE_FRAMES_WINDOW", "").strip()
# TTS: the Sarvam server holds text until this many characters (30-200) before it speaks, and
# the plugin forwards text one sentence at a time. Clause chunking feeds it the first words of
# the reply while the LLM is still writing the rest (VOICEOPS_TTS_CHUNKING=sentence disables).
TTS_MIN_BUFFER = max(30, min(200, int(os.environ.get("VOICEOPS_TTS_MIN_BUFFER", "30"))))
TTS_CHUNKING = os.environ.get("VOICEOPS_TTS_CHUNKING", "clause").strip().lower()
TTS_CLAUSE_MIN = int(os.environ.get("VOICEOPS_TTS_CLAUSE_MIN", "24"))
TTS_CLAUSE_MAX = int(os.environ.get("VOICEOPS_TTS_CLAUSE_MAX", "48"))
# Acknowledgement policy (P0.4): speak "one moment" only when the model's first token or a tool
# has not arrived within this many milliseconds. Never on every turn. Measured first-token time is
# 0.3-0.4 s on a healthy turn, so 650 ms catches the slow tail without narrating normal turns.
ACK_AFTER_MS = int(os.environ.get("VOICEOPS_ACK_AFTER_MS", "650"))
# The opening line is played from the pre-synthesised cache (P0.1) when available.
OPENING_CACHE = _flag("VOICEOPS_OPENING_CACHE", "1")
# Warm process pool (P0.2): dev mode defaults to zero idle processes, which made every call spawn.
IDLE_PROCESSES = int(os.environ.get("VOICEOPS_IDLE_PROCESSES", "1"))
CONFIG_CACHE_TTL_S = float(os.environ.get("VOICEOPS_CONFIG_CACHE_TTL_S", "30"))
# Repeat callers are recognised by phone before the first turn (name never asked twice).
CUSTOMER_LOOKUP_TIMEOUT_S = float(os.environ.get("VOICEOPS_CUSTOMER_LOOKUP_TIMEOUT_S", "1.5"))
# A telephony call knows only the number that was dialled: the control plane says whose it is.
NUMBER_LOOKUP_TIMEOUT_S = float(os.environ.get("VOICEOPS_NUMBER_LOOKUP_TIMEOUT_S", "2.0"))
# Appended to every model prompt: a short first sentence reaches the caller sooner.
RESPONSE_STYLE = os.environ.get(
    "VOICEOPS_RESPONSE_STYLE",
    " Speak in short sentences: give the direct answer first in one short sentence, "
    "then add at most one more sentence.",
)

# Identity + knowledge base (used when there is no SIP caller, e.g. console/dev).
DEFAULT_ORG = os.environ.get("VOICEOPS_DEFAULT_ORG", "")
DEFAULT_AGENT = os.environ.get("VOICEOPS_DEFAULT_AGENT", "")
KB_ID = os.environ.get("VOICEOPS_KB_ID", "")
# Opt-in local call recording (Track C). OFF unless set. Point this at the API's
# recordings_dir so the control plane can serve the captured WAV. Best-effort.
RECORDINGS_DIR = os.environ.get("VOICEOPS_RECORDINGS_DIR", "")

GREETING_LANGUAGE = "en-IN"
# Spoken when a browser demo call reaches its hard cap (instant-demo-call-setup, Req 9.2).
DEMO_CAP_MESSAGE = "This demo call has reached its time limit. Thank you for trying VoiceOps. Goodbye!"
# Said when the synthesiser has stopped producing audio. It is pre-synthesised with the openings,
# because the one thing we cannot rely on at that moment is the synthesiser.
VOICE_LOST_MESSAGE = {
    "en-IN": "I am very sorry, our line is having trouble right now. Please call us back in a few minutes.",
    "hi-IN": "माफ़ कीजिए, अभी हमारी लाइन में कुछ दिक्कत आ रही है। कृपया कुछ मिनट बाद दोबारा कॉल कीजिए।",
    "te-IN": "క్షమించండి, ప్రస్తుతం మా లైన్‌లో సమస్య ఉంది. దయచేసి కొన్ని నిమిషాల తర్వాత మళ్ళీ కాల్ చేయండి.",
}
# How many turns may produce no audio at all before the call is ended rather than left silent.
# Two, so one transient failure that the library's own retry absorbs does not end a good call.
MAX_SILENT_TURNS = int(os.environ.get("VOICEOPS_MAX_SILENT_TURNS", "2"))

_TTS_SAMPLE_RATES = frozenset((8000, 16000, 22050, 24000, 32000, 44100, 48000))
_TTS_LANGS = {
    "en-IN", "hi-IN", "te-IN", "bn-IN", "gu-IN", "kn-IN",
    "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN",
}

# The model's whole job description. The workflow lives in the engine, so this stays short
# (about 230 tokens) and is the same on every turn; the business profile, the task state and any
# retrieved passages are appended per turn.
AGENT_INSTRUCTIONS = (
    "You are the phone receptionist for this business. Speak like a professional receptionist: "
    "one or two short sentences, warm and direct. Answer questions about the business from the business "
    "profile and the passages you are given, naturally and specifically, like a person who works there. "
    "If something is not in them, say in one short sentence that you don't have that detail; never "
    "invent hours, prices, people, products, services or policies. Knowing that the business offers "
    "something is not knowing its details: if the passages only name it, say we offer it and that you "
    "don't have its details with you. Never ask whether the caller wants more details or information - "
    "give them now, or say you don't have them. Do not interview the caller or collect their "
    "background, history or preferences, and do not assess their case yourself - the business's team "
    "does that. Ask at most one short question, and only when you cannot answer without it. "
    "Never promise or offer a call back, a message, a follow-up or a transfer - the receptionist does that. "
    "Never state availability or bookings from memory. "
    "If the caller wants to book, change or cancel an appointment or reach a person, say you can help and "
    "ask what they need. Never give medical, legal or financial advice. Never mention tools, systems, "
    "lookups or that you are an AI beyond the opening. Do not ask for information that is already "
    "collected. Never ask for the caller's name or phone number yourself, and never say you have noted, "
    "sent, arranged or booked anything: the system takes those details and confirms what it has done."
)
# Sentences in a tenant's prompt that talk about tools belong to the old design (the model used to
# call functions); spoken aloud they become "<tool_call>" markup, so they are dropped.
_LEGACY_PROMPT_WORDS = ("lookup_clinic_info", "take_message", "check_availability", "book_appointment",
                        "reschedule_appointment", "cancel_appointment", "transfer_to_human", "end_call",
                        "tool", "function", "booking id", "confirmation id",
                        # 156 of 170 stored prompts (SecureShield's too) told the model to "say you will
                        # check with the team and offer to take a message". It did, on every unanswered
                        # question, and the callbacks it promised were never recorded.
                        "take a message", "check with the team", "call back", "callback", "get back to you")
_PROMPT_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _persona_from_prompt(text: str, max_chars: int = 350) -> str:
    """Keep the tenant's persona and language guidance; drop tool instructions and cap the length."""
    kept = [sent.strip() for sent in _PROMPT_SENTENCE.split(text or "")
            if sent.strip() and not any(w in sent.lower() for w in _LEGACY_PROMPT_WORDS)]
    out = ""
    for sent in kept:                     # whole sentences only: a cut one reads as an instruction
        if len(out) + len(sent) + 1 > max_chars:
            continue                      # a later, shorter sentence may still fit
        out = f"{out} {sent}".strip()
    return out


def _build_profile(business_name: str, services: list[str], facts: dict, about: list[str],
                   extra: str = "", max_chars: int = 900) -> str:
    """One paragraph the model can answer from: name, services, facts, and what the knowledge base
    says about the business (bounded so it fits every turn's prompt)."""
    parts: list[str] = []
    if business_name:
        parts.append(f"Business: {business_name}.")
    if services:
        parts.append("Services: " + ", ".join(str(x) for x in services[:12]) + ".")
    for key, label in (("hours", "Hours"), ("address", "Address"), ("prices", "Prices")):
        if facts.get(key):
            parts.append(f"{label}: {facts[key]}")
    if extra:
        parts.append(extra.strip())
    for passage in about:
        text = " ".join(str(passage).split())
        if text and text not in " ".join(parts):
            parts.append(text)
    profile = " ".join(parts)
    if len(profile) > max_chars:
        profile = profile[:max_chars].rsplit(" ", 1)[0]
    return profile
# Fragments are joined while the caller has heard nothing back, up to this many messages or seconds.
MERGE_MAX_MESSAGES = 6
MERGE_MAX_SECONDS = 20.0
# The only tools the engine calls that change nothing: the slot check before a booking and the
# lookup of the booking a change refers to. Every other tool writes - and that has to be the
# default, because a configured job's action is whatever tool its template names (create_lead,
# create_order, create_ticket). Listing the writes instead let those be re-run by a merge and sent
# without a key: a caller talking over the success line wrote the job twice.
READ_ONLY_TOOLS = frozenset({"check_availability", "find_appointment"})


def ran_a_write(tools_used) -> bool:
    """A turn that ran any tool but a read cannot be re-run as part of a merge: the write (or the
    published transfer request) cannot be taken back."""
    return any(t not in READ_ONLY_TOOLS for t in tools_used or ())


def idempotency_key(call_id: str, name: str, args: dict) -> str | None:
    """The same write asked for twice in one call (the engine's retry) is done once.

    A digest, not the arguments themselves: those carry the caller's name, number and words, and
    ran to 242 characters against a 100-character column.
    """
    if name in READ_ONLY_TOOLS:
        return None
    digest = hashlib.sha256(f"{call_id}:{name}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()
    return f"{name}:{digest}"

_speech_cache: SpeechCache | None = None
_config_cache: dict[tuple[str, str], tuple[float, dict]] = {}
# The route the control plane last gave for each dialled number (last 10 digits), used only while
# it cannot be reached. Bounded by the numbers this worker answers.
_known_routes: dict[str, dict] = {}


_VAD_MODEL = None
_HEAP_FROZEN = False


def _shared_vad():
    """One Silero model per process. On Windows every call is a thread of one process, and loading
    the model again at each call start stalled every other call's audio loop for ~80 ms."""
    global _VAD_MODEL
    if _VAD_MODEL is None:
        _VAD_MODEL = silero.VAD.load(min_silence_duration=VAD_MIN_SILENCE)
    return _VAD_MODEL


def _freeze_heap() -> None:
    """Freeze what is loaded so far (LiveKit, the model clients, the lexicons): a full collection then
    scans only what calls create. It took 50-90 ms against a 200 ms audio buffer, and ran at random."""
    global _HEAP_FROZEN
    if _HEAP_FROZEN:
        return
    _HEAP_FROZEN = True
    gc.collect()
    gc.freeze()

    def _report(phase, info):
        if info.get("generation") != 2:
            return
        if phase == "start":
            _gc_started[0] = time.perf_counter()
        elif _gc_started[0]:
            took = (time.perf_counter() - _gc_started[0]) * 1000
            if took >= 20:
                print(f"[gc] full collection took {took:.0f} ms")
    gc.callbacks.append(_report)


_gc_started = [0.0]


def prewarm(proc: JobProcess) -> None:
    """Load Silero VAD once per worker process and pre-synthesise the opening lines, off the hot path."""
    proc.userdata["vad"] = _shared_vad()
    proc.userdata["speech_cache"] = _get_speech_cache()
    _freeze_heap()
    threading.Thread(target=_prewarm_openings, daemon=True).start()


async def _chained(head: str, chunks):
    """``head`` then the rest of a text stream that has been partly read."""
    if head:
        yield head
    async for chunk in chunks:
        yield chunk


async def _next_words(chunks) -> str | None:
    """The next chunk that has words in it, or None at the end of the stream."""
    async for chunk in chunks:
        if chunk.strip():
            return chunk
    return None


async def cached_then_synthesised(expect: str, cached_frames, text, synthesise, *, on_hit=None):
    """Frames for one reply whose first line ``expect`` has a recording: the recording at once, then
    whatever text follows it, synthesised while the recording plays - one segment, no hand-off.

    ``text`` is the reply's text stream, ``synthesise(stream)`` turns a text stream into frames. When
    the text does not start with exactly the planned line, the whole reply is synthesised instead:
    playing the recording would say the wrong thing.
    """
    chunks = text.__aiter__()
    head = ""
    while True:
        try:
            head += await chunks.__anext__()
        except StopAsyncIteration:
            break
        said = " ".join(head.split())
        if said == expect or not expect.startswith(said):
            break
    if " ".join(head.split()) != expect:
        async for frame in synthesise(_chained(head, chunks)):
            yield frame
        return
    if on_hit is not None:
        on_hit()
    rest: asyncio.Queue = asyncio.Queue()
    failed: dict = {}

    async def _synthesise_rest() -> None:
        try:
            first = await _next_words(chunks)
            if first is None:
                return                   # nothing after the recording: no empty synthesis
            async for frame in synthesise(_chained(first, chunks)):
                await rest.put(frame)
        except Exception as err:  # noqa: BLE001 - raised to LiveKit after the recording
            failed["err"] = err
        finally:
            await rest.put(None)

    task = asyncio.create_task(_synthesise_rest())
    try:
        async for frame in cached_frames:
            yield frame
        while (frame := await rest.get()) is not None:
            yield frame
        if "err" in failed:
            raise failed["err"]
    finally:
        if not task.done():
            task.cancel()


def _get_speech_cache() -> SpeechCache:
    global _speech_cache
    if _speech_cache is None:
        _speech_cache = SpeechCache(SARVAM_API_KEY, cache_dir_from_env())
    return _speech_cache


def _prewarm_openings() -> None:
    cache = _get_speech_cache()
    speakers = {SARVAM_TTS_SPEAKER, "ritu"}
    lines = [(lang, opening_line(lang)) for lang in DISCLOSURE]
    lines += [(lang, text) for lang, text in VOICE_LOST_MESSAGE.items()]
    for lang, _text in lines:
        for spk in speakers:
            try:
                # Only the default delivery is worth pre-warming: an agent configured to speak
                # differently keys elsewhere and synthesises its own on the first call.
                cache.get_or_synthesize(_text, lang, spk, pace=SARVAM_TTS_PACE,
                                        temperature=SARVAM_TTS_TEMPERATURE, pitch=SARVAM_TTS_PITCH)
            except Exception:  # noqa: BLE001 - prewarm is best-effort
                pass


def _event(event_type, *, org, agent_id, call_id, session_id, from_number, to_number,
           payload=None, latency_ms=None):
    """Build a durable event dict in the control plane's expected shape."""
    return {
        "event_id": str(uuid.uuid4()),
        "organization_id": org,
        "call_id": call_id,
        "session_id": session_id,
        "agent_id": agent_id,
        "from_number": from_number,
        "to_number": to_number,
        "direction": "inbound",
        "event_type": event_type,
        "payload": payload or {},
        "latency_ms": latency_ms,
    }


def _publish_safe(publisher, event):
    """Publish telemetry; a failure must NEVER crash a live call."""
    try:
        publisher.publish(event)
    except Exception:  # noqa: BLE001 - telemetry is best-effort
        pass


def _publish_async(publisher, event):
    """Publish telemetry off the event loop so a slow control plane never stalls audio."""
    queued = getattr(publisher, "publish_async", None)
    if queued is not None:
        try:
            queued(event)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        asyncio.get_running_loop().run_in_executor(None, _publish_safe, publisher, event)
    except RuntimeError:  # no running loop (tests) - fall back to the blocking path
        _publish_safe(publisher, event)


def _turn_metric_summary(m) -> dict | None:
    """Reduce a LiveKit metrics object to the per-turn numbers that explain latency.

    eou  -> how long after the caller stopped talking the turn was committed
    stt  -> transcription request duration
    llm  -> time to first token
    tts  -> time to first audio byte for a synthesized segment
    """
    kind = getattr(m, "type", "")
    if kind == "eou_metrics":
        eou = int(m.end_of_utterance_delay * 1000)
        return {"kind": "eou", "end_of_utterance_delay_ms": eou,
                "transcription_delay_ms": int(m.transcription_delay * 1000),
                "latency_ms": eou, "speech_id": m.speech_id}
    if kind == "llm_metrics":
        return {"kind": "llm", "ttft_ms": int(m.ttft * 1000), "duration_ms": int(m.duration * 1000),
                "prompt_tokens": m.prompt_tokens, "completion_tokens": m.completion_tokens,
                "tokens_per_second": round(m.tokens_per_second, 1),
                "latency_ms": int(m.ttft * 1000), "speech_id": m.speech_id}
    if kind == "tts_metrics":
        # The metrics are emitted when the segment finishes, carrying the wall clock at that moment
        # and how long synthesis ran, so the instant the first audio byte existed is exactly
        # (timestamp - duration + ttfb). That is the moment the caller's wait actually ended.
        first_audio_wall = None
        try:
            first_audio_wall = float(m.timestamp) - float(m.duration) + float(m.ttfb)
        except (TypeError, ValueError, AttributeError):
            pass
        return {"kind": "tts", "ttfb_ms": int(m.ttfb * 1000), "duration_ms": int(m.duration * 1000),
                "audio_duration_ms": int(m.audio_duration * 1000), "characters": m.characters_count,
                "streamed": bool(m.streamed), "connection_reused": bool(getattr(m, "connection_reused", False)),
                "latency_ms": int(m.ttfb * 1000), "speech_id": m.speech_id,
                "first_audio_wall": first_audio_wall}
    if kind == "stt_metrics":
        return {"kind": "stt", "duration_ms": int(m.duration * 1000),
                "audio_duration_ms": int(m.audio_duration * 1000), "streamed": bool(m.streamed),
                "latency_ms": int(m.duration * 1000)}
    return None


def _usage_payload(usage_collector, duration_ms, tool_invocations=0, knowledge_lookups=0,
                   prompt_chars=0, completion_chars=0):
    """Map LiveKit's UsageSummary to the control plane's usage/pricing shape.

    ``stt_connected_seconds`` is what the streaming STT provider bills (audio is streamed for the
    whole call, silence included); ``stt_seconds`` is only the audio inside transcribed segments.
    Token counts arrive from the provider only when a stream completes, so the characters of every
    prompt and reply are reported too and the control plane estimates from them when needed.
    """
    duration_min = round(duration_ms / 60000, 3)
    base = {
        "stt_seconds": 0.0, "stt_connected_seconds": round(duration_ms / 1000, 1), "tts_characters": 0,
        "llm_input_tokens": 0, "llm_output_tokens": 0, "telephony_minutes": duration_min,
        "infra_minutes": duration_min, "tool_invocations": int(tool_invocations),
        "knowledge_lookups": int(knowledge_lookups),
        "llm_prompt_chars": int(prompt_chars), "llm_completion_chars": int(completion_chars),
    }
    try:
        s = usage_collector.get_summary()
        base.update({
            "stt_seconds": round(float(getattr(s, "stt_audio_duration", 0.0)), 3),
            "tts_characters": int(getattr(s, "tts_characters_count", 0)),
            "llm_input_tokens": int(getattr(s, "llm_prompt_tokens", 0)),
            "llm_output_tokens": int(getattr(s, "llm_completion_tokens", 0)),
        })
    except Exception:  # noqa: BLE001 - usage is best-effort
        pass
    return base


def _fetch_config(org: str, agent_id: str) -> dict:
    """The agent's live config, cached per process for a short TTL (blocking; run in a thread)."""
    key = (org, agent_id)
    hit = _config_cache.get(key)
    if hit and time.monotonic() - hit[0] < CONFIG_CACHE_TTL_S:
        return hit[1]
    cfg = AgentConfigClient(CONTROL_PLANE_URL, INTERNAL_SECRET, organization_id=org).fetch(agent_id) or {}
    if cfg:
        _config_cache[key] = (time.monotonic(), cfg)
        return cfg
    if hit:
        # The control plane did not answer. The config it gave last is this business's own name,
        # prompt and knowledge; the alternative is a nameless receptionist for the whole TTL.
        print(f"[setup] config fetch failed; using the last config ({int(time.monotonic() - hit[0])}s old)")
        return hit[1]
    return {}


def _lookup_number(number: str) -> dict | None:
    """Who answers calls to this number, per the control plane: the route, {} when the number is
    not routed to anyone, or None when the control plane could not be asked."""
    try:
        res = http_client.signed_post(f"{CONTROL_PLANE_URL}/internal/phone-numbers/lookup",
                                      {"number": number}, INTERNAL_SECRET, NUMBER_LOOKUP_TIMEOUT_S)
    except Exception as err:  # noqa: BLE001 - routing decides what an unanswered lookup means
        print(f"[setup] number lookup failed: {type(err).__name__}")
        return None
    if not isinstance(res, dict):
        return None
    if res.get("found"):
        _known_routes[_digits(number)] = res
        return res
    return {}


def _lookup_customer(org: str, phone: str) -> dict:
    """{"customer_id", "name", "facts"} for a known caller; {} when unknown or unreachable."""
    try:
        res = http_client.signed_post(f"{CONTROL_PLANE_URL}/internal/customers/lookup",
                                      {"organization_id": org, "phone": phone}, INTERNAL_SECRET,
                                      CUSTOMER_LOOKUP_TIMEOUT_S)
    except Exception:  # noqa: BLE001 - recognition is a nicety, never a blocker
        return {}
    return res if isinstance(res, dict) else {}


def _digits(number: str | None) -> str:
    return "".join(ch for ch in (number or "") if ch.isdigit())[-10:]


def _dedupe_words(text: str) -> str:
    """Collapse words repeated by overlapping STT fragments ("I want Want to ... At At 4")."""
    out: list[str] = []
    for word in text.split():
        if out and word.lower().strip(".,!?") == out[-1].lower().strip(".,!?"):
            continue
        out.append(word)
    return " ".join(out)


def _last_user_text(chat_ctx) -> str:
    for item in reversed(list(getattr(chat_ctx, "items", []) or [])):
        if getattr(item, "role", None) == "user":
            return _dedupe_words((getattr(item, "text_content", None) or "").strip())
    return ""


def _said_text(pieces: list[str]) -> str:
    """The reply exactly as it was sent to the voice: the pieces as yielded, joined with nothing.

    LiveKit reports what was heard as a prefix of that text. Model output arrives as token deltas
    ("Sh", "ield", "'s"), so joining them with spaces made the comparison fail and an unheard offer
    stay armed - the caller's next "yes" then started a callback they never heard offered.
    """
    return "".join(pieces)


def _merge_plan(unheard: list[str], base: int) -> list[str]:
    """The fragments to hear as one: those since the snapshot (``base`` indexes the first of them).

    Fragments before the snapshot were already applied to the engine; joining them again replayed a
    "yes" that had just confirmed a booking into the conversation after it.
    """
    return unheard[min(max(base, 0), len(unheard)):]


def _can_merge(merge: dict, pending: list[str], now: float) -> bool:
    """Whether the engine may go back to ``merge["snap"]`` and hear ``pending`` as one utterance:
    two or more fragments, none of them after a write, within the message and time bounds."""
    return (len(pending) >= 2 and merge.get("snap") is not None and not merge.get("wrote")
            and len(pending) <= MERGE_MAX_MESSAGES and now - merge.get("since", 0.0) <= MERGE_MAX_SECONDS)


# A reply talked over within its first few words was never heard: the caller had not given up the
# floor. "ఏం ప్లాన్స్ ప్రొవైడ్ చేస్తారు? ... ట్రావెల్ లో" was answered as two turns because the first
# reply played "మేము health, motor," before the caller went on (aa4ac3).
_TALKED_OVER_WORDS = 3


def _unheard_user_texts(chat_ctx) -> list[str]:
    """The caller's messages since they last heard the agent, oldest first.

    LiveKit commits a turn about 0.3 s into a pause, so one sentence said with pauses arrives as
    several messages ("దెన్", "మీరు", "రియర్ పర్సన్ ..."). A reply abandoned before any audio adds no
    assistant message, and an interrupted one adds only what was played - so everything after the
    last assistant message the caller heard is what they have said since they last heard us. One cut
    off within its first few words does not count as heard.
    """
    texts: list[str] = []
    for item in reversed(list(getattr(chat_ctx, "items", []) or [])):
        role = getattr(item, "role", None)
        text = (getattr(item, "text_content", None) or "").strip()
        if role == "assistant" and text:
            if getattr(item, "interrupted", False) and len(text.split()) <= _TALKED_OVER_WORDS:
                continue
            break
        if role == "user" and text:
            texts.append(text)
    return list(reversed(texts))


def _chunk_text(chunk) -> str:
    if isinstance(chunk, str):
        return chunk
    delta = getattr(chunk, "delta", None)
    return (getattr(delta, "content", None) or "") if delta is not None else ""


_TAG_RE = re.compile(r"<[^<>]{1,40}>")
_TAG_MAX = 42                                   # "<" + the longest tag _TAG_RE drops + ">"
_MARKUP_HINTS = ("<tool_call", "<function", "<arg_key", "<arg_value", "<|", "```", "{\"name\":")
_MARKUP_START = re.compile(r"[<`{]")            # where a hint or a tag can begin


def _speakable(text: str) -> str:
    """``text`` without emoji or markdown emphasis, which the voice would read out or stumble on."""
    return EMOJI.sub("", text).replace("*", "")


def _is_open_tag(rest: str) -> bool:
    """``rest`` (starting at "<") could still be a tag such as "<b>" once more text arrives."""
    return (rest[:1] == "<" and len(rest) <= _TAG_MAX and ">" not in rest and "<" not in rest[1:]
            and (len(rest) == 1 or rest[1].isalpha() or rest[1] in "/!_"))


def _release_prose(text: str) -> tuple[str, str, bool]:
    """``text`` split into what can be spoken now, what has to wait, and whether tool markup began.

    Markup can start anywhere in a reply ("Sure, let me check.\\n<tool_call>lookup_clinic_info\\n
    <arg_key>query..."), split over tokens ("<", "tool", "_call", ">"). Prose flows straight through;
    from a "<", "`" or "{" on, text waits only until it is clearly not markup. A tag ("<b>") is dropped
    and the text around it spoken; once markup begins, nothing after it is.
    """
    out, i = [], 0
    while (m := _MARKUP_START.search(text, i)) is not None:
        out.append(text[i:m.start()])
        rest = text[m.start():]
        if rest.startswith(_MARKUP_HINTS):
            return _speakable("".join(out)), "", True
        tag = _TAG_RE.match(rest)
        if tag:
            i = m.start() + tag.end()
            continue
        if any(h.startswith(rest) for h in _MARKUP_HINTS) or _is_open_tag(rest):
            return _speakable("".join(out)), rest, False
        out.append(rest[0])
        i = m.start() + 1
    out.append(text[i:])
    return _speakable("".join(out)), "", False


async def _spoken_model_stream(stream, fallback: str, hold_chars: int = 16):
    """Yield the model's text once its first characters prove it is prose, not tool markup.

    sarvam-105b sometimes answers with ``<tool_call>lookup_clinic_info...`` even when no tools are
    offered; read out loud that is nonsense. The first ``hold_chars`` are inspected before anything
    reaches the voice; markup before anything speakable, or an empty answer, becomes ``fallback``.
    Markup that starts later ("Sure, let me check that for you.\\n<tool_call>...", 2026-09-05) ends
    the reply where it begins: checked one chunk at a time, token-split markup was read out whole and
    whole-tag chunks still left the tool's name and arguments - the caller's name among them - to be
    spoken.
    """
    held: list[str] = []
    holding = True        # still inside the first ``hold_chars``
    waiting = ""          # a possible start of markup, spoken once it proves to be prose
    said = False          # something speakable has been yielded
    markup = False
    async for chunk in stream:
        held.append(_chunk_text(chunk))
        text = "".join(held)
        if holding and len(text) < hold_chars and "\n" not in text.strip():
            continue
        holding, held = False, []
        spoken, waiting, markup = _release_prose(waiting + text)
        if spoken.strip() or (said and spoken):     # nothing blank before the first words
            said = True
            yield spoken
        if markup:
            print("[reply] tool markup in the model's reply: nothing after it is spoken")
            break
    if held and not markup:                         # a reply shorter than the hold
        spoken = _release_prose("".join(held))[0]
        if spoken.strip():
            said = True
            yield spoken
    if not said:
        yield fallback


# Where a sentence ends: . ! ? or the danda, followed by a space - but not "Rs. 500" or "Dr. Rao".
_SENTENCE_CUT = re.compile(r"[.!?\u0964]+\s+")
# Titles and units a name or a number follows: their period never ends a sentence ("Dr. Rao",
# "Prof. Rao", "डॉ. शर्मा", "డా. రావు", "Pvt. Ltd."). Unlisted, "డా." was a sentence of its own and the
# three-sentence cap stopped the reply on it: "... డాక్టర్లు ఉన్నారు. డా." (review, 2026-09-25).
_TITLE_END = re.compile(
    r"(?:^|\s)(?:rs|dr|mr|mrs|ms|st|sr|jr|vs|e\.g|i\.e|prof|dept|pvt|sq|डॉ|श्री|శ్రీ|డా)\.$", re.IGNORECASE)
# Abbreviations that also end sentences: a sentence ends at one only when the next word starts with a
# capital. Never ending there kept "We are open from 10 a.m. to 7 p.m. Is there anything else I can
# help you with?" and "... dining tables etc. Would you like more details?" whole, closer and all;
# "10 a.m. on Monday", "Room No. 5", "7 ft. wide" and Hindi or Telugu after "a.m." (no capitals)
# stay one sentence.
_ENDABLE_END = re.compile(r"(?:^|\s)(?:no|approx|etc|a\.m|p\.m|ft|kg|hrs|ltd)\.$", re.IGNORECASE)
# A model reply is cut after this many sentences: "at most two short sentences" is only a request to
# the model, and 9-12 s answers (45747a) were talked over by the caller half the time.
MAX_REPLY_SENTENCES = int(os.environ.get("VOICEOPS_MAX_REPLY_SENTENCES", "3"))
# A piece of one or two words this short is not counted as a sentence: it is an abbreviation nobody
# listed ("Mt. Abu") or "Sure.", and spending the cap on it cut off the sentence it belongs to.
_FRAGMENT_WORDS, _FRAGMENT_WORD_CHARS = 2, 6
# How a stock closer can open (closers.py anchors every pattern at the start of the sentence) ...
_CLOSER_OPENERS = frozenset(("is", "was", "can", "may", "shall", "would", "could", "do", "anything", "something",
                             "let", "क्या", "कुछ", "మీకు", "ఇంకేమైనా"))
# ... and the words a details offer is made of, found within its first few words: "Would you like
# more details?", "So, do you want to know more?", "और जानकारी चाहिए?", "ఇంకా వివరాలు కావాలా?".
# "zyaada" is written without the nukta, with it as its own mark, and precomposed.
_ZYAADA = "ज्यादा"
_OFFER_WORDS = frozenset((
    "would", "do", "want", "need", "shall", "should", "interested", "more", "further", "additional", "if",
    "क्या", "और", "पूरी", _ZYAADA, _ZYAADA.replace("ज", "ज\N{DEVANAGARI SIGN NUKTA}"),
    _ZYAADA.replace("ज", "\N{DEVANAGARI LETTER ZA}"),
    "మీకు", "ఇంకా", "మరిన్ని", "ఇంకేమైనా", "మరేమైనా", "పూర్తి", "ఎక్కువ", "వేరే"))
_OPENING_WORDS = 3
_WORD_EDGE = " \t\r\n.,;:!?\"'()*-\u2013\u2014\u0964"


def _split_sentences(text: str) -> list[str]:
    """``text`` cut into sentences, each with its trailing space; the last may be unfinished."""
    out, start = [], 0
    for m in _SENTENCE_CUT.finditer(text):
        before, after = text[start:m.start() + 1], text[m.end():m.end() + 1]
        if after.isdigit() or _TITLE_END.search(before) or (_ENDABLE_END.search(before) and not after.isupper()):
            continue
        out.append(text[start:m.end()])
        start = m.end()
    if start < len(text):
        out.append(text[start:])
    return out


def _is_fragment(piece: str) -> bool:
    """One or two short words ending in a period, a danda or "!": not a sentence of the reply for the
    cap's count. The Hindi "जी।" counted when "Sure." did not, so Hindi replies lost the question the
    English ones kept."""
    words = piece.split()
    return (piece.rstrip().endswith((".", "!", "\u0964")) and len(words) <= _FRAGMENT_WORDS
            and all(len(w) <= _FRAGMENT_WORD_CHARS for w in words))


# Where a closing formula can be spliced onto an answer: ", would you like more details?", " - anything
# else?", a new line, or a sentence end with no space after it ("...खुली है।क्या आप और जानकारी चाहते हैं?").
_CLAUSE_CUT = re.compile(r"[,;:]\s+|\s+[-\u2013\u2014]+\s+|[\u2013\u2014]|\s*\n\s*|[.!?\u0964](?=[^\s\d.!?\u0964,])")
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


def _is_closing(sentence: str) -> bool:
    return is_stock_closer(sentence) or AQ.is_details_offer(sentence)


def _carries_content(clause: str) -> bool:
    """Whether ``clause`` tells the caller something: a figure or a word beyond filler ("Sure", "Yes, so")."""
    return (bool(re.search(r"\d", clause)) or bool(AQ.words(clause))) and not _is_closing(clause + "?")


def _as_statement(clause: str) -> str:
    clause = clause.rstrip(" ,;:-\u2013\u2014\n")
    if clause.endswith((".", "!", "?", "\u0964")):
        return clause
    return clause + ("\u0964" if _DEVANAGARI.search(clause) else ".")


def _split_closing(sentence: str) -> tuple[str, str]:
    """``sentence`` as (what the caller hears, the closing formula dropped from it); ("", sentence)
    when it is only the formula and (sentence, "") when it has none.

    A details offer is often spliced onto the answer itself: "If you are above 60, the premium is
    about 30 percent higher, would you like more details?" was dropped whole and the caller heard
    only "Yes." (review, 2026-09-25). Only the formula after the last clause boundary goes; the
    whole sentence goes only when nothing before the formula carries content.
    """
    for cut in reversed(list(_CLAUSE_CUT.finditer(sentence))):
        tail = sentence[cut.end():].strip()
        if tail and _is_closing(tail):
            head = sentence[:cut.end()]
            if _carries_content(head):
                return _as_statement(head), tail
            break
    return ("", sentence) if _is_closing(sentence) else (sentence, "")


def _may_be_closer(opening: str) -> bool:
    """Whether a sentence that starts with ``opening`` could still be a stock closer or a details
    offer. Decided on its first three finished words; until there are three, it could."""
    words = opening.split()
    if not opening[-1:].isspace():
        words = words[:-1]                      # the last word may be unfinished ("Wou")
    head = [w.strip(_WORD_EDGE).casefold() for w in words[:_OPENING_WORDS]]
    if len(head) < _OPENING_WORDS:
        return True
    return head[0] in _CLOSER_OPENERS or any(w in _OFFER_WORDS for w in head)


async def _drop_trailing_closer(stream, dropped: list | None = None, *, max_sentences: int = MAX_REPLY_SENTENCES):
    """Swallow a stock "is there anything else?" or "want more details?" when it is the last thing the
    model says, and stop after ``max_sentences`` sentences.

    Asked once it is courteous; asked after every single answer it is the tell that a machine is
    talking, and the prompt alone does not reliably stop it. "Do you want more details?" is worse:
    it offers information the model did not have ("we have travel insurance - want more details?",
    twice, 2026-09-25), where the engine's honest hand-off should follow instead. Only the final
    sentence is judged, so a question the agent genuinely needs answered survives.

    The first sentence streams straight through. Each later one is released once the next begins,
    so the last can be judged whole - the old check looked at token-sized chunks one at a time and
    never recognised a closer at all. The sentence after the first streams as soon as its first
    three words show it cannot be a closer: the voice's tokenizer hands a sentence to the
    synthesiser only once text follows it, so holding the second one back held the first audio until
    the model had finished (+0.5-0.7 s, measured with a paced token stream). What is dropped - the
    closing sentence, or only the formula spliced onto the answer's last clause - is appended to
    ``dropped`` for the engine's follow-up.
    """
    dropped = dropped if dropped is not None else []
    first_open = True     # still streaming the first sentence live
    seen = ""             # everything received, for finding the first sentence's end
    held = ""             # text after the first sentence, from the start of the unfinished one
    live = 0              # characters of ``held`` already released (the second sentence, proved safe)
    second = False        # the unfinished sentence is the one after the first
    released = 0
    cut = False           # the sentence cap withheld something
    question = ""         # the last question the cap withheld that the caller has to answer
    async for chunk in stream:
        text = _chunk_text(chunk)
        if not text:
            continue
        if first_open:
            seen += text
            parts = _split_sentences(seen)
            if len(parts) <= 1 or not parts[0].strip():
                yield text
                continue
            first = parts[0]
            already = len(seen) - len(text)       # characters of the first sentence yielded before
            if len(first) > already:
                yield first[already:]
            released, first_open, second = int(not _is_fragment(first)), False, True
            held = seen[len(first):]
        else:
            held += text
        parts = _split_sentences(held)
        # Everything but the last piece is followed by more text: not the final sentence.
        for piece in parts[:-1]:
            if released >= max_sentences:
                cut = True
                question = piece if _asks_the_caller(piece) else question
            elif piece[live:]:
                yield piece[live:]
            live, second = 0, False
            released += int(not _is_fragment(piece))
        held = parts[-1] if parts else ""
        if second and held[live:] and released < max_sentences and not _may_be_closer(held):
            yield held[live:]
            live = len(held)
    final = held.strip()
    say, closer, cut_last = ("", "", False) if first_open or not final else _last_sentence(
        final, held[live:], judged=not live, room=released < max_sentences)
    if closer:
        dropped.append(closer)
    if say or question:
        # The cap never cuts the question the caller has to answer; the sentences before it go instead.
        yield say or question
    if cut or cut_last:
        print(f"[reply] cut after {max_sentences} sentences")


def _asks_the_caller(sentence: str) -> bool:
    """A question that is not a closing formula: the caller's next line is its answer."""
    text = undecorated(sentence)
    return text.endswith(("?", "\uff1f")) and not _is_closing(text)


def _last_sentence(final: str, unreleased: str, *, judged: bool, room: bool) -> tuple[str, str, bool]:
    """The reply's last sentence: (what of it to say, the closing formula dropped, whether the cap cut it).

    ``judged``: none of it has been released, so a closer can still be dropped. ``room``: the sentence
    cap has room for it. A question the caller has to answer ("which plan would you like?") is said
    even past the cap - cut, the engine put its callback offer in its place (review, 2026-09-25).
    """
    kept, closer = _split_closing(undecorated(final)) if judged else (final, "")
    if closer:
        return (kept, closer, False) if room else ("", closer, bool(kept))
    if room or _asks_the_caller(final):
        return unreleased, "", False
    return "", "", True


async def _await_late_words(late: asyncio.Event, speaking, *, listen_s: float = HANGUP_LISTEN_S,
                            grace_s: float = HANGUP_COMMIT_GRACE_S, max_s: float = HANGUP_MAX_LISTEN_S,
                            poll_s: float = _HANGUP_POLL_S) -> str:
    """Wait for what the caller is saying over the goodbye to be heard; why it stopped: "heard" (their
    turn confirmed the goodbye), "quiet" or "cap".

    A fixed ``listen_s`` closed the room on a caller still mid-sentence when it ran out: their turn
    commits only after they stop, so ``speaking()`` keeps the wait open, up to ``max_s``.
    """
    start = last_voice = time.monotonic()
    while not late.is_set():
        now = time.monotonic()
        if speaking():
            last_voice = now
        if now - start >= max_s:
            return "cap"
        if now - start >= listen_s and now - last_voice >= grace_s:
            return "quiet"
        try:
            await asyncio.wait_for(late.wait(), timeout=poll_s)
        except TimeoutError:
            pass
    return "heard"


def _wall() -> str:
    now = time.time()
    return time.strftime("%H:%M:%S", time.localtime(now)) + f".{int((now % 1) * 1000):03d}"


async def entrypoint(ctx: JobContext) -> None:
    """Handle one inbound call: connect, open, converse through the engine, act via tools, report."""
    t_job = time.perf_counter()

    def _setup(stage: str) -> None:
        print(f"[setup] {_wall()} +{int((time.perf_counter() - t_job) * 1000)}ms {stage}")

    # Identity precedence: SIP participant attributes (telephony) -> LiveKit job dispatch
    # metadata (browser demo calls minted by the control plane) -> env defaults (console).
    job_meta = parse_job_metadata(getattr(getattr(ctx, "job", None), "metadata", None))
    early = resolve_identity(sip_attrs={}, job_metadata=job_meta, env_org=DEFAULT_ORG, env_agent=DEFAULT_AGENT,
                             env_kb=KB_ID)
    # Fetch the config while the room connects and we wait for the participant (P0.2): independent.
    cfg_task = None
    if early.organization_id and early.agent_id:
        cfg_task = asyncio.create_task(asyncio.to_thread(_fetch_config, early.organization_id, early.agent_id))
    await ctx.connect()
    _setup("room connected")
    from_number = to_number = None
    participant = None
    attrs: dict = {}
    try:
        participant = await ctx.wait_for_participant()
        attrs = dict(getattr(participant, "attributes", {}) or {})
        from_number = attrs.get("sip.phoneNumber") or attrs.get("sip.from")
        to_number = attrs.get("sip.trunkPhoneNumber") or attrs.get("sip.to")
    except Exception:  # noqa: BLE001 - attributes are best-effort
        pass
    _setup("participant present")
    ident = resolve_identity(
        sip_attrs=attrs, job_metadata=job_meta,
        env_org=DEFAULT_ORG, env_agent=DEFAULT_AGENT, env_kb=KB_ID,
    )
    org, agent_id = ident.organization_id, ident.agent_id
    routed = ""
    unrouted = False
    if ident.source == "env" and to_number:
        # A phone call: the number that was dialled decides who answers, not this worker's env.
        looked_up = await asyncio.to_thread(_lookup_number, to_number)
        route = route_phone_call(looked_up, last_known=_known_routes.get(_digits(to_number)),
                                 env_org=DEFAULT_ORG, env_agent=DEFAULT_AGENT)
        if route is None:
            # Nobody can say whose caller this is: apologise and hang up rather than answer as
            # some other business (see route_phone_call).
            unrouted = True
            org = agent_id = ""
            ident = replace(ident, organization_id="", agent_id="", knowledge_base_id="", source="unrouted")
        elif route["source"] != "env":
            org, agent_id = route["organization_id"], route["agent_id"]
            ident = replace(ident, organization_id=org, agent_id=agent_id, source=route["source"],
                            knowledge_base_id=route["knowledge_base_id"])
        routed = f" routed_by={to_number} ({ident.source})"
    _setup("identity resolved" + routed)
    caller_phone = _digits(from_number)
    customer_task = (asyncio.create_task(asyncio.to_thread(_lookup_customer, org, caller_phone))
                     if (org and len(caller_phone) >= 10) else None)

    call_id = ctx.room.name or str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    publisher = EventPublisher(CONTROL_PLANE_URL, INTERNAL_SECRET)
    tool_client = ToolClient(CONTROL_PLANE_URL, INTERNAL_SECRET, organization_id=org)
    # One latency summary per caller turn (voice.turn.completed) for the Performance page.
    tracker = TurnTracker()

    # ---- Config-driven setup: this agent's live config from the control plane (cached).
    cfg: dict = {}
    if org and agent_id:
        try:
            if cfg_task is not None and (early.organization_id, early.agent_id) == (org, agent_id):
                cfg = await cfg_task
            else:
                if cfg_task is not None:
                    cfg_task.cancel()
                cfg = await asyncio.to_thread(_fetch_config, org, agent_id)
        except Exception:  # noqa: BLE001 - config is best-effort; fall back to env defaults
            cfg = {}
    elif cfg_task is not None:
        cfg_task.cancel()          # an unrouted call: the default business's config is not wanted
    cfg = cfg or {}
    _setup("config ready")

    # Effective values: prefer config, fall back to the env constants / AGENT_INSTRUCTIONS.
    tenant_prompt = (cfg.get("prompt") or "").strip()
    voice = cfg.get("voice_settings") or {}
    speaker = voice.get("speaker") or SARVAM_TTS_SPEAKER
    usable = supported_speaker(speaker)
    if usable != speaker:
        # "sophia" passed the plugin's check and was refused by Sarvam on the first word: the demo
        # failed every time. A different voice beats no voice.
        print(f"[config] speaker {speaker!r} is not a Sarvam bulbul:v3 voice; using {usable!r}")
        speaker = usable
    # The configured language drives the opening disclosure, the voice and the model's first
    # language; the caller can still switch mid-call (STT auto-detects, engine and TTS follow).
    greeting_language = normalize_language(voice.get("language"), GREETING_LANGUAGE)
    # Whether speech recognition is pinned to this agent's language or detects per utterance.
    # Measured 2026-09-23 on one Telugu call with two English questions in it:
    #
    #   configured  the Telugu question is transcribed exactly; the English ones come back as
    #               Telugu-script nonsense and the agent never switches
    #   auto        the English questions are exact and the agent follows the caller; the Telugu
    #               question degrades to romanised "Sofa Dharayanta"
    #
    # Neither is right for everyone, so it is the tenant's call: a clinic whose callers all speak
    # Telugu wants "configured", a showroom whose callers code-switch wants "auto". Default stays
    # "configured" because degrading the agent's own language is the worse failure.
    stt_language_mode = str(voice.get("stt_language") or STT_LANGUAGE_MODE).strip().lower()
    if stt_language_mode not in ("configured", "auto"):
        stt_language_mode = STT_LANGUAGE_MODE
    greeting_text = voice.get("greeting") if isinstance(voice.get("greeting"), str) else None
    business_name = (cfg.get("business_name") or "").strip() if isinstance(cfg.get("business_name"), str) else ""
    persona = _persona_from_prompt(tenant_prompt)
    instructions = ((persona + " ") if persona else "") + AGENT_INSTRUCTIONS + \
        language_instruction(greeting_language) + RESPONSE_STYLE
    try:
        temperature = float(voice.get("temperature", SARVAM_TTS_TEMPERATURE))
    except (TypeError, ValueError):
        temperature = SARVAM_TTS_TEMPERATURE
    try:
        pace = float(voice.get("pace", SARVAM_TTS_PACE))
    except (TypeError, ValueError):
        pace = SARVAM_TTS_PACE
    try:
        pitch = float(voice.get("pitch", SARVAM_TTS_PITCH))
    except (TypeError, ValueError):
        pitch = SARVAM_TTS_PITCH
    try:
        sample_rate = int(voice.get("sample_rate", SARVAM_TTS_SAMPLE_RATE))
    except (TypeError, ValueError):
        sample_rate = SARVAM_TTS_SAMPLE_RATE
    # The plugin refuses these outside its ranges, and a refused value ends the call before its first
    # word. A hand-edited config gets the nearest value that works instead.
    pace = min(3.0, max(0.3, pace))
    temperature = min(2.0, max(0.01, temperature))
    pitch = min(0.75, max(-0.75, pitch))
    if sample_rate not in _TTS_SAMPLE_RATES:
        sample_rate = SARVAM_TTS_SAMPLE_RATE
    endpointing_cfg = voice.get("endpointing") if isinstance(voice.get("endpointing"), dict) else {}
    try:
        base_endpointing = float(endpointing_cfg.get("delay_ms", 0)) / 1000 or \
            ENDPOINTING_BY_LANGUAGE.get(greeting_language, MIN_ENDPOINTING_DELAY)
    except (TypeError, ValueError):
        base_endpointing = ENDPOINTING_BY_LANGUAGE.get(greeting_language, MIN_ENDPOINTING_DELAY)
    llm_model = (cfg.get("model_settings") or {}).get("llm_model") or SARVAM_LLM_MODEL
    kb_id = cfg.get("knowledge_base_id") or ident.knowledge_base_id
    workflow = workflow_from_config(cfg.get("workflow"))

    rag_client = (
        RagClient(CONTROL_PLANE_URL, INTERNAL_SECRET, organization_id=org, knowledge_base_id=kb_id)
        if (org and kb_id) else None
    )
    started = time.monotonic()

    def ev(event_type, payload=None, latency_ms=None):
        return _event(event_type, org=org, agent_id=agent_id, call_id=call_id,
                      session_id=session_id, from_number=from_number, to_number=to_number,
                      payload=payload, latency_ms=latency_ms)

    _publish_async(publisher, ev("call.started", {"from_number": from_number, "to_number": to_number}))

    counters = {"tools": 0, "knowledge": 0, "llm_prompt_chars": 0, "llm_completion_chars": 0,
                "speech_cache_hits": 0, "speech_cache_misses": 0}

    def _tool_timing(name, t0, **extra):
        took = int((time.perf_counter() - t0) * 1000)
        print(f"[tool] {name} {took} ms {extra}")
        tracker.metric({"kind": "tool", "tool": name, "duration_ms": took, "error": bool(extra.get("error"))})
        _publish_async(publisher, ev("turn.metrics", {"kind": "tool", "tool": name, "duration_ms": took,
                                                     "latency_ms": took, **extra}, latency_ms=took))

    def _publish_turn(summary):
        if summary:
            print(dev_log(summary))
            _publish_async(publisher, ev("voice.turn.completed", summary, latency_ms=summary.get("ttfa_ms")))

    # If the job dies before the normal shutdown hook is registered (e.g. a provider
    # rejects the config), still close the call record instead of leaving it in progress.
    _lifecycle = {"registered": False}

    async def _on_crash_shutdown():
        if _lifecycle["registered"]:
            return
        _publish_safe(publisher, ev("call.ended", {
            "status": "failed", "outcome": "error",
            "duration_ms": int((time.monotonic() - started) * 1000),
        }))

    ctx.add_shutdown_callback(_on_crash_shutdown)

    # Opt-in, best-effort local recording of the caller's audio (never breaks the call).
    recorder = None
    recording_key = None
    if RECORDINGS_DIR and participant is not None:
        try:
            _d = datetime.date.today()
            recording_key = f"{org or 'local'}/{_d.year:04d}/{_d.month:02d}/{call_id}.wav"
            recorder = CallRecorder(pathlib.Path(RECORDINGS_DIR) / recording_key)
            recorder.start(participant)
        except Exception:  # noqa: BLE001 - recording must never break the call
            recorder, recording_key = None, None

    vad = None
    try:
        vad = ctx.proc.userdata.get("vad")
    except Exception:  # noqa: BLE001
        vad = None
    if vad is None:
        vad = _shared_vad()
    try:
        speech_cache = ctx.proc.userdata.get("speech_cache") or _get_speech_cache()
    except Exception:  # noqa: BLE001
        speech_cache = _get_speech_cache()

    def _make_tts(spk):
        return sarvam.TTS(
            model="bulbul:v3",
            target_language_code=greeting_language,
            speaker=spk,
            temperature=temperature,
            pace=pace,
            pitch=pitch,
            speech_sample_rate=TTS_STREAM_SAMPLE_RATE if TTS_CODEC == "linear16" else sample_rate,
            output_audio_codec=TTS_CODEC,
            min_buffer_size=TTS_MIN_BUFFER,
            api_key=SARVAM_API_KEY,
        )

    try:
        tts = _make_tts(speaker)
    except ValueError as err:
        if "speaker" not in str(err).lower():
            raise
        # A misconfigured voice must never crash a live call: fall back to a valid speaker.
        print(f"[config] speaker {speaker!r} rejected ({err}); using {SAFE_SPEAKER!r}")
        speaker = SAFE_SPEAKER
        tts = _make_tts(speaker)
    if TTS_CHUNKING == "clause":
        install_tts_chunking(tts, ClauseTokenizer(min_len=TTS_CLAUSE_MIN, max_len=TTS_CLAUSE_MAX))
    stt_options = {}
    if STT_NEGATIVE_FRAMES_COUNT:
        stt_options["negative_frames_count"] = int(STT_NEGATIVE_FRAMES_COUNT)
    if STT_NEGATIVE_FRAMES_WINDOW:
        stt_options["negative_frames_window"] = int(STT_NEGATIVE_FRAMES_WINDOW)
    stt_engine = FlushingSarvamSTT(
        model=STT_MODEL,
        language="unknown" if stt_language_mode == "auto" else greeting_language,
        api_key=SARVAM_API_KEY,
        high_vad_sensitivity=True if STT_HIGH_VAD_SENSITIVITY else None,
        **stt_options,
    )

    max_tokens = LLM_MAX_TOKENS_INDIC if greeting_language in ("hi-IN", "te-IN") else LLM_MAX_TOKENS

    def _make_llm(model, base_url, api_key):
        return openai.LLM(model=model, api_key=api_key, base_url=base_url, max_completion_tokens=max_tokens)

    # Built in threads: each client loads a CA bundle into a new SSL context (0.2-0.35 s here), and
    # on the loop that held the greeting and the caller's first audio for up to 0.7 s.
    if LLM_FALLBACK_MODEL:
        second_args = (LLM_FALLBACK_MODEL, LLM_FALLBACK_BASE_URL, LLM_FALLBACK_API_KEY)
    else:
        # Same model on a fresh client: a stalled request is retried instead of waited out.
        second_args = (llm_model, SARVAM_LLM_BASE_URL, LLM_API_KEY)
    primary_llm, second_llm = await asyncio.gather(
        asyncio.to_thread(_make_llm, llm_model, SARVAM_LLM_BASE_URL, LLM_API_KEY),
        asyncio.to_thread(_make_llm, *second_args))
    llm_engine = lk_llm.FallbackAdapter([primary_llm, second_llm], attempt_timeout=LLM_ATTEMPT_TIMEOUT_S)
    # When both fail the adapter reports only "all LLMs failed", and a refused key or an unpaid account
    # read as "the model stopped responding". Keep the provider's own error to report instead.
    inner_llm_error: dict = {}
    for _model in (primary_llm, second_llm):
        try:
            _model.on("error", lambda e: inner_llm_error.update(err=getattr(e, "error", e)))
        except Exception:  # noqa: BLE001 - reporting only
            pass
    _engine_ref: dict = {}   # filled once the engine exists; read by the turn detector

    def _awaiting() -> str | None:
        eng = _engine_ref.get("engine")
        return eng.awaiting_kind() if eng is not None else None

    session_options = {}
    if TURN_DETECTION == "model":
        threshold = os.environ.get("VOICEOPS_EOT_THRESHOLD", "").strip()
        session_options["turn_detection"] = inference.TurnDetector(
            version="v1-mini", unlikely_threshold=float(threshold) if threshold else NOT_GIVEN)
    elif RULE_TURN_DETECTION:
        session_options["turn_detection"] = RuleTurnDetector(
            _awaiting, language=lambda: _current["lang"], today=datetime.date.today(),
            catalogue=list(workflow.services or []))
    elif TURN_DETECTION in ("vad", "stt"):
        session_options["turn_detection"] = TURN_DETECTION
    session = AgentSession(
        stt=stt_engine,
        llm=llm_engine,
        tts=tts,
        vad=vad,
        min_endpointing_delay=base_endpointing,
        max_endpointing_delay=MAX_ENDPOINTING_DELAY,
        preemptive_generation=PREEMPTIVE_GENERATION,
        allow_interruptions=True,
        min_interruption_duration=INTERRUPTION_MIN_DURATION,
        min_interruption_words=INTERRUPTION_MIN_WORDS,
        resume_false_interruption=True,
        false_interruption_timeout=FALSE_INTERRUPTION_TIMEOUT,
        conn_options=SessionConnectOptions(
            llm_conn_options=APIConnectOptions(max_retry=1, retry_interval=0.2, timeout=LLM_TIMEOUT_S),
            # NO tts_conn_options here, deliberately. Bounding synthesis at 3 s to catch an 8 s
            # mid-stream stall was tried on 2026-09-13 and reverted the same day: the plugin spends
            # that one value three ways - per received message, as the REST call's total, and as the
            # timeout for opening a websocket - so tightening it to catch a stall also broke
            # connection setup, which legitimately takes longer than 3 s. Real calls then failed
            # with "Failed to connect to Sarvam TTS WebSocket". The stall is real and still
            # unhandled; it needs a mechanism that can tell a slow handshake from a silent stream,
            # not a smaller number here. See docs/optimization/changelog.md.
            **({"tts_conn_options": APIConnectOptions(max_retry=1, retry_interval=0.2,
                                                      timeout=TTS_TIMEOUT_S)}
               if TTS_TIMEOUT_S > 0 else {}),
        ),
        **session_options,
    )

    _current = {"lang": greeting_language, "stt_lang": None, "endpointing": base_endpointing,
                "agent_speaking": False, "barge_in": False, "voice_lang": greeting_language}

    # A currency marker can end one streamed piece and its amount begin the next; held back here so
    # they meet. Flushed when the turn ends, so nothing is ever silently swallowed.
    _money_carry = {"pending": ""}

    def _spoken_money(piece: str) -> str:
        head, hold = split_trailing_marker(_money_carry["pending"] + (piece or ""))
        _money_carry["pending"] = hold
        return localise_currency(head, engine.language)

    def _flush_money() -> str:
        held, _money_carry["pending"] = _money_carry["pending"], ""
        return localise_currency(held, engine.language) if held else ""

    def _reply_voice(first_line: str | None) -> None:
        """Choose the voice once per reply, before its first word is synthesised.

        LiveKit opens the synthesis stream on the first piece and the stream keeps the options it
        was opened with, so switching per piece only ever changed the NEXT reply - a Telugu line
        whose last piece was " call" or " back" left the voice in English. An engine line is voiced
        in its own Indic language; a model reply in the call's language.
        """
        want = (voice_language(first_line, engine.language) if first_line is not None
                else (engine.decision.language or engine.language))
        if want == _current["voice_lang"]:
            return
        try:
            tts.update_options(target_language_code=want)
        except Exception:  # noqa: BLE001 - never break a call over a voice switch
            return
        _current["voice_lang"] = want

    # The engine as it was before the first of the caller's unheard fragments (see llm_node).
    _merge: dict = {"snap": None, "wrote": False, "since": 0.0, "base": 0}
    playout_done = asyncio.Event()  # set each time the agent finishes speaking
    # The transcript is collected as items are added: at hang-up the history may still be
    # waiting for the last reply's playout and would leave the agent's final lines empty.
    spoken_items: list[dict] = []

    # A call that died because a provider refused us must not be reported as a completed call.
    # Without this the console shows "completed / handled" for a call the caller heard nothing on,
    # and the demo page thanks them for trying.
    failure: dict = {}

    def _real_error(err):
        if str(getattr(err, "type", "") or "") == "llm_error" and inner_llm_error.get("err") is not None:
            return inner_llm_error["err"]
        return err

    @session.on("close")
    def _on_close(evt):
        err = getattr(evt, "error", None)
        if err is None:
            return
        failure.update(classify_session_error(_real_error(err)))
        print(f"[turn] {_wall()} call failed: {failure.get('code')} - {failure.get('detail', '')[:120]}")

    # A synthesiser that has stopped producing audio does not close the session: LiveKit treats it
    # as a per-turn failure and the agent simply falls back to listening. The caller then hears a
    # greeting (cached, so it plays) and silence for every question afterwards - a call that looks
    # connected, answers nothing, and still bills for the minutes. Count those turns and end the
    # call instead, saying so in the one voice we can still produce: the pre-synthesised cache.
    silent_turns = {"count": 0, "ending": False}

    @session.on("error")
    def _on_session_error(evt):
        source = type(getattr(evt, "source", None)).__name__.lower()
        kind = str(getattr(getattr(evt, "error", None), "type", "") or "")
        if "tts" not in source and kind != "tts_error":
            return
        if getattr(getattr(evt, "error", None), "recoverable", False):
            # LiveKit is retrying this one (a pooled websocket that went stale is routine); only a
            # turn that finally produced nothing counts. Two retried blips used to end a good call.
            return
        silent_turns["count"] += 1
        print(f"[turn] {_wall()} synthesis failed ({silent_turns['count']}/{MAX_SILENT_TURNS})")
        if silent_turns["count"] >= MAX_SILENT_TURNS and not silent_turns["ending"]:
            silent_turns["ending"] = True
            failure.update(classify_session_error(getattr(evt, "error", None)))
            failure.setdefault("code", "speech_synthesis_unavailable")
            asyncio.create_task(_end_call_without_a_voice())

    async def _end_call_without_a_voice() -> None:
        """Apologise from the cache, then hang up rather than leave the caller in silence."""
        text = VOICE_LOST_MESSAGE.get(_current["lang"]) or VOICE_LOST_MESSAGE["en-IN"]
        try:
            cached = speech_cache.get(text, _current["lang"], speaker, pace=pace,
                                      temperature=temperature, pitch=pitch)
            if cached is not None:
                await session.say(text, audio=frames_from_pcm(*cached), allow_interruptions=False)
        except Exception:  # noqa: BLE001 - the hang-up matters more than the apology
            pass
        try:
            await ctx.room.disconnect()
        except Exception:  # noqa: BLE001
            pass

    @session.on("conversation_item_added")
    def _on_item_added(evt):
        item = getattr(evt, "item", None)
        role = getattr(item, "role", None)
        text = (getattr(item, "text_content", None) or "").strip()
        if role in ("user", "assistant") and text:
            spoken_items.append({"speaker": "caller" if role == "user" else "agent", "text": text,
                                 "language": _current["lang"], "at_ms": int((time.monotonic() - started) * 1000)})
        if role == "assistant":
            # LiveKit adds a reply with only what was played; a question cut off is not awaited.
            engine.note_heard(text, interrupted=bool(getattr(item, "interrupted", False)),
                              said=_said_text(_current.get("reply_pieces") or []) or None)

    @session.on("user_state_changed")
    def _on_user_state(evt):
        # Silero heard the caller start/stop. The wall-clock lets a probe measure inbound audio
        # lag; on stop, ask for the transcript now rather than when Sarvam notices.
        _publish_async(publisher, ev("turn.metrics", {"kind": "vad", "state": evt.new_state, "wall": evt.created_at}))
        if evt.new_state in ("speaking", "listening"):
            _current["caller_speaking"] = evt.new_state == "speaking"   # the hang-up waits on it
            if evt.new_state == "speaking":
                _current["caller_spoke_at"] = time.monotonic()
        if evt.new_state == "listening" and evt.old_state == "speaking":
            _publish_turn(tracker.caller_stopped(evt.created_at))
            flushed = stt_engine.flush_live() if STT_FLUSH_ON_VAD else False
            print(f"[turn] {_wall()} caller stopped (silero); stt flush requested={flushed}")
        elif evt.new_state == "speaking":
            tracker.caller_started(evt.created_at)
            if _current["agent_speaking"]:
                _current["barge_in"] = True  # the caller talked over the agent's line
            print(f"[turn] {_wall()} caller speaking" + (" (over the agent)" if _current["barge_in"] else ""))

    @session.on("agent_state_changed")
    def _on_agent_state(evt):
        # While a reply is being prepared and nothing has played, one word ("tomorrow", "రేపు") is the
        # rest of the caller's sentence: it must commit, so the merge hears it. Once audio plays, a
        # one-word backchannel ("ok", "haan") must not cut the agent off.
        if ONE_WORD_WHILE_THINKING:
            try:
                session.options.interruption["min_words"] = (
                    1 if evt.new_state == "thinking" else INTERRUPTION_MIN_WORDS)
            except Exception:  # noqa: BLE001 - an option we cannot set leaves the default
                pass
        # "speaking" = the first audio frame of the reply is being played out.
        if evt.new_state == "speaking":
            silent_turns["count"] = 0          # consecutive silent turns, as LiveKit counts its own
            tracker.agent_speaking(evt.created_at)
            playout_done.clear()
            _current["agent_speaking"] = True
        elif evt.old_state == "speaking":
            tracker.agent_done(evt.created_at)
            playout_done.set()
            _current["agent_speaking"] = False
        print(f"[turn] {_wall()} agent {evt.old_state} -> {evt.new_state}")

    usage_collector = metrics.UsageCollector()

    @session.on("metrics_collected")
    def _on_metrics(evt):
        try:
            usage_collector.collect(evt.metrics)
        except Exception:  # noqa: BLE001 - metering is best-effort
            pass
        # Per-turn latency breakdown: to the call timeline first, then the worker log.
        try:
            summary = _turn_metric_summary(evt.metrics)
            if summary is not None:
                if summary.get("kind") == "tts":
                    tracker.agent_first_audio(summary.get("first_audio_wall"), summary.get("speech_id"))
                tracker.metric(summary)
                _publish_async(publisher, ev("turn.metrics", summary, latency_ms=summary.get("latency_ms")))
        except Exception as err:  # noqa: BLE001 - observability is best-effort
            print(f"[metrics] summary failed: {err!r}")
        try:
            metrics.log_metrics(evt.metrics)
        except Exception:  # noqa: BLE001
            pass

    @session.on("user_input_transcribed")
    def _on_user_transcript(evt):
        if getattr(evt, "is_final", False):
            tracker.transcript_final(time.time(), getattr(evt, "transcript", None))
        lang = getattr(evt, "language", None)
        if not getattr(evt, "is_final", False) or not lang:
            return
        # STT reports short tags (te, hi, en-IN); the voice wants te-IN / hi-IN / en-IN.
        lang = normalize_language(lang, lang)
        _current["stt_lang"] = lang if lang in _TTS_LANGS else None
        if lang in _TTS_LANGS and lang != _current["lang"]:
            _current["lang"] = lang
            try:
                tts.update_options(target_language_code=lang)
                _current["voice_lang"] = lang
            except Exception:  # noqa: BLE001 - never break the call over a voice switch
                pass

    # ---- Typed tools for the engine (server-side via the Tool Gateway, signed channel) ------
    async def run_tool(name: str, args: dict) -> dict:
        """Run one tool and return the gateway's structured result; never raises."""
        t0 = time.perf_counter()
        counters["tools"] += 1
        if name == "transfer_to_human":
            _publish_async(publisher, ev("human.transfer_requested", {"reason": args.get("reason")}))
            try:
                await asyncio.to_thread(tool_client.execute, name, {"reason": args.get("reason", "")}, call_id=call_id)
            except Exception:  # noqa: BLE001 - the spoken hand-over does not depend on the gateway
                pass
            _tool_timing(name, t0)
            return {"status": "succeeded", "output": {"ok": True}}
        key = idempotency_key(call_id, name, args)
        try:
            res = await asyncio.to_thread(tool_client.execute, name, args, call_id=call_id, idempotency_key=key)
        except ToolTimeout:
            res = {"status": "timeout", "error": "tool_timeout", "output": {}}
        except Exception as err:  # noqa: BLE001
            res = {"status": "failed", "error": f"unreachable:{type(err).__name__}", "output": {}}
        _tool_timing(name, t0, status=res.get("status"), error=res.get("status") != "succeeded")
        if name == "take_message" and res.get("status") == "succeeded":
            # The request on the Requests page is the record; this memory is only what the agent
            # recalls about a repeat caller. It used to be the ONLY thing sent, and the server
            # keeps it just when the caller's number is known - so 5 of 5 callbacks were lost.
            content = f"Callback for {args.get('caller_name')} ({args.get('phone')}): {args.get('message')}"
            _publish_async(publisher, ev("memory.record", {
                "kind": "callback", "content": content,
                "metadata": {"caller_name": args.get("caller_name"), "phone": args.get("phone"),
                             "reference": (res.get("output") or {}).get("reference")},
            }))
        return res

    async def search_knowledge(question: str) -> list[str]:
        """Bounded retrieval for question intents only (routing level 5)."""
        if rag_client is None:
            return []
        t0 = time.perf_counter()
        counters["knowledge"] += 1
        try:
            chunks = await asyncio.to_thread(rag_client.search, question, top_k=KNOWLEDGE_TOP_K + 1)
        except Exception:  # noqa: BLE001
            _tool_timing("knowledge_search", t0, error=True)
            return []
        _tool_timing("knowledge_search", t0, chunks=len(chunks))
        if not chunks:
            return []
        # A passage can now be a whole short policy (retrieve's whole_rules); cutting it at 600
        # characters would drop exactly the exception it was widened to include.
        return [c[:G.MAX_PASSAGE_CHARS] for c in G.distinct_passages(chunks, KNOWLEDGE_TOP_K)]

    # What the receptionist knows about the business, ready before the first turn: the agent's
    # workflow (services, facts, profile text) plus what the knowledge base says about the clinic.
    about: list[str] = []
    if rag_client is not None:
        try:
            about = await asyncio.to_thread(rag_client.search, PROFILE_QUERY, top_k=3)
        except Exception:  # noqa: BLE001 - the profile is a nicety at this point
            about = []
    workflow.profile = _build_profile(business_name, list(workflow.services or []), dict(workflow.facts or {}),
                                      [a[:500] for a in G.distinct_passages(about, 3)], extra=workflow.profile)
    print(f"[config] profile ({len(workflow.profile)} chars): {workflow.profile[:160]}")

    today = datetime.date.today()
    # Every caller hears the phrasings in the same order, starting from the first: a caller who
    # reaches us second should not be met mid-rotation by whatever the last call left behind.
    P.reset_variation()
    engine = ConversationEngine(workflow, language=greeting_language, today=today, run_tool=run_tool,
                                search=search_knowledge, ack_after_ms=ACK_AFTER_MS)
    _engine_ref["engine"] = engine
    engine.business_name = business_name
    customer: dict = {}
    if customer_task is not None:
        try:
            customer = await asyncio.wait_for(customer_task, timeout=CUSTOMER_LOOKUP_TIMEOUT_S + 0.5)
        except Exception:  # noqa: BLE001
            customer = {}
    if caller_phone:
        engine.preload_customer(name=(customer.get("name") or None), phone=caller_phone)
    facts = [str(f)[:160] for f in (customer.get("facts") or [])[:3] if f]
    if facts:
        instructions += " Known about this caller: " + " ".join(facts)

    async def _hang_up_after_playout(max_wait: float = 12.0):
        """Close the room once the goodbye has actually been heard (speaking -> listening) - and not on
        a caller still talking: the room closed on "ఎందుకండీ మాట్లాడుతున్నా అంటే" (aa4ac3) and on
        "Cheppina team" (21fd9a). What they say is heard first; a goodbye or thanks confirms the
        hang-up, anything else reopens the call (llm_node cancels this task).

        The late-turn signal exists from the moment the goodbye is decided (llm_node makes it with
        this task): made only after playout, a "bye" whose turn committed while the goodbye was still
        draining found nothing to mark, and the call sat in silence for the whole listen window."""
        since = time.monotonic()
        late = _current.get("late_turn") or asyncio.Event()
        playout_done.clear()
        try:
            await asyncio.wait_for(playout_done.wait(), timeout=max_wait)
        except TimeoutError:
            pass
        await asyncio.sleep(0.6)  # let the last audio frames drain to the caller
        why = "end_call"
        if not late.is_set() and (_current.get("caller_speaking") or _current.get("caller_spoke_at", 0.0) >= since):
            print(f"[turn] {_wall()} caller talking over the goodbye; waiting for their words")
            why = await _await_late_words(late, lambda: bool(_current.get("caller_speaking")))
        print(f"[turn] {_wall()} hanging up (engine end_call, {why})")
        try:
            await ctx.delete_room()
        except Exception:  # noqa: BLE001
            pass

    def _cancel_hangup() -> None:
        """The goodbye was not the end after all: the pending hang-up and its late-turn signal go."""
        hangup = _current.pop("hangup", None)
        _current.pop("late_turn", None)
        if hangup is not None and not hangup.done():
            hangup.cancel()

    def _apply_endpointing():
        """Relax endpointing while a phone number is being dictated; restore afterwards."""
        wanted = DIGITS_ENDPOINTING_DELAY if engine.awaiting_kind() in ("phone_number", "pincode", "number") \
            else base_endpointing
        if abs(wanted - _current["endpointing"]) > 1e-6:
            _current["endpointing"] = wanted
            try:
                session.update_options(min_endpointing_delay=wanted)
            except Exception:  # noqa: BLE001
                pass

    def _bounded_context(chat_ctx, decision) -> lk_llm.ChatContext:
        """System text + business profile + task state (+ passages) + the recent turns, never the whole call."""
        lang_name = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}.get(engine.language, "English")
        system = instructions
        if workflow.profile:
            system += f" Business profile: {workflow.profile}"
        system += f" Task state: {engine.state.summary(engine.language)}."
        if decision.knowledge:
            system += " Relevant passages from the business's own documents: " + " ".join(decision.knowledge)
        if decision.llm_task == "faq_answer":
            # Ask which case applies when the rules branch; answer for it once the caller has said.
            system += " " + G.knowledge_rules(conditional=decision.conditional, followup=decision.followup)
        # "Never mix languages" was here to stop prices coming out half in English. money.py now
        # does that deterministically, and the instruction was costing far more than it bought:
        # forbidding code-switching pushes Telugu and Hindi into formal literary register, which is
        # why callers said the agent sounded like a professional in Telugu and like a person in
        # English. Nobody in Hyderabad says "సేవలు" out loud when they mean "services".
        system += (f" Reply in {lang_name} as it is actually spoken on a phone call, including the "
                   "English words a speaker of that language would normally use for services, days "
                   "and product names. Never translate into formal or literary language. Match the "
                   "caller: if they are brisk, be brisk; if they are warm and chatty, be warm back; "
                   "if they are formal, stay formal - mirror their register without copying slang "
                   "they did not use themselves. Answer in at most two short sentences. End on the "
                   "answer: a receptionist does not close every reply with \"is there anything "
                   "else\" - ask a follow-up question only when you need something from the caller "
                   "to continue.")
        if decision.offer_after:
            # The engine offers the next step after this answer; a question from the model would
            # take its place (every reply in 45747a ended on the model's own intake question).
            system += (" The caller wants this. In one or two short sentences say how the business helps "
                       "with it, then stop - do not ask the caller anything; the receptionist offers the "
                       "next step.")
        if decision.directive:
            system += " " + decision.directive
        ctx_out = lk_llm.ChatContext.empty()
        ctx_out.add_message(role="system", content=system)
        turns = [it for it in (getattr(chat_ctx, "items", []) or [])
                 if getattr(it, "role", None) in ("user", "assistant") and getattr(it, "text_content", None)
                 and not (getattr(it, "role", None) == "assistant" and getattr(it, "interrupted", False)
                          and len(it.text_content.split()) <= 3)]
        counters["llm_prompt_chars"] += len(system)
        # The recent call by size, not by count: five messages was about two exchanges, and the model
        # asked the caller's graduation year again after they had given it (45747a).
        recent, size = [], 0
        for it in reversed(turns):
            if len(recent) >= CONTEXT_MAX_MESSAGES or (recent and size + len(it.text_content) > CONTEXT_MAX_CHARS):
                break
            recent.append(it)
            size += len(it.text_content)
        for it in reversed(recent):
            ctx_out.add_message(role=it.role, content=it.text_content)
            counters["llm_prompt_chars"] += len(it.text_content)
        return ctx_out

    # Repeated speech, served from disk instead of the synthesiser.
    #
    # Measured over 70 calls: 61% of everything the agent says, it has said before - the greeting
    # 38 times, the opening hours 35 times, the price line 34 times. Every one of those was paid
    # for and waited on again. Only DETERMINISTIC lines are cached: the engine's own phrases and
    # facts are identical every call, while a model's reply is not, and synthesising a line that
    # will never recur just to store it would cost more than it saves.
    speech_plan: dict = {"expect": None, "frames": None}

    def _cache_key_delivery() -> dict:
        return {"pace": pace, "temperature": temperature, "pitch": pitch}

    def _personal(line: str) -> bool:
        """A line carrying this caller's number, name or a long digit run: never stored on disk."""
        if re.search(r"\d{4}|\d{3}\s\d{2}", line):
            return True
        name = str(engine.state.slots.get("customer_name") or engine.customer.get("customer_name") or "")
        return bool(name) and name.lower() in line.lower()

    def _plan_cached_speech(line: str) -> None:
        """Look this line up before it is spoken; remember it for next time if it is new."""
        if not OPENING_CACHE or not line.strip():
            return
        hit = speech_cache.get(line, _current["voice_lang"], speaker, **_cache_key_delivery())
        if hit is not None:
            speech_plan["expect"], speech_plan["frames"] = line, hit
            return
        if _personal(line) or not speech_cache.seen_before(
                line, _current["voice_lang"], speaker, **_cache_key_delivery()):
            return          # one caller's details, or not heard twice yet: not worth storing
        # Said before and not stored yet: synthesise it into the cache off the hot path, so the
        # next caller who hears this line hears it instantly and free.
        threading.Thread(
            target=speech_cache.synthesize,
            args=(line, _current["voice_lang"], speaker),
            kwargs=_cache_key_delivery(), daemon=True).start()

    class Receptionist(Agent):
        """The engine speaks first; the model is consulted only when the engine defers to it."""

        def __init__(self) -> None:
            super().__init__(instructions=instructions, tools=[])

        async def tts_node(self, text, model_settings):
            """Play a cached recording when this exact line was planned, else synthesise.

            The cached line and whatever follows it (a tool's result after "let me check") stay one
            segment: the recording plays at once while the rest is synthesised alongside. Two
            segments made LiveKit hold the second one's audio until the first had played, then push
            the backlog in one burst - the same hole in the voice as an unpaced recording.
            """
            expect, frames = speech_plan["expect"], speech_plan["frames"]
            speech_plan["expect"] = speech_plan["frames"] = None
            if expect is None:
                async for frame in Agent.default.tts_node(self, text, model_settings):
                    yield frame
                return

            async def _synthesise(text_stream):
                async for frame in Agent.default.tts_node(self, text_stream, model_settings):
                    yield frame

            def _on_hit() -> None:
                counters["speech_cache_hits"] += 1
                # The caller hears this now; audio synthesised after it must not be timed as the
                # reply's first audio (it made the fastest replies look like the slowest).
                tracker.agent_first_audio(time.time())

            async for frame in cached_then_synthesised(expect, frames_from_pcm(*frames), text, _synthesise,
                                                       on_hit=_on_hit):
                yield frame

        async def llm_node(self, chat_ctx, tools, model_settings):
            # One sentence said with pauses is one turn. Each fragment used to be its own engine turn:
            # four model replies started in five seconds on a real call, none heard, and the engine
            # decided on the last fragment alone - the caller's "take my details" was in an earlier
            # one. When the caller spoke again before hearing any reply, the engine goes back to
            # where it was and hears the whole thing - unless something was written in between
            # (a booking or a callback cannot be taken back; idempotency keys stop doubles).
            unheard = _unheard_user_texts(chat_ctx)
            pending = _merge_plan(unheard, _merge["base"])
            now = time.monotonic()
            if _can_merge(_merge, pending, now):
                engine.restore(_merge["snap"])
                _cancel_hangup()           # the goodbye was never heard; the call goes on
                text = _dedupe_words(" ".join(pending))
                print(f"[turn] {_wall()} {len(pending)} fragments heard as one: {text[:80]}")
            else:
                if len(unheard) >= 2:
                    # The caller spoke again before hearing the last reply, and it cannot be re-run
                    # (it wrote something): that reply was not heard, so nothing it asked is awaited.
                    engine.note_heard("", interrupted=True, said=_said_text(_current.get("reply_pieces") or []))
                text = _last_user_text(chat_ctx)
                _merge.update(snap=engine.snapshot(), wrote=False, since=now, base=len(unheard) - 1)
            hangup = _current.get("hangup")
            if hangup is not None and not hangup.done() and engine.state.closed:
                # Said after a goodbye that played: "okay bye" lets the room close; a question reopens.
                if engine.reopen(text):
                    _cancel_hangup()
                    print(f"[turn] {_wall()} the caller kept talking after the goodbye: the call goes on")
                elif _current.get("late_turn") is not None:
                    _current["late_turn"].set()    # heard: the hang-up need not wait any longer
            t0 = time.perf_counter()
            spoken: list[str] = []
            _current["reply_pieces"] = said_pieces = []     # as sent to the voice, for note_heard
            barge_in, _current["barge_in"] = _current["barge_in"], False
            try:
                async for piece in engine.turn(text, language=_current.get("stt_lang"), interrupted=barge_in):
                    piece = _spoken_money(piece)
                    if not spoken:
                        _reply_voice(piece)
                        # Planned before the first piece is yielded, because synthesis starts as
                        # soon as it is. The voice node plays the recording at once and synthesises
                        # anything after it in the same segment (a tool's result after "let me check").
                        _plan_cached_speech(" ".join(piece.split()))
                    spoken.append(piece)
                    said_pieces.append(piece + " ")
                    yield piece + " "
            except Exception as err:  # noqa: BLE001 - the engine must never end the call
                print(f"[engine] error: {err!r}")
                engine.decision.kind = "llm"
            tail = _flush_money()          # a marker with no amount after it is still said
            if tail:
                spoken.append(tail)
                said_pieces.append(tail + " ")
                yield tail + " "
            decision = engine.decision
            _merge["wrote"] = _merge["wrote"] or ran_a_write(decision.tools_used)
            if decision.language:
                _current["lang"] = decision.language
            router_ms = int((time.perf_counter() - t0) * 1000)
            tracker.annotate(intent=decision.intent, state=decision.state, routing_strategy=decision.strategy,
                             router_ms=router_ms if decision.kind != "llm" else None, language=engine.language)
            _publish_async(publisher, ev("intent.detected", engine.intent_event()))
            if decision.kind == "llm":
                collected: list[str] = []
                stream = Agent.default.llm_node(self, _bounded_context(chat_ctx, decision), [], model_settings)
                # A statement, never an offer: the follow-up below makes the (counted) offer.
                fallback = decision.resume_question or P.phrase(
                    engine.language, "no_info_plain" if decision.llm_task == "faq_answer" else "what_else")
                dropped: list[str] = []
                guarded = _drop_trailing_closer(_spoken_model_stream(stream, fallback), dropped)
                # No "one moment" filler here: synthesis starts on the model's first sentence anyway,
                # so a filler held for it never played early - it only put ~0.9 s of "ఒక్క క్షణం" in
                # front of the answer (and of goodbyes). The engine still acknowledges slow tools.
                async for chunk in guarded:
                    # The model writes prices the way they are written down - "INR 5 లక్షల",
                    # "Rs. 29,999" - and one voice reading that gives the amount in the caller's
                    # language and the currency in English. Say the currency in the same language
                    # as the sentence carrying it.
                    piece = _spoken_money(_chunk_text(chunk))
                    if not collected:
                        _reply_voice(None)
                    collected.append(piece)
                    said_pieces.append(piece)
                    yield piece
                tail = _flush_money()
                if tail:
                    collected.append(tail)
                    said_pieces.append(tail)
                    yield tail
                # Bring the caller back to the task, unless the model already asked a question. With
                # no task, the engine follows up what the model said: a promise, "I don't have that",
                # or an answer to a caller who wants more becomes the engine's own offer, which it
                # waits for - so a yes takes the name and number instead of evaporating.
                reply = "".join(collected)
                if not reply.rstrip().endswith("?"):
                    follow = decision.resume_question or engine.model_follow_up(
                        reply, offer_after=decision.offer_after, dropped=dropped)
                    if follow:
                        yield " " + follow
                        collected.append(" " + follow)
                        said_pieces.append(" " + follow)
                counters["llm_completion_chars"] += len("".join(collected))
                engine.note_spoken("".join(collected))
            _apply_endpointing()
            if decision.end_call:
                _current["late_turn"] = asyncio.Event()   # before the task runs: any turn from now marks it
                _current["hangup"] = asyncio.create_task(_hang_up_after_playout())

    tool_labels = sorted(set(cfg.get("tool_names") or []) | {"take_message", "transfer_to_human"})
    print(
        f"[config] agent={agent_id} model={llm_model} voice={speaker} language={greeting_language} "
        f"goal={workflow.primary_goal} tools={tool_labels} kb={'yes' if rag_client else 'no'} "
        f"source={ident.source} demo={ident.is_demo} cap={ident.max_call_seconds}s "
        f"vad_silence={VAD_MIN_SILENCE}s endpointing={base_endpointing}s llm_timeout={LLM_TIMEOUT_S}s "
        f"fallback={'yes' if LLM_FALLBACK_MODEL else 'no'} turn_detection={TURN_DETECTION} "
        f"stt_flush_on_vad={STT_FLUSH_ON_VAD} stt_language={stt_language_mode} tts_chunking={TTS_CHUNKING} "
        f"tts_min_buffer={TTS_MIN_BUFFER} opening_cache={OPENING_CACHE}"
    )
    # Record exactly what this call ran with, so turns can be compared across configurations.
    snapshot = config_snapshot(
        llm_model=llm_model, stt_model=STT_MODEL, stt_high_vad_sensitivity=STT_HIGH_VAD_SENSITIVITY,
        stt_language=stt_language_mode,
        stt_flush_on_vad=STT_FLUSH_ON_VAD, turn_detection=TURN_DETECTION, vad_min_silence=VAD_MIN_SILENCE,
        min_endpointing_delay=base_endpointing, max_endpointing_delay=MAX_ENDPOINTING_DELAY,
        preemptive_generation=PREEMPTIVE_GENERATION, knowledge_prefetch=False,
        tts_model="bulbul:v3", tts_chunking=TTS_CHUNKING, tts_min_buffer=TTS_MIN_BUFFER, ack_filler=False,
        llm_base_url=SARVAM_LLM_BASE_URL, llm_timeout_s=LLM_TIMEOUT_S, llm_fallback=bool(LLM_FALLBACK_MODEL),
        llm_attempt_timeout_s=LLM_ATTEMPT_TIMEOUT_S, rule_turn_detection=RULE_TURN_DETECTION,
        interruption_min_duration=INTERRUPTION_MIN_DURATION, interruption_min_words=INTERRUPTION_MIN_WORDS,
        false_interruption_timeout=FALSE_INTERRUPTION_TIMEOUT,
        engine="state_machine", goal=workflow.primary_goal, speaker=speaker, language=greeting_language,
        tools=list(tool_labels), knowledge=rag_client is not None, opening_cache=OPENING_CACHE,
        source=ident.source, demo=ident.is_demo, max_call_seconds=ident.max_call_seconds,
    )
    tracker.config_key = snapshot["config_key"]
    _publish_async(publisher, ev("call.config", snapshot))

    _setup("session built")
    await session.start(
        agent=Receptionist(),
        room=ctx.room,
        # A phone or browser caller sends no pre-connect audio buffer; waiting for one only delays
        # the first word (measured: 4 s between "input stream attached" and "start reading stream").
        room_input_options=RoomInputOptions(pre_connect_audio=False),
    )
    _setup("session started")

    async def _watch_loop() -> None:
        # The audio loop must never stall long enough to empty the room's 200 ms audio queue; when it
        # does, say so, so a glitch a caller heard can be traced to a cause.
        while True:
            began = time.perf_counter()
            await asyncio.sleep(LOOP_WATCH_S)
            late_ms = (time.perf_counter() - began - LOOP_WATCH_S) * 1000
            if late_ms >= LOOP_STALL_MS:
                state = "speaking" if _current["agent_speaking"] else "listening"
                print(f"[loop] stalled {late_ms:.0f} ms (agent {state})")

    loop_watch = asyncio.create_task(_watch_loop())

    async def _stop_loop_watch() -> None:
        loop_watch.cancel()

    ctx.add_shutdown_callback(_stop_loop_watch)

    # Compliance: the disclosure is spoken first, in the configured language, followed by the
    # configured greeting. Played from the pre-synthesised cache when available (P0.1).
    opening = opening_line(greeting_language, greeting_text, business_name)
    if unrouted:
        opening = VOICE_LOST_MESSAGE.get(greeting_language) or VOICE_LOST_MESSAGE["en-IN"]
    frames = None
    if OPENING_CACHE:
        # Keyed on delivery too: this agent must not be handed audio synthesised for one that
        # speaks at a different pace.
        delivery = {"pace": pace, "temperature": temperature, "pitch": pitch}
        cached = speech_cache.get(opening, greeting_language, speaker, **delivery)
        if cached is not None:
            frames = frames_from_pcm(*cached)
        else:
            threading.Thread(target=lambda: speech_cache.synthesize(
                opening, greeting_language, speaker, **delivery), daemon=True).start()
        apology = VOICE_LOST_MESSAGE.get(greeting_language) or VOICE_LOST_MESSAGE["en-IN"]
        if speech_cache.get(apology, greeting_language, speaker, **delivery) is None:
            threading.Thread(target=lambda: speech_cache.get_or_synthesize(
                apology, greeting_language, speaker, **delivery), daemon=True).start()
    print(f"[turn] {_wall()} opening ({'cached' if frames is not None else 'live tts'}): {opening[:60]}")
    engine.note_spoken(opening, from_model=False)
    if frames is not None:
        handle = session.say(opening, audio=frames, allow_interruptions=not unrouted)
    else:
        handle = session.say(opening, allow_interruptions=not unrouted)
    _setup("opening queued")
    await handle
    if unrouted:
        print(f"[turn] {_wall()} hanging up: no business could be found for {to_number}")
        try:
            await ctx.delete_room()
        except Exception:  # noqa: BLE001 - the room closes with the caller anyway
            pass
        return
    _publish_async(publisher, ev("call.disclosure_played", {"language": greeting_language,
                                                              "cached": frames is not None}))

    # Browser demo calls carry a hard duration cap in the dispatch metadata (Req 9.2): say
    # goodbye, then close the room, which triggers the normal shutdown/metering path.
    cap_task = None
    if ident.max_call_seconds > 0:
        async def _demo_cap():
            await asyncio.sleep(ident.max_call_seconds)
            try:
                await session.say(DEMO_CAP_MESSAGE, allow_interruptions=False)
            except Exception:  # noqa: BLE001 - best-effort farewell
                pass
            try:
                await ctx.delete_room()
            except Exception:  # noqa: BLE001
                pass

        cap_task = asyncio.create_task(_demo_cap())

    async def _on_shutdown():
        if cap_task is not None and not cap_task.done():
            cap_task.cancel()  # caller hung up before the cap
        last_turn = tracker.flush()
        if last_turn:
            print(dev_log(last_turn))
            _publish_safe(publisher, ev("voice.turn.completed", last_turn, latency_ms=last_turn.get("ttfa_ms")))
        duration_ms = int((time.monotonic() - started) * 1000)
        # Finalize the local recording (best-effort) and register it so the control
        # plane can serve it. Only emitted when audio was actually captured.
        if recorder is not None and recording_key:
            try:
                if await recorder.stop():
                    _publish_safe(publisher, ev("recording.ready",
                                                {"storage_key": recording_key, "duration_ms": duration_ms}))
            except Exception:  # noqa: BLE001 - best-effort
                pass
        segments = [{"speaker": it["speaker"], "text": it["text"], "language": it["language"],
                     "start_ms": it["at_ms"], "end_ms": it["at_ms"]} for it in spoken_items]
        if not segments:
            try:
                for item in session.history.items:
                    role = getattr(item, "role", None)
                    text = getattr(item, "text_content", None)
                    if role in ("user", "assistant") and text:
                        segments.append({"speaker": "caller" if role == "user" else "agent", "text": text,
                                         "language": _current["lang"], "start_ms": 0, "end_ms": duration_ms})
            except Exception:  # noqa: BLE001 - transcript is best-effort
                pass
        _publish_safe(publisher, ev("call.transcript.ready",
                                    {"language": _current["lang"], "segments": segments}))
        goal_result = engine.goal_result()
        if goal_result:
            _publish_safe(publisher, ev("goal.result", goal_result))
        outcome = engine.outcome()
        if failure:
            status, outcome = "failed", "error"
        elif outcome == "human_transfer":
            status = "transferred"
        else:
            status = "completed"
        _publish_safe(publisher, ev("call.ended",
                                    {"status": status,
                                     **({"failure": failure} if failure else {}),
                                     "outcome": outcome, "duration_ms": duration_ms,
                                     "turns": engine.state.turns, "llm_turns": engine.state.llm_turns,
                                     "usage": _usage_payload(usage_collector, duration_ms, counters["tools"],
                                                             counters["knowledge"], counters["llm_prompt_chars"],
                                                             counters["llm_completion_chars"])}))
        flush = getattr(publisher, "flush", None)
        if flush is not None:
            try:
                flush(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass

    ctx.add_shutdown_callback(_on_shutdown)
    _lifecycle["registered"] = True


# LiveKit gives up after this many failed reconnects and EXITS the process. The default 16 (about
# three minutes at the 10 s backoff) killed the worker twice on 2026-09-05 during short internet
# drops on the host; keep retrying for hours instead, with scripts/run_worker.py as the backstop.
LIVEKIT_MAX_RETRY = int(os.environ.get("VOICEOPS_LIVEKIT_MAX_RETRY", "2000"))

def insecure_setup(control_plane_url: str, secret: str) -> str | None:
    """Why this worker must not start, or None. A remote control plane with the development secret
    means anyone who read the source can post call events and run tools as any business."""
    host = (urllib.parse.urlsplit(control_plane_url).hostname or "").lower()
    if host in _LOCAL_HOSTS:
        return None
    if secret == _DEV_SECRET:
        return f"APP_INTERNAL_EVENT_SECRET is the development default, and the control plane is {host}"
    if len(secret) < _MIN_SECRET_LENGTH:
        return f"APP_INTERNAL_EVENT_SECRET is shorter than {_MIN_SECRET_LENGTH} characters"
    return None


if __name__ == "__main__":
    problem = insecure_setup(CONTROL_PLANE_URL, INTERNAL_SECRET)
    if problem:
        print(f"[setup] refusing to start: {problem}")
        raise SystemExit(2)
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm, agent_name="voiceops-inbound",
                              num_idle_processes=IDLE_PROCESSES, max_retry=LIVEKIT_MAX_RETRY))
