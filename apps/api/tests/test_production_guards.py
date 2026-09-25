"""Two holes the 2026-09-24 production-readiness audit found, and that must stay closed.

1. The secret that signs the worker's internal calls (bookings, callbacks, knowledge lookups for
   any tenant) defaulted to a published value, and the boot guard checked only APP_SECRET_KEY. A
   deployed API with that default would accept forged tool calls for every business.
2. The rate limits read the client address from X-Forwarded-For, which any caller can set. Our
   own benchmarks bypass the public demo limit that way, so anyone could drain the paid speech
   credits by creating demos from "different" addresses. A global daily cap now bounds it too.
"""
from __future__ import annotations

import ipaddress

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.ratelimit import resolve_client_ip

STRONG = "s" * 48


def _prod(**over) -> Settings:
    values = {"environment": "production", "secret_key": STRONG, "internal_event_secret": STRONG,
              "recording_url_secret": STRONG}
    values.update(over)
    return Settings(**values)


# --- secrets ------------------------------------------------------------------------------------

def test_production_boots_with_every_secret_set():
    assert _prod().is_production_like


@pytest.mark.parametrize("field", ["internal_event_secret", "recording_url_secret"])
def test_a_default_internal_or_recording_secret_refuses_to_boot_in_production(field):
    with pytest.raises(ValidationError):
        _prod(**{field: Settings.model_fields[field].default})


@pytest.mark.parametrize("field", ["internal_event_secret", "recording_url_secret"])
def test_a_short_internal_or_recording_secret_refuses_to_boot_in_production(field):
    with pytest.raises(ValidationError):
        _prod(**{field: "tooshort"})


def test_local_development_keeps_working_on_the_defaults():
    assert not Settings(environment="local").is_production_like


# --- the client address ---------------------------------------------------------------------------

NONE: list = []
LB = [ipaddress.ip_network("10.0.0.0/8")]


def test_a_forwarded_header_from_an_untrusted_peer_is_ignored():
    """The attack: a caller on the internet claims to be someone else."""
    assert resolve_client_ip("198.51.100.7", "203.0.113.9", NONE, trust_local=False) == "198.51.100.7"


def test_a_trusted_load_balancer_passes_the_real_client_through():
    assert resolve_client_ip("10.0.0.5", "203.0.113.9", LB, trust_local=False) == "203.0.113.9"


def test_a_client_cannot_prepend_a_fake_address_behind_a_trusted_proxy():
    """The balancer appends the address it saw; whatever the client wrote before that is not trusted."""
    assert resolve_client_ip("10.0.0.5", "1.2.3.4, 203.0.113.9", LB, trust_local=False) == "203.0.113.9"


def test_a_chain_of_trusted_proxies_is_walked_back_to_the_client():
    assert resolve_client_ip("10.0.0.5", "203.0.113.9, 10.0.0.7", LB, trust_local=False) == "203.0.113.9"


def test_production_does_not_trust_loopback_unless_configured():
    assert resolve_client_ip("127.0.0.1", "203.0.113.9", NONE, trust_local=False) == "127.0.0.1"


def test_local_development_and_tests_trust_the_local_machine():
    """The local benchmarks set the header from 127.0.0.1; tests do it from the test client."""
    assert resolve_client_ip("127.0.0.1", "203.0.113.9", NONE, trust_local=True) == "203.0.113.9"
    assert resolve_client_ip("testclient", "203.0.113.9", NONE, trust_local=True) == "203.0.113.9"


def test_garbage_in_the_header_falls_back_to_the_peer():
    assert resolve_client_ip("10.0.0.5", "not-an-ip", LB, trust_local=False) == "10.0.0.5"


# --- the global demo cap ----------------------------------------------------------------------------

def test_demos_from_many_addresses_still_hit_a_daily_ceiling(client, monkeypatch):
    from app import ratelimit
    from app.stores import make_rate_limiter

    monkeypatch.setattr(ratelimit, "demo_global_create_limiter",
                        make_rate_limiter(None, max_events=3, window_seconds=86400.0))
    payload = {"business_name": "Cap Clinic", "business_information": "We clean teeth. Open 9 to 5."}
    codes = [client.post("/v1/demos", json=payload, headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code
             for i in range(1, 6)]
    assert codes[:3] == [201, 201, 201]
    assert codes[3:] == [429, 429], "rotating addresses must not get past the daily ceiling"
