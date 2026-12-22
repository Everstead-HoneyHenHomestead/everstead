# SPDX-License-Identifier: GPL-3.0-or-later
"""Whether the desktop wants animations: the system's reduced-motion setting.

GNOME-family desktops (Zorin, Ubuntu, Pop!_OS) keep it in
org.gnome.desktop.interface enable-animations (Settings -> Accessibility ->
Reduce animation). Cinnamon (Linux Mint) keeps its own copy under
org.cinnamon.desktop.interface. Read through `gsettings` (fixed commands from ``queries``); if the tool or
the key is missing, animations count as on.
"""

from __future__ import annotations

import shutil
from typing import Callable, Optional

# Tried in order; the first readable key wins.
ANIMATION_KEYS: tuple[tuple[str, str], ...] = (
    ("org.gnome.desktop.interface", "enable-animations"),
    ("org.cinnamon.desktop.interface", "enable-animations"),
)

def queries(desktop: str = "",
            which: Callable[[str], Optional[str]] = shutil.which) -> list[list[str]]:
    """The fixed gsettings commands to try, in order (none if gsettings is missing).
    ``desktop`` is XDG_CURRENT_DESKTOP; on Cinnamon its own key is read first."""
    tool = which("gsettings")
    if not tool:
        return []
    keys = list(ANIMATION_KEYS)
    if "cinnamon" in desktop.lower():
        keys.reverse()
    return [[tool, "get", schema, key] for schema, key in keys]


def parse(output: Optional[str]) -> Optional[bool]:
    """gsettings' answer as True/False, or None if it isn't one."""
    value = (output or "").strip().lower()
    if value in ("true", "false"):
        return value == "true"
    return None
