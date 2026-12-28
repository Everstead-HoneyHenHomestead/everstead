"""Action results in popups (Dec 23, Ubuntu 26.04 test): a success takes
down the same action's earlier error popup."""

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.notification_manager import NotificationManager


@pytest.fixture
def manager(monkeypatch):
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(NotificationManager, "_load_history", lambda self: None)
    monkeypatch.setattr(NotificationManager, "_save_history", lambda self: None)
    m = NotificationManager()
    m.dismissed = []
    m.notificationDismissed.connect(m.dismissed.append)
    return m


def test_a_success_takes_down_the_earlier_error(manager):
    error = manager.showActionResult("turn_on_tracker_shield", "Couldn't install the blocker.", "error")
    assert error > 0 and manager.dismissed == []
    manager.showActionResult("turn_on_tracker_shield", "Tracker Shield is on.", "success")
    assert manager.dismissed == [error]
    assert [n["type"] for n in manager.history] == ["error", "success"]     # history keeps both


def test_another_action_s_error_stays(manager):
    error = manager.showActionResult("install_updates", "Updates failed.", "error")
    manager.showActionResult("turn_on_tracker_shield", "Tracker Shield is on.", "success")
    assert manager.dismissed == []
    manager.showActionResult("install_updates", "Updates installed.", "success")
    assert manager.dismissed == [error]


def test_a_second_error_replaces_the_first(manager):
    first = manager.showActionResult("a", "First try failed.", "error")
    second = manager.showActionResult("a", "Second try failed.", "error")
    assert manager.dismissed == [first]
    manager.showActionResult("a", "", "success")             # result shown on its page instead
    assert manager.dismissed == [first, second]
    assert len(manager.history) == 2                          # no empty popup


def test_info_leaves_errors_alone(manager):
    manager.showActionResult("a", "Failed.", "error")
    manager.showActionResult("a", "Cancelled.", "info")
    assert manager.dismissed == []


# 0.6.37: a "safe to unplug" popup flashed minutes later, with a Terminal still in
# the stick. The window's own timer stalls while it's hidden; the popup waited.

def _run_for(seconds):
    import time
    app = QCoreApplication.instance()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def test_success_and_info_popups_go_after_real_time_even_if_the_window_is_hidden(manager, monkeypatch):
    monkeypatch.setattr(NotificationManager, "POPUP_MS", 50)
    ok = manager.show("ZORIN OS 18 is safe to unplug.", "success")
    info = manager.show("Opening Files.", "info")
    error = manager.show("Couldn't open the drive.", "error")
    _run_for(0.3)
    assert ok in manager.dismissed and info in manager.dismissed
    assert error not in manager.dismissed                   # errors stay until closed
    assert len(manager.history) == 3                        # history keeps them all


def test_a_left_over_safe_to_unplug_popup_is_taken_down(manager):
    old = manager.show("ZORIN OS 18 is safe to unplug.", "success")
    other = manager.show("Something else.", "error")
    manager.dismissContaining("safe to unplug")
    assert manager.dismissed == [old]
    manager.dismissContaining("safe to unplug")             # already gone: nothing more
    assert manager.dismissed == [old] and other not in manager.dismissed
    assert [n["message"] for n in manager.history][0] == "ZORIN OS 18 is safe to unplug."


# ------------------------------------------------- successes don't need clearing (0.6.41)

def _at(manager, monkeypatch, when):
    from PySide6.QtCore import QDateTime
    monkeypatch.setattr(manager, "_now", lambda: QDateTime.fromString(when, NotificationManager.TIME_FORMAT))


def test_the_tidy_check_runs_every_minute(manager):
    assert manager._tidy_timer.interval() == 60 * 1000 and manager._tidy_timer.isActive()


def test_a_success_older_than_10_minutes_from_last_session_goes(manager, monkeypatch):
    _at(manager, monkeypatch, "2026-12-27 12:00:00")
    manager.show("Done", "success")
    _at(manager, monkeypatch, "2026-12-27 12:10:00")       # exactly 10 minutes: still there
    manager._tidy_now()
    assert len(manager.history) == 1
    _at(manager, monkeypatch, "2026-12-27 12:10:01")
    manager._tidy_now()
    assert manager.history == []


def test_the_badge_counts_only_failures_and_warnings(manager):
    manager.show("Restore point made", "success")
    manager.show("Opening Files", "info")
    assert manager.unreadCount == 0
    manager.show("Couldn't update", "error")
    manager.show("Your disk is almost full", "warning")
    assert manager.unreadCount == 2
    manager.markAllRead()
    assert manager.unreadCount == 0


