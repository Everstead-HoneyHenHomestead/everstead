# SPDX-License-Identifier: GPL-3.0-or-later
"""Right-click → Uninstall is never hidden or greyed out silently, and its
reason line is never drawn on top of it (the I2 tests).

Runs the real window off-screen (tests/app_menu_driver.py) with pretend
PackageKit answers and pretend apps. Nothing is installed or removed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent
REASONS = {
    "Files": "Everstead won't uninstall Files: it's part of your desktop.",
    "Settings": "Everstead won't uninstall Settings: it's part of your desktop.",
    "Browsers": "is a shortcut, not an installed app",
    "Terminal": "Everstead won't uninstall Terminal: the Terminal always stays available.",
}


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "app_menu_driver.py"),
                             str(tmp_path_factory.mktemp("settings"))],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("APPMENU ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("APPMENU "):])
    assert not data["errors"], data["errors"]
    return data


@pytest.fixture(scope="module")
def menu(report):
    return {state["label"]: state for state in report["menu"]}


def test_checking_shows_first(menu):
    state = menu["Calculator at once"]
    assert state["found"] == 1 and state["visible"] and state["height"] > 0
    assert state["text"] == "Checking…" and not state["enabled"]


def test_calculator_can_be_uninstalled(menu):
    state = menu["Calculator"]
    assert state["visible"] and state["enabled"] and state["text"] == "Uninstall…" and state["detail"] == ""


@pytest.mark.parametrize("name", sorted(REASONS))
def test_refusals_are_shown_with_the_reason(menu, name):
    state = menu[name]
    assert state["visible"] and state["height"] > 36            # room for the second line
    assert not state["enabled"] and state["text"] == "Uninstall…"
    assert REASONS[name] in state["detail"]


def test_busy_says_why(menu):
    state = menu["Calculator while busy"]
    assert state["visible"] and not state["enabled"]
    assert state["detail"] == "Please wait: Everstead is finishing another change."


def assert_not_overlapping(sample):
    """The reason line starts below the title line, and the item is tall
    enough to hold both (geometry as drawn)."""
    where = f"{sample['app']} {sample.get('round', '')} {sample['moment']}: {sample}"
    assert not sample.get("missing"), where
    assert sample["title_y"] >= 0, where
    assert sample["item_height"] >= sample["title_y"] + sample["title_height"], where
    if sample["detail_visible"]:
        assert sample["detail_y"] >= sample["title_y"] + sample["title_height"], where
        assert sample["detail_height"] > 0, where
        assert sample["item_height"] >= sample["detail_y"] + sample["detail_height"], where


def test_menu_opened_many_times_never_overlaps(report):
    samples = report["cycles"]
    for name in ("Files", "Settings", "Browsers", "Calculator", "Terminal"):
        assert len({s["round"] for s in samples if s["app"] == name}) >= 10, name
    for sample in samples:
        assert_not_overlapping(sample)


def test_menu_shows_the_right_reason_every_time(report):
    settled = [s for s in report["cycles"] if s["moment"] == "settled"]
    assert len(settled) >= 50
    for sample in settled:
        if sample["app"] == "Calculator":
            assert sample["text"] == "Uninstall…" and not sample["detail_visible"], sample
        else:
            assert sample["detail_visible"] and REASONS[sample["app"]] in sample["detail_text"], sample


def test_details_page_never_overlaps(report):
    samples = report["details"]
    assert len(samples) == 10
    for sample in samples:
        assert_not_overlapping(sample)
        if sample["app"] == "Calculator":
            assert sample["state"] == "ok" and sample["button_text"] == "Uninstall…", sample
        else:
            assert sample["state"] == "refused" and REASONS[sample["app"]] in sample["detail_text"], sample
