"""Per-language voice mapping (ADR-0001, ADR-0002).

A single global voice for all languages is not acceptable. An agent carries a
structured language → (voice, provider) mapping; the runtime resolves the voice
for the caller's detected/selected language at synthesis time. Mappings are
configuration (resolved from the deployed agent version), never hard-coded.
"""
from __future__ import annotations

from dataclasses import dataclass

from voiceops_runtime.providers import Language


@dataclass(frozen=True)
class VoiceChoice:
    voice: str
    provider: str = "sarvam"


class VoiceMap:
    """Resolves a VoiceChoice for a language, with a safe default fallback."""

    def __init__(self, mapping: dict[str, VoiceChoice], default_language: str = Language.INDIAN_ENGLISH.value) -> None:
        if default_language not in mapping:
            raise ValueError("default_language must be present in the mapping")
        self._mapping = dict(mapping)
        self._default_language = default_language

    def resolve(self, language: str) -> VoiceChoice:
        """Return the voice for ``language``, falling back to the default voice."""
        return self._mapping.get(language, self._mapping[self._default_language])

    @property
    def languages(self) -> list[str]:
        return list(self._mapping.keys())

    @classmethod
    def from_config(cls, config: dict) -> VoiceMap:
        """Build from a plain dict (as stored in agent_versions.voice_config).

        Shape: {"default_language": "en-IN",
                 "languages": {"te": {"voice": "...", "provider": "sarvam"}, ...}}
        """
        langs = {
            lang: VoiceChoice(voice=v["voice"], provider=v.get("provider", "sarvam"))
            for lang, v in config["languages"].items()
        }
        return cls(langs, default_language=config.get("default_language", Language.INDIAN_ENGLISH.value))


# Default mapping using real Bulbul v3 speaker names (all valid bulbul:v3 voices).
# Speakers are configuration and can be overridden per agent/language (ADR-0001).
DEFAULT_VOICE_MAP = VoiceMap(
    {
        Language.TELUGU.value: VoiceChoice(voice="ritu"),
        Language.HINDI.value: VoiceChoice(voice="shubh"),
        Language.INDIAN_ENGLISH.value: VoiceChoice(voice="aditya"),
    }
)

# The speakers Sarvam's bulbul:v3 service accepts, as its server listed them on 2026-09-25. The
# LiveKit plugin checks speakers against its own, older table, which still had "amelia" and "sophia":
# a demo made with "sophia" passed that check and failed on its first word, every time, because the
# server refused it ("Speaker 'sophia' is not recognized"). A voice outside this list is swapped
# for a supported one before the call starts - a different voice beats no voice.
BULBUL_V3_SPEAKERS = frozenset((
    "aditya", "ritu", "ashutosh", "priya", "neha", "rahul", "pooja", "rohan", "simran", "kavya", "amit", "dev",
    "ishita", "shreya", "ratan", "varun", "manan", "sumit", "roopa", "kabir", "aayan", "shubh", "advait", "anand",
    "tanya", "tarun", "sunny", "mani", "gokul", "vijay", "shruti", "suhani", "mohit", "kavitha", "rehan", "soham",
    "rupali",
))
# The plugin refuses a speaker missing from its own table before any request is made (newer server
# voices such as "anand" or "tarun" among them), so a usable voice is one both accept.
try:
    from livekit.plugins.sarvam.tts import MODEL_SPEAKER_COMPATIBILITY as _PLUGIN_TABLE

    USABLE_SPEAKERS = BULBUL_V3_SPEAKERS & frozenset(_PLUGIN_TABLE.get("bulbul:v3", {}).get("all", ()))
except Exception:  # noqa: BLE001 - without the plugin, the server's list is the only one
    USABLE_SPEAKERS = BULBUL_V3_SPEAKERS
# Female voices that were offered once and are gone: the replacement keeps a woman's voice.
_RETIRED_FEMALE = frozenset(("amelia", "sophia", "anushka", "manisha", "vidya", "arya"))
FEMALE_FALLBACK = "ritu"
MALE_FALLBACK = "shubh"


def supported_speaker(speaker: object) -> str:
    """``speaker`` when Sarvam and the plugin accept it, else the closest usable voice. Anything that
    is not a name (a number, a list from a hand-edited config) is treated as no voice at all."""
    name = speaker.strip().lower() if isinstance(speaker, str) else ""
    if name in USABLE_SPEAKERS:
        return name
    return FEMALE_FALLBACK if name in _RETIRED_FEMALE else MALE_FALLBACK
