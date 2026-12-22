# SPDX-License-Identifier: GPL-3.0-or-later
"""TempMonitor: the processor temperature for the small thermometer in
Everstead's header and the tray icon's colour (Dec 20).

Reads the same sensor as the Health card (horizon/system/cpu_temperature.py)
every 3 seconds, off the GUI thread. The levels are relative to this
processor's own limit (constants in cpu_temperature.py), so a Ryzen at 82 °C
is "Normal" here just as it is on the Health page. Nothing is written or sent.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, Slot

from horizon.system import cpu_temperature
from horizon.system.cpu_temperature import CpuTemperature

POLL_MS = 3000

# Colours for the levels (header thermometer and tray icon), easy to change.
LEVEL_COLOURS = {
    cpu_temperature.OK: "#2e9e5b",      # green
    cpu_temperature.WARM: "#d9a400",    # yellow
    cpu_temperature.HOT: "#d64545",     # red
}


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:  # noqa: D401 - Qt API name
        self._job()


class TempMonitor(QObject):
    """temp (°C), level ("ok"/"warm"/"hot"), available, colour and tooltip for QML."""

    changed = Signal()
    enteredHot = Signal()
    _read_done = Signal(object)

    def __init__(self, read: Callable[[], Optional[CpuTemperature]] = cpu_temperature.read_cpu_temperature,
                 pool: Optional[QThreadPool] = None, interval_ms: int = POLL_MS,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._read = read
        self._pool = pool or QThreadPool.globalInstance()
        self._reading: Optional[CpuTemperature] = None
        self._busy = False
        self._stopped = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.poll)
        self._read_done.connect(self._on_read, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def start(self) -> None:
        if not self._stopped:
            self.poll()
            self._timer.start()

    @Slot()
    def stop(self) -> None:
        self._stopped = True
        self._timer.stop()

    @Slot()
    def poll(self) -> None:
        if self._busy or self._stopped:
            return
        self._busy = True

        def job() -> None:
            try:
                reading = self._read()
            except Exception:  # noqa: BLE001 - no sensor right now: hide the icon
                reading = None
            self._read_done.emit(reading)

        self._pool.start(_Task(job))

    @Slot(object)
    def _on_read(self, reading: object) -> None:
        self._busy = False
        old = self._reading
        self._reading = reading if isinstance(reading, CpuTemperature) else None
        old_key = (round(old.celsius), old.level) if old else None
        new_key = (round(self._reading.celsius), self._reading.level) if self._reading else None
        if old_key != new_key:
            self.changed.emit()
        was_hot = old is not None and old.level == cpu_temperature.HOT
        if self._reading is not None and self._reading.level == cpu_temperature.HOT and not was_hot:
            self.enteredHot.emit()

    # ------------------------------------------------------------------
    # For QML and the tray
    # ------------------------------------------------------------------

    @Property(bool, notify=changed)
    def available(self) -> bool:
        return self._reading is not None

    @Property(float, notify=changed)
    def temp(self) -> float:
        return float(self._reading.celsius) if self._reading else 0.0

    @Property(float, notify=changed)
    def safeUpTo(self) -> float:
        return float(self._reading.safe_up_to) if self._reading else 0.0

    @Property(str, notify=changed)
    def level(self) -> str:
        return self._reading.level if self._reading else ""

    @Property(str, notify=changed)
    def colour(self) -> str:
        return LEVEL_COLOURS.get(self.level, "")

    @Property(str, notify=changed)
    def tooltip(self) -> str:
        """'CPU 52 °C – Normal (safe up to 95 °C)'."""
        if self._reading is None:
            return ""
        return (f"CPU {self._reading.celsius:.0f} °C – {cpu_temperature.LEVEL_WORDS[self.level]} "
                f"(safe up to {self._reading.safe_up_to:.0f} °C)")
