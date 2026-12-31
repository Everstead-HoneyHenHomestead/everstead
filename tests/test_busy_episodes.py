# SPDX-License-Identifier: GPL-3.0-or-later
"""The background app watch alerts once per episode (Dec 31: a script with
a 15-minute repeat stacked a dozen notifications on the lock screen overnight).
One desktop notification and one panel entry per episode, refreshed silently,
taken down when things calm down; dismissed means gone; a 60-minute gap; one
extra alert if the processor reaches its safe limit; time asleep never counts."""

import pytest

from horizon.busy_watch import CALM_CHECKS, REFRESH_CHECKS, REPEAT_GAP_SECONDS, BusyWatch
from horizon.system.cpu_temperature import CpuTemperature

IDLE = 120_000


@pytest.fixture
def qt_app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


class Pool:
    def start(self, task):
        task.run()


class Recorder:
    """A desktop notifier that remembers what Everstead asked of it."""

    def __init__(self, app_name, icon, on_click, quiet=False):
        self.app_name, self.icon, self.on_click = app_name, icon, on_click
        self.available, self.quiet = True, quiet
        self.sent, self.updates, self.closed = [], [], []

    def notify(self, title, body, action_label, timeout_ms=15000, key=""):
        self.sent.append((key, title, body))
        return True

    def update(self, key, title, body, action_label):
        if self.quiet:
            self.updates.append((key, title, body))
        return self.quiet

    def close(self, key):
        self.closed.append(key)


class Load:
    """A pretend PC: what each check measures, and both clocks."""

    def __init__(self):
        self.usage, self.temperature = {"Chrome": 230.0}, None
        self.mono = self.boot = 0.0

    def measure(self):
        return dict(self.usage), IDLE, self.temperature

    def tick(self, seconds=60.0, asleep=0.0):
        self.mono += seconds
        self.boot += seconds + asleep


def _everstead(tmp_path, monkeypatch, quiet=False):
    from PySide6.QtCore import QSettings

    from horizon.busy_alert_presenter import BusyAlertPresenter
    from horizon.busy_watch_service import BusyWatchService
    from horizon.notification_manager import NotificationManager
    from horizon.tray_service import TrayService

    monkeypatch.setattr(NotificationManager, "_load_history", lambda self: None)
    monkeypatch.setattr(NotificationManager, "_save_history", lambda self: None)
    load, notifiers = Load(), []

    def factory(*args):
        notifiers.append(Recorder(*args, quiet=quiet))
        return notifiers[-1]

    settings = QSettings(str(tmp_path / "s.conf"), QSettings.Format.IniFormat)
    service = BusyWatchService(settings=settings, pool=Pool(), measure=load.measure,
                               clock=lambda: load.mono, boot_clock=lambda: load.boot)
    tray = TrayService(available=False, busy=service, notifier_factory=factory, settings=settings)
    panel = NotificationManager()
    presenter = BusyAlertPresenter(panel, tray)
    service.alertRaised.connect(presenter.raised)
    service.alertUpdated.connect(presenter.updated)
    service.alertEnded.connect(presenter.ended)
    service.presenter = presenter        # Qt doesn't keep a plain object alive (main.py keeps it)
    return service, load, notifiers[0], panel


def _checks(service, load, qt_app, count, asleep=0.0):
    for index in range(count):
        load.tick(asleep=asleep if index == 0 else 0.0)
        service.check()
        qt_app.processEvents()


def test_four_hours_of_high_load_send_one_notification(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch)
    _checks(service, load, qt_app, 4 * 60)
    assert [key for key, _title, _body in desktop.sent] == ["busy:Chrome"]
    assert desktop.sent[0][1] == "Chrome is working hard in the background"
    assert desktop.updates == [] and desktop.closed == []     # this desktop would pop a refresh up: skipped
    assert len(panel._history) == 1
    entry = panel._history[0]
    assert entry["type"] == "warning"
    assert "for 213 minutes" in entry["message"]               # refreshed silently, every 30 checks
    assert service.alerting

    # It calms down: after 5 calm checks the notification goes and the entry says so.
    load.usage = {"Chrome": 5.0}
    _checks(service, load, qt_app, CALM_CHECKS - 1)
    assert desktop.closed == []
    _checks(service, load, qt_app, 1)
    assert desktop.closed == ["busy:Chrome"] and len(desktop.sent) == 1
    assert entry["message"].startswith("Chrome has calmed down. It used about 2½ processor cores")
    assert entry["type"] == "info" and len(panel._history) == 1

    # Busy again soon: Health shows it, but nothing is sent within the 60-minute gap.
    load.usage = {"Chrome": 230.0}
    _checks(service, load, qt_app, 20)
    assert len(desktop.sent) == 1 and len(panel._history) == 1 and service.alerting


def test_a_new_episode_after_the_gap_alerts_again(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch)
    _checks(service, load, qt_app, 3)
    load.usage = {}
    _checks(service, load, qt_app, CALM_CHECKS)
    load.tick(REPEAT_GAP_SECONDS)
    load.usage = {"Chrome": 230.0}
    _checks(service, load, qt_app, 3)
    assert len(desktop.sent) == 2 and len(panel._history) == 2


