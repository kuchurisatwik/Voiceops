"""Business-outcome analytics for the Overview dashboard (R4/R5).

The Overview answers business questions, not infrastructure ones: how many calls,
how many succeeded, are goals being completed, how much human intervention is
needed, what does it cost, and which agents need attention. Engineering metrics
(TTFA, latency, LLM-skip) stay in the deeper analytics/agent views.

Everything is tenant-scoped and computed over a date range, with a comparison
against the immediately preceding period of equal length for trends.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import Agent, Call, CallEvent, Goal, GoalResult

# Owners read the Overview in Indian time: "busiest hours" are bucketed in IST. A fixed
# offset is exact (IST has no daylight saving) and needs no tz database on the host.
IST = timezone(timedelta(hours=5, minutes=30), name="IST")
# Goal names are free-form configuration; these patterns map them to the two things a
# clinic owner asks about first (bookings and answered questions).
_APPOINTMENT_GOAL = re.compile(r"appointment|booking|\bbook", re.I)
_QUESTION_GOAL = re.compile(r"faq|question|enquir|inquir|information", re.I)
# Tools whose successful run means "a caller is waiting for someone to call back". A lead kept in
# VoiceOps is one too: its success line promises "someone from the team will call you".
_CALLBACK_TOOLS = ("take_message", "request_callback", "callback", "leave_message")
_LEAD_TOOLS = ("create_lead",)

COST_TARGET_INR = 4.0     # preferred per-minute target (ADR-0003)
COST_HARD_LIMIT_INR = 5.0  # never exceed on the fleet average
MIN_BILLABLE_MS = 1000     # ignore sub-second calls when computing cost/min
HEALTH_ATTENTION = 70      # agents below this health score need attention

# Business outcome buckets surfaced in the UI.
OUTCOME_COMPLETED = "Completed"
OUTCOME_TRANSFER = "Human Transfer"
OUTCOME_PARTIAL = "Partial"
# The caller asked for a call back (or accepted one, or was promised one) and none was saved: a
# customer about to be lost, not a "partly handled" call.
OUTCOME_CALLBACK_MISSED = "Callback not saved"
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
    if "callback_not_taken" in outcome:
        return OUTCOME_CALLBACK_MISSED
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


def metered_usage(db: Session, calls: list[Call]) -> dict[str, dict]:
    """call_id -> the runtime's measured usage (from the call.ended event), for calls that have one."""
    ids = [c.id for c in calls]
    if not ids:
        return {}
    out: dict[str, dict] = {}
    rows = (
        db.query(CallEvent.call_id, CallEvent.payload_json)
        .filter(CallEvent.call_id.in_(ids), CallEvent.event_type == "call.ended")
        .order_by(CallEvent.created_at.asc(), CallEvent.id.asc())
        .all()
    )
    for call_id, payload_json in rows:
        if call_id in out:
            continue  # the first call.ended is the authoritative one
        try:
            usage = (json.loads(payload_json or "{}") or {}).get("usage") or {}
        except (TypeError, ValueError):
            usage = {}
        if usage and float(usage.get("telephony_minutes") or 0) > 0:
            out[call_id] = usage
    return out


def _billable_minutes(call: Call, usage: dict | None) -> float:
    """Connected minutes the providers bill: the worker's measurement when it exists.

    The stored duration can span far more than the call (a room reused for several calls, or
    a caller waiting for an agent that never joined), which made cost/min look tiny."""
    if usage and float(usage.get("telephony_minutes") or 0) > 0:
        return float(usage["telephony_minutes"])
    if call.duration_ms and call.duration_ms >= MIN_BILLABLE_MS:
        return call.duration_ms / 60000.0
    return 0.0


def _cost_per_minute(calls: list[Call], usage_by_id: dict[str, dict] | None = None) -> float | None:
    """Cost/min over metered calls (measured minutes) when any exist, else over stored durations."""
    usage_by_id = usage_by_id or {}
    metered = [c for c in calls if c.id in usage_by_id]
    pool = metered or calls
    total_cost = 0.0
    total_minutes = 0.0
    for c in pool:
        minutes = _billable_minutes(c, usage_by_id.get(c.id))
        if minutes > 0:
            total_minutes += minutes
            total_cost += c.cost_estimate or 0.0
    if total_minutes <= 0:
        return None
    return round(total_cost / total_minutes, 2)


