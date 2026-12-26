# SPDX-License-Identifier: GPL-3.0-or-later
"""Never start a second copy of an app Everstead opened (Dec 26, 0.6.22).

Found in the 0.6.21 retest: LocalSend's Flatpak started with no window and kept
a processor core busy. Each click on "Open LocalSend" started another copy, and
five of them ran for over an hour. Now:

- Everstead remembers which apps it opened. Opening one again while it's still
  running starts nothing: the person is told it's already open (or that it
  seems stuck, with the way to close it). Apps that hand a second launch to
  the running copy themselves (DBusActivatable) are started as usual, which
  brings that copy to the front.
- Health's busy-app watch asks it once a minute how busy those apps are, and
  says so when one Everstead opened has kept a core busy for a few minutes.
  The desktop (GNOME on Wayland) doesn't let other apps see its windows, so the
  alert says "if you can't see its window" rather than guessing.

Read only: processes are found the way Application recovery finds them, and
nothing here closes anything.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from horizon.system import app_processes as ap

BUSY_PERCENT = 80.0              # about one core
STUCK_SECONDS = 3 * 60           # busy this long since it was opened: say so
GRACE_SECONDS = 15               # an app can take this long to start


def read_desktop_file(path: str | Path) -> dict:
    """Exec and DBusActivatable from a launcher file ({} if unreadable)."""
    found: dict = {}
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return found
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
            continue
        if section != "[Desktop Entry]" or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key in ("Exec", "DBusActivatable") and key not in found:
            found[key] = value.strip()
    return found


def _ticks(pid: int, proc: Path) -> Optional[int]:
    try:
        text = (proc / str(pid) / "stat").read_text()
        fields = text[text.rfind(")") + 2:].split()
        return int(fields[11]) + int(fields[12])
    except (OSError, ValueError, IndexError):
        return None


@dataclass
class _Opened:
    desktop_id: str
    name: str
    identity: ap.AppIdentity
    opened_at: float
    last_ticks: dict = field(default_factory=dict)    # pid -> CPU ticks at the last sample
    last_time: float = 0.0
    percent: float = 0.0
    busy_since: Optional[float] = None
    alerted: bool = False


@dataclass(frozen=True)
class Stuck:
    name: str
    desktop_id: str
    minutes: int
    percent: float


class LaunchGuard:
    """Remembers the apps Everstead opened. Thread-safe: launches happen on the
    GUI thread, samples on the busy watch's background thread."""

    def __init__(self, processes: Callable[[], Iterable[ap.ProcessInfo]] = ap.user_processes,
                 clock: Callable[[], float] = time.monotonic, proc: Path = ap.PROC,
                 ticks_per_second: Optional[int] = None):
        self._processes = processes
        self._clock = clock
        self._proc = proc
        self._hz = ticks_per_second or (os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100)
        self._opened: dict[str, _Opened] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(desktop_id: str) -> str:
        return str(desktop_id).removesuffix(".desktop")

    def running(self, desktop_id: str, exec_line: str = "") -> list:
        identity = ap.identity_for(self._key(desktop_id), exec_line)
        try:
            return ap.app_processes(identity, self._processes())
        except Exception:
            return []

    def check(self, desktop_id: str, exec_line: str = "", dbus_activatable: bool = False) -> str:
        """Before opening: "" = go ahead; "open" = Everstead opened it and it's
        still running; "stuck" = and it has kept a core busy for minutes."""
        key = self._key(desktop_id)
        with self._lock:
            entry = self._opened.get(key)
        if entry is None or dbus_activatable:
            return ""
        if not self.running(key, exec_line):
            if self._clock() - entry.opened_at < GRACE_SECONDS:
                return "open"                      # still starting: don't start another
            with self._lock:
                self._opened.pop(key, None)
            return ""
        with self._lock:
            busy = entry.busy_since is not None and self._clock() - entry.busy_since >= STUCK_SECONDS
        return "stuck" if busy else "open"

    def minutes_busy(self, desktop_id: str) -> int:
        with self._lock:
            entry = self._opened.get(self._key(desktop_id))
            if entry is None or entry.busy_since is None:
                return 0
            return max(1, int((self._clock() - entry.busy_since) // 60))

    def opened(self, desktop_id: str, name: str, exec_line: str = "") -> None:
        key = self._key(desktop_id)
        with self._lock:
            self._opened[key] = _Opened(key, name, ap.identity_for(key, exec_line), self._clock())

    def stuck_names(self) -> set:
        now = self._clock()
        with self._lock:
            return {e.name for e in self._opened.values()
                    if e.busy_since is not None and now - e.busy_since >= STUCK_SECONDS}

    def sample(self) -> list[Stuck]:
        """Once a minute (off the GUI thread): how busy each opened app is.
        Returns the ones to tell the person about now (each only once)."""
        with self._lock:
            entries = list(self._opened.values())
        if not entries:
            return []
        try:
            processes = list(self._processes())
        except Exception:
            return []
        now = self._clock()
        news: list[Stuck] = []
        for entry in entries:
            mine = ap.app_processes(entry.identity, processes)
            if not mine:
                if now - entry.opened_at >= GRACE_SECONDS:
                    with self._lock:
                        self._opened.pop(entry.desktop_id, None)
                continue
            ticks = {p.pid: t for p in mine if (t := _ticks(p.pid, self._proc)) is not None}
            with self._lock:
                if entry.last_time and now > entry.last_time:
                    used = sum(max(0, t - entry.last_ticks.get(pid, t)) for pid, t in ticks.items())
                    entry.percent = used * 100.0 / (self._hz * (now - entry.last_time))
                    if entry.percent >= BUSY_PERCENT:
                        if entry.busy_since is None:
                            entry.busy_since = entry.last_time
                    else:
                        entry.busy_since = None
                        entry.alerted = False
                entry.last_ticks, entry.last_time = ticks, now
                if (entry.busy_since is not None and not entry.alerted
                        and now - entry.busy_since >= STUCK_SECONDS):
                    entry.alerted = True
                    news.append(Stuck(entry.name, entry.desktop_id,
                                      max(1, int((now - entry.opened_at) // 60)), entry.percent))
        return news


def stuck_now(guard: "LaunchGuard") -> set:
    """Names of opened apps busy for STUCK_SECONDS or longer right now."""
    return guard.stuck_names()


def message(state: str, name: str, minutes: int = 0) -> str:
    """What "Open" says instead of starting a second copy."""
    if state == "stuck":
        return ("{} is already running, but it seems stuck: it has kept a processor core busy for about {} "
                "minutes. Close it first: type \"app won't open\" in Home, then try again.").format(
                    name, max(minutes, 1))
    return "{} is already open. Look for its window, or click it in the taskbar.".format(name)
