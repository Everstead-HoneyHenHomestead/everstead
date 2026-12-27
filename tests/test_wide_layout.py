# SPDX-License-Identifier: GPL-3.0-or-later
"""On wide screens, pages and answers stay at most horizonTheme.contentMaxWidth
wide, centred, so buttons stay near their text (0.6.40)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


def _run(tmp_path_factory, width):
    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env
    root = Path(__file__).resolve().parents[1]
    base = tmp_path_factory.mktemp(f"wide-{width}")
    result = subprocess.run([sys.executable, str(root / "tests" / "wide_layout_driver.py"), str(base / "settings"),
                             str(width)], cwd=root, env=page_env(tmp_path_factory),
                            capture_output=True, text=True, timeout=240)
    lines = [line for line in result.stdout.splitlines() if line.startswith("WIDE ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("WIDE "):])
    assert report["errors"] == []
    return report


@pytest.mark.parametrize("width", [2560, 1920, 1366])
def test_no_card_is_wider_than_the_limit(tmp_path_factory, width):
    report = _run(tmp_path_factory, width)
    assert report["limit"] == 980
    assert len(report["pages"]) == report["page count"] + 1          # + the Home answer
    assert 0 < report["home panel width"] <= 980
    for name, page in report["pages"].items():
        assert page["too wide"] == [], (width, name, page)
        assert page["widest card"] > 0, (width, name)          # each page was really measured


def test_the_limit_is_one_value():
    from horizon.theme_manager import ThemeManager
    assert ThemeManager.CONTENT_MAX_WIDTH == 980
