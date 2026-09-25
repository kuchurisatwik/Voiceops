"""Who answers a phone call when the dialled-number lookup does not give a clean answer.

A phone call arrives knowing only the number that was dialled; the control plane says which
business owns it. When the lookup could not be made at all, the worker used to answer as its
configured default business - so while the control plane blinked, business B's callers would hear
business A's receptionist, and anything booked went into A's workspace. A caller is better served
by an honest "please call back in a few minutes" than by the wrong business.
"""
from __future__ import annotations

from voiceops_runtime.identity import route_phone_call

ROUTE = {"found": True, "organization_id": "org-b", "agent_id": "agent-b", "knowledge_base_id": "kb-b"}
DEFAULTS = {"env_org": "org-a", "env_agent": "agent-a"}


def test_the_dialled_number_decides_who_answers():
    route = route_phone_call(ROUTE, last_known=None, **DEFAULTS)
    assert (route["organization_id"], route["agent_id"], route["knowledge_base_id"]) == ("org-b", "agent-b", "kb-b")
    assert route["source"] == "number"


def test_an_unreachable_control_plane_uses_the_route_it_last_gave_for_that_number():
    route = route_phone_call(None, last_known=ROUTE, **DEFAULTS)
    assert route["organization_id"] == "org-b" and route["source"] == "number_cached"


def test_an_unreachable_control_plane_never_hands_the_call_to_the_default_business():
    assert route_phone_call(None, last_known=None, **DEFAULTS) is None


def test_a_number_nobody_has_routed_goes_to_the_configured_default():
    """The control plane answered and the number is not routed: the operator's default is a choice."""
    route = route_phone_call({}, last_known=None, **DEFAULTS)
    assert (route["organization_id"], route["agent_id"], route["source"]) == ("org-a", "agent-a", "env")


def test_a_number_nobody_has_routed_with_no_default_is_not_answered_by_a_nameless_agent():
    assert route_phone_call({}, last_known=None, env_org="", env_agent="") is None
    assert route_phone_call({}, last_known=None, env_org="org-a", env_agent="") is None


def test_a_number_that_was_unrouted_since_is_not_answered_from_memory():
    """A route remembered from earlier is for an outage, not for a number the owner has since released."""
    route = route_phone_call({}, last_known=ROUTE, env_org="", env_agent="")
    assert route is None
