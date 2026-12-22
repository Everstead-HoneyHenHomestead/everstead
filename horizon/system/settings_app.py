# SPDX-License-Identifier: GPL-3.0-or-later
"""Opening a panel of the system Settings app (gnome-control-center).

Why Settings is restarted instead of reused
-------------------------------------------
When Settings is already running, `gnome-control-center <panel>` does not
open a new window: it hands the request to the running copy and exits.
The running copy switches panel and asks for its window to be brought to
the front. On Wayland, GNOME only allows that with an "activation token"
from the app the user clicked in, and Everstead (a Qt app) has no way to
pass one. So the request is quietly turned down: the window stays hidden
behind Everstead, minimised or on another workspace, and nothing seems to
happen. A newly started Settings window *is* brought to the front.

So when Settings is already running, Everstead first asks it to quit through
Settings' own Quit action (the same as choosing Quit in its menu). If it is
still there after a few seconds, it is stuck, and Everstead stops it. Only
processes that are exactly the Settings app AND belong to the current user
are ever stopped. Then Settings is started fresh at the requested panel.

Everything here blocks for up to a few seconds: run it off the GUI thread.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from horizon.system.settings_panels import (
    GNOME,
    SETTINGS_PAGES,
    detect_desktop,
    resolve,
)

SETTINGS_APP = "gnome-control-center"
# The kernel cuts process names to 15 characters ("gnome-control-c").
_SHORT_NAME = SETTINGS_APP[:15]

BUS_NAME = "org.gnome.Settings"
OBJECT_PATH = "/org/gnome/Settings"

# The only settings pages Everstead opens (id -> name shown to the user).
# Which program opens each one on which desktop: horizon/system/settings_panels.py.
SETTINGS_PANELS = SETTINGS_PAGES

QUIT_WAIT = 3.0      # seconds Settings gets to quit by itself
STOP_WAIT = 2.0      # seconds after asking a stuck copy to stop
KILL_WAIT = 1.0      # seconds after forcing it to stop
POLL = 0.05


# ----------------------------------------------------------------------
# Finding the user's own Settings app
# ----------------------------------------------------------------------


def is_own_settings_app(pid: int, uid: int, proc_root: Path = Path("/proc")) -> bool:
    """True only if this live process is the Settings app and runs as this user.

    A finished process waiting to be collected (a "zombie") has no command
    line, so it never counts: it no longer holds anything.
    """
    if pid == os.getpid():
        return False
    base = Path(proc_root) / str(pid)
    try:
        status = (base / "status").read_text(errors="replace")
        cmdline = (base / "cmdline").read_bytes()
    except OSError:
        return False

    name = ""
    real_uid = None
    for line in status.splitlines():
        if line.startswith("Name:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Uid:"):
            fields = line.split(":", 1)[1].split()
            if fields and fields[0].isdigit():
                real_uid = int(fields[0])
    if name != _SHORT_NAME or real_uid != uid:
        return False

    # The short name could belong to something else; the program's own
    # name (first word of its command line) must match exactly.
    program = cmdline.split(b"\0", 1)[0].decode(errors="replace")
    return os.path.basename(program) == SETTINGS_APP


def own_settings_app_pids(uid: int, proc_root: Path = Path("/proc")) -> list[int]:
    """Process ids of the current user's running Settings app (empty if none)."""
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return []
    return sorted(
        int(entry) for entry in entries
        if entry.isdigit() and is_own_settings_app(int(entry), uid, proc_root)
    )


# ----------------------------------------------------------------------
# Closing it
# ----------------------------------------------------------------------


def _wait_until_gone(
    pids: list[int], uid: int, proc_root: Path, seconds: float,
    sleep: Callable[[float], None],
) -> list[int]:
    """Wait up to `seconds` for these processes to end; returns those still running."""
    left = [pid for pid in pids if is_own_settings_app(pid, uid, proc_root)]
    waited = 0.0
    while left and waited < seconds:
        sleep(POLL)
        waited += POLL
        left = [pid for pid in left if is_own_settings_app(pid, uid, proc_root)]
    return left


