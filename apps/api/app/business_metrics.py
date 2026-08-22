"""Business-outcome analytics for the Overview dashboard (R4/R5).

The Overview answers business questions, not infrastructure ones: how many calls,
how many succeeded, are goals being completed, how much human intervention is
needed, what does it cost, and which agents need attention. Engineering metrics
(TTFA, latency, LLM-skip) stay in the deeper analytics/agent views.

Everything is tenant-scoped and computed over a date range, with a comparison
against the immediately preceding period of equal length for trends.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Agent, Call, Goal, GoalResult

COST_TARGET_INR = 4.0     # preferred per-minute target (ADR-0003)
COST_HARD_LIMIT_INR = 5.0  # never exceed on the fleet average
MIN_BILLABLE_MS = 1000     # ignore sub-second calls when computing cost/min
HEALTH_ATTENTION = 70      # agents below this health score need attention

# Business outcome buckets surfaced in the UI.
OUTCOME_COMPLETED = "Completed"
OUTCOME_TRANSFER = "Human Transfer"
OUTCOME_PARTIAL = "Partial"
OUTCOME_FAILED = "Failed"
OUTCOME_ABANDONED = "Abandoned"
OUTCOME_OTHER = "In Progress"


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def classify_outcome(call: Call) -> str:
    """Map a call's status/outcome to a business outcome bucket."""
    status = (call.status or "").lower()
    outcome = (call.outcome or "").lower()
    if status == "transferred" or "transfer" in outcome:
        return OUTCOME_TRANSFER
    if status == "failed" or "fail" in outcome:
        return OUTCOME_FAILED
    if status == "abandoned" or "abandon" in outcome:
        return OUTCOME_ABANDONED
    if "partial" in outcome:
        return OUTCOME_PARTIAL
    if status == "completed":
        return OUTCOME_COMPLETED
    return OUTCOME_OTHER


def _resolve_range(range_key: str, now: datetime | None = None) -> tuple[datetime, datetime, str]:
    """Return (start, end, bucket) for a range key: today | 7d | 30d."""
    now = now or datetime.now(UTC)
    end = now
    if range_key == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, end, "hour"
    if range_key == "30d":
        return now - timedelta(days=30), end, "day"
    # default 7d
    return now - timedelta(days=7), end, "day"


def _cost_per_minute(calls: list[Call]) -> float | None:
    """Cost/min over calls with a valid (>= 1s) duration; None when not meaningful."""
    total_cost = 0.0
    total_minutes = 0.0
    for c in calls:
        if c.duration_ms and c.duration_ms >= MIN_BILLABLE_MS:
            total_minutes += c.duration_ms / 60000.0
            total_cost += c.cost_estimate or 0.0
    if total_minutes <= 0:
        return None
    return round(total_cost / total_minutes, 2)


def _period_stats(calls: list[Call], goal_completed_ids: set[str]) -> dict:
    """Scalar KPIs for a set of calls (used for both current and previous periods)."""
    n = len(calls)
    buckets: dict[str, int] = defaultdict(int)
    total_cost = 0.0
    durations: list[int] = []
    for c in calls:
        buckets[classify_outcome(c)] += 1
        total_cost += c.cost_estimate or 0.0
        if c.duration_ms:
            durations.append(c.duration_ms)

    successful = buckets[OUTCOME_COMPLETED]
    transfers = buckets[OUTCOME_TRANSFER]
    completed_goals = sum(1 for c in calls if c.id in goal_completed_ids)

    cpm = _cost_per_minute(calls)
    return {
        "calls_handled": n,
        "successful_calls": successful,
        "success_rate": round(successful / n * 100, 1) if n else 0.0,
        "transfers": transfers,
        "containment_rate": round((n - transfers) / n * 100, 1) if n else 0.0,
        "goal_completion_rate": round(completed_goals / n * 100, 1) if n else 0.0,
        "avg_cost_per_minute": cpm,
        "cost_per_successful_outcome": round(total_cost / successful, 2) if successful else None,
        "avg_call_duration_ms": round(sum(durations) / len(durations)) if durations else 0,
        "total_cost_inr": round(total_cost, 2),
        "outcomes": dict(buckets),
    }


def _delta_pct(cur, prev) -> float | None:
    if cur is None or prev is None or prev == 0:
        return None
    return round((cur - prev) / prev * 100, 1)


def _kpi(value, prev, invert=False) -> dict:
    """Package a KPI with its previous value and trend direction."""
    d = _delta_pct(value, prev)
    good = None
    if d is not None:
        good = (d < 0) if invert else (d > 0)
    return {"value": value, "prev": prev, "delta_pct": d, "good": good}


def _cost_status(cpm: float | None) -> str:
    if cpm is None:
        return "na"
    if cpm <= COST_TARGET_INR:
        return "below"
    if cpm <= COST_HARD_LIMIT_INR:
        return "warn"
    return "over"


def _bucket_label(dt: datetime, bucket: str) -> str:
    dt = _aware(dt)
    return dt.strftime("%H:00") if bucket == "hour" else dt.strftime("%d %b")


