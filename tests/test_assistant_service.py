# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for AssistantService and its helpers (Task C)."""

from __future__ import annotations

import subprocess
import time

import pytest

from PySide6.QtCore import QCoreApplication, QObject, QThreadPool, Signal

from horizon.actions.registry import ACTIONS
from horizon.assistant import assistant as assistant_module
from horizon.assistant.assistant import (
    CHIPS,
    MODES,
    NOT_SURE,
    AssistantService,
    build_answer,
    explain,
    folder_for,
    load_help_topics,
    offered_actions,
    panel_for,
    search_help,
    terminal_command,
)
from horizon.assistant.matcher import Match, Matcher
from horizon.health import checks


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture(scope="module")
def matcher():
    return Matcher()


TOPICS = load_help_topics()


def wait_until(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


# ----------------------------------------------------------------------
# Building answers
# ----------------------------------------------------------------------


def test_confident_answer(matcher):
    answer = build_answer("why is my PC slow", matcher.match("why is my PC slow"), "Zorin OS", TOPICS)
    assert answer["confident"] is True
    assert answer["intentId"] == "pc_slow"
    assert answer["checks"] == ["memory", "cpu_load", "temperatures", "busy_apps", "disk_space"]
    assert answer["answer"].startswith("Let me check the usual causes")
    assert answer["didYouMean"] == ""


def test_not_sure_answer_is_honest(matcher):
    answer = build_answer("order a pizza", matcher.match("order a pizza"), "Zorin OS", TOPICS)
    assert answer["confident"] is False
    assert answer["answer"] == NOT_SURE
    assert answer["checks"] == [] and answer["actions"] == []
    assert [c["label"] for c in answer["chips"]] == [
        "Why is my PC slow?", "Free up space", "Check for problems", "Make a restore point",
        "Explain an error",
    ]


def test_did_you_mean_for_near_misses(matcher):
    match = matcher.match("go back to yesterday")
    assert not match.confident
    answer = build_answer("go back to yesterday", match, "Zorin OS", TOPICS)
    assert answer["didYouMean"] == match.intent.phrases[0]


def test_chips_are_understood(matcher):
    expected = {
        "Why is my PC slow?": "pc_slow",
        "Free up space": "free_space",
        "Check for problems": "check_problems",
        "Make a restore point": "restore_point",
        "Explain an error": "explain_error",
    }
    for chip in CHIPS:
        match = matcher.match(chip["question"])
        assert match.confident and match.intent.id == expected[chip["label"]]


def test_distro_name_is_filled_in(matcher):
    answer = build_answer("what is linux", matcher.match("what is linux"), "Linux Mint", TOPICS)
    assert answer["answer"].startswith("Your computer runs Linux Mint, a free operating system")
    assert "{distro}" not in answer["answer"]


def test_settings_panel_chosen_from_the_question(matcher):
    answer = build_answer("open sound settings", matcher.match("open sound settings"), "x", TOPICS)
    assert answer["panel"] == "sound"
    assert answer["panelTitle"] == "Open Sound settings"
    answer = build_answer("open settings", matcher.match("open settings"), "x", TOPICS)
    assert answer["panel"] == ""
    assert answer["page"] == "settings"
    assert panel_for("change the screen resolution") == "display"
    assert panel_for("bluetooth please") == "bluetooth"
    assert panel_for("make it blue") == ""


def test_fixed_panels_for_things_horizon_cannot_fix(matcher):
    for question, panel in (("no sound", "sound"), ("wifi is not working", "network"),
                            ("printer is not working", "printers")):
        answer = build_answer(question, matcher.match(question), "x", TOPICS)
        assert answer["panel"] == panel
        assert len(answer["steps"]) >= 3


def test_downloads_folder(matcher):
    answer = build_answer("open downloads", matcher.match("open downloads"), "x", TOPICS)
    assert answer["page"] == "myFiles"
    assert answer["folder"].endswith("Downloads")
    assert answer["pageTitle"] == "Open Downloads"
    assert folder_for("where are my files") == ("", "")


def test_history_answer(matcher):
    answer = build_answer("what did horizon change", matcher.match("what did horizon change"), "x", TOPICS)
    assert answer["showHistory"] is True


def test_check_for_problems_runs_every_check(matcher):
    answer = build_answer("check for problems", matcher.match("check for problems"), "x", TOPICS)
    assert set(answer["checks"]) == set(checks.TITLES)


def test_nothing_typed_becomes_an_action(matcher):
    for question in ("rm -rf /", "sudo apt install vlc", "empty_trash", "run empty_trash now",
                     "clean_package_cache; reboot"):
        answer = build_answer(question, matcher.match(question), "x", TOPICS)
        for action_id in answer["actions"]:
            assert action_id in ACTIONS
        assert "rm" not in answer["actions"]


# ----------------------------------------------------------------------
# Help topics
# ----------------------------------------------------------------------


def test_help_topics_load():
    titles = [t["title"] for t in TOPICS]
    assert "Asking Everstead" in titles and "Restore points" in titles
    assert len(titles) == len(set(titles))
    for topic in TOPICS:
        assert topic["summary"] and topic["details"] and topic["category"]


def test_search_help():
    assert search_help(TOPICS, "") == []
    assert search_help(TOPICS, "timeshift")[0]["title"] == "Restore points"
    assert search_help(TOPICS, "dark theme")[0]["title"] == "Changing Everstead's appearance"
    assert search_help(TOPICS, "printer")                      # devices topic mentions printers
    assert search_help(TOPICS, "pizza") == []
    assert len(search_help(TOPICS, "the", limit=3)) <= 3


def test_missing_help_file(tmp_path):
    assert load_help_topics(tmp_path / "none.json") == []


# ----------------------------------------------------------------------
# Checks and fixes
# ----------------------------------------------------------------------


def test_explain():
    assert explain([]) == ""
    assert explain([{"status": "checking", "checking": True}]) == "Checking…"
    assert explain([{"title": "Memory", "status": "ok"}]) == "Everything I checked looks fine."
    assert explain([
        {"title": "Memory", "status": "attention"},
        {"title": "Storage space", "status": "problem"},
        {"title": "Processor", "status": "ok"},
    ]) == "I found 2 things worth a look: Memory, Storage space."
    assert explain([{"title": "Memory", "status": "unknown"}]).startswith("I couldn't check")


def test_offered_actions_are_registered_and_unique():
    answer = {"actions": ["refresh_software_lists"]}
    results = [
        {"actionIds": ["open_software_updater", "refresh_software_lists"]},
        {"actionIds": ["not_a_real_action", "empty_trash"]},
    ]
    assert offered_actions(answer, results) == [
        "refresh_software_lists", "open_software_updater", "empty_trash",
    ]


# ----------------------------------------------------------------------
# Terminal (Advanced mode)
# ----------------------------------------------------------------------


def test_terminal_choice():
    def tools(*names):
        return lambda name: f"/usr/bin/{name}" if name in names else None

    assert terminal_command(tools("gnome-terminal", "xterm")) == ["gnome-terminal"]
    assert terminal_command(tools("x-terminal-emulator", "gnome-terminal")) == ["x-terminal-emulator"]
    assert terminal_command(tools("konsole")) == ["konsole"]
    assert terminal_command(tools()) is None


# ----------------------------------------------------------------------
# The service
# ----------------------------------------------------------------------


class FakeHealth(QObject):
    resultsChanged = Signal()

    def __init__(self):
        super().__init__()
        self.results = []
        self.rechecked = []
        self.refreshed = 0

    def recheck(self, ids):
        self.rechecked.append(list(ids))
        return True

    def refresh(self):
        self.refreshed += 1
        return True


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def make_service(health=None, settings=None, which=None, launch=None):
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    service = AssistantService(
        health=health,
        settings=settings or FakeSettings(),
        pool=pool,
        distro_name=lambda: "Zorin OS",
        which=which or (lambda name: None),
        launch=launch or (lambda argv, cwd: pytest.fail("nothing may be launched")),
    )
    return service, pool


def test_ask_answers_in_the_background_and_runs_checks(app):
    health = FakeHealth()
    service, pool = make_service(health)
    assert service.ask("my laptop is sluggish") is True
    assert service.busy is True
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert service.answer["intentId"] == "pc_slow"
    assert health.rechecked == [["memory", "cpu_load", "temperatures", "busy_apps", "disk_space"]]

    # Results arrive from HealthService: only the asked-about checks are shown.
    health.results = [
        {"id": "disk_space", "title": "Storage space", "status": "attention",
         "summary": "s", "checking": False, "actionIds": ["empty_trash"]},
        {"id": "updates", "title": "Updates", "status": "attention", "summary": "u",
         "checking": False, "actionIds": ["open_software_updater"]},
        {"id": "memory", "title": "Memory", "status": "ok", "summary": "m",
         "checking": False, "actionIds": []},
    ]
    health.resultsChanged.emit()
    assert [r["id"] for r in service.checkResults] == ["disk_space", "memory"]
    assert service.checkSummary == "I found 1 thing worth a look: Storage space."
    assert service.offeredActions == ["empty_trash"]


def test_check_for_problems_refreshes_everything(app):
    health = FakeHealth()
    service, pool = make_service(health)
    service.ask("check for problems")
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert health.refreshed == 1
    assert health.rechecked == []


def test_unsure_answer_runs_nothing(app):
    health = FakeHealth()
    service, pool = make_service(health)
    service.ask("rm -rf / --no-preserve-root")
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert service.answer["confident"] is False
    assert service.answer["answer"] == NOT_SURE
    assert health.rechecked == [] and health.refreshed == 0
    assert service.offeredActions == []


def test_typed_text_is_never_executed(app, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)
    service, pool = make_service(FakeHealth())
    for text in ("rm -rf ~", "$(reboot)", "`shutdown now`", "sudo apt install vlc", "; ls"):
        service.ask(text)
        assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()


def test_newer_question_wins(app):
    service, pool = make_service(FakeHealth())
    service.ask("no sound")
    service.ask("free up space")
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    app.processEvents()
    assert service.answer["intentId"] == "free_space"


def test_empty_question_and_clear(app):
    service, pool = make_service()
    assert service.ask("   ") is False
    service.ask("no sound")
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert service.answer["intentId"] == "no_sound"
    service.clear()
    assert service.answer == {}
    assert service.checkResults == []


def test_mode_is_saved_and_defaults_to_simple(app):
    settings = FakeSettings()
    service, pool = make_service(settings=settings)
    assert service.mode == "simple"
    assert service.setMode("preview") is True
    assert settings.values["assistant/mode"] == "preview"
    assert service.setMode("hacker") is False
    assert service.mode == "preview"
    again, _ = make_service(settings=settings)
    assert again.mode == "preview"
    broken, _ = make_service(settings=FakeSettings({"assistant/mode": "nonsense"}))
    assert broken.mode == "simple"
    assert MODES == ("simple", "preview", "advanced")


def test_terminal_only_in_advanced_mode_and_with_nothing_typed(app):
    launched = []
    service, pool = make_service(
        which=lambda name: "/usr/bin/gnome-terminal" if name == "gnome-terminal" else None,
        launch=lambda argv, cwd: launched.append((list(argv), cwd)) or True,
    )
    assert service.terminalAvailable is True
    assert service.openTerminal() == ("Open in Terminal is only there when you choose “I know Linux” in "
                                      "Settings → Asking Everstead.")
    service.setMode("preview")
    service.openTerminal()
    assert launched == []

    service.setMode("advanced")
    service.ask("free up space")      # the question must not reach the terminal
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert service.openTerminal() == "Opening your Terminal."
    assert launched == [(["gnome-terminal"], str(assistant_module.Path.home()))]


def test_no_terminal_installed(app):
    service, pool = make_service(settings=FakeSettings({"assistant/mode": "advanced"}))
    assert service.terminalAvailable is False
    assert service.openTerminal() == "Couldn't find a Terminal app on this computer."


def test_a_broken_provider_says_not_sure(app):
    class Broken:
        name = "broken"
        uses_internet = False

        def match(self, question):
            raise RuntimeError("boom")

    pool = QThreadPool()
    service = AssistantService(provider=Broken(), settings=FakeSettings(), pool=pool,
                               distro_name=lambda: "x")
    service.ask("why is my pc slow")
    assert wait_until(app, lambda: not service.busy)
    pool.waitForDone()
    assert service.answer["confident"] is False


def test_provider_is_offline():
    from horizon.assistant.provider import PhraseLibraryProvider

    assert PhraseLibraryProvider.uses_internet is False
