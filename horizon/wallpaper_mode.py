# SPDX-License-Identifier: GPL-3.0-or-later
"""'Show off my wallpaper' (Settings -> Appearance, off by default).

After a quiet spell with no mouse or keyboard input in Everstead's windows, Home's
tiles fade so the scenery shows; any mouse move or key press brings them back
at once. Only Everstead's own input events are seen (an application event
filter): nothing is watched outside Everstead, and nothing is recorded.
"""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QProcess, QSettings, QTimer, Property, Signal, Slot

from horizon import brand
from horizon.system import motion

QUIET_MS = 30_000
SETTING = "appearance/showOffWallpaper"

# Clicks, wheel, keys and touch always count as "someone's here".
ACTIVITY_EVENTS = frozenset({
    QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
    QEvent.Type.Wheel, QEvent.Type.KeyPress,
    QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate,
})
# Moves count only when the pointer really moved. Hover events never count:
# Qt Quick makes them from real moves (already counted) and also invents them
# whenever something redraws under a resting cursor, such as the fade itself,
# a tooltip or a hover animation (the 0.6.4 retest).
MOVE_EVENTS = frozenset({QEvent.Type.MouseMove, QEvent.Type.TabletMove})


class WallpaperMode(QObject):
    """Tells QML when Home's tiles should fade (``idle``) and how (``reduceMotion``)."""

    enabledChanged = Signal()
    idleChanged = Signal()
    reduceMotionChanged = Signal()

    def __init__(self, app=None, settings: QSettings | None = None, quiet_ms: int = QUIET_MS,
                 read_animations: Callable[[Callable[[bool], None]], None] | None = None, parent=None):
        super().__init__(parent)
        self._settings = settings or QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
        self._enabled = self._settings.value(SETTING, False, type=bool)
        self._idle = False
        self._reduce_motion = False
        self._pointer = None            # where the pointer last really was
        # Reads the desktop's animation setting, then calls back with True/False.
        self._read_animations = read_animations or self._read_with_gsettings
        self._queries: list[list[str]] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(quiet_ms)
        self._timer.timeout.connect(self._went_quiet)
        if app is not None:
            app.installEventFilter(self)
        if self._enabled:
            self._timer.start()
            self._check_motion()

    # The setting ----------------------------------------------------

    @Property(bool, notify=enabledChanged)
    def enabled(self) -> bool:
        return self._enabled

    @Slot(bool)
    def setEnabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._settings.setValue(SETTING, enabled)
        self.enabledChanged.emit()
        if enabled:
            self._timer.start()
            self._check_motion()
        else:
            self._timer.stop()
            self._set_idle(False)

    # State for QML ---------------------------------------------------

    @Property(bool, notify=idleChanged)
    def idle(self) -> bool:
        """True while the tiles should be faded."""
        return self._idle

    @Property(bool, notify=reduceMotionChanged)
    def reduceMotion(self) -> bool:
        """True when the desktop asks for reduced motion: no fade animation."""
        return self._reduce_motion

    # Input -----------------------------------------------------------

    def eventFilter(self, watched, event) -> bool:
        if not self._enabled:
            return False
        kind = event.type()
        if kind in ACTIVITY_EVENTS:
            self.activity()
        elif kind in MOVE_EVENTS:
            where = event.globalPosition()
            point = (round(where.x()), round(where.y()))
            if point != self._pointer:
                self._pointer = point
                self.activity()
        return False

    @Slot()
    def activity(self) -> None:
        """Someone moved the mouse or pressed a key: tiles back, start counting again."""
        self._set_idle(False)
        if self._enabled:
            self._timer.start()

    def _went_quiet(self) -> None:
        if self._enabled:
            self._check_motion()
            self._set_idle(True)

    def _set_idle(self, idle: bool) -> None:
        if idle != self._idle:
            self._idle = idle
            self.idleChanged.emit()

    # Reduced motion ---------------------------------------------------

    def _check_motion(self) -> None:
        self._read_animations(lambda animations: self._set_reduce_motion(not animations))

    def _read_with_gsettings(self, done: Callable[[bool], None]) -> None:
        """Asks gsettings without waiting (QProcess, so the window never stalls)."""
        if self._queries:
            return                              # already asking
        self._queries = motion.queries(os.environ.get("XDG_CURRENT_DESKTOP", ""))
        self._ask_next(done)

    def _ask_next(self, done: Callable[[bool], None]) -> None:
        if not self._queries:
            done(True)                          # nothing answered: animations on
            return
        arguments = self._queries[0]
        process = QProcess(self)

        def finished(*_):
            if process.property("answered"):
                return                          # a crash reports both ways
            process.setProperty("answered", True)
            answer = motion.parse(bytes(process.readAllStandardOutput()).decode(errors="replace"))
            process.deleteLater()
            self._queries.pop(0)
            if answer is not None:
                self._queries = []
                done(answer)
            else:
                self._ask_next(done)

        process.finished.connect(finished)
        process.errorOccurred.connect(lambda _error: process.state() == QProcess.NotRunning and finished())
        process.start(arguments[0], arguments[1:])
        QTimer.singleShot(3000, process, process.kill)

    def _set_reduce_motion(self, reduce: bool) -> None:
        if reduce != self._reduce_motion:
            self._reduce_motion = reduce
            self.reduceMotionChanged.emit()
