# SPDX-License-Identifier: GPL-3.0-or-later
"""Home's suggestion chips (qml/ChipRows.js, Dec 21, 0.6.6): one centred line
when they fit, otherwise the fewest even rows (3 + 2), never one chip alone.
Run in Qt's own JavaScript engine, as the window runs it."""

from pathlib import Path

import pytest
from PySide6.QtQml import QJSEngine

SCRIPT = (Path(__file__).resolve().parents[1] / "qml" / "ChipRows.js").read_text()
# Today's five chips, measured in the window (14 px text).
WIDTHS = [152, 113, 145, 152, 123]
SPACING = 10
ONE_LINE = sum(WIDTHS) + SPACING * 4          # 725


@pytest.fixture(scope="module")
def js():
    from PySide6.QtCore import QCoreApplication
    js.app = QCoreApplication.instance() or QCoreApplication([])
    engine = QJSEngine()
    result = engine.evaluate(SCRIPT.replace(".pragma library", ""))
    assert not result.isError(), result.toString()

    def call(name, *args):
        value = engine.globalObject().property(name).call([engine.toScriptValue(a) for a in args])
        assert not value.isError(), value.toString()
        return value.toVariant()
    call.engine = engine
    return call


def test_one_line_when_they_fit(js):
    assert js("rows", WIDTHS, ONE_LINE, SPACING) == [[0, 1, 2, 3, 4]]
    assert js("rows", WIDTHS, 1184, SPACING) == [[0, 1, 2, 3, 4]]


def test_too_narrow_gives_three_and_two_not_four_and_one(js):
    assert js("rows", WIDTHS, ONE_LINE - 1, SPACING) == [[0, 1, 2], [3, 4]]
    assert js("rows", WIDTHS, 600, SPACING) == [[0, 1, 2], [3, 4]]


def test_never_a_chip_alone_when_avoidable(js):
    for available in range(300, ONE_LINE + 50, 7):
        rows = js("rows", WIDTHS, available, SPACING)
        sizes = [len(row) for row in rows]
        assert max(sizes) - min(sizes) <= 1, (available, rows)


def test_very_narrow_gives_one_chip_per_row(js):
    assert js("rows", WIDTHS, 100, SPACING) == [[0], [1], [2], [3], [4]]


def test_rows_are_centred(js):
    placed = js("place", WIDTHS, 38, 1000, SPACING, 10)
    assert placed["rows"] == 1 and placed["height"] == 38
    left = placed["spots"][0]["x"]
    right = 1000 - (placed["spots"][4]["x"] + WIDTHS[4])
    assert abs(left - right) <= 1
    two = js("place", WIDTHS, 38, 600, SPACING, 10)
    assert two["rows"] == 2 and two["height"] == 86
    assert [spot["y"] for spot in two["spots"]] == [0, 0, 0, 48, 48]
    second_left = two["spots"][3]["x"]
    second_right = 600 - (two["spots"][4]["x"] + WIDTHS[4])
    assert abs(second_left - second_right) <= 1


def test_no_chips(js):
    assert js("rows", [], 500, SPACING) == []
