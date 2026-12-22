# SPDX-License-Identifier: GPL-3.0-or-later
""""← Home" goes straight Home from any depth; Drives' "← Back" and Alt+Left go one page.

Runs the real Everstead window off-screen (tests/navigation_driver.py) and
clicks the real buttons with the mouse. Takes about 15 seconds.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent


def test_shared_home_helper_is_used_everywhere():
    qml = ROOT / "qml"
    assert "popToIndex(0)" in (qml / "Navigation.js").read_text()
    for name in ("ApplicationsPage", "HelpPage", "DevicesPage", "MyFilesPage", "HealthPage",
                 "SettingsPage", "DrivesPage", "InstallAppsPage", "AppDetailsPage", "Main"):
        text = (qml / f"{name}.qml").read_text()
        assert "Navigation.goHome(" in text, name
        assert ".pop()" not in text, f"{name} still pops one page directly"


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    settings = tmp_path_factory.mktemp("settings")
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "navigation_driver.py"), str(settings)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    line = next((l for l in result.stdout.splitlines() if l.startswith("NAVIGATION ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(line[len("NAVIGATION "):])
    assert not report.get("errors"), report.get("errors")
    return dict((label, place) for label, place in report["steps"])


def test_home_from_my_files_four_pages_deep(walk):
    assert walk["start"] == {"depth": 1, "page": "homePage"}
    assert walk["my files"] == {"depth": 4, "page": "myFilesPage"}
    assert walk["home button on My Files"] == {"depth": 1, "page": "homePage"}


def test_drives_back_goes_one_page_and_home_goes_home(walk):
    assert walk["drives again"] == {"depth": 3, "page": "drivesPage"}
    assert walk["back button on Drives"] == {"depth": 2, "page": "devicesPage"}
    assert walk["drives a third time"]["depth"] == 3
    assert walk["home button on Drives"] == {"depth": 1, "page": "homePage"}


@pytest.mark.parametrize("component", ["applicationsComponent", "helpComponent", "settingsComponent",
                                       "healthComponent", "devicesComponent", "myFilesComponent"])
def test_every_home_button(walk, component):
    assert walk[f"open {component}"]["depth"] == 2
    assert walk[f"home from {component}"] == {"depth": 1, "page": "homePage"}


def test_install_apps_pages(walk):
    assert walk["install: install apps"] == {"depth": 3, "page": "installAppsPage"}
    assert walk["install: details"] == {"depth": 4, "page": "appDetailsPage"}
    assert walk["install: back"] == {"depth": 3, "page": "installAppsPage"}
    assert walk["install: home"] == {"depth": 1, "page": "homePage"}


def test_alt_left_goes_back_one_page_at_a_time(walk):
    assert walk["alt: drives"] == {"depth": 3, "page": "drivesPage"}
    assert walk["alt+left once"] == {"depth": 2, "page": "devicesPage"}
    assert walk["alt+left twice"] == {"depth": 1, "page": "homePage"}
    assert walk["alt+left on Home"] == {"depth": 1, "page": "homePage"}     # nothing to go back to


def test_alt_left_does_nothing_while_a_dialog_or_menu_is_open(walk):
    assert walk["alt: drives 2"]["depth"] == 3
    assert walk["alt+left in dialog"] == {"depth": 3, "page": "drivesPage"}
    assert walk["alt+left in menu"] == {"depth": 3, "page": "drivesPage"}
    assert walk["alt+left after closing"] == {"depth": 2, "page": "devicesPage"}
    assert walk["home after alt"] == {"depth": 1, "page": "homePage"}


def test_alt_left_is_one_shared_shortcut():
    main = (ROOT / "qml" / "Main.qml").read_text()
    assert main.count('sequences: ["Alt+Left"]') == 1
    assert "Navigation.goBack(stack)" in main
