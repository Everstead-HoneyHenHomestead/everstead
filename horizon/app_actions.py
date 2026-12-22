# SPDX-License-Identifier: GPL-3.0-or-later
"""The right-click menu's app actions, for QML: Add to desktop.

(Open uses ApplicationLauncher; Show details uses what discovery already
knows, so it needs nothing here.) Only apps Everstead discovered itself can
be added: QML passes a desktop id, never a file path.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from horizon.system import desktop_launcher


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


class ApplicationActions(QObject):
    addToDesktopFinished = Signal(bool, str, arguments=["ok", "message"])

    def __init__(self, applications=(), pool: QThreadPool | None = None,
                 folder_finder=desktop_launcher.desktop_folder,
                 add=desktop_launcher.add_to_desktop, parent=None):
        super().__init__(parent)
        self.set_applications(applications)
        self._pool = pool or QThreadPool.globalInstance()
        self._folder_finder = folder_finder
        self._add = add

    def set_applications(self, applications):
        """Use a new list of installed apps (after installing or uninstalling one)."""
        apps = {}
        for app in applications:
            for installation in app.get("installations", []):
                if not installation.get("source_file"):     # Steam games have no desktop file
                    continue
                apps.setdefault(installation["desktop_id"], (app["name"], installation["source_file"]))
        self._apps = apps

    @Slot(str)
    def addToDesktop(self, desktop_id):
        known = self._apps.get(desktop_id)
        if not known:
            self.addToDesktopFinished.emit(False, "That app isn't in Everstead's list of installed apps.")
            return
        name, source_file = known
        current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
        finder, add, finished = self._folder_finder, self._add, self.addToDesktopFinished

        def work():
            try:
                result = add(source_file, desktop_id, name, finder(), current_desktop)
                finished.emit(result.ok, result.message)
            except Exception:
                finished.emit(False, f"{name} couldn't be added to your desktop.")

        job = _Job(work)
        self._pool.start(job)
