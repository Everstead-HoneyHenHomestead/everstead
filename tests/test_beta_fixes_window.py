# SPDX-License-Identifier: GPL-3.0-or-later
"""The 0.6.49 beta fixes in the real window (off-screen, tests/beta_fixes_driver.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    settings = tmp_path_factory.mktemp("settings")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "beta_fixes_driver.py"), str(settings)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    line = next((l for l in result.stdout.splitlines() if l.startswith("BETAFIXES ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(line[len("BETAFIXES "):])
    assert not report.get("errors"), report.get("errors")
    return report


def test_before_you_uninstall_says_what_was_really_changed(run):
    # Whichever this PC's Tracker Shield is, the text is one of the three plain answers.
    assert run["uninstall"].startswith(("Tracker Shield is off, so Everstead hasn't changed your internet settings.",
                                        "Tracker Shield is on, so Everstead changed how your PC looks up websites.",
                                        "Everstead hasn't changed your internet settings: another blocker",
                                        "Checking Tracker Shield…"))
    assert "never deletes your vault, files or settings" in run["uninstall"]


def test_welcome_marks_restore_points_and_privacy_optional(run):
    assert run["welcomeOptional"] == ["privacy", "restore"]


def test_get_keepassxc_for_autofill_picks_the_system_version_and_says_why(run):
    assert run["details"] == {"chosen": "apt", "note": "Choose apt for Brave autofill."}


def test_health_dismiss_and_bring_back(run):
    assert run["healthBefore"] == {"summary": "1 problem to fix", "dismissUpdates": True, "dismissDrive": False}
    assert run["healthAfter"] == {"summary": "1 problem to fix", "heading": True, "dismissedCard": True}
    assert run["healthRestored"] == {"summary": "1 problem to fix", "dismissedCard": False}


def test_privacy_shows_what_everstead_itself_can_see(run):
    from horizon.system import privacy
    assert run["privacy"] == {"card": True, "intro": privacy.SELF_INTRO, "internet": len(privacy.SELF_INTERNET)}


def test_help_opens_the_guide_and_the_faq(run):
    assert run["guide"] == {"open": 1, "markdown": True, "start": "## Words you'll see\n\n- **Linux** is the ",
                            "search": "getting started with everstead"}
    assert run["faq"]["open"] == 1 and run["faq"]["markdown"] and run["faq"]["search"] == "everstead faq"


def test_the_welcome_ends_with_links_to_them(run):
    assert run["welcomeGuides"] is True
    assert run["afterWelcome"] == {"depth": 2, "topic": "Everstead FAQ"}
