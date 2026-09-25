"""Shared test setup for the runtime."""
from __future__ import annotations

import pytest

from voiceops_runtime.conversation import phrases as P


@pytest.fixture(autouse=True)
def _fresh_phrase_rotation():
    """Each test starts where a call starts: with the phrase rotation reset, as the worker does.

    The rotation is module state. Without this, a test's wording depended on which test files ran
    before it - adding tests/test_callbacks.py moved "What day would you prefer?" to "Which day
    suits you?" in tests/test_engine.py.
    """
    P.reset_variation()
    yield