def _timeseries(calls: list[Call], goal_ids: set[str], start: datetime, end: datetime, bucket: str) -> list[dict]:
    """Bucket calls over time into calls/successful/goal/transfers/failed series."""
    step = timedelta(hours=1) if bucket == "hour" else timedelta(days=1)
    slots: list[tuple[datetime, datetime]] = []
    cursor = start
    # Cap the number of buckets so a wide custom range stays readable.
    while cursor < end and len(slots) < 60:
        slots.append((cursor, cursor + step))
        cursor += step
    out = []
    for s, e in slots:
        inb = [c for c in calls if s <= _aware(c.created_at) < e]
        out.append({
            "label": _bucket_label(s, bucket),
            "calls": len(inb),
            "successful": sum(1 for c in inb if classify_outcome(c) == OUTCOME_COMPLETED),
            "goal_completed": sum(1 for c in inb if c.id in goal_ids),
            "transfers": sum(1 for c in inb if classify_outcome(c) == OUTCOME_TRANSFER),
            "failed": sum(1 for c in inb if classify_outcome(c) in (OUTCOME_FAILED, OUTCOME_ABANDONED)),
        })
    return out


def _agent_health(calls: list[Call], goal_ids: set[str], agents: dict[str, Agent]) -> list[dict]:
    by_agent: dict[str, list[Call]] = defaultdict(list)
    for c in calls:
        if c.agent_id:
            by_agent[c.agent_id].append(c)

    rows = []
    for agent_id, group in by_agent.items():
        agent = agents.get(agent_id)
        n = len(group)
        successful = sum(1 for c in group if classify_outcome(c) == OUTCOME_COMPLETED)
        transfers = sum(1 for c in group if classify_outcome(c) == OUTCOME_TRANSFER)
        goals_done = sum(1 for c in group if c.id in goal_ids)
        success_rate = successful / n if n else 0.0
        containment = (n - transfers) / n if n else 0.0
        goal_rate = goals_done / n if n else 0.0
        cpm = _cost_per_minute(group)
        if cpm is None or cpm <= COST_HARD_LIMIT_INR:
            cost_ok = 1.0
        else:
            cost_ok = max(0.0, 1 - (cpm - COST_HARD_LIMIT_INR) / COST_HARD_LIMIT_INR)
        health = round(
            100 * (0.4 * success_rate + 0.3 * goal_rate + 0.2 * containment + 0.1 * cost_ok)
        )
        needs = health < HEALTH_ATTENTION or (cpm is not None and cpm > COST_HARD_LIMIT_INR)
        rows.append({
            "agent_id": agent_id,
            "name": agent.name if agent else agent_id[:8],
            "status": agent.status if agent else "unknown",
            "calls": n,
            "success_rate": round(success_rate * 100, 1),
            "goal_completion": round(goal_rate * 100, 1),
            "containment": round(containment * 100, 1),
            "cost_per_min": cpm,
            "health": health,
            "needs_attention": needs,
        })
    rows.sort(key=lambda r: r["health"])
    return rows


def _goal_performance(db: Session, org: str, call_ids: set[str]) -> list[dict]:
    if not call_ids:
        return []
    results = (
        db.query(GoalResult)
        .filter(GoalResult.organization_id == org, GoalResult.call_id.in_(call_ids))
        .all()
    )
    goals = {g.id: g.name for g in db.query(Goal).filter(Goal.organization_id == org).all()}
    agg: dict[str, dict] = defaultdict(lambda: {"total": 0, "completed": 0})
    for r in results:
        name = goals.get(r.goal_id, "unknown")
        agg[name]["total"] += 1
        if r.achieved:
            agg[name]["completed"] += 1
    out = []
    for name, a in agg.items():
        total = a["total"]
        out.append({
            "name": name,
            "total": total,
            "completed": a["completed"],
            "failed_or_partial": total - a["completed"],
            "completion_rate": round(a["completed"] / total * 100, 1) if total else 0.0,
        })
    out.sort(key=lambda g: g["completion_rate"])
    return out


def _alerts(cur: dict, prev: dict, agents: list[dict]) -> list[dict]:
    """Actionable operational alerts derived from the metrics."""
    alerts = []
    cpm = cur["avg_cost_per_minute"]
    if cpm is not None and cpm > COST_HARD_LIMIT_INR:
        alerts.append({"severity": "high", "title": "Cost per minute over target",
                       "detail": f"Fleet average is INR {cpm}/min, above the INR {COST_HARD_LIMIT_INR} limit.",
                       "action": {"label": "View Calls", "href": "#/calls"}})
    # Goal completion dropped materially vs the previous period.
    d_goal = _delta_pct(cur["goal_completion_rate"], prev["goal_completion_rate"])
    if d_goal is not None and d_goal <= -10:
        alerts.append({"severity": "high", "title": "Goal completion dropped",
                       "detail": f"Down {abs(d_goal)}% vs the previous period.",
                       "action": {"label": "Review Agent", "href": "#/agents"}})
    # Human intervention rising (containment fell).
    d_cont = _delta_pct(cur["containment_rate"], prev["containment_rate"])
    if d_cont is not None and d_cont <= -10:
        alerts.append({"severity": "medium", "title": "Human transfers increased",
                       "detail": "Containment fell — knowledge gaps may be causing escalations.",
                       "action": {"label": "Update Knowledge", "href": "#/knowledge"}})
    for a in agents:
        if a["needs_attention"]:
            detail = (f"Health {a['health']}/100 · success {a['success_rate']}%"
                      f" · containment {a['containment']}%.")
            alerts.append({"severity": "medium",
                           "title": f"Agent needs attention: {a['name']}",
                           "detail": detail,
                           "action": {"label": "Review Agent", "href": "#/agents/" + a["agent_id"]}})
    return alerts


