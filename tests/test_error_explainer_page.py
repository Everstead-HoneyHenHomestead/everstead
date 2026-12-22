# SPDX-License-Identifier: GPL-3.0-or-later
"""The Error explainer in the real window (off-screen, tests/error_explainer_driver.py):
Home paste -> explanation, the forum preview and Copy, an unknown message,
"what went wrong?" with Explain, Health's Recent problems and Help's button.
The PC's records and the clipboard are pretend.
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
def run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "error_explainer_driver.py"),
                             str(tmp_path_factory.mktemp("settings"))],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("EXPLAINER ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("EXPLAINER "):])
    assert not data["errors"], data["errors"]
    # Every step waited for the window to be ready, within its time limit.
    assert not data["steps"].get("waited too long"), data["steps"]["waited too long"]
    return data


def test_pasting_an_error_on_home_explains_it(run):
    steps = run["steps"]
    assert steps["hint"] == "This looks like an error message. Press Enter and Everstead explains it."
    assert steps["page after paste"] == "errorExplainerPage" and steps["bar cleared"]
    assert steps["reading"] == {"title": "A Python program is missing a part", "seriousness": "Worth a look"}


def test_copy_for_a_help_forum_shows_then_copies_the_cleaned_text(run):
    preview = run["steps"]["forum dialog"]["preview"]
    assert run["steps"]["forum dialog"]["open"] and run["steps"]["dialog closed"]
    assert preview.startswith("--- Copied from Everstead (personal details removed) ---")
    assert "/home/USER/tools/sync.py" in preview and "alex" not in preview
    assert run["copied"] == [preview]


def test_unknown_message_is_honest(run):
    assert run["steps"]["unknown"] == {"title": "I don't recognise this one", "seriousness": "Not sure"}
    assert run["steps"]["explainer forgot"]           # leaving the page forgets the text


def test_what_went_wrong_lists_and_explains_recent_problems(run):
    steps = run["steps"]
    assert steps["answer list"] and steps["answer buttons"] == 3 and steps["hidden"] == 1
    assert steps["recent titles"] == ["A drive had trouble talking to your PC",
                                      "A USB device didn't connect properly", "Battle.net.exe crashed"]
    assert steps["from answer"] == {"page": "errorExplainerPage", "title": "A drive had trouble talking to your PC",
                                    "seriousness": "Needs attention · 12 messages in the last 24 hours"}


def test_health_and_help_lead_to_it(run):
    steps = run["steps"]
    assert steps["health list"] and steps["health explain button"] and steps["help button"]
    assert steps["from help"] == "errorExplainerPage"
    assert steps["dark reading"] == "Another update is already running"