def spend_breakdown(db: Session, organization_id: str, calls: list[Call], usage_by_id: dict[str, dict]) -> dict:
    """What a minute costs, by component, over the period's metered calls (priced at today's rates)."""
    from app.cost import ProviderCostCalculator
    from app.pricing_repo import load_pricing
    from app.services.call_service import billable_usage

    metered = [c for c in calls if c.id in usage_by_id]
    minutes = sum(_billable_minutes(c, usage_by_id[c.id]) for c in metered)
    if not metered or minutes <= 0:
        return {"metered_calls": 0, "metered_minutes": 0.0, "unmetered_calls": len(calls), "per_minute": None}
    totals = {"stt_seconds": 0.0, "tts_characters": 0, "llm_input_tokens": 0, "llm_output_tokens": 0,
              "telephony_minutes": 0.0, "infra_minutes": 0.0, "tool_invocations": 0}
    for c in metered:
        acc = billable_usage(usage_by_id[c.id])
        totals["stt_seconds"] += acc.stt_seconds
        totals["tts_characters"] += acc.tts_characters
        totals["llm_input_tokens"] += acc.llm_input_tokens
        totals["llm_output_tokens"] += acc.llm_output_tokens
        totals["telephony_minutes"] += acc.telephony_minutes
        totals["infra_minutes"] += acc.infra_minutes
        totals["tool_invocations"] += acc.tool_invocations
    calc = ProviderCostCalculator(load_pricing(db, organization_id))
    # Reported per service, not as one "speech" bucket: transcription and synthesis are bought
    # separately, priced in different units, and move independently - a chart that merges them
    # cannot answer which one to attack.
    comp = {
        "telephony": calc.telephony_cost(totals["telephony_minutes"]),
        "stt": calc.stt_cost(totals["stt_seconds"]),
        "tts": calc.tts_cost(totals["tts_characters"]),
        "model": calc.llm_input_cost(totals["llm_input_tokens"]) + calc.llm_output_cost(totals["llm_output_tokens"]),
        "tools": calc.tool_cost(totals["tool_invocations"]),
        "platform": calc.infra_cost(totals["infra_minutes"]),
    }
    return {
        "metered_calls": len(metered),
        "metered_minutes": round(minutes, 1),
        "unmetered_calls": len(calls) - len(metered),
        "per_minute": {k: round(v / minutes, 2) for k, v in comp.items()},
        "excluding_telephony_per_minute": round(sum(v for k, v in comp.items() if k != "telephony") / minutes, 2),
    }


def _period_stats(calls: list[Call], goal_completed_ids: set[str], usage_by_id: dict[str, dict] | None = None) -> dict:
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

    cpm = _cost_per_minute(calls, usage_by_id)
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
            "failed": sum(1 for c in inb if classify_outcome(c) in (OUTCOME_FAILED, OUTCOME_ABANDONED,
                                                                        OUTCOME_CALLBACK_MISSED)),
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
            "language": c.language,
            "duration_ms": c.duration_ms,
            "cost": c.cost_estimate if cpm_ok else None,
            "time": _aware(c.created_at).isoformat(),
        })
    return out


def _language_mix(calls: list[Call]) -> list[dict]:
    """Calls per caller language, most common first (owner-facing labels)."""
    counts: dict[str, int] = defaultdict(int)
    for c in calls:
        counts[c.language or "unknown"] += 1
    total = sum(counts.values())
    rows = []
    for code, n in counts.items():
        label = "Not detected" if code == "unknown" else _LANG_NAMES.get(code, code)
        rows.append({"code": code, "label": label, "calls": n,
                     "pct": round(n / total * 100, 1) if total else 0.0})
    rows.sort(key=lambda r: (-r["calls"], r["label"]))
    return rows


def _hourly_profile(calls: list[Call]) -> list[int]:
    """Calls started in each hour of the day (0-23), Indian Standard Time."""
    hours = [0] * 24
    for c in calls:
        hours[_aware(c.started_at or c.created_at).astimezone(IST).hour] += 1
    return hours


