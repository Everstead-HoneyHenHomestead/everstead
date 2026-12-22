# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead's icon, the system tray and "Start Everstead when I log in"
(docs/design/TRAY_ICON.md).

Pure parts (which panel colour, the autostart file) are tested here; the
window, tray menu, dot and Settings switch run in the real window off-screen
through tests/tray_driver.py, with temporary settings and config folders.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

from horizon.system import autostart, tray
from horizon.system.system_info import distro_from_os_release, parse_desktops, parse_os_release

ROOT = Path(__file__).resolve().parent.parent

# Distro fixtures: /etc/os-release and the desktop each one reports.
DISTROS = {
    "zorin": ('NAME="Zorin OS"\nVERSION="18"\nID=zorin\nID_LIKE="ubuntu debian"\n', "zorin:GNOME"),
    "linuxmint": ('NAME="Linux Mint"\nVERSION="22 (Wilma)"\nID=linuxmint\nID_LIKE="ubuntu debian"\n',
                  "X-Cinnamon"),
    "ubuntu": ('NAME="Ubuntu"\nVERSION="24.04.1 LTS (Noble Numbat)"\nID=ubuntu\nID_LIKE=debian\n',
               "ubuntu:GNOME"),
    "pop": ('NAME="Pop!_OS"\nVERSION="24.04 LTS"\nID=pop\nID_LIKE="ubuntu debian"\n', "COSMIC"),
}


@pytest.mark.parametrize("distro_id, panel, dark, light", [
    ("zorin", "Zorin taskbar", tray.LIGHT_TEXT, tray.DARK_TEXT),        # follows light/dark
    ("linuxmint", "Cinnamon panel", tray.LIGHT_TEXT, tray.LIGHT_TEXT),  # dark panel
    ("ubuntu", "GNOME top bar", tray.LIGHT_TEXT, tray.LIGHT_TEXT),      # dark top bar
    ("pop", "COSMIC panel", tray.LIGHT_TEXT, tray.DARK_TEXT),
])
def test_tray_icon_colour_per_distro(distro_id, panel, dark, light):
    os_release, desktop = DISTROS[distro_id]
    assert distro_from_os_release(parse_os_release(os_release)).id == distro_id
    parse_desktops({"XDG_CURRENT_DESKTOP": desktop})
    found = tray.panel_for({"XDG_CURRENT_DESKTOP": desktop})
    assert found.name == panel
    assert tray.tray_colour(found, "dark") == dark
    assert tray.tray_colour(found, "light") == light


def test_unknown_desktops_keep_the_designed_grey():
    for environ in ({}, {"XDG_CURRENT_DESKTOP": "Hyprland"}, {"XDG_CURRENT_DESKTOP": "XFCE"}):
        panel = tray.panel_for(environ)
        assert tray.tray_colour(panel, "dark") == tray.DESIGN_GREY
    # Zorin with no light/dark preference: the designed grey reads on both.
    assert tray.tray_colour(tray.panel_for({"XDG_CURRENT_DESKTOP": "zorin:GNOME"}), "unknown") == "#bebebe"


def test_scheme_names():
    class Scheme:
        def __init__(self, name):
            self.name = name
    assert tray.scheme_name(Scheme("Dark")) == "dark"
    assert tray.scheme_name(Scheme("Light")) == "light"
    assert tray.scheme_name(Scheme("Unknown")) == "unknown"


def test_icon_files_are_the_designed_ones():
    names = set(os.listdir(tray.ICON_DIR))
    assert "everstead.svg" in names and "everstead-symbolic.svg" in names
    assert {f"everstead-{size}.png" for size in tray.APP_SIZES} <= names
    assert {f"everstead-symbolic-{size}.png" for size in tray.TRAY_SIZES} <= names


# ----------------------------------------------------------------------
# Start Everstead when I log in
# ----------------------------------------------------------------------


def parse_exec(value: str) -> list[str]:
    """Read an Exec value back as the Desktop Entry spec says (for checking)."""
    value = value.replace("\\\\", "\\")                     # string-level escapes first
    arguments, current, quoted, i, started = [], "", False, 0, False
    while i < len(value):
        character = value[i]
        if quoted:
            if character == "\\" and i + 1 < len(value):
                current += value[i + 1]
                i += 2
                continue
            if character == '"':
                quoted = False
            else:
                current += character
        elif character == '"':
            quoted, started = True, True
        elif character == " ":
            if current or started:
                arguments.append(current)
            current, started = "", False
        else:
            current += character
            started = True
        i += 1
    if current or started:
        arguments.append(current)
    return [argument.replace("%%", "%") for argument in arguments]


