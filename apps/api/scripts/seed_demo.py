r"""Seed a realistic demo tenant so the Voice Operations dashboard is populated.

Creates a known login and inserts ~40 calls across two agents over the last 7
days with a realistic mix of outcomes, durations (~1-4 min), costs (~INR 3.5/min),
and goal results. Run from apps/api with the API's env (SQLite dev db):

    .\.venv\Scripts\python.exe scripts\seed_demo.py

Login afterwards at http://localhost:8000/app  (owner@apexdental.example.com / demodemo123)
"""
import pathlib
import random
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    Agent,
    Call,
    Goal,
    GoalResult,
    Organization,
    OrganizationMember,
    Role,
    User,
)
from app.security import hash_password  # noqa: E402

EMAIL = "owner@apexdental.example.com"
PASSWORD = "demodemo123"
random.seed(7)


def _upsert_owner(db):
    user = db.query(User).filter(User.email == EMAIL).first()
    if user:
        m = db.query(OrganizationMember).filter(OrganizationMember.user_id == user.id).first()
        return m.organization_id
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    org = Organization(name="Apex Dental Clinic")
    db.add(user)
    db.add(org)
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=Role.OWNER.value))
    db.commit()
    return org.id


def main() -> int:
    db = SessionLocal()
    try:
        org = _upsert_owner(db)
        # Fresh agents + goals each run.
        a1 = Agent(organization_id=org, name="Apollo Front Desk", status="active", created_by="seed")
        a2 = Agent(organization_id=org, name="Lead Qualifier", status="active", created_by="seed")
        db.add(a1)
        db.add(a2)
        db.flush()
        goals = {}
        for ag, gname in [(a1, "appointment_booking"), (a1, "faq_resolution"),
                          (a2, "lead_qualification"), (a2, "order_support")]:
            g = Goal(organization_id=org, agent_id=ag.id, name=gname)
            db.add(g)
            db.flush()
            goals[gname] = g

        now = datetime.now(UTC)
        outcomes = (["completed"] * 6 + ["transferred", "failed", "abandoned"])
        goal_names = list(goals.keys())
        for _ in range(40):
            when = now - timedelta(days=random.uniform(0, 6.5), hours=random.uniform(0, 12))
            agent = random.choice([a1, a2])
            status = random.choice(outcomes)
            outcome = {"completed": "handled", "transferred": "cost_guard_transfer",
                       "failed": "error", "abandoned": "caller_hangup"}[status]
            minutes = round(random.uniform(1.0, 4.0), 2)
            duration_ms = int(minutes * 60000)
            cost = round(minutes * random.uniform(3.3, 3.9), 4)  # ~INR 3.5/min
            call = Call(organization_id=org, agent_id=agent.id, direction="inbound",
                        status=status, outcome=outcome, language=random.choice(["en-IN", "hi", "te"]),
                        from_number=f"+9198{random.randint(0, 99999999):08d}",
                        duration_ms=duration_ms, cost_estimate=cost,
                        created_at=when, started_at=when, ended_at=when)
            db.add(call)
            db.flush()
            # Attach a goal result for most completed calls.
            if status == "completed" and random.random() < 0.85:
                gname = random.choice(goal_names)
                if goals[gname].agent_id == agent.id:
                    db.add(GoalResult(organization_id=org, goal_id=goals[gname].id,
                                      call_id=call.id, achieved=random.random() < 0.8))
        db.commit()
        print(f"Seeded demo tenant org={org[:8]} with 40 calls + goals.")
        print(f"Login: {EMAIL} / {PASSWORD}  at http://localhost:8000/app")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
