# SPDX-License-Identifier: GPL-3.0-or-later
"""Drivers in the real window (tests/drivers_driver.py; Dec 26, 0.6.18):
Home "nvidia" -> Drivers -> the approval card. Pretend ubuntu-drivers; the
card is never approved, so nothing is installed."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("drivers") / "settings"
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "drivers_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report["steps"]


def test_home_nvidia_offers_drivers(run):   # the page is "Drivers & firmware" since 0.6.19
    assert run["home"] == {"intent": "drivers", "button": True}


def test_the_page_names_the_card_and_offers_the_driver(run):
    page = run["page"]
    assert page["page"] == "driversPage"
    assert page["title"] == "An extra driver is recommended"
    assert page["text"].startswith("Your NVIDIA graphics card (GeForce RTX 2060) works better")
    assert page["install"] == "Install the recommended driver…"


def test_the_card_names_the_card_and_says_restore_point_and_internet(run):
    card = run["card"]
    assert card["opened"]
    assert card["title"] == "Make a restore point, then install the recommended drivers"
    assert "your NVIDIA graphics card (GeForce RTX 2060)" in card["what"]
    assert "This uses the internet." in card["notes"]


def test_firmware_part_lists_the_update_and_opens_its_card(run):
    from horizon.firmware_service import CANT_UNDO, KEEP_PLUGGED_IN
    from tests.test_firmware import BIOS_ID

    assert run["firmware"] == {"title": "2 firmware updates are available", "button": "Update this device…"}
    card = run["firmwareCard"]
    assert card["opened"]
    assert card["title"] == "Make a restore point, then update your computer's main firmware (BIOS)"
    assert KEEP_PLUGGED_IN in card["warnings"] and CANT_UNDO in card["warnings"]
    assert card["operation"] == "fwupdmgr update " + BIOS_ID
