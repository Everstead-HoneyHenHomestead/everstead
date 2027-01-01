# SPDX-License-Identifier: GPL-3.0-or-later
"""Find the processes that belong to one installed app, for Application recovery.

Only the current user's processes are ever looked at or returned. A process
belongs to an app when the desktop says so:

- its systemd scope names the app (GNOME, Cinnamon and KDE start apps in
  "app-gnome-<id>-<pid>.scope", "app-<id>.slice", "app-flatpak-<id>-<n>.scope";
  Ubuntu's snaps run in "snap.<name>.<app>-….scope"),
- or GLib recorded which launcher started it (GIO_LAUNCHED_DESKTOP_FILE),
- or its program is the one the launcher's Exec line runs (not for shells,
  interpreters or other shared programs like python3 or java).

Protected processes are never returned: Everstead itself and the processes it
runs inside, the desktop session (gnome-shell, cinnamon, Xwayland, …), and any
process that has one of those, or a Claude session, underneath it (closing a
Terminal would close what runs in it).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

PROC = Path("/proc")

# Programs that run many different apps: never matched by name alone.
SHARED_PROGRAMS = frozenset({
    "sh", "bash", "dash", "zsh", "env", "python", "python3", "perl", "ruby", "node", "java",
    "mono", "wine", "wine64", "electron", "gjs", "flatpak", "snap", "gtk-launch", "xdg-open",
    "gio", "bwrap", "sudo", "pkexec", "steam", "exo-open", "kioclient5", "kioclient",
})

# Parts of the desktop session that must never be closed (process names as in
# /proc/<pid>/comm, which keeps only 15 characters).
PROTECTED_NAMES = frozenset({
    "systemd", "(sd-pam)", "dbus-daemon", "dbus-broker", "dbus-broker-lau", "gnome-shell",
    "gnome-session-b", "gnome-session-c", "gnome-session", "Xwayland", "Xorg", "mutter",
    "cinnamon", "cinnamon-sessio", "cinnamon-launch", "muffin", "kwin_wayland",
    "kwin_x11", "plasmashell", "ksmserver", "cosmic-comp", "cosmic-session", "cosmic-panel",
    "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio", "gdm-wayland-ses",
    "gdm-x-session", "xdg-desktop-por", "xdg-document-po", "xdg-permission-",
    "gnome-keyring-d", "at-spi-bus-laun", "at-spi2-registr", "ibus-daemon", "polkit-gnome-au",
    "claude", "Claude", "claude-desktop",
})
PROTECTED_PREFIXES = ("gsd-", "csd-", "gvfs", "ibus-", "xdg-desktop-portal", "evolution-")


@dataclass(frozen=True)
class ProcessInfo:
    """What Everstead reads about one of the user's processes."""

    pid: int
    ppid: int
    name: str                 # /proc/<pid>/comm
    program: str              # basename of the running program ("" if unknown)
    argv0: str                # basename of argv[0]
    cgroup: str               # the systemd cgroup path
    launched_by: str          # desktop id GLib recorded, or ""
    start_ticks: int          # start time in clock ticks after boot (spots pid reuse)
    exe_dir: str = ""         # the folder of the running program (/opt/brave.com/brave)


@dataclass(frozen=True)
class AppIdentity:
    """How to recognize one app's processes, read from its launcher."""

    desktop_id: str                       # without ".desktop"
    program: str = ""                     # basename of the Exec program, "" if shared
    flatpak_id: str = ""
    snap_name: str = ""
    extra_ids: tuple[str, ...] = field(default=())
    # The app's own install folder, when its launcher lives in one (0.6.38).
    folder: str = ""


