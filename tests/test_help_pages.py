# SPDX-License-Identifier: GPL-3.0-or-later
"""Help topics lead to their pages (Dec 22): a topic about something with its own
page, like Tracker Shield, has an "Open …" button beside "Read more", so a
beginner who starts in Help still finds the switch."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from horizon.assistant.assistant import PAGE_TITLES, load_help_topics
from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]

PAGES = {
    "Finding and opening applications": "Open Applications",
    "Working with files and folders": "Open My Files",
    "Checking connected devices": "Open Devices",
    "Changing Everstead's appearance": "Open Settings",
    "Checking your computer's health": "Open Health",
    "Explain an error": "Open Explain an error",
    "Password vault": "Open Passwords",
    "Tracker Shield": "Open Tracker Shield",
}
# Pages only the full build has: their topics get a button there, none here.
FULL_BUILD = {
    "Protected Browser": ("protectedBrowser", "Open Browser settings"),
    "If your PC won't start": ("rescueUsb", "Open Rescue USB"),
}
PAGES.update({title: button for title, (page, button) in FULL_BUILD.items() if page in PAGE_TITLES})


def test_topics_with_a_page_get_its_button():
    topics = {t["title"]: t for t in load_help_topics()}
    for title, button in PAGES.items():
        assert topics[title]["pageTitle"] == button, title
        assert topics[title]["page"] in PAGE_TITLES
    others = [t for title, t in topics.items() if title not in PAGES]
    assert others and all(t["page"] == "" and t["pageTitle"] == "" for t in others)


def test_an_unknown_page_gets_no_button(tmp_path):
    path = tmp_path / "topics.json"
    path.write_text(json.dumps({"topics": [
        {"title": "A", "summary": "s", "details": "d", "page": "noSuchPage"},
        {"title": "B", "summary": "s", "details": "d", "page": "trackerShield"},
    ]}))
    a, b = load_help_topics(path)
    assert (a["page"], a["pageTitle"]) == ("", "")
    assert (b["page"], b["pageTitle"]) == ("trackerShield", "Open Tracker Shield")


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    env = page_env(tmp_path_factory)
    settings = tmp_path_factory.mktemp("settings")
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "help_pages_driver.py"), str(settings)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("HELP ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("HELP "):])
    assert report["errors"] == []
    return report["steps"]


def test_help_leads_to_the_tracker_shield_switch(run):
    assert "Open Tracker Shield" in run["buttons"]           # beside it, without expanding
    assert run["read more"]                                  # next to "Read more" (or "Show less")
    assert run["switch before"] is False
    assert run["switch after"] is True                       # the page with the switch
    assert run["state"] and run["state"][0].startswith("Tracker Shield is")


def test_the_window_sees_every_topics_button(run):
    for title, button in PAGES.items():
        assert run["topic pages"][title] == button, title
