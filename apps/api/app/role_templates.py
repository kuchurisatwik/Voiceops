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


def suggest_pack(text: str) -> str | None:
    """The pack whose words best match a business description; None when nothing matches."""
    low = " " + (text or "").lower() + " "
    best: tuple[int, str] | None = None
    for pack in list_packs():
        hits = sum(1 for word in pack.get("match", []) if word in low)
        if hits and (best is None or hits > best[0]):
            best = (hits, pack["key"])
    return best[1] if best else None
