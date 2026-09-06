"""Worker identity resolution for browser demo calls (instant-demo-call-setup, §3).

The worker must accept its tenant / agent / knowledge base from LiveKit job dispatch
metadata (browser demo) in addition to SIP attributes (telephony) and env defaults
(console), and honour the demo call cap. The resolver is pure and stdlib-only; the
worker's wiring is checked at source level (the LiveKit stack is an optional extra).
"""
from __future__ import annotations

import json
import pathlib

from voiceops_runtime.identity import parse_job_metadata, resolve_identity

_WORKER_SRC = (
    pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py"
).read_text(encoding="utf-8")

_DEMO_META = {
    "organization_id": "org-demo", "agent_id": "agent-demo", "knowledge_base_id": "kb-demo",
    "demo_session_id": "sess-1", "demo": True, "max_call_seconds": 300, "language": "hi-IN",
}


def test_parse_job_metadata_tolerates_missing_or_invalid_values():
    assert parse_job_metadata(None) == {}
    assert parse_job_metadata("") == {}
    assert parse_job_metadata("   ") == {}
    assert parse_job_metadata("not json") == {}
    assert parse_job_metadata("[1, 2]") == {}
    assert parse_job_metadata(json.dumps(_DEMO_META)) == _DEMO_META
    assert parse_job_metadata({"already": "dict"}) == {"already": "dict"}


def test_dispatch_metadata_drives_a_browser_demo_call():
    ident = resolve_identity(sip_attrs={}, job_metadata=_DEMO_META,
                             env_org="org-env", env_agent="agent-env", env_kb="kb-env")
    assert (ident.organization_id, ident.agent_id, ident.knowledge_base_id) == ("org-demo", "agent-demo", "kb-demo")
    assert ident.source == "dispatch"
    assert ident.is_demo is True and ident.max_call_seconds == 300
    assert ident.demo_session_id == "sess-1" and ident.language == "hi-IN"


def test_sip_attributes_still_win_over_dispatch_metadata_and_env():
    attrs = {"voiceops.org": "org-sip", "voiceops.agent": "agent-sip", "sip.phoneNumber": "+919000000001"}
    ident = resolve_identity(sip_attrs=attrs, job_metadata=_DEMO_META,
                             env_org="org-env", env_agent="agent-env", env_kb="kb-env")
    assert (ident.organization_id, ident.agent_id) == ("org-sip", "agent-sip")
    assert ident.knowledge_base_id == "kb-demo"  # SIP carries no KB attribute; metadata beats env
    assert ident.source == "sip"


def test_env_defaults_apply_for_console_runs_with_no_cap():
    ident = resolve_identity(sip_attrs=None, job_metadata=None,
                             env_org="org-env", env_agent="agent-env", env_kb="kb-env")
    assert (ident.organization_id, ident.agent_id, ident.knowledge_base_id) == ("org-env", "agent-env", "kb-env")
    assert ident.source == "env" and ident.is_demo is False and ident.max_call_seconds == 0


def test_call_cap_is_parsed_defensively():
    for raw, expected in [("300", 300), (300.0, 300), ("abc", 0), (-5, 0), (None, 0), ("", 0)]:
        ident = resolve_identity(sip_attrs={}, job_metadata={"organization_id": "o", "max_call_seconds": raw})
        assert ident.max_call_seconds == expected, raw


def test_worker_reads_dispatch_metadata_and_schedules_the_demo_cap():
    assert "parse_job_metadata(" in _WORKER_SRC and "resolve_identity(" in _WORKER_SRC
    assert "ident.max_call_seconds" in _WORKER_SRC
    cap = _WORKER_SRC[_WORKER_SRC.index("async def _demo_cap"):]
    assert "asyncio.sleep(ident.max_call_seconds)" in cap and "ctx.delete_room()" in cap
    # The KB from dispatch metadata is the fallback when the agent config carries none.
    assert 'cfg.get("knowledge_base_id") or ident.knowledge_base_id' in _WORKER_SRC
