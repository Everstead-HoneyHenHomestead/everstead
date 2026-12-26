# SPDX-License-Identifier: GPL-3.0-or-later
"""The apps this computer uses for everyday jobs (email, web, music, photos…).

The system's own default for a kind of file or link comes from ``xdg-mime``
(it reads the desktop's choices in mimeapps.list on every freedesktop
desktop: GNOME, Cinnamon, XFCE, KDE). Jobs without a file type (calculator,
camera, screenshots) use a list of well-known apps from each desktop. Read
only; never changes a default. (Dec 26, 0.6.15.)
"""

from __future__ import annotations

import configparser
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable

from horizon.application_discovery import data_directories

DESKTOP_ID = re.compile(r"^[A-Za-z0-9_.+-]{1,150}\.desktop$")
MIME = re.compile(r"^[a-z0-9.+-]+/[a-zA-Z0-9.+-]+$")


def default_desktop_id(mime: str, which: Callable[[str], str | None] = shutil.which,
                       run: Callable = subprocess.run) -> str:
    """The desktop's default app for ``mime`` ("thunderbird.desktop"), or "" if
    none is set or it can't be read."""
    if not MIME.match(mime or ""):
        return ""
    tool = which("xdg-mime")
    if not tool:
        return ""
    try:
        result = run([tool, "query", "default", mime], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    found = (result.stdout or "").strip().split(";")[0].strip()
    return found if DESKTOP_ID.match(found) else ""


def desktop_file(desktop_id: str, directories: Iterable[Path] | None = None) -> Path | None:
    """Where an installed app's .desktop file is, or None."""
    if not DESKTOP_ID.match(desktop_id or ""):
        return None
    for directory in directories if directories is not None else data_directories():
        path = Path(directory) / "applications" / desktop_id
        if path.is_file():
            return path
    return None


def app_name(path: Path) -> str:
    """The app's name from its .desktop file; "" if it's hidden or unreadable."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
        entry = parser["Desktop Entry"]
    except (configparser.Error, KeyError, OSError, UnicodeDecodeError):
        return ""
    if entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true":
        return ""
    return " ".join(entry.get("Name", "").split())[:80]


def is_web_browser(desktop_id: str, directories: Iterable[Path] | None = None) -> bool:
    """True if the app says it's a web browser (Categories=WebBrowser)."""
    path = desktop_file(desktop_id, directories)
    if path is None:
        return False
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
        categories = parser["Desktop Entry"].get("Categories", "")
    except (configparser.Error, KeyError, OSError, UnicodeDecodeError):
        return False
    return "WebBrowser" in categories.split(";")


def installed_app(desktop_ids: Iterable[str], directories: Iterable[Path] | None = None) -> tuple[str, str]:
    """(desktop id, name) of the first of these apps that is installed and shown,
    or ("", "")."""
    directories = list(directories) if directories is not None else data_directories()
    for desktop_id in desktop_ids:
        path = desktop_file(desktop_id, directories)
        if path is not None:
            name = app_name(path)
            if name:
                return desktop_id, name
    return "", ""