def test_successes_leave_history_after_ten_minutes_problems_stay(manager, monkeypatch):
    _at(manager, monkeypatch, "2026-12-01 10:00:00")
    manager.show("Restore point made", "success")
    manager.show("Opening Files", "info")
    manager.show("Couldn't update", "error")
    manager.show("Your disk is almost full", "warning")
    _at(manager, monkeypatch, "2026-12-01 10:09:59")       # not quite 10 minutes
    manager._tidy_now()
    assert len(manager.history) == 4
    _at(manager, monkeypatch, "2026-12-01 10:10:01")
    manager._tidy_now()
    assert [n["message"] for n in manager.history] == ["Couldn't update", "Your disk is almost full"]
    _at(manager, monkeypatch, "2027-06-01 10:00:00")       # months later: still there
    manager._tidy_now()
    assert len(manager.history) == 2


def test_old_successes_go_when_history_loads(monkeypatch):
    import json
    from PySide6.QtCore import QDateTime
    QCoreApplication.instance() or QCoreApplication([])
    saved = [{"id": 1, "message": "Done", "type": "success", "timestamp": "2026-01-01 08:00:00"},
             {"id": 2, "message": "Failed", "type": "error", "timestamp": "2026-01-01 08:00:00"},
             {"id": 3, "message": "Done just now", "type": "success", "timestamp": "2026-12-27 11:55:00"}]

    class Settings:
        def __init__(self, *args):
            self.value_ = json.dumps(saved)

        def value(self, key, default=None):
            return self.value_

        def setValue(self, key, value):
            self.value_ = value

        def sync(self):
            pass

    import horizon.notification_manager as nm
    monkeypatch.setattr(nm, "QSettings", Settings)
    monkeypatch.setattr(NotificationManager, "_now",
                        lambda self: QDateTime.fromString("2026-12-27 12:00:00", NotificationManager.TIME_FORMAT))
    m = NotificationManager()
    assert [n["id"] for n in m.history] == [2, 3]
    assert [n["id"] for n in json.loads(m._settings.value_)] == [2, 3]   # saved tidied
    assert m.unreadCount == 1


def test_a_full_history_drops_the_oldest_success_never_a_failure(manager):
    manager.show("First failure", "error")
    manager.show("Old success", "success")
    for i in range(98):
        manager.show(f"Warning {i}", "warning")
    assert len(manager.history) == 100
    manager.show("New success", "success")
    messages = [n["message"] for n in manager.history]
    assert len(messages) == 100
    assert "Old success" not in messages and "First failure" in messages and "New success" in messages
    manager.show("Another failure", "error")     # only problems would be left to drop
    messages = [n["message"] for n in manager.history]
    assert "First failure" in messages and "Another failure" in messages
    assert "New success" not in messages and len(messages) == 100


def test_more_than_a_hundred_waiting_problems_are_all_kept(manager):
    for i in range(105):
        manager.show(f"Failure {i}", "error")
    assert len(manager.history) == 105
    assert manager.unreadCount == 105


def test_undo_delete_keeps_the_cap_without_losing_a_failure(manager):
    manager.show("Failure", "error")
    for i in range(99):
        manager.show(f"Success {i}", "success")
    failure = manager.history[0]["id"]
    manager.deleteHistoryEntry(failure)
    manager.show("Success 99", "success")
    assert manager.undoDelete()
    messages = [n["message"] for n in manager.history]
    assert len(messages) == 100 and messages[0] == "Failure" and "Success 0" not in messages


# ------------------------------------------------- a cancelled action is a warning (0.6.42)

def test_a_cancelled_action_names_what_didnt_happen():
    from horizon.actions.runner import not_done_notice
    pkexec = "You cancelled the password prompt, so nothing was changed."
    assert not_done_notice("Turn on Tracker Shield", pkexec) == \
        "Tracker Shield wasn't turned on: you cancelled the password prompt, so nothing was changed."
    assert not_done_notice("Turn off Protected Browser", pkexec) == \
        "Protected Browser wasn't turned off: you cancelled the password prompt, so nothing was changed."
    assert not_done_notice("Make a restore point", pkexec) == \
        "Not done: Make a restore point. You cancelled the password prompt, so nothing was changed."
    assert not_done_notice("Empty the Trash", "Everstead was closed before the Trash finished emptying.") == \
        "Not done: Empty the Trash. Everstead was closed before the Trash finished emptying."
    assert not_done_notice("", "") == "That didn't happen: nothing was changed."


