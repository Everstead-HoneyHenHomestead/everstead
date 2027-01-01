# SPDX-License-Identifier: GPL-3.0-or-later
"""Make Ctrl+Alt+Del open Everstead's close-an-app list, like Windows' Task
Manager (tester, Dec 27, 0.6.38). Opt-in, with an easy undo.

On GNOME-based desktops (Zorin OS, Ubuntu, Pop!_OS 22.04) Ctrl+Alt+Del is a
shortcut of the desktop's own settings daemon: by default it opens the Log Out
window. Turning this on:

1. remembers every media-keys shortcut that uses Ctrl+Alt+Del (normally just
   "logout") and takes Ctrl+Alt+Del out of it, so the two don't fight;
2. adds one custom shortcut, "Everstead: close an app", that runs
   ``everstead --close-app``.

Undo removes Everstead's shortcut and puts the remembered ones back exactly.
Only the user's own desktop settings change (gsettings, no password). Other
desktops (Cinnamon, KDE, COSMIC...) are told plainly that it isn't available
there yet; nothing is changed.

Every value written here is fixed text or the path of Everstead's own launcher,
never anything typed or suggested by an AI.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from horizon import brand

MEDIA_KEYS = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_SCHEMA = MEDIA_KEYS + ".custom-keybinding"
CUSTOM_LIST = "custom-keybindings"
OUR_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/everstead-close-app/"
OUR_NAME = "Everstead: close an app"
ACCEL = "<Control><Alt>Delete"
ACCELS = frozenset({"<Control><Alt>Delete", "<Primary><Alt>Delete", "<Ctrl><Alt>Delete",
                    "<Alt><Control>Delete", "<Alt><Primary>Delete", "<Control><Alt>KP_Delete"})
FLAG = "--close-app"
STATE_FILE = "ctrl-alt-del.json"

# What each media-keys action is called, for the "what it did before" line.
KEY_NAMES = {"logout": "open the Log Out window", "power": "open the Power Off window",
             "screensaver": "lock the screen", "reboot": "restart the computer"}

NOT_HERE = ("This only works on GNOME-based desktops for now, such as Zorin OS and Ubuntu. "
            "Nothing was changed.")
NO_GSETTINGS = "Your desktop's settings tool (gsettings) isn't available. Nothing was changed."
NO_LAUNCHER = ("Everstead isn't installed as an app on this computer (it's running from a folder), "
               "so the shortcut would have nothing to open. Nothing was changed.")
TIMEOUT = 5.0

Runner = Callable[[Sequence[str]], "tuple[int, str] | None"]


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str


@dataclass(frozen=True)
class Status:
    available: bool          # this desktop's Ctrl+Alt+Del can be changed
    on: bool                 # Everstead's shortcut is set up
    before: str = ""         # what Ctrl+Alt+Del did before ("open the Log Out window")
    problem: str = ""        # why it isn't available, in plain language


def _run(argv: Sequence[str]) -> "tuple[int, str] | None":
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, (done.stdout or "").strip()


def is_gnome(environ: Optional[dict] = None) -> bool:
    """GNOME-based (Zorin "zorin:GNOME", Ubuntu "ubuntu:GNOME", Pop "pop:GNOME")."""
    env = os.environ if environ is None else environ
    desktop = (env.get("XDG_CURRENT_DESKTOP") or "").lower().split(":")
    return "gnome" in desktop and not {"cinnamon", "x-cinnamon", "kde", "cosmic", "mate", "xfce"} & set(desktop)


def gvariant_strings(values: Sequence[str]) -> str:
    """A GVariant text array of strings: ['a', 'b'] (an empty one is @as [])."""
    if not values:
        return "@as []"
    return "[" + ", ".join(gvariant_string(v) for v in values) + "]"


def gvariant_string(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def parse_strings(text: str) -> list[str] | None:
    """gsettings' printout of a string array ("['<Control><Alt>Delete']", "@as []")."""
    text = (text or "").strip()
    if text.startswith("@as"):
        text = text[3:].strip()
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return None
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return list(value)
    return None


