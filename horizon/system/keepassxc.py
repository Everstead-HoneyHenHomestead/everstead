# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding KeePassXC and opening the vault in it (vault step V2).

KeePassXC opens Everstead's vault (a standard KDBX 4 file) with the Recovery
Key. Everstead hands the key over privately on KeePassXC's standard input
(``--pw-stdin``): never on the command line or the screen, never copied
(Dec 11). The vault service then locks Everstead's copy, so the two apps
never edit the file at the same time.

Where KeePassXC comes from differs between systems, so it's looked up here:

- the system package (``keepassxc`` on the PATH, e.g. from apt): preferred;
- the Flatpak ``org.keepassxc.KeePassXC`` (Flathub);
- the Snap: refused with a plain reason, because snaps can't read hidden
  folders such as ``~/.local/share`` where the vault lives.

If KeePassXC is already running, it opens the file but asks for the key
itself (it only reads the key when it starts), so Everstead says so.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

FLATPAK_ID = "org.keepassxc.KeePassXC"
FLATPAK_FOLDERS = (Path("/var/lib/flatpak/app"), Path.home() / ".local/share/flatpak/app")
SNAP_BIN = "/snap/bin/"


@dataclass(frozen=True)
class KeePassXC:
    """How to start KeePassXC on this PC. ``kind`` is "system", "flatpak" or "snap"."""

    kind: str
    argv: tuple[str, ...]


def find(which: Callable[[str], Optional[str]] = shutil.which,
         flatpak_folders: Sequence[Path] = FLATPAK_FOLDERS) -> Optional[KeePassXC]:
    """KeePassXC on this PC, or None if it isn't installed."""
    program = which("keepassxc")
    snap = None
    if program:
        resolved = os.path.realpath(program)
        if program.startswith(SNAP_BIN) or resolved.endswith("/usr/bin/snap"):
            snap = KeePassXC("snap", (program,))
        else:
            return KeePassXC("system", (program,))
    flatpak = which("flatpak")
    if flatpak and any((Path(folder) / FLATPAK_ID / "current").exists()
                       for folder in flatpak_folders):
        return KeePassXC("flatpak", (flatpak, "run", FLATPAK_ID))
    return snap


def open_vault(program: KeePassXC, vault: Path, key: str, token: str = "",
               popen: Callable[..., subprocess.Popen] = subprocess.Popen) -> bool:
    """Start KeePassXC on ``vault`` and give it ``key`` on its standard input.
    Returns False if it couldn't be started."""
    if program.kind == "snap":
        return False
    argv = list(program.argv) + ["--pw-stdin", str(vault)]
    env = dict(os.environ)
    if token:
        env["XDG_ACTIVATION_TOKEN"] = token
        env["DESKTOP_STARTUP_ID"] = token
    try:
        process = popen(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, env=env, close_fds=True,
                        start_new_session=True)
    except OSError:
        return False
    try:
        process.stdin.write((key + "\n").encode("utf-8"))
    except (OSError, ValueError):
        pass        # a KeePassXC already running took the file without reading the key
    finally:
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
    # Collect it when it closes, so it doesn't linger as a finished process.
    threading.Thread(target=process.wait, daemon=True).start()
    return True
