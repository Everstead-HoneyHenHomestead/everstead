# SPDX-License-Identifier: GPL-3.0-or-later
"""Home and Back stay visible and clickable at the top of every page, also once
the page is scrolled to the bottom (0.6.49 beta feedback). Runs the real window
off-screen (tests/scroll_nav_driver.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    settings = tmp_path_factory.mktemp("settings")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "scroll_nav_driver.py"), str(settings)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("SCROLLNAV ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(line[len("SCROLLNAV "):])
    assert not report.get("errors"), report.get("errors")
    report["pages"]["_quit"] = report["quit"]
    return report["pages"]


def test_home_stays_on_screen_uncovered_and_works_on_every_page(pages):
    assert len(pages) >= 15
    for name, page in pages.items():
        if name == "_quit":
            continue
        assert page["home"], name
        assert page["home"]["onScreen"] and not page["home"]["covered"], (name, page["home"])
        assert page["homeWorked"], name
        if page["back"]:
            assert page["back"]["onScreen"] and not page["back"]["covered"], (name, page["back"])


def test_the_long_pages_really_were_scrolled(pages):
    assert {"settingsComponent", "healthComponent", "privacyComponent", "helpComponent"} <= {
        name for name, page in pages.items() if name != "_quit" and page["scrolledDown"]}


def test_quit_everstead_is_in_the_main_window(pages):
    # 0.6.49: it was only in Settings and the tray menu.
    assert pages["_quit"] == {"visible": True, "text": "Quit Everstead", "calls": True}
