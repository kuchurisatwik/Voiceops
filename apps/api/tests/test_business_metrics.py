"""Business Overview analytics (KPIs, agent health, goals, alerts)."""
from datetime import UTC, datetime, timedelta

from app.business_metrics import (
    OUTCOME_COMPLETED,
    OUTCOME_TRANSFER,
    business_overview,
    classify_outcome,
)
from app.models import Agent, Call, Goal, GoalResult


class _C:
    def __init__(self, status, outcome=None):
        self.status = status
        self.outcome = outcome


def test_classify_outcome_buckets():
    assert classify_outcome(_C("completed", "handled")) == OUTCOME_COMPLETED
    assert classify_outcome(_C("transferred", "cost_guard_transfer")) == OUTCOME_TRANSFER
    assert classify_outcome(_C("failed")) == "Failed"
    assert classify_outcome(_C("abandoned")) == "Abandoned"
    assert classify_outcome(_C("completed", "partial refund")) == "Partial"


def _mk_call(db, org, agent_id, status, outcome, duration_ms, cost, when):
    c = Call(organization_id=org, agent_id=agent_id, direction="inbound", status=status,
             outcome=outcome, duration_ms=duration_ms, cost_estimate=cost,
             from_number="+9190000", created_at=when, started_at=when, ended_at=when)
    db.add(c)
    db.flush()
    return c


def test_business_overview_kpis_and_cost_guard(db_session):
    org = "orgB"
    now = datetime.now(UTC)
    agent = Agent(organization_id=org, name="Front Desk", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()

    # 3 completed (valid durations) + 1 transferred, all within the last 7 days.
    c1 = _mk_call(db_session, org, agent.id, "completed", "handled", 120000, 7.0, now - timedelta(days=1))
    _mk_call(db_session, org, agent.id, "completed", "handled", 180000, 10.0, now - timedelta(days=2))
    _mk_call(db_session, org, agent.id, "completed", "handled", 60000, 3.5, now - timedelta(days=3))
    _mk_call(db_session, org, agent.id, "transferred", "cost_guard_transfer", 30000, 2.0, now - timedelta(days=1))

    # A goal completed on c1.
    goal = Goal(organization_id=org, agent_id=agent.id, name="book_appointment")
    db_session.add(goal)
    db_session.flush()
    db_session.add(GoalResult(organization_id=org, goal_id=goal.id, call_id=c1.id, achieved=True))
    db_session.commit()

    data = business_overview(db_session, org, "7d", now=now)
    k = data["kpis"]
    assert k["calls_handled"]["value"] == 4
    assert k["successful_calls"]["value"] == 3
    # containment = 3/4 = 75%
    assert k["containment_rate"]["value"] == 75.0
    # cost/min is meaningful (valid durations) and packaged with target + status
    assert k["avg_cost_per_minute"]["value"] is not None
    assert k["avg_cost_per_minute"]["status"] in ("below", "warn", "over")
    assert k["avg_cost_per_minute"]["target"] == 4.0
    # one agent present in health list
    assert len(data["agents"]) == 1
    assert data["agents"][0]["name"] == "Front Desk"
    # goal performance reflects the one completed goal
    assert data["goals"][0]["name"] == "book_appointment"
    assert data["goals"][0]["completion_rate"] == 100.0


def test_cost_per_minute_is_none_for_zero_duration(db_session):
    org = "orgZ"
    now = datetime.now(UTC)
    _mk_call(db_session, org, None, "completed", "handled", 0, 0.0, now - timedelta(hours=1))
    db_session.commit()
    data = business_overview(db_session, org, "today", now=now)
    # No valid duration -> cost/min must be None (UI shows "—"), status "na".
    assert data["kpis"]["avg_cost_per_minute"]["value"] is None
    assert data["kpis"]["avg_cost_per_minute"]["status"] == "na"


def test_alert_when_cost_over_limit(db_session):
    org = "orgHot"
    now = datetime.now(UTC)
    # 1 minute call costing INR 12 -> cost/min 12 > hard limit 5.
    _mk_call(db_session, org, None, "completed", "handled", 60000, 12.0, now - timedelta(hours=1))
    db_session.commit()
    data = business_overview(db_session, org, "today", now=now)
    titles = [a["title"] for a in data["alerts"]]
    assert any("Cost per minute" in t for t in titles)


def test_business_endpoint_is_tenant_scoped(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "biz-a@clinic.example.com", "Biz A")
    resp = client.get("/v1/analytics/business?range=7d", headers=auth_header(a["access_token"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["kpis"]["calls_handled"]["value"] == 0
    assert "timeseries" in body and "agents" in body and "alerts" in body


def test_business_endpoint_rejects_bad_range(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "biz-range@clinic.example.com", "Biz Range")
    resp = client.get("/v1/analytics/business?range=all-time", headers=auth_header(a["access_token"]))
    assert resp.status_code == 422


# --- Per-agent summaries + overview (Agents control center) ----------------

def test_agent_summaries_and_overview(db_session):
    from app.business_metrics import agent_overview, agent_summaries
    org = "orgAg"
    now = datetime.now(UTC)
    agent = Agent(organization_id=org, name="Receptionist", description="Handles clinic calls",
                  status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    goal = Goal(organization_id=org, agent_id=agent.id, name="book_appointment")
    db_session.add(goal)
    db_session.flush()
    c1 = _mk_call(db_session, org, agent.id, "completed", "handled", 120000, 7.0, now - timedelta(days=1))
    _mk_call(db_session, org, agent.id, "completed", "handled", 90000, 5.0, now - timedelta(days=2))
    _mk_call(db_session, org, agent.id, "transferred", "cost_guard_transfer", 60000, 3.0, now - timedelta(days=1))
    db_session.add(GoalResult(organization_id=org, goal_id=goal.id, call_id=c1.id, achieved=True))
    db_session.commit()

    summ = agent_summaries(db_session, org, "30d", now=now)
    assert summ["summary"]["total"] == 1
    row = summ["agents"][0]
    assert row["name"] == "Receptionist"
    assert row["calls"] == 3
    assert row["successful_calls"] == 2
    assert row["containment_rate"] == round(2 / 3 * 100, 1)
    assert row["goals_count"] == 1
    assert 0 <= row["health_score"] <= 100
    assert "readiness" in row

    ov = agent_overview(db_session, org, agent.id, "30d", now=now)
    assert ov["name"] == "Receptionist"
    assert ov["performance"]["calls"] == 3
    assert ov["readiness"]["total"] == 6
    assert any(i["key"] == "goals" and i["done"] for i in ov["readiness"]["items"])
    assert len(ov["recent_calls"]) == 3
    # business outcome present on recent calls
    assert ov["recent_calls"][0]["outcome"] in {"Completed", "Human Transfer", "Failed", "Abandoned", "Partial"}


def test_agent_overview_404_for_unknown(db_session):
    from app.business_metrics import agent_overview
    assert agent_overview(db_session, "orgX", "no-such-agent") is None


def test_agent_endpoints_via_api(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "agctl@clinic.example.com", "Ag Ctl")
    hdr = auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Front Desk", "description": "Reception"},
                      headers=hdr).json()["id"]
    summ = client.get("/v1/analytics/agents", headers=hdr)
    assert summ.status_code == 200
    assert summ.json()["summary"]["total"] == 1
    ov = client.get("/v1/analytics/agents/" + aid, headers=hdr)
    assert ov.status_code == 200
    assert ov.json()["name"] == "Front Desk"
    assert client.get("/v1/analytics/agents/does-not-exist", headers=hdr).status_code == 404
