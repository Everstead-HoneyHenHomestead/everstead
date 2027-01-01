# SPDX-License-Identifier: GPL-3.0-or-later
"""Where an installed app came from, in plain language.

Worked out from where its desktop file lives (and, for Windows programs,
how it starts). No package tool is run. These folders are the usual ones on
Ubuntu-family systems; add others here if a distro uses different ones.
"""

from __future__ import annotations

from pathlib import Path

APT = "apt"
FLATPAK = "flatpak"
SNAP = "snap"
WINE = "wine"
STEAM = "steam"
USER = "user"
UNKNOWN = "unknown"

SOURCE_TEXT = {
    APT: "Installed from your system's software (apt)",
    FLATPAK: "Installed as a Flatpak",
    SNAP: "Installed as a Snap",
    WINE: "A Windows program (through Wine or Bottles)",
    STEAM: "A game in Steam (it opens through Steam)",
    USER: "A shortcut added for you only",
    UNKNOWN: "Not known",
}

# Folders that hold the system's own packaged apps.
SYSTEM_APP_FOLDERS = (
    "/usr/share/applications",
    "/usr/share/zorin/applications",
    "/usr/share/ubuntu/applications",
    "/usr/share/cinnamon/applications",
    "/usr/share/pop/applications",
)


def app_source(source_file: str, windows_program: bool = False,
               home: Path | None = None) -> str:
    """One of APT, FLATPAK, SNAP, WINE, USER or UNKNOWN.

    Where the desktop file lives decides first, so Wine's own tools and
    Bottles (installed with apt or Flatpak) say so. A Windows program is a
    shortcut in the user's own folder that starts through Wine or Bottles.
    """
    path = str(source_file)
    if "/flatpak/exports/share/applications/" in path:
        return FLATPAK
    if path.startswith("/var/lib/snapd/desktop/") or path.startswith("/snap/"):
        return SNAP
    if any(path.startswith(folder + "/") for folder in SYSTEM_APP_FOLDERS):
        return APT
    home_apps = str(Path(home or Path.home()) / ".local/share/applications") + "/"
    if path.startswith(home_apps):
        return WINE if windows_program or "/applications/wine/" in path else USER
    return WINE if windows_program else UNKNOWN
