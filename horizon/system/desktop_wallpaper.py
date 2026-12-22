# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the desktop keeps its wallpaper setting (read-only: Everstead never changes it).

GNOME-family desktops (Zorin, Ubuntu, Pop!_OS on GNOME) keep it in
org.gnome.desktop.background: `picture-uri` (light) and `picture-uri-dark`.
Cinnamon (Linux Mint) keeps one picture in org.cinnamon.desktop.background
`picture-uri`. Desktops without either (COSMIC, KDE) have nothing to read, and
Everstead uses its own scenery.

Only fixed commands are built here: `gsettings get <schema> <key>` and
`gsettings monitor <schema>`. Nothing from the setting's value ever goes into
a command.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import unquote, urlparse


@dataclass(frozen=True)
class WallpaperKeys:
    schema: str
    light: str
    dark: Optional[str]     # None: the desktop has one picture for both


GNOME = WallpaperKeys("org.gnome.desktop.background", "picture-uri", "picture-uri-dark")
CINNAMON = WallpaperKeys("org.cinnamon.desktop.background", "picture-uri", None)


def keys_for(desktop: str) -> WallpaperKeys:
    """The wallpaper keys for XDG_CURRENT_DESKTOP (GNOME's unless it's Cinnamon)."""
    return CINNAMON if "cinnamon" in desktop.lower() else GNOME


def read_commands(desktop: str = "",
                  which: Callable[[str], Optional[str]] = shutil.which) -> dict[str, list[str]]:
    """{"light": [...], "dark": [...]} gsettings commands to read the setting
    (empty if gsettings is missing). Without a dark key, both read the light one."""
    tool = which("gsettings")
    if not tool:
        return {}
    keys = keys_for(desktop)
    return {
        "light": [tool, "get", keys.schema, keys.light],
        "dark": [tool, "get", keys.schema, keys.dark or keys.light],
    }


def monitor_command(desktop: str = "",
                    which: Callable[[str], Optional[str]] = shutil.which) -> list[str]:
    """The gsettings command that prints a line whenever the wallpaper setting changes."""
    tool = which("gsettings")
    return [tool, "monitor", keys_for(desktop).schema] if tool else []


def parse_uri(output: Optional[str]) -> Optional[Path]:
    """A local picture path from gsettings' answer ('file:///…'), or None for an
    empty value, an error or anything that isn't a local file."""
    value = (output or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    if not value:
        return None
    if value.startswith("/"):
        return Path(value)
    parsed = urlparse(value)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    path = unquote(parsed.path)
    return Path(path) if path.startswith("/") else None