def test_the_refresh_is_silent_where_the_desktop_allows_it(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch, quiet=True)
    _checks(service, load, qt_app, 3 + REFRESH_CHECKS)
    assert len(desktop.sent) == 1
    assert desktop.updates == [("busy:Chrome", "Chrome is working hard in the background",
                                desktop.updates[0][2])]
    assert "for 33 minutes" in desktop.updates[0][2]


def test_a_deleted_panel_entry_is_never_brought_back(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch)
    _checks(service, load, qt_app, 3)
    assert panel.deleteHistoryEntry(panel._history[0]["id"])
    _checks(service, load, qt_app, REFRESH_CHECKS)               # a refresh
    load.usage = {}
    _checks(service, load, qt_app, CALM_CHECKS)                  # and the end
    assert panel._history == [] and desktop.closed == ["busy:Chrome"]


def test_time_asleep_never_counts_and_waking_sends_no_burst(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch)
    load.usage = {"Chrome": 230.0, "Brave": 230.0, "blender": 300.0}
    _checks(service, load, qt_app, 2)                            # 2 busy checks, then sleep
    _checks(service, load, qt_app, 1, asleep=8 * 3600)           # the check after waking is skipped
    _checks(service, load, qt_app, 2)
    assert desktop.sent == []                                    # counting started again
    _checks(service, load, qt_app, 1)
    assert len(desktop.sent) == 3                                # one each, after 3 fresh checks

    # An episode that was going on before the sleep carries on: nothing new on waking.
    _checks(service, load, qt_app, 1, asleep=3600)
    _checks(service, load, qt_app, 30)
    assert len(desktop.sent) == 3 and desktop.closed == []


def test_turning_the_watch_off_takes_its_notification_down(qt_app, tmp_path, monkeypatch):
    service, load, desktop, panel = _everstead(tmp_path, monkeypatch)
    _checks(service, load, qt_app, 3)
    service.setSensitivity("off")
    assert desktop.closed == ["busy:Chrome"]
    assert panel._history[0]["type"] == "warning"               # no false "calmed down"


# ----------------------------------------------------------------------
# The processor's temperature
# ----------------------------------------------------------------------

def hot(celsius=88.0, safe=95.0):
    return CpuTemperature(celsius, safe, "Tctl")


def feed(watch, minutes, start, temperature, usage=None):
    alerts = []
    for minute in range(minutes):
        alerts += watch.feed(usage or {}, IDLE, start + minute * 60, temperature)
    return alerts


def test_temperature_alerts_once_per_episode_and_once_more_at_the_safe_limit():
    watch = BusyWatch()
    first = feed(watch, 60, 0, hot())
    assert [a.title for a in first] == ["Your processor is running hot"]
    danger = feed(watch, 1, 3600, hot(96.0))
    assert [a.title for a in danger] == ["Your processor is too hot"]
    assert "safe limit is 95 °C" in danger[0].message
    assert feed(watch, 30, 3660, hot(97.0)) == []               # only one extra alert


def test_the_safe_limit_alerts_even_within_the_gap():
    watch = BusyWatch()
    assert len(feed(watch, 3, 0, hot())) == 1
    feed(watch, CALM_CHECKS, 180, None)                          # cooled down: ended
    assert feed(watch, 3, 600, hot()) == []                      # back within the gap: silent
    assert [a.title for a in feed(watch, 1, 780, hot(95.5))] == ["Your processor is too hot"]


def test_the_temperature_says_when_it_has_calmed_down():
    watch = BusyWatch()
    feed(watch, 3, 0, hot())
    feed(watch, CALM_CHECKS, 180, None)
    changes = watch.take_changes()
    assert [(c.kind, c.key) for c in changes] == [("calm", "hot")]
    assert changes[0].alert.message == "Your processor has calmed down: it isn't running hot any more."


# ----------------------------------------------------------------------
# The desktop side: keys, dismissing, silent refreshes, and the sender
# ----------------------------------------------------------------------

class Bus:
    """A pretend session bus with a notification server called `server`."""

    def __init__(self, server="gnome-shell"):
        self.server, self.sent, self.signals, self.next_id = server, [], [], 41

    def members(self, name):
        from jeepney import HeaderFields

        return [m for m in self.sent if m.header.fields.get(HeaderFields.member) == name]

    def send_and_get_reply(self, message, timeout=None):
        from jeepney import HeaderFields

        self.sent.append(message)
        member = message.header.fields.get(HeaderFields.member)
        if member == "Notify":
            replaces = message.body[1]
            if not replaces:
                self.next_id += 1
            return type("Reply", (), {"body": (replaces or self.next_id,)})()
        if member == "GetServerInformation":
            return type("Reply", (), {"body": (self.server, "Test", "1", "1.2")})()
        return type("Reply", (), {"body": ()})()

    def filter(self, rule):
        import contextlib

        return contextlib.nullcontext(object())

    def recv_until_filtered(self, _queue, timeout=None):
        import time

        if self.signals:
            return self.signals.pop(0)
        time.sleep(0.01)
        raise TimeoutError

    def close(self):
        pass


