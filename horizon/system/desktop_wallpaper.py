# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the desktop keeps its wallpaper setting (read-only: Everstead never changes it).

GNOME-family desktops (Zorin, Ubuntu, Pop!_OS on GNOME) keep it in
org.gnome.desktop.background: `picture-uri` (light) and `picture-uri-dark`.
Cinnamon (Linux Mint) keeps one picture in org.cinnamon.desktop.background
`picture-uri`. Any other desktop (XFCE, COSMIC, KDE, or no XDG_CURRENT_DESKTOP)
gets nothing read at all, and Everstead uses its own scenery: GNOME's keys can
still be installed there with an old picture in them.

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


def keys_for(desktop: str) -> Optional[WallpaperKeys]:
    """The wallpaper keys for XDG_CURRENT_DESKTOP, or None for a desktop Everstead
    doesn't know (XFCE, KDE, an empty value...). GNOME's keys are never guessed:
    on another desktop they can still hold GNOME's old picture, which would be
    the wrong wallpaper. Everstead shows its own scenery instead."""
    parts = {part.strip().lower() for part in desktop.split(":") if part.strip()}
    if parts & {"x-cinnamon", "cinnamon"}:
        return CINNAMON
    if parts & {"gnome", "unity", "budgie"}:     # Zorin, Ubuntu, Pop!_OS 22.04, Budgie: "…:GNOME"
        return GNOME
    return None


def read_commands(desktop: str = "",
                  which: Callable[[str], Optional[str]] = shutil.which) -> dict[str, list[str]]:
    """{"light": [...], "dark": [...]} gsettings commands to read the setting
    (empty if gsettings is missing or the desktop isn't known). Without a dark
    key, both read the light one."""
    tool = which("gsettings")
    keys = keys_for(desktop)
    if not tool or keys is None:
        return {}
    return {
        "light": [tool, "get", keys.schema, keys.light],
        "dark": [tool, "get", keys.schema, keys.dark or keys.light],
    }


def monitor_command(desktop: str = "",
                    which: Callable[[str], Optional[str]] = shutil.which) -> list[str]:
    """The gsettings command that prints a line whenever the wallpaper setting changes."""
    tool = which("gsettings")
    keys = keys_for(desktop)
    return [tool, "monitor", keys.schema] if tool and keys else []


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
