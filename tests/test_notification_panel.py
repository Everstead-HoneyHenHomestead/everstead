# SPDX-License-Identifier: GPL-3.0-or-later
"""Notification History never hides a kept warning (0.6.44): failures and
warnings are listed first, and the scroll bar shows when there's more below."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


def test_a_kept_warning_is_at_the_top_and_the_scroll_bar_shows(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env
    root = Path(__file__).resolve().parents[1]
    base = tmp_path_factory.mktemp("panel")
    result = subprocess.run([sys.executable, str(root / "tests" / "notification_panel_driver.py"),
                             str(base / "settings")], cwd=root, env=page_env(tmp_path_factory),
                            capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("PANEL ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("PANEL "):])
    assert report["errors"] == []
    assert report["first"] == "warning"
    assert report["count_text"].endswith(" of 100 saved notifications · 1 needs a look (shown first)")
    assert report["overflow"] is True                  # five long entries don't fit at 768 px high
    assert report["bar_visible"] is True and report["bar_policy"] is True     # ScrollBar.AlwaysOn
