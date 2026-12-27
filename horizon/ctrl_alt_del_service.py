# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings → Keyboard and Home's frozen-app tip: is Ctrl+Alt+Del Everstead's
close-an-app list? (0.6.38, horizon/system/ctrl_alt_del.py). Reading runs off
the GUI thread; changing it is always an approval-card action
(ctrl_alt_del_on / ctrl_alt_del_off), never done from here."""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QThreadPool, Qt, Signal, Slot

from horizon.app_recovery import _Task
from horizon.system import ctrl_alt_del


class CtrlAltDelService(QObject):
    statusChanged = Signal()
    _read = Signal(object)

    def __init__(self, shortcut=None, pool: QThreadPool | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._shortcut = shortcut or ctrl_alt_del.CtrlAltDel()
        self._pool = pool or QThreadPool.globalInstance()
        self._status = {"loaded": False, "available": False, "on": False, "before": "", "problem": ""}
        self._read.connect(self._on_read, Qt.ConnectionType.QueuedConnection)

    def _get_status(self) -> dict:
        return dict(self._status)

    status = Property("QVariantMap", _get_status, notify=statusChanged)

    @Slot()
    def refresh(self) -> None:
        def job() -> None:
            try:
                found = self._shortcut.status()
                status = {"loaded": True, "available": found.available, "on": found.on,
                          "before": found.before, "problem": found.problem}
            except Exception:
                status = {"loaded": True, "available": False, "on": False, "before": "",
                          "problem": "Everstead couldn't read your keyboard shortcuts."}
            try:
                self._read.emit(status)
            except RuntimeError:
                pass   # Everstead is closing.

        self._pool.start(_Task(job))

    @Slot("QVariant")
    def actionFinished(self, result) -> None:
        """Read again after "Make Ctrl+Alt+Del…", "Put it back" or "Undo Everstead's changes"."""
        action_id = result.get("actionId", "") if isinstance(result, dict) else ""
        if action_id in ("ctrl_alt_del_on", "ctrl_alt_del_off", "undo_my_horizon_changes"):
            self.refresh()

    def _on_read(self, status: dict) -> None:
        self._status = status
        self.statusChanged.emit()
