"""Shared logic for the configurable-agents backend.

Per-agent behavior config is stored on the agent's *live* ``AgentVersion``:

    prompt             <- system prompt (str)
    voice_config_json  <- JSON {"speaker","temperature","pace","pitch","sample_rate"}
    model_config_json  <- JSON {"llm_model"}
    rules_json         <- JSON {"tool_names": [...], "knowledge_base_id": str|null}
    workflow_json      <- JSON workflow (goal, slots, services, escalation) or NULL

This module centralizes how that config is resolved and parsed so the user API
(``routers/agents.py``) and the signed runtime endpoint (``routers/events.py``)
resolve the exact same version and decode it the same way.
"""
import json

from sqlalchemy.orm import Session

from app.models import Agent, AgentVersion, ToolDefinition

# Shape returned when an agent has no version yet (or none was found).
_EMPTY_CONFIG: dict = {
    "prompt": None,
    "voice_settings": {},
    "model_settings": {},
    "tool_names": [],
    "knowledge_base_id": None,
    "workflow": None,
    "version": 0,
}


def _loads_obj(raw: str | None) -> dict:
    """Parse a JSON object column, tolerating NULL / invalid data by returning {}."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def resolve_live_version(db: Session, agent: Agent) -> AgentVersion | None:
    """Resolve the version the runtime reads.

    Prefers ``agent.current_version_id``; if that is unset (or dangling) falls
    back to the highest ``version`` for the agent. Returns None when the agent
    has no versions at all.
    """
    if agent.current_version_id:
        current = (
            db.query(AgentVersion)
            .filter(
                AgentVersion.id == agent.current_version_id,
                AgentVersion.agent_id == agent.id,
            )
            .first()
        )
        if current is not None:
            return current
    return (
        db.query(AgentVersion)
        .filter(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.version.desc())
        .first()
    )


def parse_version_config(version: AgentVersion | None) -> dict:
    """Decode a version's JSON columns into a config dict (safe against bad data).

    ``workflow`` is always present: the stored dict, or None when unset/empty.
    """
    if version is None:
        return dict(_EMPTY_CONFIG)
    rules = _loads_obj(version.rules_json)
    raw_names = rules.get("tool_names")
    tool_names = [str(n) for n in raw_names] if isinstance(raw_names, list) else []
    workflow = _loads_obj(version.workflow_json)
    return {
        "prompt": version.prompt,
        "voice_settings": _loads_obj(version.voice_config_json),
        "model_settings": _loads_obj(version.model_config_json),
        "tool_names": tool_names,
        "knowledge_base_id": rules.get("knowledge_base_id"),
        "workflow": workflow or None,
        "version": version.version,
    }


def filter_enabled_tool_names(
    db: Session, organization_id: str, names: list[str]
) -> list[str]:
    """Keep only names that are currently ENABLED tools for the org.

    Order-preserving; silently drops any tool that has since been disabled or
    deleted so the runtime never sees a stale/unauthorized tool.
    """
    if not names:
        return []
    rows = (
        db.query(ToolDefinition.name)
        .filter(
            ToolDefinition.organization_id == organization_id,
            ToolDefinition.name.in_(names),
            ToolDefinition.enabled.is_(True),
        )
        .all()
    )
    enabled = {r[0] for r in rows}
    return [n for n in names if n in enabled]
