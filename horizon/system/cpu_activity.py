# SPDX-License-Identifier: GPL-3.0-or-later
"""How hard each app is working the processor right now (Health: "What's making
my PC work hard?", Dec 20).

Real use over a short window: every process's CPU time is read from /proc twice,
a few seconds apart, and the difference is what it used in between. (Not "ps",
whose numbers are averages over each process's whole life.) Only the current
user's own processes are counted; nothing is ever changed.

Processes are grouped by app. Browsers come first, using the same grouping as
an earlier browser-cpu-watch prototype (Chrome, Brave, Chromium, Edge, Vivaldi,
Opera, Firefox, LibreWolf), with one addition: the program's own path is checked
first, so snap Chromium (whose program is also called "chrome") and LibreWolf's
helper processes (named like Firefox's) are counted for the right browser.
Everything else is grouped by its program name; the desktop itself (GNOME
Shell, Cinnamon, …) and Everstead are left out, since nobody can close those.

100 % means one processor core fully busy, as in the prototype and "top".
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from horizon.system.app_processes import is_protected_name

PROC = Path("/proc")
SAMPLE_SECONDS = 10.0

# Browser display names, in the order Health lists them when equally busy.
BROWSERS = ("Chrome", "Brave", "Chromium", "Edge", "Vivaldi", "Opera", "Firefox", "LibreWolf")
FIREFOX_OR_LIBREWOLF = "Firefox or LibreWolf"

# 1. The program's path (first word of its command line). Snap, Flatpak and
#    distro packages all keep the browser's name somewhere in the path.
_PATH_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"librewolf", re.I), "LibreWolf"),
    (re.compile(r"chromium", re.I), "Chromium"),
    (re.compile(r"brave", re.I), "Brave"),
    (re.compile(r"microsoft[-/]edge|msedge", re.I), "Edge"),
    (re.compile(r"vivaldi", re.I), "Vivaldi"),
    (re.compile(r"/opera|^opera", re.I), "Opera"),
    (re.compile(r"google[-/]chrome|/chrome$|^chrome$", re.I), "Chrome"),
    (re.compile(r"firefox", re.I), "Firefox"),
)

# 2. The process name (/proc/<pid>/comm), exactly as browser-cpu-watch does it.
_FIREFOX_HELPERS = frozenset({
    "Isolated Web Co", "Web Content", "WebExtensions", "RDD Process", "Socket Process",
    "Privileged Cont", "Utility Process", "GPU Process",
})


def browser_for(comm: str, program: str = "") -> str:
    """The browser a process belongs to, or "" if it isn't a browser's."""
    if program:
        for pattern, name in _PATH_RULES:
            if pattern.search(program):
                return name
    if comm == "chrome":
        return "Chrome"
    for prefix, name in (("brave", "Brave"), ("chromium", "Chromium"), ("msedge", "Edge"),
                         ("vivaldi", "Vivaldi"), ("opera", "Opera"),
                         ("librewolf", "LibreWolf"), ("firefox", "Firefox")):
        if comm.startswith(prefix):
            return name
    if comm in _FIREFOX_HELPERS:
        return FIREFOX_OR_LIBREWOLF
    return ""


def app_name(comm: str, program: str = "", exe: str = "") -> str:
    """The name an app is grouped and shown under ("" = leave it out).

    exe is the program file (/proc/<pid>/exe). Worker processes that rename
    themselves after their app ("stress-ng-cpu" from /usr/bin/stress-ng) are
    shown under the app's own name."""
    browser = browser_for(comm, program)
    if browser:
        return browser
    if not comm or is_protected_name(comm) or comm.startswith(("everstead", "horizon")):
        return ""
    if comm in ("python3", "python") and "/everstead/" in program + "/":
        return ""
    base = os.path.basename(exe)
    if base and comm != base and comm.startswith(base + "-") and not is_protected_name(base):
        return base
    return comm


