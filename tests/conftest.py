"""Shared test setup."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_app_catalog(monkeypatch):
    """Home search's "download vlc" never reads this PC's real app catalogs in
    tests (tests/test_install_words.py tests the lookup with pretend output)."""
    from horizon.assistant import install_words
    monkeypatch.setattr(install_words, "find_app", lambda name, *args, **kwargs: None)


@pytest.fixture(autouse=True)
def _no_real_closest_model(monkeypatch):
    """Home search answers with the older word matching in tests, unless a test
    gives it a model (tests/test_closest*.py)."""
    from horizon.assistant import assistant
    monkeypatch.setattr(assistant, "make_closest", lambda service: None)
