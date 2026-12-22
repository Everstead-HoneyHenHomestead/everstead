# SPDX-License-Identifier: GPL-3.0-or-later
"""Shortcuts made by Wine or Bottles for Windows programs: are they still OK?

Reads a shortcut's Exec line (never runs it) to find:

- the Wine prefix ("WINEPREFIX=...", or ~/.wine when none is given) and the
  Windows program it opens ("C:\\...\\Battle.net.lnk", or a Linux path after
  "start /unix"). If either is gone, the shortcut is broken;
- for Bottles shortcuts ("bottles-cli run -b <bottle> ..."), whether that
  bottle still exists.

Also knows the game launchers that crash under plain Wine but work through
Steam (Battle.net, EA app, Ubisoft Connect).

Windows paths ignore upper and lower case, so each part of a path is
looked up that way. Where Wine and Bottles keep things is in this file
and horizon/system/bottles.py.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from horizon.system import bottles as bt
from horizon.system.app_groups import WINDOWS_LAYER_PROGRAMS, BOTTLES_APP_ID

OK = "ok"
MISSING = "missing"
UNKNOWN = "unknown"

MISSING_NOTE = "This shortcut points to a Windows program that isn't there any more."
STEAM_NOTE = "Works best through Steam"
STEAM_REASON = ("This game launcher often crashes when it's started with Wine directly. "
                "Through Steam (which runs it with Proton) it usually works.")

WINE_PROGRAMS = frozenset(p for p in WINDOWS_LAYER_PROGRAMS if p.startswith("wine"))
# `wine start` options that come before the program ("/unix" means a Linux path follows).
START_OPTIONS = frozenset({"unix", "exec", "wait", "min", "max", "b", "l", "w", "progidopen",
                           "high", "low", "normal", "realtime", "abovenormal", "belownormal"})
NATIVE_BOTTLES_FOLDER = Path(".local") / "share" / "bottles" / "bottles"


@dataclass(frozen=True)
class Launcher:
    """A game launcher that works best through Steam."""

    name: str
    words: tuple[str, ...]        # any of these in the name or Exec line (lower case)


KNOWN_LAUNCHERS: tuple[Launcher, ...] = (
    Launcher("Battle.net", ("battle.net",)),
    Launcher("EA app", ("ea app", "eadesktop", "ea desktop")),
    Launcher("Ubisoft Connect", ("ubisoft connect", "ubisoftconnect", "uplay")),
)


@dataclass(frozen=True)
class ShortcutCheck:
    state: str                     # OK, MISSING or UNKNOWN
    missing: str = ""              # what is gone, for "Show details"


def unescape_exec(value: str) -> str:
    """A desktop file's Exec value as written -> the command line it means.

    Desktop files escape backslashes (\\\\) in strings; shlex then handles
    the quoting rules of the Exec key."""
    out: list[str] = []
    index = 0
    while index < len(value):
        ch = value[index]
        if ch == "\\" and index + 1 < len(value):
            nxt = value[index + 1]
            out.append({"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(nxt, "\\" + nxt))
            index += 2
            continue
        out.append(ch)
        index += 1
    return "".join(out)


def exec_words(exec_line: str) -> list[str]:
    text = unescape_exec(exec_line or "")
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _split_env(words: list[str]) -> tuple[dict[str, str], list[str]]:
    env: dict[str, str] = {}
    if words and os.path.basename(words[0]) == "env":
        index = 1
        while index < len(words) and ("=" in words[index] or words[index].startswith("-")):
            if "=" in words[index] and not words[index].startswith("-"):
                key, _, value = words[index].partition("=")
                env[key] = value
            index += 1
        return env, words[index:]
    return env, words


def find_case_insensitive(base: Path, parts: list[str]) -> Path | None:
    """base/parts..., matching each part with upper/lower case ignored."""
    current = base
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            return None
        exact = current / part
        if exact.exists():
            current = exact
            continue
        try:
            names = os.listdir(current)
        except OSError:
            return None
        found = next((name for name in names if name.lower() == part.lower()), None)
        if found is None:
            return None
        current = current / found
    return current


def windows_path(prefix: Path, path: str) -> Path | None:
    """"C:\\Program Files\\X\\x.exe" inside a Wine prefix -> the real file, or None."""
    if len(path) < 3 or path[1] != ":" or not path[0].isalpha():
        return None
    drive = path[0].lower()
    parts = path[2:].replace("\\", "/").split("/")
    base = prefix / "dosdevices" / f"{drive}:"
    if not base.exists() and drive == "c":
        base = prefix / "drive_c"
    if not base.exists():
        return None
    return find_case_insensitive(base, parts)


def check_shortcut(exec_line: str, home: Path, bottle_names: set[str] | None = None) -> ShortcutCheck:
    """Is this Wine or Bottles shortcut's program still there? Only reads files."""
    env, words = _split_env(exec_words(exec_line))
    if not words:
        return ShortcutCheck(UNKNOWN)
    program = os.path.basename(words[0])
    rest = words[1:]
    if program in WINE_PROGRAMS:
        prefix = Path(env.get("WINEPREFIX") or Path(home) / ".wine").expanduser()
        if not prefix.is_dir():
            return ShortcutCheck(MISSING, f"Wine folder: {prefix}")
        if rest and rest[0].lower() == "start":
            rest = rest[1:]
            unix = False
            while rest and rest[0].startswith("/") and rest[0][1:].lower() in START_OPTIONS:
                unix = unix or rest[0].lower() == "/unix"
                rest = rest[1:]
            if unix and rest:
                target = Path(rest[0])
                return ShortcutCheck(OK) if target.exists() else ShortcutCheck(MISSING, f"Program: {target}")
        if not rest:
            return ShortcutCheck(UNKNOWN)
        target_text = rest[0]
        if target_text.startswith("/"):
            return ShortcutCheck(OK) if Path(target_text).exists() else ShortcutCheck(MISSING, f"Program: {target_text}")
        if len(target_text) >= 3 and target_text[1] == ":":
            if windows_path(prefix, target_text) is None:
                return ShortcutCheck(MISSING, f"Program: {target_text}")
            return ShortcutCheck(OK)
        return ShortcutCheck(UNKNOWN)
    bottle = _bottle_of(program, rest)
    if bottle is not None:
        names = bottle_names if bottle_names is not None else known_bottles(home)
        if bottle and bottle not in names:
            return ShortcutCheck(MISSING, f"Bottle: {bottle}")
        return ShortcutCheck(OK) if bottle else ShortcutCheck(UNKNOWN)
    return ShortcutCheck(UNKNOWN)


