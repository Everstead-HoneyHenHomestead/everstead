# SPDX-License-Identifier: GPL-3.0-or-later
"""Pages that scroll (tests/scroll_menu_driver.py; Dec 26, 0.6.20): once
scrolled down, a round button at the bottom right opens "Back to top", "Back"
and "Home"; the Home key goes to the top and Alt+Home goes Home. Runs the real
window off-screen at its smallest size."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("scroll") / "settings"
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "scroll_menu_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=200)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report


def test_hidden_at_the_top_shown_once_scrolled(run):
    steps = run["steps"]
    assert steps["at top"]["scrolls"] and not steps["at top"]["button"]
    assert steps["scrolled"]["button"]


def test_the_menu_has_three_big_plain_items(run):
    assert run["steps"]["menu"] == {"open": True, "items": [["Back to top", True, 48.0], ["Back", True, 48.0],
                                                            ["Home", True, 48.0]]}


def test_back_to_top_and_the_home_key_go_to_the_top(run):
    for step in ("after back to top", "after Home key"):
        assert run["steps"][step]["page"] == "settingsPage" and not run["steps"][step]["button"]


def test_menu_back_and_home(run):
    assert run["steps"]["after menu Back"]["depth"] == 1
    assert run["steps"]["three deep, scrolled"]["depth"] == 3
    assert run["steps"]["after menu Home"]["depth"] == 1


def test_alt_home_goes_home(run):
    assert run["steps"]["after Alt+Home"]["page"] == "homePage"


def test_home_in_a_search_box_stays_in_the_box(run):
    assert run["steps"]["Home in a search box"] == {"cursor": 0, "text": "zzq", "depth": 2}
    assert run["steps"]["Alt+Home from a search box"]["depth"] == 1


def test_never_over_the_page_at_the_smallest_size(run):
    """Scrolled to the bottom: the button sits in the strip kept free below the
    page, inside the window, on every page that scrolls."""
    scrolling = {name: s for name, s in run["pages"].items() if s["scrolls"]}
    assert {"settingsComponent", "healthComponent", "helpComponent", "privacyComponent",
            "devicesComponent", "applicationsComponent"} <= set(scrolling)
    for name, s in scrolling.items():
        assert s["button"] and s["padding"] == 60.0 and s["clear"] and s["inWindow"], name
    for name, s in run["pages"].items():
        if not s["scrolls"]:
            assert not s["button"], name
