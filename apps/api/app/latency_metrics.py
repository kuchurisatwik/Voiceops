"""Response-latency analytics over the worker's per-turn summaries.

The voice worker publishes ``call.config`` (a snapshot of every latency-relevant knob with a
``config_key`` hash) once per call and one per-turn summary per caller turn (time to first
audio and the stages that make it up). The conversation engine publishes that summary as
``voice.turn.completed`` — the same payload plus ``intent``, ``state``, ``routing_strategy``,
``bottleneck``, ``cost_inr`` and ``stages``; the legacy ``turn.summary`` name is still read.
This module turns those events into the numbers an operator needs to make the receptionist
faster: percentiles against the 1 s target, where the time goes, which configuration
performed best, which agent, which tools are slow, and the slowest turns to open.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.business_metrics import _aware, _bucket_label, _resolve_range
from app.models import Agent, Call, CallEvent, ToolDefinition, ToolExecution

TARGET_TTFA_MS = 1000  # the product target: the caller hears the agent within one second

# Stages of a turn, in the order they happen, with the label an operator sees.
STAGES = (
    ("transcript_delay_ms", "Transcript wait"),
    ("ttft_ms", "Model first token"),
    ("tool_ms", "Tools and lookups"),
    ("tts_ttfb_ms", "Speech first byte"),
    ("unattributed_ms", "First clause and playout"),
)
# Per-turn summary event names (old and new) plus the per-call config snapshot.
TURN_SUMMARY_EVENTS = ("turn.summary", "voice.turn.completed")
_TURN_EVENTS = (*TURN_SUMMARY_EVENTS, "call.config")
# Conversation-engine fields surfaced on every per-turn dict (None when the worker
# did not send them, e.g. a legacy turn.summary).
_ENGINE_FIELDS = ("intent", "state", "bottleneck")


def _percentile(values: list[float], pct: float) -> int:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return int(round(ordered[idx]))


def _stats(values: list[float]) -> dict:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0, "p50": None, "p95": None, "max": None}
    return {"n": len(vals), "p50": _percentile(vals, 50), "p95": _percentile(vals, 95), "max": int(max(vals))}


def _ttfa_stats(turns: list[dict]) -> dict:
    # A negative wait is a measurement error (a late metric of another reply), never a fast turn.
    vals = [t["ttfa_ms"] for t in turns if t.get("ttfa_ms") is not None and t["ttfa_ms"] >= 0]
    out = _stats(vals)
    out["under_target_pct"] = round(100 * sum(1 for v in vals if v <= TARGET_TTFA_MS) / len(vals), 1) if vals else None
    return out


def _payload(event: CallEvent) -> dict:
    try:
        data = json.loads(event.payload_json or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _engine_fields(p: dict) -> dict:
    return {key: p.get(key) for key in _ENGINE_FIELDS}


def call_turns(db: Session, org: str, call_id: str) -> dict:
    """Per-turn timing for one call plus the runtime configuration it ran with."""
    events = (
        db.query(CallEvent)
        .filter(CallEvent.organization_id == org, CallEvent.call_id == call_id,
                CallEvent.event_type.in_(_TURN_EVENTS))
        .order_by(CallEvent.created_at.asc(), CallEvent.id.asc())
        .all()
    )
    config = None
    turns: list[dict] = []
    for e in events:
        p = _payload(e)
        if e.event_type == "call.config":
            config = p
        else:
            turns.append({**p, **_engine_fields(p), "event_type": e.event_type,
                          "recorded_at": _aware(e.created_at).isoformat()})
    turns.sort(key=lambda t: t.get("turn") or 0)
    return {
        "call_id": call_id,
        "config": config,
        "turns": turns,
        "summary": {"turns": len(turns), "target_ms": TARGET_TTFA_MS, "ttfa": _ttfa_stats(turns)},
    }


def _gateway_tools(db: Session, org: str, start: datetime, end: datetime, agent_id: str | None) -> list[dict]:
    """Tool Gateway executions in the range: runs, latency percentiles, failure rate per tool."""
    q = (
        db.query(ToolExecution, ToolDefinition.name, Call.agent_id)
        .join(ToolDefinition, ToolDefinition.id == ToolExecution.tool_id)
        .outerjoin(Call, Call.id == ToolExecution.call_id)
        .filter(ToolExecution.organization_id == org)
    )
    rows = [(x, name, aid) for x, name, aid in q.all() if start <= _aware(x.created_at) < end]
    if agent_id:
        rows = [r for r in rows if r[2] == agent_id]
    by_name: dict[str, list[ToolExecution]] = defaultdict(list)
    for x, name, _ in rows:
        by_name[name].append(x)
    out = []
    for name, xs in by_name.items():
        failed = sum(1 for x in xs if (x.status or "") != "succeeded")
        lat = _stats([x.latency_ms for x in xs if x.latency_ms is not None])
        out.append({"name": name, "source": "gateway", "runs": len(xs), "p50": lat["p50"], "p95": lat["p95"],
                    "failed": failed, "failure_pct": round(100 * failed / len(xs), 1) if xs else 0.0})
    return out


def _worker_tools(turns: list[dict]) -> list[dict]:
    """In-call lookups timed by the worker itself (knowledge prefetch, clinic lookups)."""
    by_name: dict[str, list[dict]] = defaultdict(list)
    for t in turns:
        for tool in t.get("tools") or []:
            if tool.get("name"):
                by_name[tool["name"]].append(tool)
    out = []
    for name, ts in by_name.items():
        failed = sum(1 for t in ts if t.get("error"))
        lat = _stats([t.get("ms") for t in ts if t.get("ms") is not None])
        out.append({"name": name, "source": "worker", "runs": len(ts), "p50": lat["p50"], "p95": lat["p95"],
                    "failed": failed, "failure_pct": round(100 * failed / len(ts), 1) if ts else 0.0})
    return out


def latency_overview(db: Session, org: str, range_key: str = "7d", agent_id: str | None = None,
                     now: datetime | None = None) -> dict:
    """Everything the Performance page shows for a tenant, range and optional agent."""
    start, end, bucket = _resolve_range(range_key, now)
    q = (
        db.query(CallEvent, Call)
        .join(Call, Call.id == CallEvent.call_id)
        .filter(CallEvent.organization_id == org, CallEvent.event_type.in_(_TURN_EVENTS))
    )
    if agent_id:
        q = q.filter(Call.agent_id == agent_id)
    rows = [(e, c) for e, c in q.all() if start <= _aware(e.created_at) < end]
    agents = {a.id: a.name for a in db.query(Agent).filter(Agent.organization_id == org).all()}

    configs: dict[str, dict] = {}
    turns: list[dict] = []
    calls: set[str] = set()
    for e, c in rows:
        p = _payload(e)
        if e.event_type == "call.config":
            if p.get("config_key"):
                configs.setdefault(p["config_key"], p)
            continue
        turns.append({**p, "call_id": c.id, "agent_id": c.agent_id, "agent": agents.get(c.agent_id, "-"),
                      "when": _aware(e.created_at)})
        calls.add(c.id)

    # Stage percentiles and the p50 profile of a turn (what a typical turn is made of).
    stages = []
    for key, label in STAGES:
        st = _stats([t.get(key) for t in turns if t.get(key) is not None])
        stages.append({"key": key, "label": label, **st})
    reply = _stats([t.get("reply_ms") for t in turns if t.get("reply_ms") is not None])

    # Time series: p50 / p95 time to first audio per day (or per hour for "today").
    step = timedelta(hours=1) if bucket == "hour" else timedelta(days=1)
    series = []
    cursor = start
    while cursor < end and len(series) < 60:
        inb = [t for t in turns if cursor <= t["when"] < cursor + step]
        st = _ttfa_stats(inb)
        series.append({"label": _bucket_label(cursor, bucket), "turns": len(inb), "p50": st["p50"], "p95": st["p95"]})
        cursor += step

    by_agent = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for t in turns:
        grouped[t["agent_id"] or "-"].append(t)
    for aid, ts in grouped.items():
        by_agent.append({"agent_id": aid, "name": agents.get(aid, "Unassigned"), "turns": len(ts),
                         "calls": len({t["call_id"] for t in ts}), **_ttfa_stats(ts)})
    by_agent.sort(key=lambda r: (r["p50"] is None, r["p50"] or 0))

    by_config = []
    grouped_cfg: dict[str, list[dict]] = defaultdict(list)
    for t in turns:
        grouped_cfg[t.get("config_key") or "unknown"].append(t)
    for key, ts in grouped_cfg.items():
        ttft = _stats([t.get("ttft_ms") for t in ts if t.get("ttft_ms") is not None])
        by_config.append({
            "config_key": key, "config": configs.get(key, {}), "turns": len(ts),
            "calls": len({t["call_id"] for t in ts}), **_ttfa_stats(ts), "ttft_p50": ttft["p50"],
            "first_seen": min(t["when"] for t in ts).isoformat(), "last_seen": max(t["when"] for t in ts).isoformat(),
        })
    by_config.sort(key=lambda r: r["last_seen"], reverse=True)

    models = []
    grouped_model: dict[str, list[dict]] = defaultdict(list)
    for t in turns:
        model = (configs.get(t.get("config_key") or "", {}) or {}).get("llm_model") or "unknown"
        grouped_model[model].append(t)
    for model, ts in grouped_model.items():
        models.append({
            "model": model, "turns": len(ts),
            "ttft": _stats([t.get("ttft_ms") for t in ts if t.get("ttft_ms") is not None]),
            "tokens_per_second_p50": _percentile([t["tokens_per_second"] for t in ts if t.get("tokens_per_second")], 50)
            if any(t.get("tokens_per_second") for t in ts) else None,
            "ttfa": _ttfa_stats(ts),
        })
    models.sort(key=lambda r: -r["turns"])

    tools = _gateway_tools(db, org, start, end, agent_id) + _worker_tools(turns)
    tools.sort(key=lambda r: (-(r["p95"] or 0), r["name"]))

    slowest = sorted([t for t in turns if t.get("ttfa_ms") is not None], key=lambda t: -t["ttfa_ms"])[:10]
    slowest_out = [{
        "call_id": t["call_id"], "turn": t.get("turn"), "agent": t["agent"], "when": t["when"].isoformat(),
        "ttfa_ms": t["ttfa_ms"], "transcript_delay_ms": t.get("transcript_delay_ms"), "ttft_ms": t.get("ttft_ms"),
        "tts_ttfb_ms": t.get("tts_ttfb_ms"), "tool_ms": t.get("tool_ms"), "caller_said": t.get("caller_said"),
        "config_key": t.get("config_key"), **_engine_fields(t),
    } for t in slowest]

    return {
        "range": range_key,
        "agent_id": agent_id,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "target_ms": TARGET_TTFA_MS,
        "turns": len(turns),
        "calls": len(calls),
        "ttfa": _ttfa_stats(turns),
        "reply": reply,
        "stages": stages,
        "series": series,
        "by_agent": by_agent,
        "by_config": by_config,
        "models": models,
        "tools": tools,
        "slowest": slowest_out,
    }