def _unescape(text: str) -> str:
    """systemd writes "-" inside a name as \\x2d."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), text)


# Folders many programs share: an app's own folder is never one of these.
SHARED_FOLDERS = frozenset({
    "/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin", "/usr/games",
    "/usr/local/games", "/usr/lib", "/usr/lib64", "/usr/libexec", "/usr/lib/x86_64-linux-gnu",
    "/usr/lib/aarch64-linux-gnu", "/usr/share", "/snap/bin", "/app/bin", "/opt", "/usr/local/lib",
    "/var/lib/flatpak/exports/bin",
})


def _own_folder(program_path: str) -> str:
    """The app's own install folder, from its launcher's real place.

    Brave's launcher /usr/bin/brave-browser-stable is a link to the script
    /opt/brave.com/brave/brave-browser, which starts /opt/brave.com/brave/brave.
    Brave then files itself under "org.chromium.Chromium" and isn't started with
    a desktop id, so its folder is the only sure way to know its processes
    (tester, Dec 27, 0.6.38: Brave stayed running after it was closed).
    """
    if not program_path:
        return ""
    path = program_path if os.path.isabs(program_path) else (shutil.which(program_path) or "")
    if not path:
        return ""
    folder = os.path.dirname(os.path.realpath(path))
    if folder in SHARED_FOLDERS or folder.endswith("/.local/bin") or folder.startswith(("/tmp", "/home/")):
        return ""
    return folder


def identity_for(desktop_id: str, exec_line: str = "", resolve: Callable[[str], str] = _own_folder) -> AppIdentity:
    """Read an app's Exec line (never run) to learn how its processes look."""
    desktop_id = str(desktop_id).removesuffix(".desktop")
    try:
        words = shlex.split(exec_line or "")
    except ValueError:
        words = (exec_line or "").split()
    words = [w for w in words if not w.startswith("%")]
    # Skip "env" and VAR=value settings in front of the program.
    while words and (os.path.basename(words[0]) == "env" or re.match(r"^[A-Za-z_]\w*=", words[0])):
        words.pop(0)
    program = os.path.basename(words[0]) if words else ""
    flatpak_id = ""
    snap_name = ""
    if program == "flatpak" and "run" in words:
        rest = words[words.index("run") + 1:]
        flatpak_id = next((w for w in rest if not w.startswith("-")), "")
    if words and words[0].startswith("/snap/bin/"):
        snap_name = program.split(".")[0]
    folder = ""
    if program in SHARED_PROGRAMS:
        program = ""
    elif program and not flatpak_id and not snap_name:
        try:
            folder = resolve(words[0])
        except (OSError, ValueError):
            folder = ""
    return AppIdentity(desktop_id=desktop_id, program=program, flatpak_id=flatpak_id,
                       snap_name=snap_name, folder=folder)


LAUNCHER_PARTS = frozenset({"gnome", "cinnamon", "kde", "cosmic", "xfce", "mate", "flatpak", "dbus"})


def _scope_ids(cgroup: str) -> set[str]:
    """The app ids the systemd scopes and slices in a cgroup path mention.

    "app-gnome-org.gnome.Nautilus-1234.scope" -> "org.gnome.Nautilus";
    "app-flatpak-org.onlyoffice.desktopeditors-99.scope" -> the Flatpak id;
    "app-org.gnome.Terminal.slice" -> "org.gnome.Terminal";
    "snap.firefox.firefox-<uuid>.scope" -> "snap:firefox".
    (A "-" inside an id is written \\x2d, so splitting on "-" is safe.)
    """
    found = set()
    for unit in cgroup.split("/"):
        stem, _dot, suffix = unit.rpartition(".")
        if suffix not in ("scope", "slice", "service") or not stem:
            continue
        if stem.startswith("snap."):
            found.add("snap:" + stem.split(".")[1])
            continue
        parts = [_unescape(part) for part in stem.split("-")]
        if parts[0] != "app" or len(parts) < 2:
            continue
        parts = parts[1:]
        if len(parts) > 1 and parts[0] in LAUNCHER_PARTS:
            launcher = parts.pop(0)
            if launcher == "dbus" and len(parts) > 1 and parts[0].startswith(":"):
                parts.pop(0)
        if suffix == "scope" and len(parts) > 1 and parts[-1].isdigit():
            parts.pop()
        app_id = "-".join(parts).split("@")[0]
        # Started by D-Bus: "app-dbus\x2d:1.2\x2dorg.gnome.Nautilus.slice".
        app_id = re.sub(r"^dbus-:[^-]*-", "", app_id)
        if app_id:
            found.add(app_id)
    return found


