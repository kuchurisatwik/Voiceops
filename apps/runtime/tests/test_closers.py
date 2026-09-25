"""A receptionist does not end every sentence the same way.

From a real call, every single answer closed with the same question - in Hindi after the Hindi
answer, in English after the English one - which is what made the caller say it did not sound like
a person. Only a closer that is the LAST thing said is dropped, and only when it carries nothing.
"""
from __future__ import annotations

import pytest

from voiceops_runtime.closers import is_stock_closer

CLOSERS = [
    "Is there anything else I can help with?",
    "Is there anything else?",
    "Can I help you with anything else?",
    "Would you like details on any other products?",
    "Anything else I can do for you?",
    "क्या आप कुछ और जानना चाहते हैं?",
    "क्या मैं आपकी कोई और मदद करूँ?",
    "మీకు ఇంకేమైనా సహాయం కావాలా?",
]

KEEPERS = [
    "Which colour would you like?",                      # the agent needs this answer
    "What day works for you?",
    "May I have your name, please?",
    "The Comfort 3-Seater Sofa costs 32,999 rupees.",
    "आपका नाम क्या है?",
    "Delivery to Hyderabad is 1,499 rupees.",
    # Mentions "else" but is carrying information, not closing.
    "Everything else on that order is already confirmed.",
]


@pytest.mark.parametrize("line", CLOSERS)
def test_the_stock_closer_is_recognised(line):
    assert is_stock_closer(line) is True


@pytest.mark.parametrize("line", KEEPERS)
def test_a_question_the_agent_needs_answered_is_kept(line):
    assert is_stock_closer(line) is False


def test_a_closer_buried_in_a_real_answer_is_not_matched():
    """Only a line that is nothing but the formula counts; this one carries the price."""
    assert is_stock_closer("The sofa is 32,999 rupees. Is there anything else I can help with?") is False


def test_empty_and_oversized_input_is_safe():
    assert is_stock_closer("") is False
    assert is_stock_closer("   ") is False
    assert is_stock_closer("Is there anything else " + "x" * 200) is False
