"""Test fixtures.

Tests run against an in-memory SQLite database so they need no external services
and run fast in CI. The tenant-isolation logic is database-agnostic (it filters on
``organization_id`` in application code), so SQLite is a valid proving ground.
"""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# The suite must behave the same on every machine: a developer's local apps/api/.env may hold
# LiveKit credentials, but the demo tests assert the "not configured" path. Environment
# variables beat the .env file in pydantic-settings, so blank them before settings load.
for _key in ("APP_LIVEKIT_URL", "APP_LIVEKIT_API_KEY", "APP_LIVEKIT_API_SECRET"):
    os.environ[_key] = ""
# Retrieval quality is measured by scripts/retrieval_bench.py against real providers. The suite
# pins the hashed stand-in: it is deterministic, needs no model on disk, and embeds instantly -
# a real multilingual model would add ~11 s of load and ~13 ms per call to every test that
# touches a knowledge base, and would make assertions depend on model weights.
os.environ["VOICEOPS_EMBED_PROVIDER"] = "mock"

from app.db import Base, get_db  # noqa: E402  (after the environment is pinned)
from app.main import create_app  # noqa: E402


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.state.session_factory = TestingSession  # exposed so tests can inspect audit logs
    from app.ratelimit import (
        demo_call_limiter,
        demo_email_limiter,
        demo_global_call_limiter,
        demo_global_create_limiter,
        demo_ip_limiter,
        login_limiter,
        signup_limiter,
    )

    for limiter in (login_limiter, signup_limiter, demo_ip_limiter, demo_email_limiter, demo_call_limiter,
                    demo_global_create_limiter, demo_global_call_limiter):
        limiter.reset()  # isolate rate-limit state between tests
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def db_session():
    """A standalone SQLite session for repository/unit tests (no HTTP layer)."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def signup(client, email: str, org_name: str) -> dict:
    resp = client.post(
        "/v1/auth/signup",
        json={"email": email, "password": "supersecret123", "organization_name": org_name},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
