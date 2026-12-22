# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for My Files search skip rules (no display needed)."""

import threading
from pathlib import Path

import pytest

from horizon.file_manager import FileManager


def touch(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def home(tmp_path):
    home = (tmp_path / "home").resolve()
    home.mkdir()
    return home


@pytest.fixture
def manager(home):
    fm = FileManager()
    fm.home = home
    return fm


def found(manager, query):
    result = manager._search(query)
    assert result["ok"]
    return sorted(Path(entry["path"]).relative_to(manager.home).as_posix()
                  for entry in result["results"])


def test_finds_normal_files_and_folders(manager, home):
    touch(home / "Documents/report.txt")
    (home / "Documents/Reports").mkdir()
    assert found(manager, "REPORT") == ["Documents/Reports", "Documents/report.txt"]


@pytest.mark.parametrize("folder", [
    ".git", "node_modules", "__pycache__", "snap",
    "steamapps", "SteamLibrary", "Steam", "Heroic", "Lutris",
    "STEAMAPPS", "steam", "NODE_MODULES",  # names compared case-insensitively
])
def test_excluded_folder_names_are_skipped(manager, home, folder):
    touch(home / "projects" / folder / "match.txt")
    touch(home / "projects/match-ok.txt")
    assert found(manager, "match") == ["projects/match-ok.txt"]


def test_excluded_folder_itself_is_not_a_result(manager, home):
    (home / "node_modules").mkdir()
    assert found(manager, "node") == []


@pytest.mark.parametrize("marker", [
    "pyvenv.cfg", "libraryfolder.vdf", "libraryfolders.vdf",
])
def test_folders_with_marker_files_are_skipped(manager, home, marker):
    touch(home / "anything" / marker)
    touch(home / "anything/lib/match.py")
    touch(home / "Documents/match.doc")
    assert found(manager, "match") == ["Documents/match.doc"]


def test_hidden_files_and_folders_are_skipped(manager, home):
    touch(home / ".config/match.conf")
    touch(home / ".match")
    touch(home / "visible/match")
    assert found(manager, "match") == ["visible/match"]


def test_symlinks_are_not_followed(manager, home, tmp_path):
    outside = tmp_path / "outside"
    touch(outside / "match-secret.txt")
    (home / "link-to-outside").symlink_to(outside, target_is_directory=True)
    (home / "match-link.txt").symlink_to(outside / "match-secret.txt")
    assert found(manager, "match") == []


def test_is_excluded_folder_directly(manager, home):
    (home / "plain").mkdir()
    touch(home / "venv/pyvenv.cfg")
    assert not manager._is_excluded_folder("plain", str(home / "plain"))
    assert manager._is_excluded_folder("venv", str(home / "venv"))
    assert manager._is_excluded_folder("Lutris", str(home / "missing"))


def test_empty_query_returns_nothing(manager, home):
    touch(home / "a.txt")
    result = manager._search("   ")
    assert result["ok"] and result["results"] == []


def test_results_are_capped(manager, home, monkeypatch):
    monkeypatch.setattr(FileManager, "MAX_SEARCH_RESULTS", 5)
    for index in range(20):
        touch(home / f"match{index:02d}.txt")
    result = manager._search("match")
    assert result["truncated"]
    assert len(result["results"]) == 5


def test_cancelled_search_reports_cancelled(manager, home):
    touch(home / "match.txt")
    cancel = threading.Event()
    cancel.set()
    result = manager._search("match", cancel)
    assert result["cancelled"] and result["results"] == []