def test_every_registered_action_gets_a_clear_notice():
    import horizon.actions.registry as registry
    from horizon.actions.runner import not_done_notice
    for name in dir(registry):
        table = getattr(registry, name)
        if name.endswith("ACTIONS") and isinstance(table, dict):
            for action in table.values():
                notice = not_done_notice(action.title, "You cancelled the password prompt, so nothing was changed.")
                assert ("wasn't" in notice or notice.startswith("Not done: ")) and "nothing was changed" in notice


def test_a_cancelled_warning_stays_and_counts_while_successes_go(manager, monkeypatch):
    _at(manager, monkeypatch, "2026-12-27 12:00:00")
    manager.show("Tracker Shield wasn't turned on: you cancelled the password prompt, so nothing was changed.",
                 "warning")
    manager.show("Restore point made", "success")
    manager.show("Opening Files", "info")
    assert manager.unreadCount == 1
    _at(manager, monkeypatch, "2026-12-28 12:00:00")
    manager._tidy_now()
    assert [n["type"] for n in manager.history] == ["warning"]
    assert manager.unreadCount == 1


def test_record_adds_to_history_without_a_popup(manager):
    shown = []
    manager.notificationRequested.connect(lambda *args: shown.append(args))
    manager.record("Not done: Make a restore point. You cancelled the password prompt, so nothing was changed.",
                   "warning")
    assert shown == [] and len(manager.history) == 1 and manager.unreadCount == 1
    manager.show("Popup please", "warning")
    assert len(shown) == 1


def test_the_runner_adds_the_notice_only_for_cancelled(monkeypatch):
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    from horizon.actions.runner import ActionRunner
    from horizon.actions.local import ActionOutcome
    runner = ActionRunner.__new__(ActionRunner)
    ActionRunner.__init__(runner)
    monkeypatch.setattr(runner, "checkSetup", lambda: None)
    got = []
    runner.actionFinished.connect(got.append)
    runner._on_finished("turn_on_tracker_shield", ActionOutcome("cancelled", "You cancelled the password prompt, so nothing was changed."), None)
    runner._on_finished("empty_trash", ActionOutcome("done", "The Trash is empty."), None)
    assert got[0]["notice"].endswith("wasn't turned on: you cancelled the password prompt, so nothing was changed.")
    assert got[1]["notice"] == ""


# ------------------------------------------------- warnings survive restarts (0.6.44)

class _Disk:
    """A stand-in for QSettings that keeps its value between managers (a restart)."""
    store: dict = {}

    def __init__(self, *args):
        pass

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value

    def sync(self):
        pass


def test_a_warning_survives_restarts_reinstalls_and_the_cleanup(monkeypatch):
    from PySide6.QtCore import QDateTime
    import horizon.notification_manager as nm
    QCoreApplication.instance() or QCoreApplication([])
    _Disk.store = {}
    monkeypatch.setattr(nm, "QSettings", _Disk)
    clock = {"now": "2026-12-27 19:24:43"}
    monkeypatch.setattr(NotificationManager, "_now",
                        lambda self: QDateTime.fromString(clock["now"], NotificationManager.TIME_FORMAT))
    first = NotificationManager()
    first.show("Not done: Make a restore point. You cancelled the password prompt, so nothing was changed.",
               "warning")
    first.show("Restore point made", "success")
    first.markAllRead()
    # Everstead is closed, reinstalled and opened again 40 minutes later.
    clock["now"] = "2026-12-27 20:03:02"
    second = NotificationManager()
    assert [n["type"] for n in second.history] == ["warning"]       # the success is gone, the warning isn't
    for _ in range(4):
        second.show("Tracker Shield is on.", "success")
    clock["now"] = "2026-12-28 09:00:00"                             # and the next morning
    second._tidy_now()
    third = NotificationManager()
    assert [n["type"] for n in third.history] == ["warning"]
    assert third.problemCount == 1 and third.unreadCount == 0        # read, but kept until deleted


def test_history_shows_failures_and_warnings_first(manager):
    manager.show("Old warning", "warning")
    manager.show("Success 1", "success")
    manager.show("Failure", "error")
    manager.show("Success 2", "success")
    assert [n["message"] for n in manager.historyForView] == ["Failure", "Old warning", "Success 2", "Success 1"]
    assert [n["message"] for n in manager.history] == ["Old warning", "Success 1", "Failure", "Success 2"]
    assert manager.problemCount == 2