def _business_summary(db: Session, org: str, calls: list[Call], goals: list[dict], outcomes: dict) -> dict:
    """The plain-language counts an owner asks about: bookings, questions, callbacks, failures."""
    appt_total = appt_done = q_total = q_done = 0
    for g in goals:
        name = g["name"] or ""
        if _APPOINTMENT_GOAL.search(name):
            appt_total += g["total"]
            appt_done += g["completed"]
        elif _QUESTION_GOAL.search(name):
            q_total += g["total"]
            q_done += g["completed"]
    return {
        "appointments_booked": appt_done,
        "appointments_requested": appt_total,
        "questions_answered": q_done,
        "questions_asked": q_total,
        "callbacks_requested": _callbacks_waiting(db, org, {c.id for c in calls}),
        "callbacks_missed": outcomes.get(OUTCOME_CALLBACK_MISSED, 0),
        "failed_calls": outcomes.get(OUTCOME_FAILED, 0),
        "abandoned_calls": outcomes.get(OUTCOME_ABANDONED, 0),
        "transfers": outcomes.get(OUTCOME_TRANSFER, 0),
    }


def _callbacks_waiting(db: Session, org: str, call_ids: set[str]) -> int:
    """Callers from these calls still waiting for a call back.

    A callback kept on the Requests page waits until the owner marks it done; one sent to the
    business's own system (a webhook) is outside what the console can track, so it counts as taken.
    Counting tool runs alone never went down: a caller called back an hour ago still showed.
    """
    if not call_ids:
        return 0
    from app.models import CustomerRequest, ToolDefinition, ToolExecution
    runs = (
        db.query(ToolExecution.output_json, ToolDefinition.kind, ToolDefinition.name)
        .join(ToolDefinition, ToolDefinition.id == ToolExecution.tool_id)
        .filter(ToolExecution.organization_id == org, ToolExecution.call_id.in_(call_ids),
                ToolExecution.status == "succeeded",
                ToolDefinition.name.in_(_CALLBACK_TOOLS + _LEAD_TOOLS))
        .all()
    )
    # A lead sent to the business's own CRM is the CRM's to follow up, not a waiting callback here.
    elsewhere = sum(1 for _, kind, name in runs if kind != "record" and name not in _LEAD_TOOLS)
    references = {_reference(output) for output, kind, _ in runs if kind == "record"} - {None}
    if not references:
        return elsewhere
    still_open = (
        db.query(CustomerRequest)
        .filter(CustomerRequest.organization_id == org, CustomerRequest.reference.in_(references),
                CustomerRequest.status != "done")
        .count()
    )
    return elsewhere + still_open


def _reference(output_json: str | None) -> str | None:
    try:
        ref = json.loads(output_json or "{}").get("reference")
    except (ValueError, AttributeError):
        return None
    return ref if isinstance(ref, str) and ref else None


def _connected_tools(db: Session, org: str) -> int:
    """Tools the owner connected. A built-in the platform created on first use does not count; the
    same name pointed at the business's own system (or configured differently) does."""
    from app.models import ToolDefinition
    from app.tools.gateway import is_builtin_definition
    rows = db.query(ToolDefinition).filter(ToolDefinition.organization_id == org).all()
    return sum(1 for t in rows if not is_builtin_definition(t))


def _setup_state(db: Session, org: str, agents: dict[str, Agent], all_calls: list[Call]) -> dict:
    """Workspace-level readiness, so the Overview can guide a first-time owner."""
    from app.models import KnowledgeBase, PhoneNumber
    return {
        "agents": len(agents),
        "active_agents": sum(1 for a in agents.values() if (a.status or "").lower() == "active"),
        "has_knowledge": db.query(KnowledgeBase).filter(KnowledgeBase.organization_id == org).count() > 0,
        "has_phone": db.query(PhoneNumber).filter(
            PhoneNumber.organization_id == org, PhoneNumber.agent_id.isnot(None)).count() > 0,
        "has_tools": _connected_tools(db, org) > 0,
        "has_calls": len(all_calls) > 0,
    }


