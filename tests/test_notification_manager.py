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
