"""Goal definitions: what a transactional conversation must collect, do and confirm.

A goal is data, not prompt text. The engine reads it to know which slots are required, in
what order to ask for them, what action closes the goal, and when to give up and hand over
to a person. Tenants configure goals through the agent version's ``workflow`` field; the
defaults below cover the clinic use cases and are used when the workflow is absent.
"""
from __future__ import annotations

from dataclasses import dataclass, field

GOAL_BOOK = "book_appointment"
GOAL_RESCHEDULE = "reschedule_appointment"
GOAL_CANCEL = "cancel_appointment"
GOAL_FAQ = "faq"
GOAL_LEAD = "lead_qualification"
GOAL_TRANSFER = "human_transfer"


SLOT_TYPES = ("date", "time", "phone", "name", "service", "booking_id", "yes_no",
              "text", "address", "number", "pincode", "choice")
LANGUAGES = ("en-IN", "hi-IN", "te-IN")


@dataclass(frozen=True)
class SlotSpec:
    """One piece of information a declared goal collects."""

    name: str
    type: str = "text"
    required: bool = True
    question: dict[str, str] = field(default_factory=dict)          # language -> what to ask
    options: dict[str, tuple[str, ...]] = field(default_factory=dict)  # choice: value -> synonyms

    def question_for(self, language: str) -> str | None:
        return self.question.get(language) or self.question.get("en-IN") or next(iter(self.question.values()), None)


@dataclass(frozen=True)
class GoalDefinition:
    name: str
    required_slots: tuple[str, ...]
    optional_slots: tuple[str, ...] = ()
    # Slots asked in this order (required ones the caller has not given yet).
    ask_order: tuple[str, ...] = ()
    # The tool that completes the goal, and the tool that checks feasibility first (may be empty).
    action_tool: str | None = None
    check_tool: str | None = None
    lookup_tool: str | None = None       # finds the existing booking before confirming a change
    confirm_before_action: bool = True
    max_failed_attempts: int = 3
    close_after_goal: bool = True
    # Per-slot maximum number of times the agent may ask before escalating.
    max_asks_per_slot: int = 3  # unanswered asks of one slot before handing over
    # Declared (tenant-defined) goals carry their own slot specs, trigger words and wording.
    custom: bool = False
    slots: tuple[SlotSpec, ...] = ()
    intents: tuple[str, ...] = ()                                   # lower-cased trigger substrings
    confirm: dict[str, str] = field(default_factory=dict)          # language -> "{slot}" template
    success: dict[str, str] = field(default_factory=dict)          # language -> "{slot}" template
    action_args: dict[str, str] = field(default_factory=dict)      # tool argument -> "{slot}" template

    def missing(self, slots: dict[str, str]) -> list[str]:
        order = self.ask_order or self.required_slots
        return [s for s in order if s in self.required_slots and not slots.get(s)]

    def spec(self, slot: str) -> SlotSpec | None:
        return next((sp for sp in self.slots if sp.name == slot), None)


def _lang_map(value, max_chars: int = 400) -> dict[str, str]:
    """{"en-IN": "...", "hi-IN": "..."} from a dict or a bare string (English)."""
    if isinstance(value, str):
        return {"en-IN": value.strip()[:max_chars]} if value.strip() else {}
    if isinstance(value, dict):
        return {str(k): str(v).strip()[:max_chars] for k, v in value.items() if isinstance(v, str) and v.strip()}
    return {}


def slot_spec_from_config(raw: dict) -> SlotSpec | None:
    name = str(raw.get("name") or "").strip().lower().replace(" ", "_")
    if not name or not name.replace("_", "").isalnum():
        return None
    kind = str(raw.get("type") or "text").strip().lower()
    if kind not in SLOT_TYPES:
        kind = "text"
    options: dict[str, tuple[str, ...]] = {}
    raw_options = raw.get("options")
    if isinstance(raw_options, list):
        options = {str(o).strip(): () for o in raw_options if str(o).strip()}
    elif isinstance(raw_options, dict):
        for value, syns in raw_options.items():
            words = tuple(str(x).strip() for x in (syns if isinstance(syns, list) else [syns]) if str(x).strip())
            options[str(value).strip()] = words
    if kind == "choice" and not options:
        kind = "text"
    return SlotSpec(name=name, type=kind, required=bool(raw.get("required", True)),
                    question=_lang_map(raw.get("question")), options=options)


def goal_from_config(raw: dict) -> GoalDefinition | None:
    """A declared goal; None when the definition is unusable (no name, no slots, no action)."""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip().lower().replace(" ", "_")
    if not name or not name.replace("_", "").isalnum():
        return None
    specs = [sp for sp in (slot_spec_from_config(x) for x in raw.get("slots") or [] if isinstance(x, dict)) if sp]
    action = raw.get("action") if isinstance(raw.get("action"), dict) else {}
    tool = str(action.get("tool") or "").strip() or None
    raw_args = action.get("args")
    args = {str(k): str(v) for k, v in raw_args.items()} if isinstance(raw_args, dict) else {}
    if not specs and not tool:
        return None
    intents = tuple(str(x).strip().lower() for x in raw.get("intents") or [] if str(x).strip())
    escalation = raw.get("escalation") if isinstance(raw.get("escalation"), dict) else {}
    return GoalDefinition(
        name=name,
        required_slots=tuple(sp.name for sp in specs if sp.required),
        optional_slots=tuple(sp.name for sp in specs if not sp.required),
        ask_order=tuple(sp.name for sp in specs),
        action_tool=tool,
        confirm_before_action=bool(raw.get("confirm_before_action", True)),
        max_failed_attempts=int(escalation.get("max_failed_attempts", 3) or 3),
        close_after_goal=bool(raw.get("close_after_goal", True)),
        max_asks_per_slot=int(escalation.get("max_asks_per_slot", 3) or 3),
        custom=True,
        slots=tuple(specs),
        intents=intents,
        confirm=_lang_map(raw.get("confirm")),
        success=_lang_map(raw.get("success")),
        action_args=args,
    )


