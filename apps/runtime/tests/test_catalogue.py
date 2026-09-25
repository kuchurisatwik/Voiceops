"""The services list a receptionist reads out: clean, short, once.

SecureShield's stored list was prose cut on commas - "health", "families", "four main insurance
categories: health insurance", "pre" - and it was read aloud verbatim, 21-25 s, twice in one call.
"""
from __future__ import annotations

from voiceops_runtime.conversation.goals import clean_catalogue, workflow_from_config

SECURESHIELD_STORED = ["health", "motor", "travel", "life insurance products to individuals", "families",
                       "four main insurance categories: health insurance", "motor insurance", "travel insurance",
                       "term life insurance", "coverage for hospitalization", "eligible day-care procedures", "pre"]


def test_the_stored_insurer_list_is_cleaned_when_the_config_is_read():
    wf = workflow_from_config({"services": SECURESHIELD_STORED})
    assert wf.services[:4] == ["health insurance", "motor insurance", "travel insurance", "term life insurance"]
    assert not {"families", "pre", "health", "motor"} & set(wf.services)
    assert all(":" not in s for s in wf.services)


def test_times_and_fragments_are_not_services():
    stored = ["general dentistry", "root canal treatment", "dental implants", "braces",
              "ed priority slots between 10 AM", "12 PM on weekdays"]
    assert clean_catalogue(stored) == ["general dentistry", "root canal treatment", "dental implants", "braces"]


def test_a_clean_list_is_left_alone():
    clean = ["root canal", "teeth cleaning", "consultation", "braces", "dental implants"]
    assert clean_catalogue(clean) == clean
