# SPDX-License-Identifier: GPL-3.0-or-later
"""Progress for every software change is visible wherever it was started
(a test: uninstalling Photoflare from Applications' right-click menu
showed no text at all, and there was a long gap before the second password).

Runs the real window off-screen (tests/progress_banner_driver.py) with
pretend PackageKit and a pretend restore point. Nothing real is changed.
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


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "progress_banner_driver.py"),
                             str(tmp_path_factory.mktemp("settings"))],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("BANNER ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("BANNER "):])
    assert not data["errors"], data["errors"]
    return {run["label"]: run["samples"] for run in data["runs"]}


def working(samples):
    return [s for s in samples if s["mode"] == "working"]


def steps(samples):
    out = []
    for s in working(samples):
        if not out or out[-1] != s["step"]:
            out.append(s["step"])
    return out


@pytest.mark.parametrize("label,page", [("applications uninstall", "applicationsPage"),
                                        ("details install", "appDetailsPage"),
                                        ("install apps tool", "installAppsPage")])
def test_banner_is_visible_on_the_page_it_was_started_from(runs, label, page):
    samples = runs[label]
    busy = working(samples)
    assert len(busy) >= 5, samples
    for s in busy:
        assert s["page"] == page
        assert s["visible"] and s["height"] > 0 and s["y"] == 0          # at the top of the window
        assert s["stack_y"] == s["height"]                               # the page starts below it
        assert s["title"] and s["step"] and s["bar"]


def test_uninstall_from_applications_shows_every_step(runs):
    samples = runs["applications uninstall"]
    assert all(s["title"] == "Uninstalling Calculator" for s in working(samples))
    shown = steps(samples)
    want = ["Waiting for your password…", "Making a restore point… This can take a minute.",
            "Checking everything is still the same…", "Waiting for your password…", "Removing…"]
    position = 0
    for step in shown:                      # in this order (fast steps may be too quick to see)
        if position < len(want) and step == want[position]:
            position += 1
    assert position == len(want), shown


def test_restore_point_keeps_the_bar_moving(runs):
    restore = [s for s in working(runs["applications uninstall"])
               if s["step"].startswith("Making a restore point")]
    assert restore and all(s["indeterminate"] for s in restore)


def test_cancel_only_while_it_can_still_stop(runs):
    for label in ("applications uninstall", "details install", "install apps tool"):
        busy = working(runs[label])
        assert any(s["cancel"] for s in busy), label                     # while PackageKit allows it
        for s in busy:
            if s["step"].startswith(("Making a restore point", "Removing", "Installing")):
                assert not s["cancel"], s


@pytest.mark.parametrize("label,message", [
    ("applications uninstall", "Calculator was uninstalled."),
    ("details install", "Photoflare is installed. You'll find it in Applications."),
    ("install apps tool", "App catalog tools is installed."),
])
def test_result_is_shown_when_finished(runs, label, message):
    last = runs[label][-1]
    assert last["visible"] and last["mode"] == "result"
    assert last["title"] == "✓  Done" and last["step"] == message
    assert last["close"] and not last["cancel"] and not last["bar"]


def test_details_page_has_no_second_progress_box():
    page = (ROOT / "qml" / "AppDetailsPage.qml").read_text()
    assert "cancelInstallButton" not in page and "softwareService.progressText" not in page
