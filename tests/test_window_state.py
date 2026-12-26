# SPDX-License-Identifier: GPL-3.0-or-later
"""How Everstead's window opens (horizon/window_state.py; Dec 26, 0.6.16):
maximised the first time, then as it was left, or always maximised. The real
window is started three times off-screen (tests/window_state_driver.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from horizon.window_state import DEFAULT_SIZE, WindowState
from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def test_the_first_time_it_opens_maximised():
    state = WindowState(FakeSettings())
    assert state.openMode == "asLeft"
    assert state.startMaximised is True
    assert (state.startWidth, state.startHeight) == DEFAULT_SIZE


def test_then_as_it_was_left():
    settings = FakeSettings()
    state = WindowState(settings)
    state.rememberMaximised(False)
    state.rememberSize(1000, 700)
    again = WindowState(settings)
    assert again.startMaximised is False and (again.startWidth, again.startHeight) == (1000, 700)
    again.rememberMaximised(True)
    assert WindowState(settings).startMaximised is True
    # QSettings gives text back from its file.
    assert WindowState(FakeSettings({"window/maximised": "false"})).startMaximised is False


def test_always_maximised_when_chosen():
    settings = FakeSettings({"window/maximised": False})
    state = WindowState(settings)
    assert state.setOpenMode("maximised") is True
    assert WindowState(settings).startMaximised is True
    assert state.setOpenMode("fullscreen") is False and state.openMode == "maximised"
    assert WindowState(FakeSettings({"window/openMode": "odd"})).openMode == "asLeft"


@pytest.mark.parametrize("width, height", [(100, 700), (1000, 50), (99999, 800)])
def test_odd_sizes_are_not_kept(width, height):
    settings = FakeSettings()
    WindowState(settings).rememberSize(width, height)
    assert "window/width" not in settings.values
    stored = WindowState(FakeSettings({"window/width": width, "window/height": height}))
    assert (stored.startWidth, stored.startHeight) == DEFAULT_SIZE
    assert WindowState(FakeSettings({"window/width": "wide"})).startWidth == DEFAULT_SIZE[0]


# The real window -----------------------------------------------------------

def start(folder, tmp_path_factory, action):
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "window_state_driver.py"), str(folder), action],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("window") / "settings"
    first = start(folder, tmp_path_factory, "make-windowed")     # opens, then the user un-maximises
    second = start(folder, tmp_path_factory, "choose-maximised") # opens windowed; Settings: Maximised
    third = start(folder, tmp_path_factory, "look")
    return first, second, third


def test_window_first_run_is_maximised_never_full_screen(runs):
    first = runs[0]
    assert first["opened"] == "maximised"
    assert first["settings_row"] is True and first["buttons"] == ["Maximised", "As I left it"]


def test_window_reopens_as_it_was_left(runs):
    second = runs[1]
    assert second["opened"] == "windowed"
    assert (second["width"], second["height"]) == (1000, 700)


def test_window_always_maximised_when_chosen(runs):
    assert runs[2]["opened"] == "maximised"
    assert runs[2]["mode"] == "maximised"
