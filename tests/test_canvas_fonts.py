"""Home's Canvas-drawn text keeps its own size on any desktop (0.6.10).

Under XFCE on Wayland the desktop names Cantarell as the app font, which Zorin OS
doesn't have. A Canvas given a family it can't find keeps its last font: the
tagline came out at the title's 40 px (huge, clipped) and the greeting at the
Canvas default 10 px (tiny, off-centre). horizon/fonts.py now hands the Canvas
the family that's really installed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

from horizon import fonts
from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QGuiApplication):
        pytest.skip("an earlier test started a non-GUI Qt app; fonts need a GUI one")
    return existing or QGuiApplication([])


def test_a_missing_family_gives_an_installed_one(qt_app):
    family = fonts.canvas_font_family(QFont("No Such Family Everstead", 11))
    assert family and family in QFontDatabase.families()


def test_an_installed_family_is_kept(qt_app):
    installed = QFontDatabase.families()[0]
    assert fonts.canvas_font_family(QFont(installed, 11)) == installed


def run_home(tmp_path_factory, family: str) -> dict:
    pytest.importorskip("PySide6.QtQuick")
    settings = tmp_path_factory.mktemp("settings")
    shots = tmp_path_factory.mktemp("shots")
    env = page_env(tmp_path_factory, XDG_CURRENT_DESKTOP="XFCE")
    env.pop("QT_QPA_PLATFORMTHEME", None)          # as on a desktop that sets none
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "canvas_font_driver.py"),
                             str(settings), str(shots), family],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    line = next((l for l in result.stdout.splitlines() if l.startswith("CANVAS ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("CANVAS "):])
    assert not data["errors"], data["errors"]
    assert all(data["saved"].values()), data["saved"]
    if family and data["asked_installed"]:
        pytest.skip(f"{family} is installed here, so it can't stand in for a missing font")
    return data


@pytest.fixture(scope="module", params=["Cantarell", ""], ids=["xfce-missing-font", "normal"])
def home(request, tmp_path_factory):
    return run_home(tmp_path_factory, request.param)


def test_canvas_gets_an_installed_family(home):
    assert home["canvas_family_installed"], home["canvas_family"]


def test_tagline_stays_small_and_fits(home):
    tagline = home["tagline"]
    assert tagline, "no tagline drawn"
    size = home["tagline_size"]
    assert size * 0.5 <= tagline["h"] <= size * 1.3, tagline     # 14 px text, not the title's 40
    assert tagline["right"] > 0 and tagline["top"] + tagline["h"] < tagline["canvas_h"], tagline


def test_greeting_is_full_size_and_centred(home):
    greeting = home["greeting"]
    assert greeting, "no greeting drawn"
    size = home["greeting_size"]
    assert greeting["h"] >= size * 0.55, greeting                # 30 px text, not 10
    assert abs(greeting["left"] - greeting["right"]) <= 8, greeting   # fills its own box
