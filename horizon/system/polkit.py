# SPDX-License-Identifier: GPL-3.0-or-later
"""Does this person need to type their password for a system permission?

Asked with polkit's own `pkcheck`, WITHOUT --allow-user-interaction, so it
never shows a password window: it only looks the answer up. Distros set
this differently (Ubuntu-family systems let the "sudo" group change
system-wide Flatpaks without a password, for example), so Everstead asks
instead of guessing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Callable

FLATPAK_UNINSTALL = "org.freedesktop.Flatpak.app-uninstall"
FLATPAK_INSTALL = "org.freedesktop.Flatpak.app-install"

YES, INTERACTIVE, NO, UNKNOWN = "yes", "interactive", "no", "unknown"


def can_act(action_id: str, pid: int | None = None,
            run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
            which: Callable[[str], str | None] = shutil.which) -> str:
    """yes (no password), interactive (a password window), no, or unknown."""
    pkcheck = which("pkcheck")
    if not pkcheck:
        return UNKNOWN
    try:
        done = run([pkcheck, "--action-id", action_id, "--process", str(pid or os.getpid())],
                   capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return UNKNOWN
    # pkcheck: 0 authorized, 1 not authorized, 2 a password would be asked for.
    return {0: YES, 1: NO, 2: INTERACTIVE}.get(done.returncode, UNKNOWN)