@pytest.mark.parametrize("command", [
    ["/home/alex/Project-Everstead/.venv/bin/python", "/home/alex/Project-Everstead/main.py", "--tray"],
    ["/home/alex/My Projects/Everstead/.venv/bin/python", "/home/alex/My Projects/Everstead/main.py", "--tray"],
    ['/home/o"brien/$HOME/100%/back\\slash/python', "/x/`tick`/main.py", "--tray"],
])
def test_exec_line_round_trips(command):
    text = autostart.entry_text(command, Path("/icons/horizon.svg"))
    exec_line = next(line for line in text.splitlines() if line.startswith("Exec="))[len("Exec="):]
    assert parse_exec(exec_line) == command


def test_switch_is_off_by_default_and_writes_then_removes_the_entry(tmp_path):
    environ = {"XDG_CONFIG_HOME": str(tmp_path / "config")}
    assert not autostart.is_enabled(environ)
    assert autostart.enable(tray.APP_ICON, environ=environ) == ""
    path = tmp_path / "config" / "autostart" / "everstead.desktop"
    text = path.read_text()
    assert autostart.is_enabled(environ)
    assert text.startswith("[Desktop Entry]\nType=Application\nName=Everstead\n")
    assert "--tray" in text and "X-Everstead-Autostart=true" in text and "Terminal=false" in text
    assert f"Icon={tray.APP_ICON}" in text
    assert re.search(r"^Exec=.*main\.py --tray$", text, re.M)
    assert oct(path.stat().st_mode & 0o777) == "0o644"
    assert autostart.disable(environ) == ""
    assert not path.exists() and not autostart.is_enabled(environ)
    assert autostart.disable(environ) == ""               # already off: fine