def _closed_signal(notification_id, reason):
    from jeepney import DBusAddress, new_signal

    from horizon.system import desktop_notify as dn

    return new_signal(DBusAddress(dn.PATH, interface=dn.INTERFACE), "NotificationClosed", "uu",
                      (notification_id, reason))


def _wait(condition, seconds=3.0):
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def _notifier(bus):
    from horizon.system.desktop_notify import DesktopNotifier

    notifier = DesktopNotifier("Everstead", "com.honeyhenhomestead.Everstead", lambda _id: None,
                               connect=lambda: bus)
    assert notifier.wait_ready()
    return notifier


def test_gnome_would_pop_a_refresh_up_so_it_is_skipped():
    bus = Bus("gnome-shell")
    notifier = _notifier(bus)
    try:
        notifier.notify("Chrome is working hard", "for 3 minutes", "Open Health", key="busy:Chrome")
        assert _wait(lambda: len(bus.members("Notify")) == 1)
        assert notifier.update("busy:Chrome", "Chrome is working hard", "for 33 minutes",
                               "Open Health") is False
        notifier.close("busy:Chrome")
        assert _wait(lambda: len(bus.members("CloseNotification")) == 1)
        assert bus.members("CloseNotification")[0].body == (42,)
        assert len(bus.members("Notify")) == 1
    finally:
        notifier.stop()


def test_on_a_quiet_desktop_the_refresh_replaces_it_without_sound(monkeypatch):
    from horizon.system import desktop_notify

    monkeypatch.setattr(desktop_notify, "QUIET_REPLACE_SERVERS", frozenset({"quiet-test"}))
    bus = Bus("quiet-test")
    notifier = _notifier(bus)
    try:
        notifier.notify("t", "for 3 minutes", "Open Health", key="busy:Chrome")
        assert _wait(lambda: len(bus.members("Notify")) == 1)
        assert notifier.update("busy:Chrome", "t", "for 33 minutes", "Open Health") is True
        assert _wait(lambda: len(bus.members("Notify")) == 2)
    finally:
        notifier.stop()
    app, replaces, icon, title, body, actions, hints, timeout = bus.members("Notify")[1].body
    assert replaces == 42 and body == "for 33 minutes"
    assert hints["suppress-sound"] == ("b", True) and timeout == -1


def test_a_dismissed_notification_is_never_brought_back(monkeypatch):
    from horizon.system import desktop_notify

    monkeypatch.setattr(desktop_notify, "QUIET_REPLACE_SERVERS", frozenset({"quiet-test"}))
    bus = Bus("quiet-test")
    notifier = _notifier(bus)
    try:
        notifier.notify("t", "b", "Open Health", key="busy:Chrome")
        assert _wait(lambda: len(bus.members("Notify")) == 1)
        bus.signals.append(_closed_signal(42, 2))               # 2: dismissed by the person
        assert _wait(lambda: "busy:Chrome" not in notifier._keys)
        notifier.update("busy:Chrome", "t", "newer", "Open Health")
        notifier.close("busy:Chrome")
        notifier.notify("t", "other", "Open Health", key="busy:Brave")   # the worker has moved on
        assert _wait(lambda: len(bus.members("Notify")) == 2)
    finally:
        notifier.stop()
    assert bus.members("Notify")[1].body[4] == "other"           # no refresh of the dismissed one
    assert bus.members("CloseNotification") == []


def test_a_new_episode_replaces_the_last_one_instead_of_stacking():
    bus = Bus()
    notifier = _notifier(bus)
    try:
        notifier.notify("t", "first", "Open Health", key="hot")
        notifier.notify("t", "too hot", "Open Health", key="hot")
        assert _wait(lambda: len(bus.members("Notify")) == 2)
    finally:
        notifier.stop()
    assert [m.body for m in bus.members("CloseNotification")] == [(42,)]


def test_the_sender_is_everstead_with_its_desktop_entry(qt_app, tmp_path):
    from PySide6.QtCore import QSettings

    from horizon import brand
    from horizon.system.desktop_notify import DesktopNotifier
    from horizon.tray_service import TrayService

    bus = Bus()
    made = []

    def factory(app_name, icon, on_click):
        made.append(DesktopNotifier(app_name, icon, on_click, connect=lambda: bus))
        return made[-1]

    tray = TrayService(available=False, notifier_factory=factory,
                       settings=QSettings(str(tmp_path / "t.conf"), QSettings.Format.IniFormat))
    try:
        assert made[0].wait_ready()
        assert tray.desktopMessage("Chrome is working hard", "m", "busy:Chrome")
        assert _wait(lambda: bus.members("Notify"))
    finally:
        made[0].stop()
    app, replaces, icon, title, body, actions, hints, timeout = bus.members("Notify")[0].body
    assert app == brand.NAME == "Everstead"
    assert hints["desktop-entry"] == ("s", brand.APP_ID)
