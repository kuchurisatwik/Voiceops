"""The library of ready-made jobs an agent can be given (order taking, order status, ...).

A template is a **conversation goal declared as data** plus the tool it calls. The console offers
them in the agent's "What it does" tab; picking one writes the goal into the agent version's
``workflow`` and, when the template names a tool, creates it. The runtime reads the same shape
(``voiceops_runtime.conversation.goals.goal_from_config``), so a template that parses here runs
there; ``apps/runtime/tests/test_role_templates.py`` holds that contract test.

The built-in receptionist goals (appointments, questions, messages, transfer) are not templates:
every agent has them already.
"""
from __future__ import annotations

import json
import pathlib
import re
from functools import lru_cache

TEMPLATES_PATH = pathlib.Path(__file__).parent / "roles" / "templates.json"
PACKS_PATH = pathlib.Path(__file__).parent / "roles" / "packs.json"


@lru_cache(maxsize=1)
def list_templates() -> list[dict]:
    """Every template, in the order the console shows them."""
    data = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def get_template(key: str) -> dict | None:
    return next((t for t in list_templates() if t.get("key") == key), None)


@lru_cache(maxsize=1)
def list_packs() -> list[dict]:
    """Business types a tenant can pick, each naming the templates it installs.

    A pack only ever lists jobs that work the moment they are added (the ``record`` tool keeps
    what the caller asked for), so choosing one never leaves an agent half-configured. Jobs that
    need the tenant's own system are added deliberately, one at a time.
    """
    data = json.loads(PACKS_PATH.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def get_pack(key: str) -> dict | None:
    return next((p for p in list_packs() if p.get("key") == key), None)


def _hit_words(words: list[str], text: str, stems: frozenset[str] = frozenset()) -> set[str]:
    """Which of ``words`` appear in ``text`` as whole words, plural allowed ("hospitals", but not
    "hospitalization"; "dental" is not in "accidental", "spa" not in "spare"). ``stems`` match as the
    start of a word ("plumb" in "plumber"). A word counts once, not again through a shorter one it
    starts with: "repairs" and "repair" in "sofa repairs" are one hit.
    """
    low = (text or "").lower()
    hits = set()
    for word in words:
        tail = "" if word in stems else r"(?:s|es)?(?![a-z])"
        if re.search(rf"(?<![a-z]){re.escape(word)}{tail}", low):
            hits.add(word)
    return {w for w in hits if not any(o != w and o.startswith(w) for o in hits)}


def _word_hits(words: list[str], text: str) -> int:
    return len(_hit_words(words, text))


# A word in the business's name says what it is (10); a generic one ("Health", "Services",
# "Institute") says much less (4). Notes count 1 a word, generic 0.4. "Star Health Insurance" is an
# insurer, "Sai Insurance Services" too, and "LV Prasad Eye Institute" a hospital.
_NAME_WEIGHT, _GENERIC_NAME_WEIGHT, _NOTE_WEIGHT, _GENERIC_NOTE_WEIGHT = 10.0, 4.0, 1.0, 0.4


def suggest_pack(text: str, name: str = "") -> str | None:
    """The pack whose words best match a business; None when nothing matches.

    The business's name says what it is and outweighs its notes: "SecureShield Insurance" was set
    up as a clinic because its notes mention health, hospitals and "accidental" damage (which held
    "dental"), and its callers were offered appointments. Matches start a word.
    """
    best: tuple[tuple[float, int], str] | None = None
    for pack in list_packs():
        words = pack.get("match", [])
        generic = set(pack.get("generic", []))
        stems = frozenset(pack.get("stems", []))
        # Words that name a kind of business only in its name: "Hotel Saravana Bhavan" is a
        # restaurant; "coffee tables" and "hotels" in a showroom's notes are not.
        name_hits = _hit_words(words + pack.get("name_match", []), name, stems)
        note_hits = _hit_words(words, text, stems)
        score = (sum(_GENERIC_NAME_WEIGHT if w in generic else _NAME_WEIGHT for w in name_hits)
                 + sum(_GENERIC_NOTE_WEIGHT if w in generic else _NOTE_WEIGHT for w in note_hits))
        specific = len({w for w in name_hits | note_hits if w not in generic})
        # A tie goes to the pack with more specific words, never to whichever is listed first.
        if score and (best is None or (score, specific) > best[0]):
            best = ((score, specific), pack["key"])
    return best[1] if best else None


# Packs whose business has no appointment book: the receptionist's next step after an answer is to
# have the team call the caller back, not to offer "an appointment".
CALLBACK_PACKS = frozenset(("sales_office", "restaurant"))


def next_step_for(pack: str | None) -> str:
    return "callback" if pack in CALLBACK_PACKS else "book"
