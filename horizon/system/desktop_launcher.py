# SPDX-License-Identifier: GPL-3.0-or-later
"""Putting an app's launcher on the desktop.

The launcher is a copy of the app's own desktop file, put in the user's
Desktop folder. Desktops differ in what makes such a launcher start the
app instead of showing it as a text file ("trusting" it):

- GNOME's desktop icons (Zorin, Ubuntu): the file must be executable AND
  carry the file attribute metadata::trusted = "true".
- Cinnamon (Linux Mint, Nemo's desktop): an executable launcher works; the
  same attribute is set too, which Nemo accepts.
- Desktops without desktop icons (Pop!_OS COSMIC by default): the file is
  still put in the Desktop folder, but nothing shows on screen. Everstead
  says so.

Everything here touches the disk or runs `gio`: call it off the GUI thread.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

# Desktops known to show icons on the desktop (from XDG_CURRENT_DESKTOP).
DESKTOPS_WITH_ICONS = frozenset({"GNOME", "X-Cinnamon", "Cinnamon", "MATE", "XFCE", "Unity"})
DESKTOPS_WITHOUT_ICONS = frozenset({"COSMIC", "pop:COSMIC"})


def desktop_folder(home: Path | None = None, config_home: Path | None = None) -> Path | None:
    """The user's Desktop folder (from user-dirs.dirs), if it exists inside home."""
    home = Path(home or Path.home()).resolve()
    config_home = Path(config_home or os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    candidate = home / "Desktop"
    try:
        text = (config_home / "user-dirs.dirs").read_text(errors="replace")
    except OSError:
        text = ""
    match = re.search(r'^XDG_DESKTOP_DIR="([^"]*)"', text, re.MULTILINE)
    if match:
        value = match.group(1).replace("$HOME", str(home))
        if value.startswith("/"):
            candidate = Path(value)
    try:
        real = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not real.is_dir() or real == home or home not in real.parents:
        return None
    return real


def trust_command(launcher: Path, which: Callable[[str], str | None] = shutil.which) -> list[str] | None:
    """The command that marks a launcher as trusted, or None if gio is missing."""
    gio = which("gio")
    if not gio:
        return None
    return [gio, "set", "-t", "string", str(launcher), "metadata::trusted", "true"]


def shows_desktop_icons(current_desktop: str) -> bool | None:
    """True / False if known for this desktop, None if Everstead can't tell."""
    names = {part for part in current_desktop.split(":") if part}
    if names & DESKTOPS_WITHOUT_ICONS:
        return False
    if names & DESKTOPS_WITH_ICONS:
        return True
    return None


@dataclass(frozen=True)
class AddResult:
    ok: bool
    message: str


def _run(argv: Sequence[str]) -> int:
    try:
        return subprocess.run(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=10, check=False,
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return -1


def add_to_desktop(
    source_file: str,
    desktop_id: str,
    app_name: str,
    folder: Path | None,
    current_desktop: str = "",
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[[Sequence[str]], int] = _run,
) -> AddResult:
    """Copy an app's launcher to the Desktop folder and mark it trusted."""
    if folder is None:
        return AddResult(False, "You don't have a Desktop folder, so nothing was added.")
    if not desktop_id or "/" in desktop_id or desktop_id.startswith("."):
        return AddResult(False, "This app can't be added to the desktop.")
    target = folder / f"{desktop_id}.desktop"
    if os.path.lexists(target):
        return AddResult(True, f"{app_name} is already on your desktop.")
    try:
        with open(source_file, "rb") as reader, open(target, "xb") as writer:
            writer.write(reader.read())
        os.chmod(target, 0o755)
    except FileExistsError:
        return AddResult(True, f"{app_name} is already on your desktop.")
    except OSError:
        return AddResult(False, f"{app_name} couldn't be added to your desktop.")

    command = trust_command(target, which)
    trusted = command is not None and run(command) == 0
    icons = shows_desktop_icons(current_desktop)
    if icons is False:
        return AddResult(True, f"{app_name} was added to your Desktop folder. "
                               "This desktop doesn't show icons, so you'll find it in My Files.")
    if not trusted:
        return AddResult(True, f"{app_name} was added to your desktop. If it asks, "
                               "right-click it and choose \"Allow Launching\".")
    return AddResult(True, f"{app_name} was added to your desktop.")
