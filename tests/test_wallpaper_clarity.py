# SPDX-License-Identifier: GPL-3.0-or-later
"""Home over the desktop wallpaper at each "Wallpaper clarity", and fully clear
while "Show off my wallpaper" has faded the tiles (Dec 26, 0.6.13). The
real window off-screen (tests/wallpaper_clarity_driver.py) on a pretend desktop
whose wallpaper is a picture made here."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def shots(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clarity")
    picture = folder / "night sky.png"
    sky = QImage(320, 200, QImage.Format_RGB32)
    sky.fill(QColor("#05070f"))
    assert sky.save(str(picture))
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "wallpaper_clarity_driver.py"),
                             str(folder / "settings"), "", str(picture)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    assert report["has_clarity"] is True
    return {shot["shot"].split("-", 2)[-1]: shot for shot in report["shots"]}


def test_every_shot_is_on_the_wallpaper(shots):
    assert len(shots) == 8
    assert all("night%20sky.png" in s["source"] or "night sky.png" in s["source"] for s in shots.values())


def test_clear_is_nearly_the_real_picture(shots):
    assert shots["light-clear"]["veilOpacity"] == 0.06
    assert shots["dark-clear"]["veilOpacity"] == 0.14
    # No blur at all for Clear, so no blur layer either.
    assert shots["light-clear"]["blurOn"] is False


def test_balanced_and_soft_calm_it_more(shots):
    for theme in ("light", "dark"):
        clear, balanced, soft = (shots[f"{theme}-{c}"]["veilOpacity"] for c in ("clear", "balanced", "soft"))
        assert clear < balanced < soft
    assert shots["light-soft"]["veilOpacity"] == 0.40      # the 0.6.12 look
    assert shots["dark-soft"]["veilOpacity"] == 0.56


def test_show_off_leaves_the_wallpaper_fully_clear(shots):
    assert shots["light-faded"]["veilOpacity"] == 0
    assert shots["dark-faded"]["veilOpacity"] == 0