def belongs_to(process: ProcessInfo, app: AppIdentity) -> bool:
    """True when this process is one of the app's own processes."""
    ids = {app.desktop_id, *app.extra_ids}
    if app.flatpak_id:
        ids.add(app.flatpak_id)
    scope = _scope_ids(process.cgroup)
    if scope & ids:
        return True
    if app.snap_name and "snap:" + app.snap_name in scope:
        return True
    if process.launched_by and process.launched_by in ids:
        return True
    if app.program and app.program in (process.program, process.argv0):
        return True
    if app.folder and process.exe_dir == app.folder:
        return True
    # comm keeps 15 characters only.
    return bool(app.program) and not process.program and process.name == app.program[:15]


def is_protected_name(name: str) -> bool:
    return name in PROTECTED_NAMES or name.startswith(PROTECTED_PREFIXES)


# ----------------------------------------------------------------------
# Reading /proc
# ----------------------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def read_process(pid: int, proc: Path = PROC) -> ProcessInfo | None:
    """One of the user's processes, or None (gone, or someone else's)."""
    base = proc / str(pid)
    stat = _read(base / "stat")
    if not stat or ")" not in stat:
        return None
    fields = stat[stat.rfind(")") + 2:].split()
    try:
        ppid, start_ticks = int(fields[1]), int(fields[19])
    except (IndexError, ValueError):
        return None
    cmdline = _read(base / "cmdline").split("\0")
    if not cmdline or not cmdline[0]:
        return None                                    # kernel threads and zombies
    try:
        exe = os.readlink(base / "exe").removesuffix(" (deleted)")
    except OSError:
        exe = ""
    program = os.path.basename(exe)
    exe_dir = os.path.dirname(exe) if exe.startswith("/") else ""
    cgroup = _read(base / "cgroup").strip().splitlines()
    cgroup_name = cgroup[-1].split("::", 1)[-1] if cgroup else ""
    launched_by = ""
    for item in _read(base / "environ").split("\0"):
        if item.startswith("GIO_LAUNCHED_DESKTOP_FILE="):
            launched_by = os.path.basename(item.split("=", 1)[1]).removesuffix(".desktop")
            break
    return ProcessInfo(
        pid=pid, ppid=ppid, name=_read(base / "comm").strip(),
        program=program, argv0=os.path.basename(cmdline[0].split(" ")[0]),
        cgroup=cgroup_name, launched_by=launched_by, start_ticks=start_ticks, exe_dir=exe_dir,
    )


