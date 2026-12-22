# SPDX-License-Identifier: GPL-3.0-or-later
"""How far browser autofill is set up, for the Passwords page.

Everything is looked up in the background (small file reads) and published
as one plain dictionary. Changes are never made here: they are the
registered autofill actions, run through the approval card.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon.system import browser_autofill, keepassxc


def autofill_status(home: Path,
                    which: Callable[[str], Optional[str]] = shutil.which,
                    find_keepassxc: Optional[Callable[[], object]] = None,
                    running: Callable[[], bool] = browser_autofill.keepassxc_running,
                    record: Optional[Path] = None,
                    flatpak_folders=browser_autofill.FLATPAK_FOLDERS) -> dict:
    """Each step of the setup, plus the browsers that aren't supported yet."""
    program = find_keepassxc() if find_keepassxc else keepassxc.find(which)
    kind = program.kind if program else ""
    browsers = browser_autofill.find_browsers(which, flatpak_folders)
    brave = next((b for b in browsers if b.info.id == "brave" and b.can_set_up), None)
    others = [b.label for b in browsers if not b.can_set_up]
    connected = browser_autofill.connection_ok(home)
    integration = browser_autofill.integration_on(home)
    return {
        "keepassxc": kind,                       # "", "system", "flatpak" or "snap"
        "brave": brave is not None,
        "keepassxcReady": bool(integration and connected),
        "extensionAdded": bool(brave) and browser_autofill.extension_added(home),
        "keepassxcOpen": bool(running()),
        "setUpByHorizon": browser_autofill.was_set_up_by_horizon(record),
        "notYet": others,
    }


class _Job(QRunnable):
    def __init__(self, work, done) -> None:
        super().__init__()
        self._work, self._done = work, done

    def run(self) -> None:
        try:
            result = self._work()
        except Exception:
            result = {}
        try:
            self._done(result)
        except RuntimeError:
            pass   # Everstead is closing.


class AutofillService(QObject):
    """Publishes the autofill status; QML calls refresh() when it shows the card."""

    statusChanged = Signal()
    _ready = Signal(int, "QVariantMap")

    def __init__(self, home: Optional[Path] = None, status=None, parent=None) -> None:
        super().__init__(parent)
        self._home = home or Path.home()
        self._status_of = status or (lambda: autofill_status(self._home))
        self._status: dict = {}
        self._generation = 0
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._ready.connect(self._publish)

    def _get_status(self) -> dict:
        return self._status

    status = Property("QVariantMap", _get_status, notify=statusChanged)

    @Slot()
    def refresh(self) -> None:
        self._generation += 1
        generation, work, ready = self._generation, self._status_of, self._ready.emit
        self._pool.start(_Job(work, lambda result: ready(generation, result)))

    def _publish(self, generation: int, status: dict) -> None:
        if generation != self._generation:
            return       # an older look; a newer one is on its way
        self._status = dict(status)
        self.statusChanged.emit()

    @Slot()
    def shutdown(self) -> None:
        self._generation += 1
        self._pool.clear()
        self._pool.waitForDone(2000)
