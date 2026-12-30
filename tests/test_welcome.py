# SPDX-License-Identifier: GPL-3.0-or-later
"""First-run welcome (Dec 14). Settings are always a fresh pretend folder."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from horizon import welcome_service as w

ROOT = Path(__file__).resolve().parent.parent


def settings(tmp_path, values=None):
    store = QSettings(str(tmp_path / "horizon.conf"), QSettings.IniFormat)
    for key, value in (values or {}).items():
        store.setValue(key, value)
    store.sync()
    return store


def test_a_fresh_horizon_shows_the_welcome(tmp_path):
    assert w.start_state(settings(tmp_path)) == w.SHOW


def test_quitting_before_the_welcome_ends_shows_it_again(tmp_path):
    """A new install saves its Background choice at the first start (Dec 21)."""
    assert w.start_state(settings(tmp_path, {"appearance/backgroundSource": "wallpaper"})) == w.SHOW


def test_horizon_used_before_gets_a_note_once(tmp_path):
    store = settings(tmp_path, {"appearance/theme": "dark", "assistant/mode": "simple"})
    assert w.start_state(store) == w.NOTE
    w.WelcomeService(settings=store).noteShown()
    assert w.start_state(store) == w.NONE


def test_finished_or_skipped_is_remembered(tmp_path):
    store = settings(tmp_path)
    service = w.WelcomeService(settings=store)
    assert service.startState == w.SHOW
    service.finish()
    assert w.start_state(store) == w.NONE
    assert store.allKeys() == ["welcome/done"]                    # nothing else written


class Health:
    def __init__(self):
        self.calls = []
        self.results = [
            {"id": "disk_space", "title": "Storage", "status": "attention", "summary": "Getting full."},
            {"id": "updates", "title": "Updates", "status": "attention", "summary": "4 updates are waiting."},
            {"id": "restore_points", "title": "Restore points", "status": "ok", "summary": "Set up."},
            {"id": "memory", "title": "Memory", "status": "problem", "summary": "Almost full."},
            {"id": "battery", "title": "Battery", "status": "attention", "summary": "Worn."},
        ]
        self.overall = "problem"
        self.headline = "2 things need a look."

    def refreshIfStale(self):
        self.calls.append("refreshIfStale")
        return True


class Privacy:
    def __init__(self):
        self.calls = []
        self.status = {"summary": {"state": "suggest", "text": "Looking fine. 2 things you could tighten."}}

    def refresh(self):
        self.calls.append("refresh")


def test_the_summary_reuses_existing_checks_and_changes_nothing(tmp_path):
    health, privacy = Health(), Privacy()
    service = w.WelcomeService(settings=settings(tmp_path), health=health, privacy=privacy,
                               drive_check=lambda: ("busy", "Timeshift is running right now (timeshift-gtk)."))
    service.scan()
    assert health.calls == ["refreshIfStale"] and privacy.calls == ["refresh"]
    cards = {c["id"]: c for c in service.cards}
    assert list(cards) == ["health", "updates", "restore", "privacy"]
    assert cards["health"]["state"] == "problem"
    assert "Storage: Getting full." in cards["health"]["text"] and "Memory: Almost full." in cards["health"]["text"]
    assert "Battery" not in cards["health"]["text"]               # the top 2 only
    assert cards["updates"]["text"] == "4 updates are waiting."
    assert "timeshift-gtk" in cards["restore"]["text"] and cards["restore"]["state"] == "suggest"
    assert cards["privacy"]["page"] == "privacy" and cards["privacy"]["text"].startswith("Looking fine")
    assert service._settings.allKeys() == []                       # the scan writes nothing


def test_before_the_checks_finish_it_says_checking():
    cards = w.summary_cards([], "checking", "", None, None)
    assert [c["text"] for c in cards][1:] == ["Checking…", "Checking…", "Checking…"]


def test_tour_and_detail_levels():
    assert len(w.TOUR) == 5
    assert [m["id"] for m in w.MODES] == ["simple", "preview", "advanced"]
    from horizon.assistant.assistant import MODES
    assert tuple(m["id"] for m in w.MODES) == MODES
    assert "Nothing changes without asking" in [t["title"] for t in w.TOUR]


def test_there_is_no_auto_fix():
    """Dec 14: every change keeps its approval card."""
    from horizon.actions.registry import ACTIONS, Risk
    for action in ACTIONS.values():
        if action.risk is not Risk.NONE or action.needs_admin:
            assert action.needs_card, action.id
    for path in list((ROOT / "qml").glob("*.qml")) + list((ROOT / "horizon").rglob("*.py")):
        assert "Auto-fix minor issues" not in path.read_text(encoding="utf-8"), path


# ----------------------------------------------------------------------
# The real window (tests/welcome_driver.py): fresh, and used before
# ----------------------------------------------------------------------


def drive(tmp_path_factory, existing):
    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env

    base = tmp_path_factory.mktemp("welcome-page")
    folder = base / "settings"
    (folder / "Everstead").mkdir(parents=True)
    if existing:
        (folder / "Everstead" / "Everstead.conf").write_text("[appearance]\ntheme=light\n")
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "welcome_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True,
                            text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("WELCOME ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("WELCOME "):])
    report["conf"] = (folder / "Everstead" / "Everstead.conf").read_text() \
        if (folder / "Everstead" / "Everstead.conf").exists() else ""
    return report


def test_welcome_on_a_fresh_horizon(tmp_path_factory):
    report = drive(tmp_path_factory, existing=False)
    steps = report["steps"]
    assert report["errors"] == []
    assert steps["welcome shown"] is True
    assert steps["cards"] == ["welcomeCard_health", "welcomeCard_privacy", "welcomeCard_restore",
                              "welcomeCard_updates"]
    assert steps["mode after choosing"] == "preview"
    login = steps["login choice"]                                  # off unless picked
    assert login["entry at first"] is False
    assert login["shown"] and login["ticked at first"] is False   # (a stand-in tray if none)
    assert login["after tick"] == [True, True] and login["after untick"] == [False, False]
    assert steps["tour titles"][0] == "Ask in plain words" and len(steps["tour titles"]) == 5
    # Skip is really on screen and on top (not covered) on all 7 screens, and a real
    # mouse click on it works (Dec 14: it was hidden under the notification button).
    assert steps["skip on top"] == [True] * 7
    assert steps["skip text"] == "Skip for now"
    assert steps["tour only shown"] is True and steps["close text"] == "Close the tour"
    assert steps["close on top"] == [True] * 5
    assert steps["closed to home"] is True
    assert steps["changes run"] == []                              # the welcome changed nothing
    assert steps["home after finish"] is True
    assert "done=true" in report["conf"]
    assert steps["modal windows"] == []


def test_welcome_on_horizon_used_before(tmp_path_factory):
    report = drive(tmp_path_factory, existing=True)
    steps = report["steps"]
    assert report["errors"] == []
    assert steps["welcome shown"] is False
    assert any("a short welcome and a quick tour" in n for n in steps["notifications"])
    assert "noteShown=true" in report["conf"] and "done=true" not in report["conf"]


def test_restore_points_and_privacy_are_marked_optional():
    # 0.6.49: they read like a to-do list.
    cards = {c["id"]: c for c in w.summary_cards([], "checking", "", None, None)}
    assert cards["restore"]["optional"] == cards["privacy"]["optional"] == "Optional: nothing here needs doing now."
    assert "optional" not in cards["health"] and "optional" not in cards["updates"]


def test_the_tour_names_the_one_exception():
    step = next(s for s in w.TOUR if s["title"] == "Nothing changes without asking")
    assert "Tracker Shield" in step["text"] and "turns itself off" in step["text"]
