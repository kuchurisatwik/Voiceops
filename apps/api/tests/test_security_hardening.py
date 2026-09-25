"""Tests for the Pre-Phase-1 security hardening controls."""
import time

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models import AuditLog
from app.webhooks import (
    WebhookVerificationError,
    compute_signature,
    verify_webhook,
)
from tests.conftest import auth_header, signup

# --- CR-2: weak-secret startup guard ---------------------------------------

def test_default_secret_rejected_in_production():
    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="insecure-dev-key-change-me")


def test_short_secret_rejected_in_production():
    with pytest.raises(ValidationError):
        Settings(environment="production", secret_key="tooshort")


def test_strong_secret_accepted_in_production():
    # Production must set every signing secret (see test_production_guards.py).
    s = Settings(environment="production", secret_key="x" * 48, internal_event_secret="y" * 48,
                 recording_url_secret="z" * 48)
    assert s.is_production_like is True


def test_default_secret_allowed_in_local():
    s = Settings(environment="local", secret_key="insecure-dev-key-change-me")
    assert s.is_production_like is False


# --- G-4: login brute-force rate limiting ----------------------------------

def test_login_rate_limited_after_repeated_failures(client):
    signup(client, "rl@clinic.example.com", "Clinic")
    codes = []
    for _ in range(7):
        resp = client.post(
            "/v1/auth/login",
            json={"email": "rl@clinic.example.com", "password": "wrongpassword"},
        )
        codes.append(resp.status_code)
    # First 5 attempts are 401 (bad creds); subsequent ones are 429 (rate limited).
    assert codes[:5] == [401] * 5
    assert 429 in codes[5:]


# --- CR-5: append-only audit logging ---------------------------------------

def test_audit_log_written_on_signup_and_login(client):
    signup(client, "audit@clinic.example.com", "Clinic")
    client.post(
        "/v1/auth/login",
        json={"email": "audit@clinic.example.com", "password": "supersecret123"},
    )
    session = client.app.state.session_factory()
    try:
        actions = [row.action for row in session.query(AuditLog).all()]
    finally:
        session.close()
    assert "user.signup" in actions
    assert "user.login" in actions


def test_audit_log_written_on_agent_create(client):
    data = signup(client, "audit2@clinic.example.com", "Clinic")
    client.post(
        "/v1/agents", json={"name": "Front Desk"}, headers=auth_header(data["access_token"])
    )
    session = client.app.state.session_factory()
    try:
        rows = session.query(AuditLog).filter(AuditLog.action == "agent.create").all()
    finally:
        session.close()
    assert len(rows) == 1
    assert rows[0].outcome == "success"
    assert rows[0].organization_id == data["organization_id"]


# --- G-9: security headers --------------------------------------------------

def test_security_headers_present(client):
    resp = client.get("/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" in resp.headers


# --- T-2: webhook signature / timestamp / replay verification ---------------

def test_webhook_valid_signature_passes():
    secret, body, ts = "whsec_test", b'{"event":"call.ended"}', str(int(time.time()))
    sig = compute_signature(secret, ts, body)
    verify_webhook(secret=secret, body=body, signature=sig, timestamp=ts)  # no raise


def test_webhook_tampered_body_fails():
    secret, ts = "whsec_test", str(int(time.time()))
    sig = compute_signature(secret, ts, b'{"event":"call.ended"}')
    with pytest.raises(WebhookVerificationError):
        verify_webhook(secret=secret, body=b'{"event":"tampered"}', signature=sig, timestamp=ts)


def test_webhook_stale_timestamp_fails():
    secret, body = "whsec_test", b"{}"
    old_ts = str(int(time.time()) - 10_000)
    sig = compute_signature(secret, old_ts, body)
    with pytest.raises(WebhookVerificationError):
        verify_webhook(secret=secret, body=body, signature=sig, timestamp=old_ts)


def test_webhook_replay_detected():
    secret, body, ts = "whsec_test", b"{}", str(int(time.time()))
    sig = compute_signature(secret, ts, body)
    seen: set[str] = set()

    def seen_signature(s: str) -> bool:
        if s in seen:
            return True
        seen.add(s)
        return False

    verify_webhook(secret=secret, body=body, signature=sig, timestamp=ts, seen_signature=seen_signature)
    with pytest.raises(WebhookVerificationError):
        verify_webhook(secret=secret, body=body, signature=sig, timestamp=ts, seen_signature=seen_signature)
