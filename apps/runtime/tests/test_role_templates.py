"""Contract: every role template the console offers must run in this engine.

The library lives with the control plane (``apps/api/app/roles/templates.json``) because the
console serves it, but the runtime is what executes the goals in it. This test reads that file
directly, so a template that is added or edited over there cannot reach a caller unless it parses
here, names slot types this engine knows, asks its questions in all three languages, and only
uses placeholders that can be filled.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import pathlib
import re

import pytest

from voiceops_runtime.conversation.engine import _PLACEHOLDER_RE, ConversationEngine
from voiceops_runtime.conversation.goals import LANGUAGES, SLOT_TYPES, goal_from_config, workflow_from_config

TEMPLATES_PATH = pathlib.Path(__file__).resolve().parents[2] / "api" / "app" / "roles" / "templates.json"
TODAY = dt.date(2026, 9, 5)


def _templates() -> list[dict]:
    if not TEMPLATES_PATH.exists():  # pragma: no cover - only when the API app is not checked out
        pytest.skip(f"template library not found at {TEMPLATES_PATH}", allow_module_level=True)
    return json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))


def _ids(items):
    return [t["key"] for t in items]


ALL = _templates()


def test_the_library_is_not_empty_and_keys_are_unique():
    keys = [t["key"] for t in ALL]
    assert keys and len(keys) == len(set(keys))
    for t in ALL:
        assert t["label"] and t["summary"] and t["good_for"], t["key"]


@pytest.mark.parametrize("template", ALL, ids=_ids(ALL))
def test_template_parses_into_a_runnable_goal(template):
    goal = goal_from_config(template["goal"])
    assert goal is not None and goal.custom
    assert goal.required_slots, "a goal with nothing to collect would answer instantly"
    assert goal.intents, "without trigger words a caller can never start this goal"
    for spec in goal.slots:
        assert spec.type in SLOT_TYPES, (spec.name, spec.type)
        if spec.type == "choice":
            assert spec.options, spec.name


BUILTIN_TYPES = ("phone", "name", "date", "time", "service", "booking_id")


@pytest.mark.parametrize("template", ALL, ids=_ids(ALL))
def test_every_slot_can_be_filled_and_is_asked_in_all_three_languages(template):
    """A slot with its own wording must have it in each language; slots that reuse a built-in
    extractor (phone, name, date) may leave the question out and inherit the standard one.

    An optional slot is never asked for, so it can only ever be filled by a type the engine picks
    up from any utterance: a built-in extractor or a choice. An optional free-text slot would be
    dead configuration.
    """
    goal = goal_from_config(template["goal"])
    for spec in goal.slots:
        if not spec.required:
            assert spec.type in (*BUILTIN_TYPES, "choice"), (spec.name, "optional slot can never be filled")
        if not spec.question:
            assert spec.type in BUILTIN_TYPES, spec.name
            continue
        for language in LANGUAGES:
            assert spec.question.get(language), (spec.name, language)
    for field in ("confirm", "success"):
        wording = getattr(goal, field)
        if wording:
            assert set(wording) >= set(LANGUAGES), (field, sorted(wording))


# Fields every fulfilment hands back whatever the tenant runs: the ``record`` tool returns them,
# and a webhook's ``response_map`` value is exposed as ``reference``/``value`` too.
FULFILMENT_FIELDS = {"reference", "value", "ok", "recorded", "kind"}


@pytest.mark.parametrize("template", ALL, ids=_ids(ALL))
def test_placeholders_and_tool_arguments_can_actually_be_filled(template):
    """A ``{placeholder}`` must name a slot, a field the tool's sample response returns, or one of
    the fields every fulfilment provides."""
    goal = goal_from_config(template["goal"])
    slot_names = {spec.name for spec in goal.slots}
    tool = template.get("tool") or {}
    output_fields = set((tool.get("sample_response") or {}).keys()) | FULFILMENT_FIELDS
    for language, text in goal.confirm.items():
        assert set(_PLACEHOLDER_RE.findall(text)) <= slot_names, (template["key"], "confirm", language)
    for language, text in goal.success.items():
        unknown = set(_PLACEHOLDER_RE.findall(text)) - slot_names - output_fields
        assert not unknown, (template["key"], "success", language, unknown)
    for arg, value in goal.action_args.items():
        assert set(_PLACEHOLDER_RE.findall(value)) <= slot_names, (template["key"], arg)
    if goal.action_tool:
        assert tool.get("name") == goal.action_tool, template["key"]
        assert tool.get("kind") and tool.get("expects") and tool.get("sample_response")


def test_the_order_template_runs_a_whole_call():
    """The shipped template, end to end, with the tool answering like its sample response."""
    template = next(t for t in ALL if t["key"] == "order_taking")
    calls: list[tuple[str, dict]] = []

    async def run_tool(name, args):
        calls.append((name, dict(args)))
        # What both fulfilments return: the tenant's own fields plus the reference read back.
        return {"status": "succeeded",
                "output": {"ok": True, "reference": "ORD-K7MPQ", **template["tool"]["sample_response"]}}

    engine = ConversationEngine(workflow_from_config({"goals": [template["goal"]]}), language="en-IN",
                                today=TODAY, run_tool=run_tool, search=None)

    def say(text):
        async def go():
            return " ".join([p async for p in engine.turn(text)])
        return asyncio.run(go())

    assert say("I want to place an order") == "What would you like to order?"
    say("chicken biryani")
    say("two")
    say("I'll pay by gpay")
    say("Flat 4B, Sai Plaza, Kondapur")
    confirm = say("98480 12345")
    assert confirm.startswith("So that's 2 chicken biryani") and confirm.endswith("Shall I place the order?")
    assert calls == []                                   # nothing written before the caller agrees
    done = say("yes")
    assert calls == [("create_order", {"items": "chicken biryani", "quantity": "2", "payment": "UPI",
                                       "address": "Flat 4B, Sai Plaza, Kondapur", "phone": "9848012345"})]
    assert "ORD-K7MPQ" in done and "40 minutes" in done  # the reference and the tenant's own field
    assert engine.state.completed and engine.state.llm_turns == 0


def test_every_template_reaches_its_tool_from_a_cold_start():
    """Each template's first trigger word starts its goal, and answering every question in turn
    ends in exactly one call to its tool."""
    answers = {"text": "something", "address": "MIG 12, Madhapur", "number": "2", "phone": "9848012345",
               "name": "Ravi Kumar", "pincode": "500081"}
    for template in ALL:
        goal_cfg = template["goal"]
        goal = goal_from_config(goal_cfg)
        calls: list[tuple[str, dict]] = []

        async def run_tool(name, args, _calls=calls, _t=template):
            _calls.append((name, dict(args)))
            return {"status": "succeeded", "output": {"ok": True, **(_t["tool"]["sample_response"])}}

        engine = ConversationEngine(workflow_from_config({"goals": [goal_cfg]}), language="en-IN",
                                    today=TODAY, run_tool=run_tool, search=None)

        def say(text, _e=engine):
            async def go():
                return " ".join([p async for p in _e.turn(text)])
            return asyncio.run(go())

        trigger = goal.intents[0]
        say(f"I need help, {trigger} please" if re.search(r"[a-z]", trigger) else trigger)
        assert engine.state.goal == goal.name, template["key"]
        for _ in range(len(goal.slots) + 2):
            pending = goal.missing(engine.state.slots)
            if not pending:
                break
            spec = goal.spec(pending[0])
            if spec.type == "choice":
                say(next(iter(spec.options)))
            else:
                say(answers.get(spec.type, "something"))
        if engine.state.awaiting == "confirm_details":
            say("yes")
        assert [name for name, _ in calls] == [goal.action_tool], (template["key"], calls)
        assert engine.state.completed, template["key"]


# --- business-type packs: one click, and the agent works ---------------------

PACKS_PATH = TEMPLATES_PATH.parent / "packs.json"
PACKS = json.loads(PACKS_PATH.read_text(encoding="utf-8")) if PACKS_PATH.exists() else []


def test_pack_jobs_exist_and_work_the_moment_they_are_added():
    """A pack is a promise that picking it leaves nothing half-configured: every job it names is a
    real template, and none of them need an integration the tenant has not built yet."""
    assert PACKS, "no packs found next to the templates"
    keys = {t["key"] for t in ALL}
    for pack in PACKS:
        assert pack["key"] and pack["label"] and pack["summary"] and pack["adds"], pack["key"]
        assert pack.get("match"), pack["key"]
        for job in pack.get("jobs", []):
            assert job in keys, (pack["key"], job)
            template = next(t for t in ALL if t["key"] == job)
            assert not template.get("needs_integration"), (pack["key"], job)
            assert template.get("record_kind"), (pack["key"], job, "nothing to fulfil it with")


@pytest.mark.parametrize("template", [t for t in ALL if t.get("record_kind")],
                         ids=[t["key"] for t in ALL if t.get("record_kind")])
def test_a_job_kept_in_voiceops_can_still_say_everything_it_promises(template):
    """With no integration the tool answers {"ok", "recorded", "reference", "kind"}; the closing
    line must still say something, and anything it says must be fillable from that."""
    goal = goal_from_config(template["goal"])
    slot_names = {spec.name for spec in goal.slots}
    recorded = {"ok", "recorded", "reference", "kind"}
    for language, text in goal.success.items():
        sentences = [s for s in re.split(r"(?<=[.!?।])\s+", text) if s.strip()]
        usable = [s for s in sentences
                  if set(re.findall(r"\{([a-z0-9_]+)\}", s, re.IGNORECASE)) <= (slot_names | recorded)]
        assert usable, (template["key"], language, "nothing left to say without an integration")