def stop_settings_app(
    pids: list[int],
    uid: int,
    proc_root: Path = Path("/proc"),
    send: Callable[[int, int], None] = os.kill,
    sleep: Callable[[float], None] = time.sleep,
) -> list[int]:
    """Stop a stuck Settings app: ask it to end, then force it if it doesn't.

    Every process is checked again right before each signal, so a process
    id that was reused by another program is never touched.
    Returns the ids still running afterwards.
    """

    def signal_all(targets: list[int], sig: int) -> None:
        for pid in targets:
            if not is_own_settings_app(pid, uid, proc_root):
                continue
            try:
                send(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass

    signal_all(pids, signal.SIGTERM)
    left = _wait_until_gone(pids, uid, proc_root, STOP_WAIT, sleep)
    if left:
        signal_all(left, signal.SIGKILL)
        left = _wait_until_gone(left, uid, proc_root, KILL_WAIT, sleep)
    return left


def quit_command(which: Callable[[str], "str | None"] = shutil.which) -> list[str] | None:
    """Ask Settings to quit through its own Quit action (as its menu does)."""
    gdbus = which("gdbus")
    if not gdbus:
        return None
    return [
        gdbus, "call", "--session",
        "--dest", BUS_NAME,
        "--object-path", OBJECT_PATH,
        "--method", "org.gtk.Actions.Activate",
        "quit", "[]", "{}",
    ]


def _run_quiet(argv: Sequence[str], timeout: float) -> bool:
    try:
        result = subprocess.run(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _launch_and_collect(argv: Sequence[str]) -> bool:
    """Start Settings in its own session, and collect it when it ends.

    Collecting it means it never lingers as a finished "zombie" process.
    """
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    threading.Thread(target=process.wait, name="settings-app-wait", daemon=True).start()
    return True


# ----------------------------------------------------------------------
# Opening a panel
# ----------------------------------------------------------------------


@dataclass
class SettingsSystem:
    """How Everstead reaches the system. Tests replace these."""

    which: Callable[[str], "str | None"] = shutil.which
    uid: Callable[[], int] = os.getuid
    proc_root: Path = Path("/proc")
    run: Callable[[Sequence[str], float], bool] = _run_quiet
    launch: Callable[[Sequence[str]], bool] = _launch_and_collect
    send: Callable[[int, int], None] = os.kill
    sleep: Callable[[float], None] = time.sleep
    desktop: Callable[[], "str | None"] = detect_desktop
    # Where installed panels are looked for; None means the system's own.
    folders: "Sequence[Path] | None" = None


@dataclass(frozen=True)
class OpenResult:
    ok: bool
    message: str
    restarted: bool = False      # a running Settings was closed first
    forced: bool = False         # ...and it had to be stopped (it was stuck)
    details: list[str] = field(default_factory=list)


def open_settings_panel(panel_id: str, system: SettingsSystem | None = None) -> OpenResult:
    """Open an approved settings page so that its window really appears.

    On GNOME a running Settings is closed and started again (see the notes
    at the top). Other desktops' settings apps are simply started.
    """
    system = system or SettingsSystem()
    if panel_id not in SETTINGS_PANELS:
        return OpenResult(False, "This system settings panel is not approved.")
    name = SETTINGS_PANELS[panel_id]

    desktop = system.desktop()
    page = resolve(panel_id, desktop, system.which, system.folders)
    if page is None:
        if desktop is None:
            return OpenResult(False, "Everstead doesn't know how to open settings on this desktop yet.")
        return OpenResult(False, f"Could not find the {name} settings on this computer.")

    restarted = forced = False
    if desktop == GNOME:
        uid = system.uid()
        running = own_settings_app_pids(uid, system.proc_root)
        if running:
            restarted = True
            command = quit_command(system.which)
            if command:
                system.run(command, 5.0)
            left = _wait_until_gone(running, uid, system.proc_root, QUIT_WAIT, system.sleep)
            if left:
                forced = True
                left = stop_settings_app(left, uid, system.proc_root, system.send, system.sleep)
            if left:
                return OpenResult(
                    False,
                    "The Settings app is stuck and couldn't be closed. "
                    "Try logging out and back in.",
                    restarted, forced,
                )

    if not system.launch(list(page.argv)):
        return OpenResult(False, f"Could not open {name} settings.", restarted, forced)
    return OpenResult(True, f"Opening {name} settings…", restarted, forced)