def user_processes(proc: Path = PROC, uid: int | None = None) -> list[ProcessInfo]:
    """All of the current user's processes (never anyone else's)."""
    uid = os.getuid() if uid is None else uid
    found = []
    try:
        entries = list(proc.iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
        except OSError:
            continue
        info = read_process(int(entry.name), proc)
        if info is not None:
            found.append(info)
    return found


def protected_pids(processes: Iterable[ProcessInfo], own_pid: int | None = None) -> set[int]:
    """Processes that must never be closed: the session, Everstead and its parents,
    and everything above a protected process (its Terminal, for example)."""
    processes = list(processes)
    own_pid = os.getpid() if own_pid is None else own_pid
    parent = {p.pid: p.ppid for p in processes}
    roots = {p.pid for p in processes if is_protected_name(p.name) or p.pid == own_pid}
    roots.add(own_pid)
    protected = set()
    for pid in roots:
        seen = 0
        while pid and pid not in protected and seen < 200:
            protected.add(pid)
            pid = parent.get(pid, 0)
            seen += 1
    protected.discard(0)
    return protected | {1}


def app_processes(app: AppIdentity, processes: Iterable[ProcessInfo],
                  own_pid: int | None = None) -> list[ProcessInfo]:
    """The app's own processes that Everstead may close, oldest first."""
    processes = list(processes)
    blocked = protected_pids(processes, own_pid)
    mine = [p for p in processes if p.pid not in blocked and belongs_to(p, app)]
    return sorted(mine, key=lambda p: (p.start_ticks, p.pid))


def protected_matches(app: AppIdentity, processes: Iterable[ProcessInfo],
                      own_pid: int | None = None) -> list[ProcessInfo]:
    """The app's processes Everstead won't close (so it can say why)."""
    processes = list(processes)
    blocked = protected_pids(processes, own_pid)
    return [p for p in processes if p.pid in blocked and belongs_to(p, app)]


def running_seconds(process: ProcessInfo, proc: Path = PROC) -> float:
    """How long the process has been running, or 0 if unknown."""
    try:
        uptime = float(_read(proc / "uptime").split()[0])
        return max(0.0, uptime - process.start_ticks / os.sysconf("SC_CLK_TCK"))
    except (IndexError, ValueError, OSError):
        return 0.0


def describe_duration(seconds: float) -> str:
    """3 -> "a few seconds", 6000 -> "1 h 40 min"."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{hours // 24} days"


# ----------------------------------------------------------------------
# Closing
# ----------------------------------------------------------------------


def stop_processes(
    targets: list[ProcessInfo],
    proc: Path = PROC,
    kill: Callable[[int, int], None] = os.kill,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    grace: float = 5.0,
) -> tuple[int, int, int]:
    """Ask each process to close, wait up to `grace` seconds, then force only
    what is left. A pid that now belongs to a different process is left alone.

    Returns (closed politely, forced, still running).
    """

    def same(process: ProcessInfo) -> bool:
        now = read_process(process.pid, proc)
        return now is not None and now.start_ticks == process.start_ticks

    alive = [p for p in targets if same(p)]
    for process in alive:
        try:
            kill(process.pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = clock() + grace
    while clock() < deadline:
        alive = [p for p in alive if same(p)]
        if not alive:
            break
        sleep(0.25)
    alive = [p for p in alive if same(p)]
    forced = 0
    for process in alive:
        try:
            kill(process.pid, signal.SIGKILL)
            forced += 1
        except OSError:
            pass
    sleep(0.3)
    left = sum(1 for p in alive if same(p))
    return len(targets) - len(alive), max(forced - left, 0), left


# ----------------------------------------------------------------------
# Close an app, step by step (0.6.29): ask first, force only on a second click
# ----------------------------------------------------------------------


def still_running(targets: Iterable[ProcessInfo], proc: Path = PROC) -> list[ProcessInfo]:
    """The targets that are still the same running process (a reused pid is not)."""
    left = []
    for process in targets:
        now = read_process(process.pid, proc)
        if now is not None and now.start_ticks == process.start_ticks:
            left.append(process)
    return left


def copies(targets: Iterable[ProcessInfo]) -> int:
    """How many separate copies of an app are running: processes whose parent
    isn't one of the app's own (a browser's helper processes don't count)."""
    targets = list(targets)
    pids = {p.pid for p in targets}
    return sum(1 for p in targets if p.ppid not in pids)


def ask_to_close(
    targets: list[ProcessInfo],
    proc: Path = PROC,
    kill: Callable[[int, int], None] = os.kill,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    grace: float = 5.0,
) -> list[ProcessInfo]:
    """Ask each process to close (SIGTERM, like "End task"), wait up to `grace`
    seconds, and return the ones still running. Nothing is forced here."""
    alive = still_running(targets, proc)
    for process in alive:
        try:
            kill(process.pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = clock() + grace
    while alive and clock() < deadline:
        sleep(0.25)
        alive = still_running(alive, proc)
    return still_running(alive, proc)


def force_close(
    targets: list[ProcessInfo],
    proc: Path = PROC,
    kill: Callable[[int, int], None] = os.kill,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wait: float = 2.0,
) -> list[ProcessInfo]:
    """Force the targets to close (SIGKILL) and return any still running."""
    alive = still_running(targets, proc)
    for process in alive:
        try:
            kill(process.pid, signal.SIGKILL)
        except OSError:
            pass
    deadline = clock() + wait
    while alive and clock() < deadline:
        sleep(0.1)
        alive = still_running(alive, proc)
    return still_running(alive, proc)
