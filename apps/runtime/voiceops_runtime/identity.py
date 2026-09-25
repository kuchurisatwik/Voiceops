"""Resolve which tenant / agent / knowledge base a live call belongs to.

The worker learns its identity from one of three sources, in this order:

  1. SIP participant attributes (``voiceops.org`` / ``voiceops.agent``) - telephony calls.
  2. LiveKit job dispatch metadata (JSON) - browser demo calls minted by the control
     plane (``instant-demo-call-setup``). It also carries the demo call cap.
  3. Environment defaults (``VOICEOPS_DEFAULT_ORG`` / ``_AGENT`` / ``VOICEOPS_KB_ID``) -
     console and dev runs.

Pure, stdlib-only, and independent of the LiveKit SDK so it can be unit-tested
without the optional ``livekit`` extra installed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class CallIdentity:
    organization_id: str
    agent_id: str
    knowledge_base_id: str
    source: str  # "sip" | "dispatch" | "env"
    is_demo: bool = False
    max_call_seconds: int = 0
    demo_session_id: str | None = None
    language: str | None = None


def parse_job_metadata(raw) -> dict:
    """Parse ``ctx.job.metadata`` (a JSON string) into a dict; anything else is ``{}``."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _seconds(value) -> int:
    try:
        secs = int(float(value))
    except (TypeError, ValueError):
        return 0
    return secs if secs > 0 else 0


def resolve_identity(
    *,
    sip_attrs: dict | None,
    job_metadata: dict | None,
    env_org: str = "",
    env_agent: str = "",
    env_kb: str = "",
) -> CallIdentity:
    attrs = sip_attrs or {}
    meta = job_metadata or {}

    sip_org, sip_agent = _text(attrs.get("voiceops.org")), _text(attrs.get("voiceops.agent"))
    meta_org, meta_agent = _text(meta.get("organization_id")), _text(meta.get("agent_id"))

    organization_id = sip_org or meta_org or _text(env_org)
    agent_id = sip_agent or meta_agent or _text(env_agent)
    # A SIP call has no KB attribute; the KB comes from dispatch metadata, then env. (The
    # agent's live config, fetched later over the signed channel, takes precedence in the worker.)
    knowledge_base_id = _text(meta.get("knowledge_base_id")) or _text(env_kb)

    if sip_org or sip_agent:
        source = "sip"
    elif meta_org or meta_agent:
        source = "dispatch"
    else:
        source = "env"

    return CallIdentity(
        organization_id=organization_id,
        agent_id=agent_id,
        knowledge_base_id=knowledge_base_id,
        source=source,
        is_demo=bool(meta.get("demo")),
        max_call_seconds=_seconds(meta.get("max_call_seconds")),
        demo_session_id=_text(meta.get("demo_session_id")) or None,
        language=_text(meta.get("language")) or None,
    )


def route_phone_call(looked_up: dict | None, *, last_known: dict | None, env_org: str,
                     env_agent: str) -> dict | None:
    """Who answers a phone call, from the control plane's answer about the dialled number.

    ``looked_up`` is that answer: the route, ``{}`` when the number is not routed to anyone, or
    ``None`` when the control plane could not be asked. ``last_known`` is the route it last gave
    for this number. Returns ``{"organization_id", "agent_id", "knowledge_base_id", "source"}``,
    or ``None`` when the call must not be answered as any business.

    The configured default answers only a number the control plane says is not routed (the
    operator's choice for a single-business setup). It never answers because the lookup failed:
    then the caller may belong to any business, and answering as the default would book them
    into the wrong one.
    """
    def route(found: dict, source: str) -> dict:
        return {"organization_id": _text(found.get("organization_id")), "agent_id": _text(found.get("agent_id")),
                "knowledge_base_id": _text(found.get("knowledge_base_id")), "source": source}

    if looked_up:
        return route(looked_up, "number")
    if looked_up is None:
        return route(last_known, "number_cached") if last_known else None
    if _text(env_org) and _text(env_agent):
        return {"organization_id": _text(env_org), "agent_id": _text(env_agent), "knowledge_base_id": "",
                "source": "env"}
    return None
