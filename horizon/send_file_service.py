# SPDX-License-Identifier: GPL-3.0-or-later
"""The "Send a big file" page (Dec 26, 0.6.20). Says which sharing
apps are installed; "Open" starts one by its fixed desktop id, and "Get…" goes
to Install apps (the usual approval card). Nothing here sends files.

0.6.21: the check runs off the GUI thread (it asks GSettings whether a phone is
paired) and reports by ``statusReady``; the page asks again when it's shown and
when the window comes back into focus, so a just-installed app is seen."""

from __future__ import annotations

import shutil
import subprocess
import threading
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QObject, Signal, Slot

from horizon.system import launch_guard
from horizon.system import sharing_apps as sa


class SendFileService(QObject):
    """For QML: ``sendFileService``."""

    statusReady = Signal("QVariant")
    _finished = Signal(int, object)

    def __init__(self, known_apps: Callable[[], Iterable[str]], firewall: Callable[[], bool] = sa.firewall_on,
                 dirs: Optional[Callable[[], Iterable]] = None, paired: Optional[Callable] = None,
                 vpn: Callable[[], bool] = sa.vpn_active,
                 popen=subprocess.Popen, which=shutil.which, guard: Optional[launch_guard.LaunchGuard] = None,
                 parent=None):
        super().__init__(parent)
        self._known = known_apps
        self._firewall = firewall
        self._vpn = vpn
        self._dirs = dirs or sa.desktop_dirs
        self._paired = paired or sa.phone_paired
        self._popen = popen
        self._which = which
        self._guard = guard if guard is not None else launch_guard.LaunchGuard()
        self._generation = 0
        self._last: dict = {}
        self._finished.connect(self._deliver)

    @Slot(result="QVariant")
    def status(self) -> dict:
        """Work out what's installed (reads files; asks GSettings about pairing)."""
        try:
            known = set(self._known())
        except Exception:
            known = set()
        try:
            dirs = list(self._dirs())
        except Exception:
            dirs = []

        def entry(app: sa.SharingApp) -> dict:
            desktop_id = sa.installed_desktop_id(app, known, dirs)
            return {"key": app.key, "name": app.name, "installed": bool(desktop_id), "desktopId": desktop_id,
                    "installId": app.install_id, "search": app.search}

        link, link_id = sa.phone_link(known, dirs)
        phone = {}
        if link:
            try:
                paired = self._paired(link)
            except Exception:
                paired = None
            # "unknown" when it can't be read: the page then words it as "if it's paired".
            phone = {"key": link.key, "name": link.name, "desktopId": link_id,
                     "paired": "unknown" if paired is None else ("yes" if paired else "no")}
        try:
            firewall = bool(self._firewall())
        except Exception:
            firewall = False
        try:
            vpn = bool(self._vpn())
        except Exception:
            vpn = False
        result = {"checked": True, "localsend": entry(sa.LOCALSEND), "warp": entry(sa.WARP),
                  "phoneLink": phone, "firewall": firewall, "vpn": vpn}
        self._last = result
        return result

    @Slot()
    def refresh(self) -> None:
        """Check again in the background; the answer comes by ``statusReady``."""
        self._generation += 1
        generation = self._generation

        def work():
            try:
                result = self.status()
            except Exception:
                result = None
            self._finished.emit(generation, result)

        threading.Thread(target=work, daemon=True).start()

    def _deliver(self, generation: int, result) -> None:
        if generation == self._generation and result is not None:
            self.statusReady.emit(result)

    @Slot(str, result=str)
    def open(self, key: str) -> str:
        """Start LocalSend, Warp or the phone link by its fixed desktop id (from
        the last check). Returns "" or a plain-language problem."""
        allowed = {sa.LOCALSEND.key, sa.WARP.key} | {app.key for app in sa.PHONE_LINKS}
        if key not in allowed:
            return "That app isn't one Everstead can open here."
        found = next((e for e in (self._last.get("localsend"), self._last.get("warp"), self._last.get("phoneLink"))
                      if e and e.get("key") == key and e.get("desktopId")), None)
        if not found:
            return "That app doesn't seem to be installed."
        desktop_id = found["desktopId"]
        known_ids = {d for app in (sa.LOCALSEND, sa.WARP, *sa.PHONE_LINKS) for d in app.desktop_ids}
        if desktop_id not in known_ids:          # only ids from the fixed table, ever
            return "That app isn't one Everstead can open here."
        # Never a second copy (0.6.22: five stuck LocalSends ran for an hour).
        try:
            dirs = list(self._dirs())
        except Exception:
            dirs = []
        launcher_file = next((d / desktop_id for d in dirs if (d / desktop_id).is_file()), None)
        info = launch_guard.read_desktop_file(launcher_file) if launcher_file else {}
        exec_line = info.get("Exec", "")
        state = self._guard.check(desktop_id, exec_line, info.get("DBusActivatable", "").lower() == "true")
        if state:
            return launch_guard.message(state, found["name"], self._guard.minutes_busy(desktop_id))
        launcher = self._which("gtk-launch")
        if not launcher:
            return "Couldn't open {}: the app starter (gtk-launch) is missing.".format(found["name"])
        try:
            self._popen([launcher, desktop_id[:-len(".desktop")]], stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return "Couldn't open {}.".format(found["name"])
        self._guard.opened(desktop_id, found["name"], exec_line)
        return ""
