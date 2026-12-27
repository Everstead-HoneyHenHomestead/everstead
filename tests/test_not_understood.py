"""The opt-in list of questions Everstead didn't understand (0.6.26): off by
default, personal details removed, at most 200 / 30 days, and only in tester
results when ticked."""

import datetime
import io
import json
import time
import zipfile

from horizon.assistant import not_understood as nu
from horizon.system import tester_kit as kit

NOW = datetime.datetime(2026, 12, 27, 12, 0, 0)


def _log(tmp_path, now=NOW):
    return nu.NotUnderstoodLog(tmp_path / "nu.json", clean=lambda t: t.replace("Michael", "[name]"),
                               now=lambda: now)


def test_adds_cleaned_questions_and_shows_them(tmp_path):
    log = _log(tmp_path)
    log.add("why does Michael's   computer beep", nu.NOT_SURE)
    log.add("computer weird", nu.CLOSEST, ["Check for problems", "Why is my computer slow"])
    log.note_choice("Check for problems")
    entries = log.entries()
    assert entries[0]["question"] == "why does [name]'s computer beep"
    assert entries[1]["offered"] == ["Check for problems", "Why is my computer slow"]
    assert entries[1]["clicked"] == "Check for problems"
    text = log.text()
    assert "2026-12-27 12:00  computer weird  (closest matches; offered: Check for problems, " in text
    assert "clicked: Check for problems)" in text
    assert oct((tmp_path / "nu.json").stat().st_mode & 0o777) == "0o600"


def test_keeps_at_most_200_and_30_days(tmp_path):
    old = _log(tmp_path, NOW - datetime.timedelta(days=31))
    old.add("ancient question", nu.NOT_SURE)
    log = _log(tmp_path)
    for n in range(205):
        log.add(f"question {n}", nu.NOT_SURE)
    entries = log.entries()
    assert len(entries) == 200 and entries[0]["question"] == "question 5"
    assert "ancient question" not in log.text()


def test_clear_and_broken_file(tmp_path):
    log = _log(tmp_path)
    log.add("x y", nu.NOT_SURE)
    log.clear()
    assert log.entries() == [] and log.text() == ""
    log.clear()                                           # nothing there: fine
    (tmp_path / "nu.json").write_text("not json")
    assert log.entries() == []


def test_default_path_is_in_everstead_data(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert nu.default_path() == tmp_path / "everstead" / "not-understood.json"


def test_tester_bundle_only_includes_it_when_given(monkeypatch):
    monkeypatch.setattr(kit, "report_html", lambda data: "<html></html>")
    without = zipfile.ZipFile(io.BytesIO(kit.finished_bundle({"steps": {}}, "log", [])))
    assert not [n for n in without.namelist() if "understand" in n]
    with_it = zipfile.ZipFile(io.BytesIO(kit.finished_bundle({"steps": {}}, "log", [], "q1 (not sure)")))
    name = f"{kit.RESULTS}/{kit.NOT_UNDERSTOOD_TXT}"
    assert with_it.read(name).decode() == "q1 (not sure)"


# Through Home: nothing is kept unless it's turned on.

class _Settings:
    def __init__(self, on):
        self.values = {nu.SETTING: "true" if on else "false"}

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def _ask(tmp_path, on, question):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant.assistant import AssistantService
    app = QCoreApplication.instance() or QCoreApplication([])
    pool = QThreadPool()
    log = _log(tmp_path)
    service = AssistantService(settings=_Settings(on), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=None, find_app=lambda n: None, not_understood_log=log)
    service.ask(question)
    end = time.monotonic() + 5
    while service.busy and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    pool.waitForDone()
    return service, log


def test_off_by_default_keeps_nothing(tmp_path):
    service, log = _ask(tmp_path, False, "flibbertigibbet wobble")
    assert service.notUnderstoodOn is False and log.entries() == []


def test_on_keeps_not_sure_questions_only(tmp_path):
    service, log = _ask(tmp_path, True, "flibbertigibbet wobble")
    assert [e["question"] for e in log.entries()] == ["flibbertigibbet wobble"]
    service.ask("free up space")                          # understood: not kept
    service2, _ = _ask(tmp_path, True, "free up space")
    assert len(log.entries()) == 1


def test_switch_and_clear(tmp_path):
    service, log = _ask(tmp_path, True, "zzzz qqqq")
    service.setNotUnderstood(False)
    assert service.notUnderstoodOn is False
    assert "zzzz qqqq" in service.notUnderstoodText()
    service.clearNotUnderstood()
    assert service.notUnderstoodText() == ""