def _bottle_of(program: str, rest: list[str]) -> str | None:
    """The bottle a Bottles shortcut uses ("" if it doesn't say), or None if
    this isn't a Bottles shortcut."""
    if program == "flatpak":
        if BOTTLES_APP_ID not in rest:
            return None
    elif program not in ("bottles", "bottles-cli"):
        return None
    for index, word in enumerate(rest):
        if word in ("-b", "--bottle") and index + 1 < len(rest):
            return rest[index + 1]
        if word.startswith("--bottle="):
            return word.split("=", 1)[1]
    return ""


def known_bottles(home: Path) -> set[str]:
    """Bottles in the Flatpak's folder and in a non-Flatpak Bottles' folder."""
    names = bt.bottle_names(home)
    folder = Path(home) / NATIVE_BOTTLES_FOLDER
    try:
        for entry in list(os.scandir(folder))[:500]:
            if entry.is_dir():
                names.add(entry.name)
    except OSError:
        pass
    return names


def known_launcher(name: str, exec_line: str = "") -> Launcher | None:
    """Battle.net, EA app or Ubisoft Connect, from a name or Exec line."""
    text = f"{name or ''} {unescape_exec(exec_line or '')}".lower()
    for launcher in KNOWN_LAUNCHERS:
        if any(word in text for word in launcher.words):
            return launcher
    return None
