"""Analytics endpoints — tenant-scoped read models over calls + events (R4).

Aggregations for operators: call volume/outcomes, cost per minute vs the ADR-0003
band, routing-strategy distribution (how often the LLM was skipped), and TTFA
latency percentiles. Read-only; Analyst role and above.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.business_metrics import agent_overview, agent_summaries, business_overview
from app.db import get_db
from app.deps import Principal, get_principal
from app.latency_metrics import latency_overview
from app.models import Call, CallEvent

router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


@router.get("/latency")
def latency(
    range: str = Query(default="7d", pattern="^(today|7d|30d)$"),
    agent_id: str | None = Query(default=None, max_length=64),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Response-latency analytics (Performance page): time to first audio vs the 1 s target,
    where the time goes, and results per configuration, agent, model and tool."""
    return latency_overview(db, principal.organization_id, range, agent_id=agent_id)


@router.get("/business")
def business(
    range: str = Query(default="7d", pattern="^(today|7d|30d)$"),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Business-outcome Overview: KPIs, trends, agent health, goals, alerts.

    Answers 'are agents completing business tasks fast and cost-efficiently?'
    Engineering metrics stay in /overview and /routing (deeper analytics views).
    """
    return business_overview(db, principal.organization_id, range)


@router.get("/agents")
def agents_summary(
    range: str = Query(default="30d", pattern="^(today|7d|30d)$"),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Per-agent business summaries for the Agents control center (list page)."""
    return agent_summaries(db, principal.organization_id, range)


@router.get("/agents/{agent_id}")
def agent_detail(
    agent_id: str,
    range: str = Query(default="30d", pattern="^(today|7d|30d)$"),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Full agent overview: performance, goals, recent calls, issues, readiness."""
    data = agent_overview(db, principal.organization_id, agent_id, range)
    if data is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return data


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


@router.get("/overview")
def overview(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    calls = db.query(Call).filter(Call.organization_id == principal.organization_id).all()
    outcomes: dict[str, int] = {}
    total_cost = 0.0
    total_minutes = 0.0
    durations: list[float] = []
    for c in calls:
        key = c.outcome or c.status
        outcomes[key] = outcomes.get(key, 0) + 1
        if c.cost_estimate:
            total_cost += c.cost_estimate
        if c.duration_ms:
            durations.append(c.duration_ms)
            total_minutes += c.duration_ms / 60000.0

    # TTFA from the first-audio events.
    ttfa = [
        e.latency_ms
        for e in db.query(CallEvent).filter(
            CallEvent.organization_id == principal.organization_id,
            CallEvent.event_type == "tts.first_audio",
        ).all()
        if e.latency_ms is not None
    ]

    return {
        "call_count": len(calls),
        "outcomes": outcomes,
        "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
        "total_cost_inr": round(total_cost, 4),
        "avg_cost_per_minute_inr": round(total_cost / total_minutes, 4) if total_minutes else 0.0,
        "ttfa_ms_p50": _percentile(ttfa, 50),
        "ttfa_ms_p95": _percentile(ttfa, 95),
    }


@router.get("/routing")
def routing(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Distribution of per-turn routing strategies and how often the LLM was skipped."""
    events = (
        db.query(CallEvent)
        .filter(
            CallEvent.organization_id == principal.organization_id,
            CallEvent.event_type == "intent.detected",
        )
        .all()
    )
    counts: dict[str, int] = {}
    for e in events:
        try:
            strategy = json.loads(e.payload_json or "{}").get("routing_strategy", "unknown")
        except (ValueError, TypeError):
            strategy = "unknown"
        counts[strategy] = counts.get(strategy, 0) + 1

    total = sum(counts.values())
    llm_turns = counts.get("fast_llm", 0) + counts.get("fallback_llm", 0)
    non_llm = total - llm_turns
    return {
        "total_turns": total,
        "strategy_counts": counts,
        "llm_turns": llm_turns,
        "llm_skipped_turns": non_llm,
        "llm_skip_pct": round(non_llm / total * 100, 1) if total else 0.0,
        "fallback_turns": counts.get("fallback_llm", 0),
    }