def test_default_autostart_folder(monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert autostart.autostart_folder() == Path.home() / ".config" / "autostart"


def test_someone_elses_entry_is_left_alone(tmp_path):
    environ = {"XDG_CONFIG_HOME": str(tmp_path)}
    folder = tmp_path / "autostart"
    folder.mkdir()
    theirs = folder / "everstead.desktop"
    theirs.write_text("[Desktop Entry]\nType=Application\nName=Some other Everstead\nExec=other\n")
    assert not autostart.is_enabled(environ)
    assert "didn't make" in autostart.enable(tray.APP_ICON, environ=environ)
    assert "wasn't made by Everstead" in autostart.disable(environ)
    assert theirs.read_text().endswith("Exec=other\n")


def test_switched_off_in_the_desktops_own_settings(tmp_path):
    environ = {"XDG_CONFIG_HOME": str(tmp_path)}
    autostart.enable(tray.APP_ICON, environ=environ)
    path = autostart.entry_path(environ)
    path.write_text(path.read_text().replace("X-GNOME-Autostart-enabled=true",
                                             "X-GNOME-Autostart-enabled=false"))
    assert not autostart.is_enabled(environ)


def test_entry_follows_horizon_if_it_moves(tmp_path):
    environ = {"XDG_CONFIG_HOME": str(tmp_path)}
    autostart.enable(tray.APP_ICON, ["/old/python", "/old/main.py", "--tray"], environ)
    autostart.refresh(tray.APP_ICON, ["/new/python", "/new/main.py", "--tray"], environ)
    assert "Exec=/new/python /new/main.py --tray" in autostart.entry_path(environ).read_text()
    autostart.disable(environ)
    autostart.refresh(tray.APP_ICON, None, environ)       # off stays off
    assert not autostart.entry_path(environ).exists()


def test_launch_command_uses_this_python_and_main():
    command = autostart.launch_command()
    assert command[0] == sys.executable and command[1].endswith("main.py") and command[2] == "--tray"


def test_nothing_here_uses_the_network_or_runs_commands():
    for path in (ROOT / "horizon/system/tray.py", ROOT / "horizon/system/autostart.py",
                 ROOT / "horizon/tray_service.py"):
        source = path.read_text()
        for word in ("subprocess", "import socket", "urllib", "requests", "QNetwork", "os.system"):
            assert word not in source, f"{path.name}: {word}"


# ----------------------------------------------------------------------
# In the real window (off-screen)
# ----------------------------------------------------------------------


def run_driver(tmp_path, mode, settings=None):
    settings = settings or tmp_path / f"settings-{mode}"
    settings.mkdir(exist_ok=True)
    config = tmp_path / "config"
    config.mkdir(exist_ok=True)
    env = page_env(tmp_path, XDG_CONFIG_HOME=str(config))
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "tray_driver.py"), str(settings), mode],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("TRAY ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("TRAY "):])
    assert not data["errors"], data["errors"]
    assert "ReferenceError" not in result.stderr and "TypeError" not in result.stderr, result.stderr[-2000:]
    return data["steps"], result


@pytest.fixture(scope="module")
def tray_run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    steps, result = run_driver(tmp_path_factory.mktemp("tray"), "tray")
    assert "TRAY-STILL-RUNNING" not in result.stdout          # Quit Everstead quit
    return steps


def test_window_and_tray_icons(tray_run):
    assert tray_run["window icon sizes"] == [16, 22, 24, 32, 48, 64, 128, 256, 512]
    assert tray_run["desktop file name"] == "com.honeyhenhomestead.Everstead"   # matches the menu entry (packaging)
    assert tray_run["plain icon"] == {"corner": "clear", "grey": "#f2f2f2"}       # recoloured
    assert tray_run["dotted icon"] == {"corner": "#e5533d", "grey": "#f2f2f2"}
    assert tray_run["designed grey kept"] == "#bebebe"
    assert tray_run["icons unchanged"]


def test_closing_keeps_horizon_in_the_tray_with_a_one_time_note(tray_run):
    assert tray_run["quit on close"] is False
    assert tray_run["window shown at start"]
    # Dec 9: no note on a test PC (an earlier run had already set the old
    # flag). The note is now inside the window and must be closed first.
    assert tray_run["note open, window still shown"] == {"opened": True, "visible": True}
    assert tray_run["note text"] == ("Everstead will keep running near the clock. "
                                     "Right-click its icon to quit.")
    assert tray_run["hidden after OK"] and tray_run["still running"]
    assert tray_run["second close"] == {"hidden": True, "note": False}
    assert tray_run["seen saved"] and tray_run["desktop balloons"] == []


def test_tray_menu(tray_run):
    assert tray_run["menu"] == ["Open Everstead", "Check my PC", "Explain an error", "Quit Everstead"]
    assert tray_run["check my pc"] == {"visible": True, "page": "healthPage"}
    assert tray_run["explain an error"] == "errorExplainerPage"


def test_attention_dot_follows_health(tray_run):
    assert tray_run["dot on"]["attention"] and tray_run["dot on"]["icon"]["corner"] == "#e5533d"
    # Second line (if this PC has a sensor): "CPU 52 °C – Normal (safe up to 95 °C)".
    assert tray_run["dot on"]["tooltip"].split("\n")[0] == "Everstead: something needs your attention"
    assert tray_run["left click with dot"] == {"visible": True, "page": "healthPage"}
    # The window already open on another page (the 0.6.1 retest): still Health.
    assert tray_run["open on settings"] == {"visible": True, "page": "settingsPage"}
    assert tray_run["left click with dot, open on settings"] == {"visible": True, "page": "healthPage"}
    assert tray_run["menu open with dot, open on settings"] == "healthPage"
    assert not tray_run["dot off"]["attention"] and tray_run["dot off"]["icon"]["corner"] == "clear"
    assert tray_run["left click no dot"] == {"visible": True, "page": "homePage"}


def test_start_at_login_switch(tray_run):
    assert tray_run["switch starts off"]
    assert tray_run["switched on"] == {"checked": True, "file": True}
    assert "main.py --tray" in tray_run["autostart text"]
    assert tray_run["switched off"] == {"checked": False, "file": False}
    assert tray_run["quit button"]


def test_no_tray_says_so_once_and_closing_quits(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    settings = tmp_path / "settings"
    first, _ = run_driver(tmp_path, "notray", settings)
    second, _ = run_driver(tmp_path, "notray", settings)
    for steps in (first, second):
        assert steps["available"] is False and steps["quit on close"] is True
        assert steps["quit after close"] is True
        # Said once: the second start adds nothing new.
        assert steps["no tray note"] == [
            "Your desktop doesn't show tray icons, so closing Everstead's window quits Everstead."]