def _recent_calls(calls: list[Call], agents: dict[str, Agent], goal_name_by_call: dict[str, str]) -> list[dict]:
    ordered = sorted(calls, key=lambda c: _aware(c.created_at), reverse=True)[:12]
    out = []
    for c in ordered:
        agent = agents.get(c.agent_id) if c.agent_id else None
        cpm_ok = c.duration_ms and c.duration_ms >= MIN_BILLABLE_MS
        out.append({
            "id": c.id,
            "caller": c.from_number or "unknown",
            "agent": agent.name if agent else "-",
            "goal": goal_name_by_call.get(c.id, "-"),
            "outcome": classify_outcome(c),
            "duration_ms": c.duration_ms,
            "cost": c.cost_estimate if cpm_ok else None,
            "time": _aware(c.created_at).isoformat(),
        })
    return out


def business_overview(db: Session, organization_id: str, range_key: str = "7d",
                      now: datetime | None = None) -> dict:
    """Compose the full business Overview payload for a tenant + range."""
    start, end, bucket = _resolve_range(range_key, now)
    span = end - start
    prev_start, prev_end = start - span, start

    all_calls = db.query(Call).filter(Call.organization_id == organization_id).all()
    cur_calls = [c for c in all_calls if start <= _aware(c.created_at) < end]
    prev_calls = [c for c in all_calls if prev_start <= _aware(c.created_at) < prev_end]

    def goal_completed_ids(calls: list[Call]) -> tuple[set[str], dict[str, str]]:
        ids = {c.id for c in calls}
        if not ids:
            return set(), {}
        results = (
            db.query(GoalResult)
            .filter(GoalResult.organization_id == organization_id, GoalResult.call_id.in_(ids))
            .all()
        )
        goals = {g.id: g.name for g in db.query(Goal).filter(Goal.organization_id == organization_id).all()}
        done, name_by_call = set(), {}
        for r in results:
            if r.achieved:
                done.add(r.call_id)
            name_by_call.setdefault(r.call_id, goals.get(r.goal_id, "-"))
        return done, name_by_call

    cur_goal_ids, goal_name_by_call = goal_completed_ids(cur_calls)
    prev_goal_ids, _ = goal_completed_ids(prev_calls)

    cur = _period_stats(cur_calls, cur_goal_ids)
    prev = _period_stats(prev_calls, prev_goal_ids)

    agents_map = {a.id: a for a in db.query(Agent).filter(Agent.organization_id == organization_id).all()}
    agents = _agent_health(cur_calls, cur_goal_ids, agents_map)
    needing = sum(1 for a in agents if a["needs_attention"])

    kpis = {
        "calls_handled": _kpi(cur["calls_handled"], prev["calls_handled"]),
        "goal_completion_rate": _kpi(cur["goal_completion_rate"], prev["goal_completion_rate"]),
        "containment_rate": _kpi(cur["containment_rate"], prev["containment_rate"]),
        "successful_calls": _kpi(cur["successful_calls"], prev["successful_calls"]),
        "avg_cost_per_minute": {**_kpi(cur["avg_cost_per_minute"], prev["avg_cost_per_minute"], invert=True),
                                 "target": COST_TARGET_INR, "hard_limit": COST_HARD_LIMIT_INR,
                                 "status": _cost_status(cur["avg_cost_per_minute"])},
        "cost_per_successful_outcome": _kpi(
            cur["cost_per_successful_outcome"], prev["cost_per_successful_outcome"], invert=True),
        "avg_call_duration_ms": _kpi(cur["avg_call_duration_ms"], prev["avg_call_duration_ms"]),
        "agents_needing_attention": {"value": needing},
    }

    return {
        "range": range_key,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "kpis": kpis,
        "timeseries": {"buckets": _timeseries(cur_calls, cur_goal_ids, start, end, bucket)},
        "agents": agents,
        "goals": _goal_performance(db, organization_id, {c.id for c in cur_calls}),
        "alerts": _alerts(cur, prev, agents),
        "recent_calls": _recent_calls(cur_calls, agents_map, goal_name_by_call),
        "outcomes": cur["outcomes"],
    }