def is_browser(name: str) -> bool:
    return name in BROWSERS or name == FIREFOX_OR_LIBREWOLF


# ----------------------------------------------------------------------
# Reading /proc
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class ProcessTime:
    comm: str
    program: str
    ticks: int          # user + system CPU time so far, in clock ticks
    exe: str = ""       # the program file, if it can be read


def _parse_stat(text: str) -> tuple[str, int] | None:
    start, end = text.find("("), text.rfind(")")
    if start < 0 or end < start:
        return None
    fields = text[end + 1:].split()
    try:
        return text[start + 1:end], int(fields[11]) + int(fields[12])
    except (IndexError, ValueError):
        return None


def read_times(proc: Path = PROC, uid: int | None = None) -> dict[int, ProcessTime]:
    """CPU time used so far by each of the user's processes, by process id."""
    uid = os.getuid() if uid is None else uid
    times: dict[int, ProcessTime] = {}
    try:
        entries = list(os.scandir(proc))
    except OSError:
        return times
    for entry in entries:
        if not entry.name.isdigit():
            continue
        folder = Path(entry.path)
        try:
            if folder.stat().st_uid != uid:
                continue
            parsed = _parse_stat((folder / "stat").read_text(errors="replace"))
            if parsed is None:
                continue
            raw = (folder / "cmdline").read_bytes()
        except OSError:
            continue                                  # the process just ended
        program = raw.split(b"\0", 1)[0].decode(errors="replace")
        try:
            exe = os.readlink(folder / "exe")
        except OSError:
            exe = ""
        times[int(entry.name)] = ProcessTime(parsed[0], program, parsed[1], exe)
    return times


def usage_by_app(before: Mapping[int, ProcessTime], after: Mapping[int, ProcessTime],
                 seconds: float, ticks_per_second: int) -> dict[str, float]:
    """Percent of one core each app used between two readings (100 = one core).
    Processes that started or ended in between count only for the time both
    readings saw them."""
    if seconds <= 0 or ticks_per_second <= 0:
        return {}
    used: dict[str, float] = {}
    for pid, now in after.items():
        then = before.get(pid)
        if then is None or then.comm != now.comm:
            continue
        delta = now.ticks - then.ticks
        if delta <= 0:
            continue
        name = app_name(now.comm, now.program, now.exe)
        if not name:
            continue
        used[name] = used.get(name, 0.0) + delta * 100.0 / (ticks_per_second * seconds)
    return used


def ticks_per_second() -> int:
    try:
        return int(os.sysconf("SC_CLK_TCK"))
    except (ValueError, OSError, AttributeError):
        return 100


def measure(proc: Path = PROC, seconds: float = SAMPLE_SECONDS,
            sleep: Callable[[float], None] | None = None,
            clock: Callable[[], float] | None = None) -> dict[str, float]:
    """Measure each app's real processor use over ``seconds``. Blocks: run it
    off the GUI thread."""
    import time

    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    start = clock()
    before = read_times(proc)
    sleep(seconds)
    after = read_times(proc)
    elapsed = clock() - start
    return usage_by_app(before, after, elapsed if elapsed > 0 else seconds, ticks_per_second())


def ranked(usage: Mapping[str, float]) -> list[tuple[str, float]]:
    """Busiest first; browsers before other apps when equally busy."""
    return sorted(usage.items(), key=lambda item: (-round(item[1]), not is_browser(item[0]), item[0]))


def describe_cores(percent: float) -> str:
    """'about 2 processor cores', 'about half a processor core' (rounded to halves)."""
    if percent < 25:
        return "less than half a processor core"
    halves = max(1, round(percent / 50))
    if halves == 1:
        return "about half a processor core"
    if halves == 2:
        return "about 1 processor core"
    whole, half = divmod(halves, 2)
    number = f"{whole}½" if half else str(whole)
    return f"about {number} processor cores"
