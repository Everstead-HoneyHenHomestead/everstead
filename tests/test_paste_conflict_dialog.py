# SPDX-License-Identifier: GPL-3.0-or-later
"""Pasting several files whose names are already there (a test: copy
file1-4 into a folder with file1-3). Every question shows Cancel, Replace
and Keep both at full width, plus "Do this for the rest (N more)".

Runs the real window off-screen (tests/paste_conflict_driver.py): normal
size, and a narrow window with large text. Temporary home, pretend Trash.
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


def run_driver(tmp_path_factory, **env_extra):
    pytest.importorskip("PySide6.QtQuick")
    env = page_env(tmp_path_factory, **env_extra)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "paste_conflict_driver.py"),
                             str(tmp_path_factory.mktemp("settings"))],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    line = next((l for l in result.stdout.splitlines() if l.startswith("CONFLICT ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("CONFLICT "):])
    assert not data["errors"], data["errors"]
    return data


@pytest.fixture(scope="module", params=["normal", "narrow, large text"])
def run(request, tmp_path_factory):
    if request.param == "normal":
        return run_driver(tmp_path_factory)
    return run_driver(tmp_path_factory, DRIVER_WIDTH="560", QT_FONT_DPI="150")


def test_every_question_offers_replace_keep_both_and_cancel(run):
    assert len(run["questions"]) == 2
    for question in run["questions"]:
        assert question["open"]
        assert [b["text"] for b in question["buttons"]] == ["Cancel", "Replace", "Keep both"]
        for button in question["buttons"]:
            assert button["visible"] and button["width"] >= button["implicitWidth"] - 0.5 > 0, button
            assert button["x"] >= -0.5 and button["x"] + button["width"] <= button["rootWidth"] + 0.5, button


def test_one_question_per_name_with_do_this_for_the_rest(run):
    first, second = run["questions"]
    assert first["title"] == '"file1.txt" is already here' and first["rest"] == "Do this for the rest (2 more)"
    assert second["title"] == '"file2.txt" is already here' and second["rest"] == "Do this for the rest (1 more)"


def test_answers_are_followed(run):
    assert not run["stillOpen"]
    assert run["trashed"] == ["file1.txt"]            # Replace: the old one went to the Trash
    assert run["result"] == {"file1.txt": "new", "file2 (2).txt": "new", "file2.txt": "old",
                             "file3 (2).txt": "new", "file3.txt": "old", "file4.txt": "new"}
