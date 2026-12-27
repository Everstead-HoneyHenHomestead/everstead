# SPDX-License-Identifier: GPL-3.0-or-later
"""Send a big file in the real window (tests/send_file_driver.py; Dec 26,
0.6.20): Home -> the page -> both choices -> "Get LocalSend…" opens Install
apps. Nothing is installed or sent."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    folder = tmp_path_factory.mktemp("sendfile") / "settings"
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "send_file_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=120)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report["steps"]


def test_move_video_asks_which_and_send_opens_the_page(run):
    vague = run["vague"]
    assert vague["intent"] == "transfer_which" and vague["answer"] == "What would you like to do?"
    assert vague["labels"][:2] == ["Send it to another device or person", "Move it to another folder on this PC"]
    assert all(vague["buttons"])
    # Opens at its question, even after a double click or a quick extra click.
    assert run["chosen"] == {"page": "sendFilePage", "where": "", "depth": 2}


def test_home_offers_the_page(run):
    assert run["home"] == {"intent": "send_file", "button": True}
    assert run["page"] == {"page": "sendFilePage", "near": False, "far": False}   # asks first


def test_somewhere_else_offers_warp_and_says_internet_and_restart(run):
    far = run["far"]
    assert far["warp"] == "Get Warp…" and not far["near"]
    assert far["internet"].startswith("This uses the internet.")
    assert far["restart"].startswith("If the transfer is interrupted, it starts again from the beginning.")


def test_same_wifi_offers_localsend_the_phone_link_and_the_firewall_note(run):
    assert run["near"] == {"localsend": "Get LocalSend…", "phone": "Pair your phone first",
                           "phoneText": "Sending to your own phone? Zorin Connect can do it, once you",
                           "firewall": True, "vpn": True,
                           "fallback": "If LocalSend doesn't open, try Zorin Connect (for your phone) or Warp instead.",
                           "far": False}


def test_get_opens_install_apps_on_localsend(run):
    assert run["install"] == {"page": "installAppsPage", "search": "LocalSend"}


def test_going_back_after_installing_shows_open(run):
    assert run["back"] == {"page": "sendFilePage", "localsend": "Open LocalSend"}
