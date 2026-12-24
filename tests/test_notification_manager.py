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
