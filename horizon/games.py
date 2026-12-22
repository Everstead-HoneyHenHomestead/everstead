# SPDX-License-Identifier: GPL-3.0-or-later
"""Steam games in Applications, and notes on Windows programs' shortcuts.

- Steam games and non-Steam games (from horizon/system/steam.py) become
  entries in the Games group. They start only through Steam.
- Wine and Bottles shortcuts get a note when their program or Wine folder
  is gone ("This shortcut points to a Windows program that isn't there any
  more"), and known game launchers (Battle.net, EA app, Ubisoft Connect)
  get "Works best through Steam", with the matching entry in Steam when
  there is one.

Only files are read here; nothing is started.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from horizon.system import steam as st
from horizon.system import wine_shortcuts as ws
from horizon.system.app_groups import GROUP_LABELS, launches_windows_program
from horizon.system.app_sources import SOURCE_TEXT, STEAM

GAMES_GROUP = "games"
STEAM_ICON = "steam"           # the Steam icon from the icon theme, when Steam has none
RUNGAMEID = re.compile(r"steam://rungameid/([0-9]{1,20})")


def desktop_id_for(game: st.SteamGame) -> str:
    return f"steam-game-{game.kind}-{game.game_id}"


def game_entry(game: st.SteamGame, both_kinds: bool = False) -> dict[str, Any]:
    """One Applications entry for a Steam game (the same shape as other apps)."""
    where = "In Steam (Flatpak)" if both_kinds and game.kind == st.FLATPAK else "In Steam"
    icon = game.icon or STEAM_ICON
    description = ("A non-Steam game in your Steam library. It opens through Steam."
                   if game.non_steam else "A game in your Steam library. It opens through Steam.")
    return {
        "name": game.name,
        "description": description,
        "generic_name": "",
        "icon": icon,
        "group": GAMES_GROUP,
        "group_label": GROUP_LABELS[GAMES_GROUP],
        "categories": ["Game"],
        "subtitle": where,
        "steam": {"kind": game.kind, "gameId": game.game_id, "nonSteam": game.non_steam},
        "installations": [{
            "desktop_id": desktop_id_for(game),
            "source_file": "",
            "icon": icon,
            "mime_types": [],
            "source": STEAM,
            "source_text": SOURCE_TEXT[STEAM] if not game.non_steam
            else "A non-Steam game in Steam (it opens through Steam)",
        }],
    }


def steam_ids_in_shortcuts(raw_apps: Iterable[dict]) -> set[str]:
    """Game numbers that already have a desktop shortcut made by Steam."""
    found = set()
    for app in raw_apps:
        match = RUNGAMEID.search(app.get("exec", "") or "")
        if match:
            found.add(match.group(1))
    return found


def add_games(applications: list[dict], raw_apps: Iterable[dict], games: Iterable[st.SteamGame]) -> list[dict]:
    """Applications plus a Games entry for every Steam game that doesn't
    already have a desktop shortcut (Steam's own shortcuts are listed already)."""
    games = list(games)
    have = steam_ids_in_shortcuts(raw_apps)
    both = len({game.kind for game in games}) > 1
    entries = [game_entry(game, both) for game in games if game.game_id not in have]
    return sorted(list(applications) + entries, key=lambda app: app["name"].casefold())


def _launcher_entry(launcher: ws.Launcher, games: list[st.SteamGame]) -> st.SteamGame | None:
    """The Steam entry for a launcher: one that Steam runs with Proton first
    (one that starts Wine itself would crash the same way)."""
    matches = [game for game in games
               if ws.known_launcher(game.name, game.exe) == launcher]
    matches.sort(key=lambda game: (game.runs_wine, not game.windows_program, game.name.casefold()))
    return matches[0] if matches else None


def annotate_shortcuts(applications: list[dict], raw_apps: Iterable[dict], games: Iterable[st.SteamGame],
                       home: Path, steam_kinds: list[str]) -> None:
    """Add notes to Wine and Bottles shortcuts, in place.

    Keys added to an app: note, noteKind ("missing" or "steam"), noteDetail,
    subtitle, steamKind (which Steam "Open Steam" opens, "" if none is
    installed), steamEntryId / steamEntryName (its entry in Steam)."""
    games = list(games)
    exec_of = {app["desktop_id"]: app.get("exec", "") for app in raw_apps}
    bottles: set[str] | None = None
    for app in applications:
        if app.get("steam"):
            continue
        installations = app.get("installations") or []
        if not installations:
            continue
        exec_line = exec_of.get(installations[0].get("desktop_id", ""), "")
        if not launches_windows_program(exec_line):
            continue
        if bottles is None:
            bottles = ws.known_bottles(home)
        check = ws.check_shortcut(exec_line, home, bottles)
        if check.state == ws.MISSING:
            app.update(note=ws.MISSING_NOTE, noteKind="missing", noteDetail=check.missing,
                       subtitle="Program is missing")
            continue
        launcher = ws.known_launcher(app.get("name", ""), exec_line)
        if launcher is None:
            continue
        entry = _launcher_entry(launcher, games)
        kind = entry.kind if entry else (steam_kinds[0] if steam_kinds else "")
        note = ws.STEAM_NOTE + "."
        if not kind:
            note += " Install Steam from Install apps, then add it to Steam."
        app.update(note=note, noteKind="steam", noteDetail=ws.STEAM_REASON, subtitle=ws.STEAM_NOTE,
                   steamKind=kind,
                   steamEntryId=desktop_id_for(entry) if entry else "",
                   steamEntryName=entry.name if entry else "")


def load_applications(home: Path | None = None) -> list[dict]:
    """Everything Applications shows: desktop apps (grouped), Steam games,
    and notes on Windows programs' shortcuts. Reads files only."""
    from horizon.application_discovery import discover_applications, group_applications

    home = Path(home) if home else Path.home()
    raw = discover_applications()
    applications = group_applications(raw)
    try:
        games = st.all_games(home)
    except Exception:        # Steam's files must never stop Applications from opening
        games = []
    applications = add_games(applications, raw, games)
    try:
        annotate_shortcuts(applications, raw, games, home, st.installed_kinds(home))
    except Exception:
        pass
    return applications