class CtrlAltDel:
    """Reads and changes the Ctrl+Alt+Del shortcut. Tests pass a fake runner."""

    def __init__(self, run: Runner = _run, which: Callable[[str], Optional[str]] = shutil.which,
                 state_dir: Optional[Path] = None, environ: Optional[dict] = None) -> None:
        self._run = run
        self._which = which
        self._state = (state_dir or brand.config_dir()) / STATE_FILE
        self._environ = environ

    # -- reading -----------------------------------------------------------------

    def _gsettings(self) -> Optional[str]:
        return self._which("gsettings")

    def _get(self, gs: str, schema: str, key: str) -> Optional[str]:
        out = self._run([gs, "get", schema, key])
        return out[1] if out and out[0] == 0 else None

    def _keys(self, gs: str) -> list[str]:
        out = self._run([gs, "list-keys", MEDIA_KEYS])
        return sorted(out[1].split()) if out and out[0] == 0 else []

    def _custom_list(self, gs: str) -> list[str] | None:
        text = self._get(gs, MEDIA_KEYS, CUSTOM_LIST)
        return parse_strings(text) if text is not None else None

    def _saved(self) -> dict:
        try:
            data = json.loads(self._state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def remembered(self) -> bool:
        """Everstead changed Ctrl+Alt+Del and hasn't put it back yet."""
        return self._state.is_file()

    def status(self) -> Status:
        if not is_gnome(self._environ):
            return Status(False, False, problem=NOT_HERE)
        gs = self._gsettings()
        if not gs:
            return Status(False, False, problem=NO_GSETTINGS)
        custom = self._custom_list(gs)
        if custom is None:
            return Status(False, False, problem=NOT_HERE)
        on = OUR_PATH in custom
        if on:
            saved = self._saved().get("keys", {})
            before = ", ".join(KEY_NAMES.get(k, k) for k in saved) if isinstance(saved, dict) else ""
        else:
            before = ", ".join(KEY_NAMES.get(k, k) for k in self._bound_keys(gs))
        return Status(True, on, before=before)

    def _bound_keys(self, gs: str) -> dict[str, list[str]]:
        """Media-keys shortcuts that use Ctrl+Alt+Del now: {key: its whole value}."""
        found = {}
        for key in self._keys(gs):
            if key == CUSTOM_LIST:
                continue
            value = parse_strings(self._get(gs, MEDIA_KEYS, key) or "")
            if value and ACCELS & set(value):
                found[key] = value
        return found

    # -- changing ----------------------------------------------------------------

    def _set(self, gs: str, schema: str, key: str, value: str) -> bool:
        out = self._run([gs, "set", schema, key, value])
        return bool(out) and out[0] == 0

    def turn_on(self) -> Result:
        if not is_gnome(self._environ):
            return Result(False, NOT_HERE)
        gs = self._gsettings()
        if not gs:
            return Result(False, NO_GSETTINGS)
        launcher = self._which("everstead")
        if not launcher:
            return Result(False, NO_LAUNCHER)
        custom = self._custom_list(gs)
        if custom is None:
            return Result(False, NOT_HERE)
        if OUR_PATH in custom:
            return Result(True, "Ctrl+Alt+Del already opens Everstead's close-an-app list.")
        bound = self._bound_keys(gs)
        # Remember first, so undo can always put things back.
        try:
            self._state.parent.mkdir(parents=True, exist_ok=True)
            self._state.write_text(json.dumps({"keys": bound}, indent=1), encoding="utf-8")
        except OSError:
            return Result(False, "Everstead couldn't save what Ctrl+Alt+Del does now. Nothing was changed.")
        relocatable = f"{CUSTOM_SCHEMA}:{OUR_PATH}"
        steps_ok = (self._set(gs, relocatable, "name", gvariant_string(OUR_NAME))
                    and self._set(gs, relocatable, "command", gvariant_string(f"{launcher} {FLAG}"))
                    and self._set(gs, relocatable, "binding", gvariant_string(ACCEL)))
        if steps_ok:
            for key, value in bound.items():
                kept = [v for v in value if v not in ACCELS]
                steps_ok = steps_ok and self._set(gs, MEDIA_KEYS, key, gvariant_strings(kept))
        if steps_ok:
            steps_ok = self._set(gs, MEDIA_KEYS, CUSTOM_LIST, gvariant_strings(custom + [OUR_PATH]))
        if not steps_ok:
            self.turn_off()
            return Result(False, "Your desktop didn't accept the new shortcut. Everything was put back.")
        return Result(True, "Done. Press Ctrl+Alt+Del to choose an app to close. To undo it, use "
                            "Settings → Keyboard in Everstead.")

    def turn_off(self) -> Result:
        """Remove Everstead's shortcut and put back what Ctrl+Alt+Del did before."""
        gs = self._gsettings()
        if not gs:
            return Result(False, NO_GSETTINGS)
        problems = []
        custom = self._custom_list(gs)
        if custom is not None and OUR_PATH in custom:
            if not self._set(gs, MEDIA_KEYS, CUSTOM_LIST,
                             gvariant_strings([p for p in custom if p != OUR_PATH])):
                problems.append("Everstead's shortcut")
        relocatable = f"{CUSTOM_SCHEMA}:{OUR_PATH}"
        for key in ("name", "command", "binding"):
            self._run([gs, "reset", relocatable, key])
        saved = self._saved().get("keys", {})
        if isinstance(saved, dict):
            for key, value in saved.items():
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    continue
                if key not in self._keys(gs):
                    continue
                now = parse_strings(self._get(gs, MEDIA_KEYS, key) or "") or []
                # Put the shortcut back, keeping anything the person added since.
                wanted = value + [v for v in now if v not in value]
                if now != wanted and not self._set(gs, MEDIA_KEYS, key, gvariant_strings(wanted)):
                    problems.append(KEY_NAMES.get(key, key))
        if problems:
            return Result(False, "Some of it couldn't be put back: " + ", ".join(problems) + ".")
        try:
            self._state.unlink()
        except OSError:
            pass
        return Result(True, "Done. Ctrl+Alt+Del works as it did before.")
