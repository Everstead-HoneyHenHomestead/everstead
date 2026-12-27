"""Is an app installed, however it was installed? (0.6.31)

Everstead's own lists name apps by their AppStream id ("com.brave.Browser"),
but the same app has another launcher id for each way it can be installed:

- Flatpak: the AppStream id itself ("com.brave.Browser").
- Snap: "<snap>_<app>" ("brave_brave").
- .deb: whatever the package chose ("brave-browser"; Brave's .deb also ships a
  hidden com.brave.Browser launcher, which isn't in the app list).

So an app counts as installed when one of its launchers has the id, or when
its name is the one asked for, or starts with it ("Brave Web Browser"), or its
launcher id is the name in the usual deb or snap shape.
"""

from __future__ import annotations

import re
from typing import Sequence


def _bare(desktop_id: str) -> str:
    return (desktop_id or "").removesuffix(".desktop")


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def find_installed(applications: Sequence[dict], app_id: str, name: str) -> int:
    """The position in `applications` of the installed app, or -1."""
    wanted_id = _bare(app_id)
    wanted = _plain(name)
    joined = wanted.replace(" ", "")
    tiers: list[list[int]] = [[], [], []]
    for index, app in enumerate(applications):
        ids = [_bare(i.get("desktop_id", "")) for i in app.get("installations", []) or []]
        if not ids:
            continue
        if wanted_id and wanted_id in ids:
            return index
        if not wanted:
            continue
        plain = _plain(app.get("name", ""))
        lowered = [i.lower() for i in ids]
        if plain == wanted:
            tiers[0].append(index)
        elif plain.startswith(wanted + " "):
            tiers[1].append(index)
        elif len(joined) >= 3 and any(i == joined or i.startswith(joined + "-") or i == f"{joined}_{joined}"
                                      or i.startswith(joined + "_") for i in lowered):
            tiers[2].append(index)
    for tier in tiers:
        if tier:
            return tier[0]
    return -1
