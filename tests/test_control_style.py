# SPDX-License-Identifier: GPL-3.0-or-later
"""Tick boxes, radio buttons and switches are easy to see (Dec 14): every
border at least 3:1 against what it sits on, in both themes (WCAG 1.4.11), a
visible ticked state and a keyboard focus ring. Applied in one shared style
(qml/HorizonStyle) so it covers every control in Everstead."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from horizon.theme_manager import ThemeManager

ROOT = Path(__file__).resolve().parent.parent
# Everything a control can sit on.
BACKGROUNDS = ("background", "surface", "surfaceHover", "subtle", "subtleAlt", "panel", "input",
               "rowHover", "rowSelected", "selection")


def luminance(color: str) -> float:
    color = color.lstrip("#")
    channels = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["Light", "Dark"])
@pytest.mark.parametrize("role", ["controlBorder", "controlFill", "focusRing"])
def test_control_colours_stand_out_on_every_background(theme, role):
    colors = ThemeManager.THEMES[theme]
    for background in BACKGROUNDS:
        assert contrast(colors[role], colors[background]) >= 3.0, (theme, role, background)


@pytest.mark.parametrize("theme", ["Light", "Dark"])
def test_the_tick_is_clear_on_the_filled_box(theme):
    colors = ThemeManager.THEMES[theme]
    assert contrast(colors["controlTick"], colors["controlFill"]) >= 4.5


def test_the_shared_style_draws_them(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env

    (tmp_path / "settings").mkdir()
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "control_style_driver.py"),
                             str(tmp_path / "settings")], cwd=ROOT, env=page_env(tmp_path),
                            capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith("STYLE ")]
    assert lines, result.stdout[-1500:] + result.stderr[-1500:]
    report = json.loads(lines[-1][len("STYLE "):])
    assert report["style"] == "HorizonStyle"
    for name, found in report["themes"].items():
        colors = ThemeManager.THEMES[name]
        for control in ("boxOff", "radioOff", "switchOff"):
            drawn = found[control]
            assert drawn["indicator"].startswith("horizon"), (name, control)
            assert drawn["width"] >= 2 and drawn["border"] == colors["controlBorder"].lower()
            for background in BACKGROUNDS:
                assert contrast(drawn["border"], colors[background]) >= 3.0, (name, control, background)
        # Ticked / chosen / on: filled with the strong colour, not just a faint change.
        assert found["boxOn"]["fill"] == colors["controlFill"].lower()
        assert found["switchOn"]["fill"] == colors["controlFill"].lower()
        assert found["radioOn"]["border"] == colors["controlFill"].lower() and found["radioOn"]["dot"]
        # Keyboard focus: a 2 px ring, shown only for keyboard focus.
        assert found["ringBefore"] is False and found["ringOnTab"] is True
        assert found["ring"] == colors["focusRing"].lower() and found["ringWidth"] >= 2
