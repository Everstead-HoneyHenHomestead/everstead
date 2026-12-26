# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings -> Appearance -> Background in the real window (off-screen,
tests/wallpaper_driver.py; Dec 21, 0.6.4). The desktop is pretend and the
wallpaper is a busy picture made here: never this PC's real setting."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def steps(tmp_path_factory):
    folder = tmp_path_factory.mktemp("wallpaper")
    busy = QImage(320, 200, QImage.Format_RGB32)
    for x in range(320):                         # stripes: a busy picture
        for y in range(200):
            busy.setPixelColor(x, y, QColor("#000000" if (x // 8 + y // 8) % 2 else "#ffcc00"))
    picture = folder / "busy wallpaper.png"
    assert busy.save(str(picture))
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "wallpaper_driver.py"),
                             str(folder / "settings"), str(picture)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    report["picture"] = str(picture)
    return report


def test_scenery_until_a_wallpaper_is_known(steps):
    scenery = steps["steps"]["scenery"]
    assert scenery["source"].endswith("sunrise-countryside.jpg") and scenery["ready"]
    assert scenery["blurred"] is False and scenery["usingWallpaper"] is False


def test_desktop_wallpaper_shows_nearly_clear(steps):
    # Dec 26: "Wallpaper clarity" starts at Clear, a light veil only.
    wallpaper = steps["steps"]["wallpaper"]
    assert wallpaper["usingWallpaper"] is True and wallpaper["ready"]
    assert wallpaper["source"].endswith("/busy wallpaper.png?v=1")
    assert wallpaper["homeTint"] == 0.06
    # Off-screen tests use Qt's software renderer, which can't draw the blur:
    # the picture must still show (the blur is on only with graphics acceleration).
    assert wallpaper["blurred"] is False


def test_settings_offers_both_choices(steps):
    settings = steps["steps"]["settings"]
    assert settings["row_visible"] is True
    assert settings["buttons"] == ["My desktop wallpaper", "Everstead scenery"]
    assert settings["note_visible"] is False


def test_settings_offers_wallpaper_clarity(steps):
    settings = steps["steps"]["settings"]
    assert settings["clarity_row_visible"] is True
    assert settings["clarity_buttons"] == ["Clear", "Balanced", "Soft"]
    assert settings["after_soft"] == {"clarity": "soft", "homeTint": 0.4}


def test_missing_file_falls_back_to_scenery_and_says_why(steps):
    missing = steps["steps"]["missing"]
    assert missing["usingWallpaper"] is False
    assert missing["source"].endswith("sunrise-countryside.jpg") and missing["ready"]
    assert missing["note"].startswith("Your wallpaper's picture file can't be found")
    assert missing["note_visible"] is True


def test_only_reads_the_setting(steps):
    assert {command[0] for command in steps["commands"]} == {"get"}


def test_upgrade_keeps_scenery_and_tips_once(steps):
    upgrade = steps["steps"]["upgrade"]
    assert upgrade["source"] == "scenery"
    assert upgrade["tip_in_notifications"] is True
    assert upgrade["tip_left"] == ""                 # shown once, then gone
