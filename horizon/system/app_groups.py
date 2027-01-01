# SPDX-License-Identifier: GPL-3.0-or-later
"""Application groups: plain-language groups built from desktop-file categories.

Every app's desktop file lists Categories (freedesktop.org "main" categories
such as Network, Office, Game, plus more specific "additional" ones such as
WebBrowser or Email). Everstead turns them into one plain-language group per app.

How the best group is picked
----------------------------
Apps often list several categories (Steam says "FileTransfer;Game;Network").
The rules below are tried top to bottom and the FIRST category the app lists
that appears in the rules decides its group. The order says which category
describes an app best:

1. Game, then Development: an app that is a game or a programming tool is
   that first, whatever else it lists (Steam is a game shop, not a browser).
2. A few specific kinds of app that say exactly what they are: web
   browsers, email and chat go to Internet even when they also say Office
   (Thunderbird). Terminals, software installers, file managers, printer
   and hardware settings, and the system's own help go to System tools,
   even though most of them also say Utility (Files, Help).
3. Education and Science, then Office.
4. Pictures and video: Video beats Audio, so a player that lists both
   goes to Photos & Video; Audio alone goes to Music; Graphics goes to
   Photos & Video. AudioVideo with neither Audio nor Video (a general media
   player) goes to Photos & Video.
5. The broad ones last: Network (Internet), Settings and System (System
   tools), Utility (Accessories).

Windows programs: Wine's own tools (Configure Wine, Browse C: Drive) and
Bottles say "Wine" in their categories, so a rule puts them in Accessories.
Shortcuts that Wine or Bottles create for installed Windows programs
(Battle.net, for example) usually have no categories at all; Everstead spots
them because their Exec line starts the program through wine or Bottles
(WINDOWS_LAYER_PROGRAMS), and they go to Accessories too.

Apps with no category Everstead knows go to Other.

A few apps can't be placed by category, because their desktop file has
nothing that says what they are. Those are listed by desktop id in
APP_OVERRIDES, which is checked before the rules. Keep that list short:
add a category rule instead whenever a category can do the job.

This is the one place the mapping lives. If a distro or desktop files its
apps differently, adjust GROUP_RULES (or add to it) here. APP_OVERRIDES
is the last resort.
"""

from __future__ import annotations

import os
import shlex
from typing import Iterable

ALL = "all"
OTHER = "other"

# Every group, in the order the buttons are shown: (id, label).
GROUPS: tuple[tuple[str, str], ...] = (
    (ALL, "All"),
    ("internet", "Internet"),
    ("office", "Office"),
    ("photos_video", "Photos & Video"),
    ("music", "Music"),
    ("games", "Games"),
    ("learning", "Learning"),
    ("programming", "Programming"),
    ("system", "System tools"),
    ("accessories", "Accessories"),
    (OTHER, "Other"),
)

GROUP_LABELS: dict[str, str] = dict(GROUPS)

# Category -> group, best match first (see the module notes above).
GROUP_RULES: tuple[tuple[str, str], ...] = (
    ("Game", "games"),
    ("Development", "programming"),
    # Specific kinds of app that say exactly what they are.
    ("WebBrowser", "internet"),
    ("Email", "internet"),
    ("Chat", "internet"),
    ("InstantMessaging", "internet"),
    ("IRCClient", "internet"),
    ("VideoConference", "internet"),
    ("Telephony", "internet"),
    ("TerminalEmulator", "system"),
    ("PackageManager", "system"),
    ("FileManager", "system"),        # Files, Nemo, Caja
    ("Printing", "system"),           # Printers (system-config-printer)
    ("HardwareSettings", "system"),
    ("Documentation", "system"),      # the system Help app (yelp)
    # Main categories.
    ("Education", "learning"),
    ("Science", "learning"),
    ("Office", "office"),
    ("Video", "photos_video"),
    ("Graphics", "photos_video"),
    ("Audio", "music"),
    ("AudioVideo", "photos_video"),
    ("Network", "internet"),
    ("Settings", "system"),
    ("System", "system"),
    ("Utility", "accessories"),
    # Not a freedesktop category, but Wine's tools and Bottles use it.
    ("Wine", "accessories"),
)

