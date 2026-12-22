# SPDX-License-Identifier: GPL-3.0-or-later
"""Home's greeting (Dec 21, 0.6.7): time of day plus the account's first name."""

import pytest
from PySide6.QtCore import QCoreApplication

from horizon import greeting as g
from horizon.system import user_account


@pytest.fixture
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.mark.parametrize("hour, words", [
    (0, "Good evening"), (4, "Good evening"), (5, "Good morning"), (11, "Good morning"),
    (12, "Good afternoon"), (17, "Good afternoon"), (18, "Good evening"), (23, "Good evening"),
])
def test_part_of_day(hour, words):
    assert g.greeting_text(hour) == words


def test_with_and_without_a_name():
    assert g.greeting_text(9, "Alex") == "Good morning, Alex"
    assert g.greeting_text(20, "") == "Good evening"


@pytest.mark.parametrize("full, first", [
    ("Alex,,,", "Alex"),                 # Zorin's usual full-name field
    ("Alex J. Rivera,,,", "Alex"),
    ("  Sam  ", "Sam"),
    ("José García", "José"),
    (",,,", ""),                               # no full name: no name at all
    ("", ""),
    (None, None),                              # read from this account (checked below)
])
def test_first_name(full, first):
    if full is None:
        assert isinstance(user_account.first_name(), str)
    else:
        assert user_account.first_name(full) == first


def test_greeting_follows_the_clock(qt_app):
    hour = {"now": 11}
    hello = g.Greeting(name="Sam", hour=lambda: hour["now"])
    assert hello.text == "Good morning, Sam"
    changed = []
    hello.textChanged.connect(lambda: changed.append(hello.text))
    hour["now"] = 12
    hello.refresh()
    assert changed == ["Good afternoon, Sam"]
    hello.refresh()                            # same hour: no change signal
    assert changed == ["Good afternoon, Sam"]
    assert hello.subtitle == "Your computer, made simpler."


def test_no_name_on_the_account(qt_app):
    assert g.Greeting(name="", hour=lambda: 21).text == "Good evening"
