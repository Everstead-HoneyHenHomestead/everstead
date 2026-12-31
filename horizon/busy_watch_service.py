# SPDX-License-Identifier: GPL-3.0-or-later
"""BusyWatchService: runs Health's background app watch once a minute, off the
GUI thread (Dec 20). Free, like every Health check.

Each check measures every app's real processor use for 10 seconds, asks the
desktop how long the keyboard and mouse have been idle, and reads the
processor's temperature. The rules (horizon/busy_watch.py) decide whether to
say anything: one alert per episode, refreshed silently and ended when things
calm down (horizon/busy_alert_presenter.py shows them). A check that comes
after the PC slept is skipped, and counting starts again (Dec 31).
Nothing is sent anywhere, written to disk or changed; the only setting is the sensitivity (Off, Low, Normal, High) in Everstead's settings.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QSettings, QThreadPool, QTimer, Qt, Signal, Slot

from horizon import brand
from horizon.busy_watch import (
    CHECK_SECONDS,
    DEFAULT_SENSITIVITY,
    HELP_BUTTON,
    HELP_TOPIC,
    SENSITIVITIES,
    BusyWatch,
)
from horizon.system import cpu_activity
from horizon.system.cpu_temperature import read_cpu_temperature
from horizon.system.idle_time import IdleTime

SETTINGS_KEY = "health/busyWatch"
FIRST_CHECK_MS = 15_000
SLEPT_SECONDS = 30      # this much more boot time than awake time between checks: the PC slept


def _boot_time() -> float:
    """Seconds since boot, counting time asleep (monotonic time doesn't)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)

SENSITIVITY_CHOICES = [
    {"id": "off", "title": "Off", "detail": "Don't watch for busy apps."},
    {"id": "low", "title": "Low", "detail": "Only when an app uses about 2 cores for 5 minutes."},
    {"id": "normal", "title": "Normal", "detail": "When an app uses about 1½ cores for 3 minutes."},
    {"id": "high", "title": "High", "detail": "When an app uses about 1 core for 3 minutes."},
]


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:  # noqa: D401 - Qt API name
        self._job()


def default_measure() -> tuple[dict, Optional[int], object]:
    """One check: (usage by app, idle milliseconds or None, processor temperature)."""
    usage = cpu_activity.measure()
    return usage, _IDLE.idle_ms(), read_cpu_temperature()


_IDLE = IdleTime()


class BusyWatchService(QObject):
    """The background app watch for QML, the tray and Health."""

    changed = Signal()
    # title, message, the help topic to offer ("" for none), and the episode's key
    alertRaised = Signal(str, str, str, str)
    # key, title, message: the same alert with newer text (show it silently)
    alertUpdated = Signal(str, str, str)
    # key, message: the episode has ended ("… has calmed down"; "" when watching stopped)
    alertEnded = Signal(str, str)
    _measured = Signal(object)

    def __init__(self, watch: Optional[BusyWatch] = None, settings: Optional[QSettings] = None,
                 measure: Callable[[], tuple] = default_measure,
                 clock: Callable[[], float] = time.monotonic,
                 boot_clock: Callable[[], float] = _boot_time,
                 pool: Optional[QThreadPool] = None, interval_ms: int = CHECK_SECONDS * 1000,
                 guard=None, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.guard = guard            # LaunchGuard: apps Everstead opened (0.6.22)
        self._settings = settings or QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
        saved = str(self._settings.value(SETTINGS_KEY, DEFAULT_SENSITIVITY))
        self.watch = watch or BusyWatch()
        self.watch.set_sensitivity(saved)
        self._measure = measure
        self._clock = clock
        self._boot_clock = boot_clock
        self._last_clocks: Optional[tuple[float, float]] = None
        self._pool = pool or QThreadPool.globalInstance()
        self._running = False
        self._stopped = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        self._measured.connect(self._on_measured, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------

    @Slot()
    def start(self, first_check_ms: int = FIRST_CHECK_MS) -> None:
        """Start checking once a minute; the first check comes sooner, so the
        Health card has something to show."""
        if self.watch.enabled and not self._stopped:
            self._timer.start()
            if first_check_ms >= 0:
                QTimer.singleShot(first_check_ms, self, self.check)

    @Slot()
    def stop(self) -> None:
        self._stopped = True
        self._timer.stop()

    @Slot()
    def check(self) -> None:
        """Measure once in the background (skipped while one is running)."""
        if self._running or self._stopped or not self.watch.enabled:
            return
        self._running = True

        def job() -> None:
            try:
                result = self._measure()
            except Exception:  # noqa: BLE001 - a failed check just waits for the next
                result = None
            stuck = ([], set())
            if self.guard is not None:
                try:
                    stuck = (self.guard.sample(), self.guard.stuck_names())
                except Exception:  # noqa: BLE001
                    pass
            self._measured.emit((result, stuck))

        self._pool.start(_Task(job))

    @Slot(object)
    def _on_measured(self, result: object) -> None:
        self._running = False
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], tuple):
            result, (news, still) = result
        else:
            news, still = [], set()
        if self._stopped or not result:
            return
        usage, idle_ms, temperature = result
        now = self._clock()
        if self._slept(now):
            self.watch.woke()       # this check spans the sleep: skip it and count afresh
            return
        was_alerting = self.watch.alerting
        alerts = self.watch.feed(usage, idle_ms, now, temperature)
        alerts += self.watch.feed_stuck(news, still, now)
        for alert in alerts:
            self.alertRaised.emit(alert.title, alert.message, HELP_TOPIC if alert.browser else "",
                                  alert.key)
        self._send_changes()
        if alerts or was_alerting != self.watch.alerting:
            self.changed.emit()

    def _slept(self, now: float) -> bool:
        """Did the PC sleep since the last check? (Boot time counts sleep; the
        monotonic clock doesn't.)"""
        try:
            boot = self._boot_clock()
        except (OSError, AttributeError, ValueError):
            return False
        last, self._last_clocks = self._last_clocks, (now, boot)
        return last is not None and (boot - last[1]) - (now - last[0]) > SLEPT_SECONDS

    def _send_changes(self) -> None:
        for change in self.watch.take_changes():
            if change.kind == "refresh":
                self.alertUpdated.emit(change.key, change.alert.title, change.alert.message)
            elif change.kind == "calm":
                self.alertEnded.emit(change.key, change.alert.message)
            else:
                self.alertEnded.emit(change.key, "")

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _get_sensitivity(self) -> str:
        return self.watch.sensitivity

    @Slot(str)
    def setSensitivity(self, value: str) -> None:
        if value not in SENSITIVITIES:
            return
        self._settings.setValue(SETTINGS_KEY, value)
        self.watch.set_sensitivity(value)
        self._send_changes()
        if self.watch.enabled:
            self._stopped = False
            self.start()
        else:
            self._timer.stop()
        self.changed.emit()

    sensitivity = Property(str, _get_sensitivity, notify=changed)

    @Property("QVariantList", constant=True)
    def sensitivities(self) -> list:
        return SENSITIVITY_CHOICES

    @Property(bool, notify=changed)
    def alerting(self) -> bool:
        return self.watch.alerting

    @Property(str, constant=True)
    def helpTopic(self) -> str:
        return HELP_TOPIC

    @Property(str, constant=True)
    def helpButton(self) -> str:
        return HELP_BUTTON