def _plan_summary(db: Session, org: str) -> dict | None:
    """The subscription plan and the minutes used so far in the current billing period."""
    from app import billing
    from app.models import Subscription
    from app.plans import get_plan
    sub = db.query(Subscription).filter(Subscription.organization_id == org).first()
    if sub is None:
        return None
    try:
        plan = get_plan(sub.plan_id)
    except Exception:  # noqa: BLE001 - an unknown plan id must not break the Overview
        plan = None
    if plan is None:
        return None
    try:
        used = billing.current_period_usage(db, org).get("unbilled_minutes")
    except Exception:  # noqa: BLE001 - usage is decorative here
        used = None
    return {"id": sub.plan_id, "name": plan.name, "included_minutes": plan.included_minutes,
            "used_minutes": used}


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

    cur_usage = metered_usage(db, cur_calls)
    cur = _period_stats(cur_calls, cur_goal_ids, cur_usage)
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

    cost = {
        "total_inr": cur["total_cost_inr"],
        "avg_cost_per_minute": cur["avg_cost_per_minute"],
        "target": COST_TARGET_INR,
        "hard_limit": COST_HARD_LIMIT_INR,
        "status": _cost_status(cur["avg_cost_per_minute"]),
        "cost_per_successful_outcome": cur["cost_per_successful_outcome"],
        "avg_duration_ms": cur["avg_call_duration_ms"],
        # Cost per minute is measured over metered calls only (the runtime's connected minutes);
        # the split says what a minute is made of at today's rates.
        **spend_breakdown(db, organization_id, cur_calls, cur_usage),
    }

    goals = _goal_performance(db, organization_id, {c.id for c in cur_calls})
    return {
        "range": range_key,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "kpis": kpis,
        "cost": cost,
        "success_rate": cur["success_rate"],
        "timeseries": {"buckets": _timeseries(cur_calls, cur_goal_ids, start, end, bucket)},
        "agents": agents,
        "goals": goals,
        "alerts": _alerts(cur, prev, agents),
        "recent_calls": _recent_calls(cur_calls, agents_map, goal_name_by_call),
        "outcomes": cur["outcomes"],
        # Owner-facing additions (Overview redesign): what happened in plain terms,
        # who called in which language and when, whether the workspace is set up, the plan.
        "business": _business_summary(db, organization_id, cur_calls, goals, cur["outcomes"]),
        "languages": _language_mix(cur_calls),
        "hours": _hourly_profile(cur_calls),
        "minutes": round(sum((c.duration_ms or 0) for c in cur_calls) / 60000.0, 1),
        "setup": _setup_state(db, organization_id, agents_map, all_calls),
        "plan": _plan_summary(db, organization_id),
    }


# --- Per-agent summaries + overview (Agents control center) ----------------

_LANG_NAMES = {"te": "Telugu", "hi": "Hindi", "en-IN": "Indian English", "en": "English"}


def _health_score(success_rate: float, goal_rate: float, containment: float, cpm: float | None) -> int:
    """Composite 0-100 health from success, goals, containment and cost (rates 0-1)."""
    if cpm is None or cpm <= COST_HARD_LIMIT_INR:
        cost_ok = 1.0
    else:
        cost_ok = max(0.0, 1 - (cpm - COST_HARD_LIMIT_INR) / COST_HARD_LIMIT_INR)
    return round(100 * (0.4 * success_rate + 0.3 * goal_rate + 0.2 * containment + 0.1 * cost_ok))


def _agent_languages(calls: list[Call]) -> list[str]:
    seen: list[str] = []
    for c in calls:
        if c.language and c.language not in seen:
            seen.append(c.language)
    return [_LANG_NAMES.get(code, code) for code in seen]


def _agent_phone(db: Session, org: str, agent_id: str) -> str | None:
    from app.models import PhoneNumber
    num = (
        db.query(PhoneNumber)
        .filter(PhoneNumber.organization_id == org, PhoneNumber.agent_id == agent_id)
        .first()
    )
    return num.number if num else None


