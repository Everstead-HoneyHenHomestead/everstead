# SPDX-License-Identifier: GPL-3.0-or-later
"""Which system settings page opens for each kind of device, on each desktop.

Everstead talks about settings pages by plain ids ("display", "sound",
"wifi", ...). Each desktop opens them differently:

- GNOME (Zorin, Ubuntu): `gnome-control-center <panel>`. A panel exists
  when its `gnome-<panel>-panel.desktop` file is installed.
- Cinnamon (Linux Mint): `cinnamon-settings <module>`. A module exists when
  its `cs_<module>.py` file is installed. Mint uses separate apps for
  Bluetooth (Blueman) and printers (system-config-printer).
- COSMIC (Pop!_OS 24.04): `cosmic-settings <page>`. Its pages can't be
  listed, so they count as present when cosmic-settings is installed.
  (Unverified on a real Pop!_OS: see docs/LAST_REPORT.md.)

If a page isn't available, Everstead shows no button for it rather than one
that fails. Nothing here runs a program: it only looks for files.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

GNOME = "gnome"
CINNAMON = "cinnamon"
COSMIC = "cosmic"

# Every settings page Everstead may open: id -> the name shown to the user.
SETTINGS_PAGES: dict[str, str] = {
    "display": "Display",
    "network": "Network",
    "wifi": "Wi-Fi",
    "sound": "Sound",
    "bluetooth": "Bluetooth",
    "power": "Power",
    "printers": "Printers",
    "background": "Desktop Background",
    "keyboard": "Keyboard",
    "mouse": "Mouse & Touchpad",
    "notifications": "Notifications",
    "sharing": "Sharing",
}

# Kind of device (from the Devices page) -> settings page id.
# Storage has none yet: Everstead's own Drives page comes later in Phase 2.
DEVICE_SETTINGS: dict[str, str | None] = {
    "display": "display",
    "audio": "sound",
    "wired": "network",
    "wifi": "wifi",
    "bluetooth": "bluetooth",
    "printer": "printers",
    "keyboard": "keyboard",
    "mouse": "mouse",
    "touchpad": "mouse",
    "storage": None,
    "other": None,
}


@dataclass(frozen=True)
class Page:
    """How one desktop opens one settings page."""

    program: str                 # looked up with shutil.which
    args: tuple[str, ...]        # added after the program
    # A file that must exist for the page to be there (relative to a data
    # folder such as /usr/share), or "" when the program alone is enough.
    marker: str = ""


def _gnome(panel: str) -> Page:
    return Page("gnome-control-center", (panel,), f"applications/gnome-{panel}-panel.desktop")


def _cinnamon(module: str) -> Page:
    return Page("cinnamon-settings", (module,), f"cinnamon/cinnamon-settings/modules/cs_{module}.py")


def _cosmic(page: str) -> Page:
    return Page("cosmic-settings", (page,))


PRINTER_TOOL = Page("system-config-printer", ())

PAGES: dict[str, dict[str, Page]] = {
    GNOME: {
        "display": _gnome("display"),
        "network": _gnome("network"),
        "wifi": _gnome("wifi"),
        "sound": _gnome("sound"),
        "bluetooth": _gnome("bluetooth"),
        "power": _gnome("power"),
        "printers": _gnome("printers"),
        "background": _gnome("background"),
        "keyboard": _gnome("keyboard"),
        "mouse": _gnome("mouse"),
        "notifications": _gnome("notifications"),
        "sharing": _gnome("sharing"),
    },
    CINNAMON: {
        "display": _cinnamon("display"),
        "network": _cinnamon("network"),
        "wifi": _cinnamon("network"),          # one Network module for both
        "sound": _cinnamon("sound"),
        "bluetooth": Page("blueman-manager", ()),
        "power": _cinnamon("power"),
        "printers": PRINTER_TOOL,
        "background": _cinnamon("backgrounds"),
        "keyboard": _cinnamon("keyboard"),
        "mouse": _cinnamon("mouse"),
        "notifications": _cinnamon("notifications"),   # Mint has no Sharing module
    },
    COSMIC: {
        "display": _cosmic("display"),
        "network": _cosmic("wired"),
        "wifi": _cosmic("wireless"),
        "sound": _cosmic("sound"),
        "bluetooth": _cosmic("bluetooth"),
        "power": _cosmic("power"),
        "printers": PRINTER_TOOL,              # COSMIC Settings has no printer page
        "background": _cosmic("wallpaper"),
        "keyboard": _cosmic("keyboard"),
        "mouse": _cosmic("mouse"),
        "notifications": _cosmic("notifications"),
    },
}


def detect_desktop(current_desktop: str | None = None) -> str | None:
    """GNOME, CINNAMON or COSMIC from XDG_CURRENT_DESKTOP ("zorin:GNOME" -> GNOME)."""
    value = current_desktop if current_desktop is not None else os.environ.get("XDG_CURRENT_DESKTOP", "")
    names = {part.strip().lower() for part in value.split(":") if part.strip()}
    if "cosmic" in names:
        return COSMIC
    if names & {"x-cinnamon", "cinnamon"}:
        return CINNAMON
    if names & {"gnome", "unity"}:
        return GNOME
    return None


def data_folders() -> list[Path]:
    """Where installed desktop files and modules live (XDG_DATA_DIRS)."""
    value = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    return [Path(part) for part in value.split(":") if part]


@dataclass(frozen=True)
class Resolved:
    page_id: str
    name: str
    argv: tuple[str, ...]
    desktop: str


def resolve(
    page_id: str,
    desktop: str | None,
    which: Callable[[str], str | None] = shutil.which,
    folders: Sequence[Path] | None = None,
) -> Resolved | None:
    """How to open this page on this desktop, or None if it isn't there."""
    if page_id not in SETTINGS_PAGES or desktop not in PAGES:
        return None
    page = PAGES[desktop].get(page_id)
    if page is None:
        return None
    program = which(page.program)
    if not program:
        return None
    if page.marker:
        folders = data_folders() if folders is None else folders
        if not any((Path(folder) / page.marker).is_file() for folder in folders):
            return None
    return Resolved(page_id, SETTINGS_PAGES[page_id], (program, *page.args), desktop)


def available_pages(
    desktop: str | None,
    which: Callable[[str], str | None] = shutil.which,
    folders: Sequence[Path] | None = None,
    page_ids: Iterable[str] = SETTINGS_PAGES,
) -> dict[str, Resolved]:
    """Every settings page that really exists on this desktop."""
    found = {}
    for page_id in page_ids:
        resolved = resolve(page_id, desktop, which, folders)
        if resolved:
            found[page_id] = resolved
    return found


def settings_for_device(kind: str, available: dict[str, Resolved]) -> str:
    """The settings page id for a kind of device, or "" if there's none here."""
    page_id = DEVICE_SETTINGS.get(kind)
    return page_id if page_id and page_id in available else ""
