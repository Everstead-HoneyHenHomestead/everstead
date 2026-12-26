# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix my printer in the real window (tests/printer_fix_driver.py; Dec 26,
0.6.17): Home -> the page -> the approval card -> exactly the known fix, with a
pretend CUPS. Nothing on this computer is checked or changed."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("printer") / "settings"
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "printer_fix_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report["steps"]


def test_home_answer_offers_fix_my_printer(run):
    assert run["home"] == {"intent": "printer_problem", "button": True, "settings_button": True}


def test_the_page_finds_the_lost_printer_and_runs_nothing_yet(run):
    page = run["page"]
    assert page["page"] == "printerFixPage"
    assert page["cards"] == ["printerFinding_driver_missing"]
    assert page["setup_button"] == "Set up Canon D570…"
    assert page["ran_before_card"] == []


def test_the_card_comes_first(run):
    card = run["card"]
    assert card["opened"] and card["title"] == "Set up Canon D570 without a separate driver"
    assert card["risk"] == "Medium risk" and card["ran_before_approve"] == []


def test_approved_it_runs_exactly_the_known_fix(run):
    done = run["done"]
    assert done["ran"] == [
        ["/usr/bin/lpadmin", "-p", "Canon_D570", "-E", "-v", "ipp://Canon%20D570%20(USB)._ipp._tcp.local/",
         "-m", "everywhere"],
        ["/usr/bin/lpoptions", "-d", "Canon_D570"]]
    assert done["message"] == "Canon D570 is set up and is now your main printer. Print a test page to check it."


def test_a_printer_needing_its_makers_driver_offers_the_install_card(run):
    driver = run["driver"]
    assert driver["cards"] == ["printerFinding_needs_driver"]
    assert driver["package"] == "hplip"
    assert driver["button"] == "Install HP's printer driver (HPLIP)…"