def _readiness(db: Session, org: str, agent: Agent, calls: list[Call], goals_count: int) -> dict:
    from app.models import KnowledgeBase, PhoneNumber
    has_kb = db.query(KnowledgeBase).filter(KnowledgeBase.organization_id == org).count() > 0
    has_tool = _connected_tools(db, org) > 0
    has_phone = db.query(PhoneNumber).filter(
        PhoneNumber.organization_id == org, PhoneNumber.agent_id == agent.id).count() > 0
    has_success = any(classify_outcome(c) == OUTCOME_COMPLETED for c in calls)
    items = [
        {"key": "business", "label": "Business configured", "done": bool(agent.description)},
        {"key": "goals", "label": "Goals defined", "done": goals_count > 0},
        {"key": "knowledge", "label": "Knowledge connected", "done": has_kb},
        {"key": "tools", "label": "Tools connected", "done": has_tool},
        {"key": "phone", "label": "Phone number assigned", "done": has_phone},
        {"key": "test", "label": "Successful test call", "done": has_success},
    ]
    completed = sum(1 for i in items if i["done"])
    # "Ready to deploy" needs everything configured except the first live call.
    ready = all(i["done"] for i in items if i["key"] != "test")
    return {"items": items, "completed": completed, "total": len(items), "ready": ready}


def _display_status(agent: Agent, needs_attention: bool, ready: bool) -> str:
    base = (agent.status or "draft").lower()
    if base == "active":
        return "needs_attention" if needs_attention else "active"
    if base == "paused":
        return "paused"
    return "ready" if ready else "draft"


def _agent_metrics(calls: list[Call], goal_ids: set[str]) -> dict:
    stats = _period_stats(calls, goal_ids)
    success_rate = (stats["successful_calls"] / stats["calls_handled"]) if stats["calls_handled"] else 0.0
    goal_rate = stats["goal_completion_rate"] / 100
    containment = stats["containment_rate"] / 100
    cpm = stats["avg_cost_per_minute"]
    health = _health_score(success_rate, goal_rate, containment, cpm)
    # An agent that has not taken a call yet has nothing to review; only judge real traffic.
    needs = stats["calls_handled"] > 0 and (
        health < HEALTH_ATTENTION or (cpm is not None and cpm > COST_HARD_LIMIT_INR))
    return {**stats, "health": health, "needs_attention": needs}


def _attention_reason(m: dict) -> str | None:
    """A single concise reason an agent needs attention (for the list card)."""
    if m["calls_handled"] == 0:
        return None
    cpm = m["avg_cost_per_minute"]
    if cpm is not None and cpm > COST_HARD_LIMIT_INR:
        return "Cost above target"
    if m["goal_completion_rate"] < 60:
        return "Goal completion dropped"
    if m["containment_rate"] < 70:
        return "Human transfers increased"
    if m["health"] < HEALTH_ATTENTION:
        return "Performance needs review"
    return None


def _agent_issues(agent_id: str, m: dict) -> list[dict]:
    issues = []
    if m["calls_handled"] == 0:
        return issues
    cpm = m["avg_cost_per_minute"]
    if cpm is not None and cpm > COST_HARD_LIMIT_INR:
        issues.append({"severity": "high", "title": f"Cost increased to INR {cpm}/min",
                       "detail": "Above the INR 5/min limit.",
                       "action": {"label": "Review Cost", "href": "#/agents/" + agent_id + "/calls"}})
    if m["goal_completion_rate"] < 60:
        issues.append({"severity": "high", "title": f"Goal completion low at {m['goal_completion_rate']}%",
                       "detail": "Review failed calls to find where goals break down.",
                       "action": {"label": "Review Calls", "href": "#/agents/" + agent_id + "/calls"}})
    if m["containment_rate"] < 70:
        issues.append({"severity": "medium", "title": "Human transfers are high",
                       "detail": "Knowledge gaps may be causing escalations.",
                       "action": {"label": "Update Knowledge", "href": "#/knowledge"}})
    return issues