DEFAULT_GOALS: dict[str, GoalDefinition] = {
    GOAL_BOOK: GoalDefinition(
        name=GOAL_BOOK,
        required_slots=("service", "date", "time", "customer_name", "phone_number"),
        optional_slots=("notes",),
        ask_order=("service", "date", "time", "customer_name", "phone_number"),
        action_tool="book_appointment",
        check_tool="check_availability",
    ),
    # Existing bookings are found by the caller's phone number (known from caller id on a real
    # call), never by reading a booking id over the phone; a spoken id still works if given.
    GOAL_RESCHEDULE: GoalDefinition(
        name=GOAL_RESCHEDULE,
        required_slots=("phone_number", "date", "time"),
        optional_slots=("booking_id",),
        ask_order=("phone_number", "date", "time"),
        action_tool="reschedule_appointment",
        check_tool="check_availability",
        lookup_tool="find_appointment",
    ),
    GOAL_CANCEL: GoalDefinition(
        name=GOAL_CANCEL,
        required_slots=("phone_number",),
        optional_slots=("booking_id",),
        ask_order=("phone_number",),
        action_tool="cancel_appointment",
        lookup_tool="find_appointment",
    ),
    GOAL_LEAD: GoalDefinition(
        name=GOAL_LEAD,
        required_slots=("customer_name", "phone_number", "need"),
        ask_order=("need", "customer_name", "phone_number"),
        action_tool="take_message",
        confirm_before_action=False,
    ),
    GOAL_FAQ: GoalDefinition(name=GOAL_FAQ, required_slots=(), close_after_goal=False),
    GOAL_TRANSFER: GoalDefinition(name=GOAL_TRANSFER, required_slots=(), action_tool="transfer_to_human",
                                  confirm_before_action=False),
}


@dataclass
class Workflow:
    """A tenant's conversation configuration: goals, service catalogue, static facts."""

    goals: dict[str, GoalDefinition] = field(default_factory=lambda: dict(DEFAULT_GOALS))
    primary_goal: str = GOAL_BOOK
    services: list[str] = field(default_factory=list)
    # Deterministic answers for the questions every clinic gets (hours, address, prices...).
    facts: dict[str, str] = field(default_factory=dict)
    max_turns: int = 24
    profile: str = ""                   # what the receptionist knows about the business (prose)


def workflow_from_config(config: dict | None) -> Workflow:
    """Build a Workflow from the agent version's ``workflow`` dict (tolerant of partial input)."""
    wf = Workflow()
    if not isinstance(config, dict):
        return wf
    # Declared goals first, so "goal" may name one of them as the primary goal.
    for raw in config.get("goals") or []:
        declared = goal_from_config(raw)
        if declared is not None:
            wf.goals[declared.name] = declared
    goal_name = config.get("goal")
    if isinstance(goal_name, str) and goal_name in wf.goals and wf.goals[goal_name].custom:
        wf.primary_goal = goal_name
    elif isinstance(goal_name, str) and goal_name in wf.goals:
        wf.primary_goal = goal_name
        base = wf.goals[goal_name]
        required = config.get("required_slots")
        optional = config.get("optional_slots")
        escalation = config.get("escalation") or {}
        wf.goals[goal_name] = GoalDefinition(
            name=goal_name,
            required_slots=tuple(required) if isinstance(required, list) and required else base.required_slots,
            optional_slots=tuple(optional) if isinstance(optional, list) else base.optional_slots,
            ask_order=tuple(required) if isinstance(required, list) and required else base.ask_order,
            action_tool=base.action_tool,
            check_tool=base.check_tool,
            confirm_before_action=bool(config.get("confirm_before_action", base.confirm_before_action)),
            max_failed_attempts=int(escalation.get("max_failed_attempts", base.max_failed_attempts) or 3),
            close_after_goal=bool(config.get("close_after_goal", base.close_after_goal)),
        )
    services = config.get("services")
    if isinstance(services, list):
        wf.services = [str(s) for s in services if str(s).strip()]
    facts = config.get("facts")
    if isinstance(facts, dict):
        wf.facts = {str(k): str(v) for k, v in facts.items() if str(v).strip()}
    if isinstance(config.get("max_turns"), int) and config["max_turns"] > 0:
        wf.max_turns = config["max_turns"]
    if isinstance(config.get("profile"), str) and config["profile"].strip():
        wf.profile = config["profile"].strip()[:1200]
    return wf