# Programs that run Windows software. A desktop file whose Exec line starts
# one of these is a Windows program's shortcut, made by Wine or Bottles.
WINDOWS_LAYER_GROUP = "accessories"
WINDOWS_LAYER_PROGRAMS = frozenset({
    "wine", "wine64", "wine-stable", "wine-development", "wine-staging",
    "bottles", "bottles-cli",
})
BOTTLES_APP_ID = "com.usebottles.bottles"   # Bottles installed as a Flatpak


# Desktop id (without ".desktop") -> group, for apps whose categories
# can't place them. Checked before GROUP_RULES.
APP_OVERRIDES: dict[str, str] = {
    # Font viewers list only "Utility" (freedesktop has no font category).
    "org.gnome.font-viewer": "system",     # GNOME Fonts (Zorin, Ubuntu, Mint)
    "gnome-font-viewer": "system",         # older name of the same app
    "org.gnome.FontManager": "system",     # Font Manager
    "font-manager": "system",
    # Canon's printer driver tools list only "Utility".
    "cnsetuputil2": "system",              # Canon Printer Setup Utility 2
    "cngplp2": "system",                   # Canon UFR II printer settings
}


def parse_categories(value: str) -> list[str]:
    """Split a desktop file's "Categories=" value ("GNOME;GTK;Utility;")."""
    if not isinstance(value, str):
        return []
    return [item.strip() for item in value.split(";") if item.strip()]


def launches_windows_program(exec_line: str) -> bool:
    """True if a desktop file's Exec line runs its program through Wine or Bottles.

    Handles "env WINEPREFIX=... wine-stable ...", full paths such as
    "/usr/bin/wine", and "flatpak run ... com.usebottles.bottles ...".
    Nothing is ever run: the line is only read.
    """
    if not isinstance(exec_line, str) or not exec_line.strip():
        return False
    try:
        words = shlex.split(exec_line)
    except ValueError:              # odd quoting, e.g. Windows paths
        words = exec_line.split()

    index = 0
    if words and os.path.basename(words[0]) == "env":
        index = 1
        while index < len(words) and (
            "=" in words[index] or words[index].startswith("-")
        ):
            index += 1
    if index >= len(words):
        return False

    program = os.path.basename(words[index])
    if program in WINDOWS_LAYER_PROGRAMS:
        return True
    if program == "flatpak":
        return BOTTLES_APP_ID in words[index + 1:]
    return False


def group_for_app(categories: Iterable[str], desktop_id: str = "", exec_line: str = "") -> str:
    """The one group an app belongs in.

    In order: the per-app overrides, then Windows programs (by how they
    start), then the category rules.
    """
    if desktop_id in APP_OVERRIDES:
        return APP_OVERRIDES[desktop_id]
    if launches_windows_program(exec_line):
        return WINDOWS_LAYER_GROUP
    return group_for_categories(categories)


def group_for_categories(categories: Iterable[str], desktop_id: str = "") -> str:
    """The one group an app belongs in, from its desktop-file categories.

    desktop_id (e.g. "org.gnome.font-viewer") is only used for the few
    apps in APP_OVERRIDES.
    """
    if desktop_id in APP_OVERRIDES:
        return APP_OVERRIDES[desktop_id]
    listed = set(categories or ())
    for category, group in GROUP_RULES:
        if category in listed:
            return group
    return OTHER


def available_groups(applications: Iterable[dict]) -> list[dict]:
    """The group buttons to show: All, then every group that has apps.

    Each entry is {"id", "label", "count"}; groups with no apps are left out.
    """
    apps = list(applications)
    counts: dict[str, int] = {}
    for app in apps:
        group = app.get("group", OTHER)
        counts[group] = counts.get(group, 0) + 1

    result = [{"id": ALL, "label": GROUP_LABELS[ALL], "count": len(apps)}]
    for group_id, label in GROUPS:
        if group_id != ALL and counts.get(group_id):
            result.append({"id": group_id, "label": label, "count": counts[group_id]})
    return result