def _agent_call_scope(db: Session, org: str, agent_id: str, start, end):
    calls = [c for c in db.query(Call).filter(
        Call.organization_id == org, Call.agent_id == agent_id).all()
        if start <= _aware(c.created_at) < end]
    ids = {c.id for c in calls}
    goal_ids, name_by_call = set(), {}
    if ids:
        results = db.query(GoalResult).filter(
            GoalResult.organization_id == org, GoalResult.call_id.in_(ids)).all()
        goal_names = {g.id: g.name for g in db.query(Goal).filter(Goal.organization_id == org).all()}
        for r in results:
            if r.achieved:
                goal_ids.add(r.call_id)
            name_by_call.setdefault(r.call_id, goal_names.get(r.goal_id, "-"))
    return calls, goal_ids, name_by_call


def agent_summaries(db: Session, org: str, range_key: str = "30d", now=None) -> dict:
    start, end, _ = _resolve_range(range_key, now)
    agents = db.query(Agent).filter(Agent.organization_id == org).all()
    goal_counts = defaultdict(int)
    for g in db.query(Goal).filter(Goal.organization_id == org).all():
        goal_counts[g.agent_id] += 1

    out = []
    counts = {"active": 0, "draft": 0, "needs_attention": 0, "total": len(agents)}
    for a in agents:
        calls, goal_ids, _ = _agent_call_scope(db, org, a.id, start, end)
        m = _agent_metrics(calls, goal_ids)
        readiness = _readiness(db, org, a, calls, goal_counts[a.id])
        status = _display_status(a, m["needs_attention"], readiness["ready"])
        counts[status] = counts.get(status, 0) + 1
        out.append({
            "agent_id": a.id, "name": a.name, "description": a.description,
            "status": status, "raw_status": a.status,
            "languages": _agent_languages(calls),
            "phone_number": _agent_phone(db, org, a.id),
            "calls": m["calls_handled"], "successful_calls": m["successful_calls"],
            "goal_success_rate": m["goal_completion_rate"], "containment_rate": m["containment_rate"],
            "average_duration_ms": m["avg_call_duration_ms"],
            "cost_per_minute": m["avg_cost_per_minute"],
            "cost_per_successful_outcome": m["cost_per_successful_outcome"],
            "health_score": m["health"], "goals_count": goal_counts[a.id],
            "attention_reason": _attention_reason(m) if status == "needs_attention" else None,
            "readiness": {"completed": readiness["completed"], "total": readiness["total"],
                          "ready": readiness["ready"]},
        })
    return {"range": range_key,
            "summary": {"active": counts.get("active", 0), "draft": counts.get("draft", 0),
                        "ready": counts.get("ready", 0), "needs_attention": counts.get("needs_attention", 0),
                        "total": counts["total"]},
            "agents": out}


def agent_overview(db: Session, org: str, agent_id: str, range_key: str = "30d", now=None) -> dict | None:
    agent = db.query(Agent).filter(
        Agent.organization_id == org, Agent.id == agent_id).first()
    if agent is None:
        return None
    start, end, _ = _resolve_range(range_key, now)
    calls, goal_ids, name_by_call = _agent_call_scope(db, org, agent_id, start, end)
    goals_count = db.query(Goal).filter(
        Goal.organization_id == org, Goal.agent_id == agent_id).count()
    m = _agent_metrics(calls, goal_ids)
    readiness = _readiness(db, org, agent, calls, goals_count)
    status = _display_status(agent, m["needs_attention"], readiness["ready"])
    agents_map = {agent.id: agent}
    return {
        "agent_id": agent.id, "name": agent.name, "description": agent.description,
        "status": status, "raw_status": agent.status,
        "languages": _agent_languages(calls), "phone_number": _agent_phone(db, org, agent_id),
        "performance": {
            "calls": m["calls_handled"], "goal_completion_rate": m["goal_completion_rate"],
            "containment_rate": m["containment_rate"], "successful_calls": m["successful_calls"],
            "average_duration_ms": m["avg_call_duration_ms"],
            "cost_per_minute": m["avg_cost_per_minute"],
            "cost_per_successful_outcome": m["cost_per_successful_outcome"],
            "health_score": m["health"],
        },
        "readiness": readiness,
        "goals": _goal_performance(db, org, {c.id for c in calls}),
        "goals_count": goals_count,
        "issues": _agent_issues(agent_id, m),
        "recent_calls": _recent_calls(calls, agents_map, name_by_call),
        "outcomes": m["outcomes"],
    }
