"""The business type decides the receptionist's next step: an appointment, or a call from the team.

SecureShield Insurance was set up as a clinic because its notes mention health, hospitals and
"accidental" damage ("dental" matched inside it), so its callers were asked "shall I book an
appointment?".
"""
from __future__ import annotations

from app.role_templates import next_step_for, suggest_pack

INSURER_NOTES = ("SecureShield Insurance offers health, motor, travel and term life insurance. Health plans cover "
                 "hospitalization, day-care procedures and medical conditions. Motor plans cover accidental damage.")


def test_an_insurer_is_a_sales_office_not_a_clinic():
    assert suggest_pack(INSURER_NOTES, name="SecureShield Insurance") == "sales_office"
    assert next_step_for(suggest_pack(INSURER_NOTES, name="SecureShield Insurance")) == "callback"


def test_dental_is_not_found_inside_accidental():
    assert suggest_pack("Covers accidental damage.") != "clinic"


def test_a_dental_clinic_is_still_a_clinic_and_books():
    notes = "We offer general dentistry, root canal treatment and braces. We accept health insurance."
    assert suggest_pack(notes, name="Aarogya Dental Care") == "clinic"
    assert next_step_for("clinic") == "book" and next_step_for(None) == "book"


def test_a_furniture_showroom_is_a_sales_line_not_a_service_centre_or_restaurant():
    notes = "We sell sofas, beds, dining sets and coffee tables. Sofa repairs and hotels supplied."
    pack = suggest_pack(notes, name="UrbanNest Furniture")
    assert pack == "sales_office" and next_step_for(pack) == "callback"


def test_hotel_and_coffee_name_a_restaurant_only_in_its_name():
    assert suggest_pack("South Indian meals and tiffin.", name="Hotel Saravana Bhavan") == "restaurant"
    assert suggest_pack("Coffee tables and hotel furniture.", name="WoodCraft") != "restaurant"


def test_a_word_is_counted_once_not_again_through_a_shorter_one():
    from app.role_templates import _word_hits

    assert _word_hits(["repair", "repairs", "appliance"], "appliance repairs") == 2


def test_a_name_alone_sets_the_next_step_and_nothing_else():
    from app.agent_context import derived_workflow_context

    class _NoKnowledge:        # derived_workflow_context only queries when a knowledge base is given
        pass

    assert derived_workflow_context(_NoKnowledge(), "org", None, "SecureShield Insurance") == {
        "next_step": "callback"}
    assert derived_workflow_context(_NoKnowledge(), "org", None, "Zenith") == {}


def test_a_tenants_lead_goal_keeps_the_callback_next_step():
    from app.agent_context import with_derived_context

    merged = with_derived_context({"goal": "lead_qualification"}, {"next_step": "book", "profile": "p"})
    assert "next_step" not in merged and merged["profile"] == "p"


def test_a_negative_time_to_first_audio_is_not_counted_as_a_fast_turn():
    from app.latency_metrics import _ttfa_stats

    stats = _ttfa_stats([{"ttfa_ms": -13939}, {"ttfa_ms": 900}])
    assert stats["n"] == 1 and stats["p50"] == 900
