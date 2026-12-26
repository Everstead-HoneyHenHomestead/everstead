# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows programs (.exe, .msi): a card instead of running them (step W1).

Opening a Windows program anywhere in Everstead (My Files, Home search, Open,
Open with…) never runs it. Everstead shows a card instead:

1. "Use a Linux app instead", when the program is on Everstead's list
   (horizon/system/windows_alternatives.json), with buttons into Install apps;
2. "Run it with Bottles", in its own separate space named after the
   program, after offering to install Bottles if it's missing;
3. "Open with Steam" (step W2): add it to Steam as a non-Steam game, so
   Steam runs it with Proton. Only while Steam is closed and after the
   approval card (horizon/system/steam.py keeps a copy of Steam's list and
   checks it); otherwise the card explains the clicks in Steam;
4. Cancel.

Recognising the program: its file name and the version information inside
it, read without running it (horizon/system/pe_version.py). A downloaded
file says where it came from (horizon/system/file_origin.py), with a plain
caution. Everstead never says a file is "safe".

Everything that reads files or starts tools runs in the background.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon import file_operations as ops
from horizon.actions.history import ActionHistory
from horizon.system import bottles as bt
from horizon.system import file_origin
from horizon.system import steam as st
from horizon.system.pe_version import ProgramInfo, read_program_info

EXTENSIONS = (".exe", ".msi")
ALTERNATIVES_FILE = Path(__file__).resolve().parent / "system" / "windows_alternatives.json"
OPEN_PREFIX = "Windows program:"      # what open_file returns instead of opening one
CAUTION = "Only run programs from websites you trust."
BOTTLES_ID = bt.APP_ID
HISTORY_ID = "run_windows_program"
STEAM_HISTORY_ID = "add_to_steam"
STEAM_STEPS = ("In Steam, click “Add a Game” at the bottom left, then “Add a Non-Steam Game…”.",
               "Click “Browse…”, choose “{file}”{where}, then click “Add Selected Programs”.")
PROTON_TIP = ("Steam runs it with Proton: if it doesn't start, right-click it in Steam's Library, choose "
              "Properties › Compatibility, and tick “Force the use of a specific Steam Play compatibility tool”.")

# Words in installer names that aren't part of the program's name.
NOISE = {"setup", "installer", "install", "x64", "x86", "win64", "win32", "64bit", "32bit", "amd64",
         "arm64", "full", "offline", "online", "web", "portable", "release", "final", "latest",
         "windows", "win", "en", "us", "multi", "stable", "exe", "msi", "64", "32"}


def is_windows_program(path: str) -> bool:
    """By name only (instant, no disk access): .exe or .msi."""
    return isinstance(path, str) and path.lower().endswith(EXTENSIONS)


# ----------------------------------------------------------------------
# Recognising the program
# ----------------------------------------------------------------------


def _words(text: str) -> str:
    """Lower case, anything but letters, digits and "+" becomes one space.

    CamelCase stays together ("ChromeSetup" -> "chromesetup"), as installer
    names are matched by how they start.
    """
    return " ".join(re.sub(r"[^a-z0-9+]+", " ", (text or "").lower()).split())


@dataclass(frozen=True)
class Known:
    """One program on Everstead's list."""

    name: str
    kind: str                  # alternative / same / steam / horizon
    reason: str
    alternatives: tuple[dict, ...]
    patterns: tuple[str, ...]
    companies: tuple[str, ...] = ()
    page: str = ""
    search: tuple[str, ...] = ()   # names people type in Home search ("ms word")


def load_known(path: Path = ALTERNATIVES_FILE) -> list[Known]:
    """The built-in list. Broken entries are skipped; a missing file gives []."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    known = []
    for entry in data.get("programs", []) if isinstance(data, dict) else []:
        try:
            alternatives = tuple(
                {"id": str(a["id"]), "name": str(a["name"]), "sameFiles": bool(a.get("same_files", False))}
                for a in entry.get("alternatives", [])
            )
            known.append(Known(
                name=str(entry["name"]), kind=str(entry["kind"]), reason=str(entry["reason"]),
                alternatives=alternatives, patterns=tuple(str(p) for p in entry["match"]),
                companies=tuple(str(c) for c in entry.get("company", [])), page=str(entry.get("page", "")),
                search=tuple(str(w) for w in entry.get("search", [])),
            ))
        except (KeyError, TypeError):
            continue
    return known


def _pattern_matches(pattern: str, text: str) -> bool:
    """Whole words in order; a trailing * lets the last word start a longer one."""
    prefix = pattern.endswith("*")
    words = _words(pattern.rstrip("*"))
    if not words or not text:
        return False
    expression = r"(?:^| )" + re.escape(words) + (r"[a-z0-9+]*" if prefix else "") + r"(?= |$)"
    return re.search(expression, text) is not None


def recognise(file_name: str, info: ProgramInfo, known: list[Known]) -> Known | None:
    """The program on the list this file is, or None.

    The program's own version information counts more than its file name,
    and a longer (more exact) match wins: "Paint.NET" over "Paint".
    """
    inside = _words(" ".join([info.get("ProductName"), info.get("FileDescription"),
                              info.get("InternalName"), info.get("OriginalFilename")]))
    named = _words(Path(file_name).stem)
    company = _words(info.company)
    best: tuple[int, int, Known] | None = None
    for entry in known:
        for pattern in entry.patterns:
            for weight, text in ((2, inside), (1, named)):
                if _pattern_matches(pattern, text):
                    score = (weight, len(_words(pattern.rstrip("*"))))
                    if any(_words(c) and _words(c) in company for c in entry.companies):
                        score = (score[0] + 1, score[1])
                    if best is None or score > best[:2]:
                        best = (score[0], score[1], entry)
    return best[2] if best else None


def bottle_name(file_name: str, info: ProgramInfo, match: Known | None) -> str:
    """A name for the program's own bottle: "Notepad++", "Battle.net", "My Tool"."""
    candidates = []
    if match is not None:
        candidates.append(match.name.split(" / ")[0])
    candidates.append(info.get("ProductName"))
    stem = Path(file_name).stem
    words = [w for w in re.split(r"[\s_.\-]+", stem)
             if w and w.lower() not in NOISE and not re.fullmatch(r"v?\d[\d.]*", w.lower())]
    candidates.append(" ".join(words))
    for candidate in candidates:
        cleaned = re.sub(r"[^A-Za-z0-9 +._()&-]+", " ", candidate or "")
        cleaned = " ".join(cleaned.split())[:40].strip(" .-")
        if cleaned and not cleaned[0].isalnum():
            cleaned = cleaned.lstrip("+._()&-").strip()
        if cleaned and bt.valid_bottle_name(cleaned):
            return cleaned
    return "Windows program"


def about_sentence(info: ProgramInfo, match: Known | None) -> str:
    """ "It looks like Notepad++ (by Don Ho, version 8.6)." or ""."""
    name = match.name if match else info.product
    if not name:
        return ""
    extras = []
    if info.company:
        extras.append(f"by {info.company}")
    if info.version:
        extras.append(f"version {info.version}")
    return f"It looks like {name}" + (f" ({', '.join(extras)})" if extras else "") + "."


# ----------------------------------------------------------------------
# The card
# ----------------------------------------------------------------------


def bottles_part(setup: bt.BottlesSetup, path: Path, name: str, home: Path) -> dict[str, Any]:
    """What the "Run it with Bottles" part of the card says and offers."""
    part: dict[str, Any] = {
        "installed": setup.installed,
        "bottleName": name,
        "bottleExists": name in setup.bottles,
        "needsCopy": False,
        "copyTo": "",
        "usesInternet": False,
        "state": "missing",
        "text": "",
    }
    if not setup.installed:
        part["text"] = (
            "Bottles runs Windows programs in their own separate space. Many work; some don't. "
            "It isn't installed yet: Everstead can install it from Flathub, like any other app. "
            "When it's installed, open this program again."
        )
        if setup.problem:
            part["text"] = setup.problem
            part["state"] = "unavailable"
        return part
    part["state"] = "ready"
    space = (f"It goes into its own separate space, “{name}”, which already exists, so it keeps "
             "anything installed there before." if part["bottleExists"] else
             f"It goes into its own separate space called “{name}”, so it doesn't share "
             "a Windows folder with other programs.")
    paragraphs = ["Bottles runs Windows programs in their own separate space. Many work; some don't. " + space]
    if not bt.can_reach(path, setup.reachable):
        inbox = bt.inbox_folder(home)
        part["needsCopy"] = True
        part["copyTo"] = str(inbox)
        paragraphs.append(
            f"Bottles isn't allowed to see the folder “{path.parent.name or path.parent}”, so Everstead will "
            f"first copy “{path.name}” into Bottles' own folder (“{inbox.name}”). Your original stays "
            "where it is. If the program needs other files from the same folder, it may not work this way."
        )
    if not part["bottleExists"] and not setup.runner:
        part["usesInternet"] = True
        paragraphs.append("The first time, Bottles downloads the Windows parts it needs. This uses the internet.")
    part["text"] = "\n\n".join(paragraphs)
    return part


def steam_name(name: str, path: Path, taken: set[str]) -> str:
    """The name in Steam's library: the program's name, or the file's if
    Steam already has something called that."""
    return name if name and name != "Windows program" and name not in taken else path.name


def steam_part(status: st.ProgramStatus | None, path: Path, name: str, home: Path) -> dict[str, Any]:
    """What the "Open with Steam" part of the card says and offers.

    state: "none" (no Steam: the part is hidden), "ready" (Add to Steam…,
    through the approval card), "added" (already in Steam), or "explain"
    (Everstead won't change Steam's files now: the clicks in Steam instead)."""
    part: dict[str, Any] = {"state": "none", "text": "", "steps": [], "kind": "", "name": "",
                            "canRetry": False, "tip": PROTON_TIP}
    if status is None or not status.setup.kind:
        return part
    setup = status.setup
    part["kind"] = setup.kind
    which = st.KIND_TEXT.get(setup.kind, "Steam")
    try:
        where = f" (in “{path.parent.relative_to(home)}”)"
    except ValueError:
        where = f" (in “{path.parent}”)"
    steps = [STEAM_STEPS[0], STEAM_STEPS[1].format(file=path.name, where=where)]
    intro = ("For games and game launchers: Steam can run Windows programs with Proton, "
             "its own way of running Windows games.")
    if status.existing:
        part.update(state="added", name=status.existing,
                    text=f"{intro} It's already in your Steam library as “{status.existing}”. Open Steam to start it.")
        return part
    reason = ""
    if not status.reachable:
        reason = (f"{which} isn't allowed to see the folder “{path.parent.name or path.parent}”, so it couldn't "
                  "run it from there. Move it to a folder Steam can see, then add it yourself:")
    elif setup.shortcuts is None:
        reason = f"{which} hasn't been set up with your account yet. Open Steam and sign in, then add it yourself:"
    elif not status.readable:
        reason = "Everstead didn't recognise Steam's list of games, so it won't change it. You can add it yourself:"
    elif status.running:
        reason = ("Steam is open, and it rewrites its list of games when it closes, so Everstead won't change it now. "
                  "Close Steam (Steam menu › Exit) and press “Try again”, or add it yourself:")
        part["canRetry"] = True
    if reason:
        part.update(state="explain", text=f"{intro}\n\n{reason}", steps=steps)
        return part
    part.update(state="ready", name=steam_name(name, path, status.names),
                text=f"{intro} Everstead can add it to your Steam library as a non-Steam game "
                     "while Steam is closed. You'll see what changes first.",
                steps=steps)
    return part


def steam_card(path: Path, name: str, shortcuts: Path, kind: str) -> dict[str, Any]:
    """The approval card for adding a program to Steam."""
    return {
        "id": STEAM_HISTORY_ID,
        "title": f"Add “{name}” to Steam?",
        "whatItDoes": (f"Adds “{path.name}” to your Steam library as a non-Steam game called “{name}”, "
                       "so Steam can run it with Proton. Nothing is started."),
        "risk": "low",
        "riskText": "Low risk",
        "warnings": [],
        "notes": ["Steam is closed, so its list of games can be changed safely.",
                  "Everstead keeps a copy of Steam's list first, next to it, and checks the new list afterwards."],
        "undoHint": ("In Steam, right-click it, then Manage › Remove non-Steam game from your library. "
                     "Or put back the copy Everstead keeps (shortcuts.vdf.everstead-backup-…)."),
        "estimatedTime": "A moment.",
        "operation": (f"Add a non-Steam game to {shortcuts} ({st.KIND_TEXT.get(kind, 'Steam')}); "
                      f"a copy is kept as {shortcuts.name}.everstead-backup-<date>"),
        "needsAdmin": False,
        "canApprove": True,
    }


def build_card(path: Path, info: ProgramInfo, match: Known | None, origin: str,
               setup: bt.BottlesSetup, home: Path,
               steam_status: st.ProgramStatus | None = None) -> dict[str, Any]:
    """Everything the Windows-program card shows, as plain data for QML."""
    name = bottle_name(path.name, info, match)
    card: dict[str, Any] = {
        "ok": True,
        "path": str(path),
        "fileName": path.name,
        "title": f"“{path.name}” is a Windows program.",
        "intro": "Linux can't run it directly. Here's what you can do:",
        "about": about_sentence(info, match),
        "origin": origin,
        "caution": CAUTION,
        "match": None,
        "search": "",
        "bottles": bottles_part(setup, path, name, home),
        "steam": steam_part(steam_status, path, name, home),
        "details": [],
    }
    if match is not None:
        card["match"] = {
            "name": match.name,
            "kind": match.kind,
            "reason": match.reason,
            "alternatives": list(match.alternatives),
            "page": match.page,
            "heading": {
                "same": f"{match.name} is made for Linux too",
                "steam": "Works best through Steam",
                "horizon": "Everstead can do this",
            }.get(match.kind, "Use a Linux app instead"),
        }
    elif info.product:
        card["search"] = info.product
    details = [f"File: {path}", "Type: " + {"exe": "Windows program (.exe)", "msi": "Windows installer (.msi)"}
               .get(info.kind, "Windows program (by its name; the file doesn't look like one inside)")]
    if info.machine:
        details.append(f"Made for: {info.machine} Windows")
    for key in ("ProductName", "CompanyName", "FileDescription", "ProductVersion", "OriginalFilename"):
        if info.get(key):
            details.append(f"{key}: {info.get(key)}")
    details.append("Everstead read this from the file without running it.")
    card["details"] = details
    return card


# ----------------------------------------------------------------------
# The service for QML
# ----------------------------------------------------------------------


class _Job(QRunnable):
    def __init__(self, work: Callable[[], None]) -> None:
        super().__init__()
        self._work = work

    def run(self) -> None:
        self._work()


class WindowsPrograms(QObject):
    """Shows the Windows-program card and runs a program with Bottles when asked."""

    # The card for a file: build_card() output, or {"ok": False, "message"}.
    cardReady = Signal("QVariant", arguments=["card"])
    busyChanged = Signal()
    progressChanged = Signal()
    # {"ok", "message", "path"} when a Bottles run has started (or failed).
    bottlesFinished = Signal("QVariant", arguments=["result"])
    # "Open with Steam": the approval card ({"token", ...}), or {"path",
    # "problem"} / {"path", "steam": the card's Steam part} when it can't be done.
    steamReady = Signal("QVariant", arguments=["card"])
    # {"ok", "message", "path", "added"} after adding to Steam.
    steamFinished = Signal("QVariant", arguments=["result"])

    def __init__(self, home: Path | None = None, history: ActionHistory | None = None,
                 bottles: bt.BottlesSystem | None = None,
                 read_info: Callable[[Path], ProgramInfo] = read_program_info,
                 origin: Callable[[Path, float], str] = file_origin.origin_sentence,
                 clock: Callable[[], float] = time.time,
                 known: list[Known] | None = None,
                 steam_status: Callable[[Path, Path], st.ProgramStatus] | None = None,
                 add_to_steam: Callable[[Path, str, Path], st.AddResult] = st.add_shortcut,
                 pool: QThreadPool | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._home = Path(home) if home else None
        self._history = history or ActionHistory()
        self._bottles = bottles or bt.BottlesSystem(home=self._home or Path.home())
        self._read_info = read_info
        self._origin = origin
        self._clock = clock
        self._known = known if known is not None else load_known()
        self._steam_status = steam_status or (lambda home, program: st.program_status(home, program))
        self._add_to_steam = add_to_steam
        # Approved-card tokens -> (program, name in Steam, Steam's list file).
        self._steam_plans: dict[str, tuple[str, str, Path]] = {}
        self._pool = pool or QThreadPool.globalInstance()
        self._busy = False
        self._progress = ""
        self._lock = threading.Lock()

    @property
    def _home_folder(self) -> Path:
        return self._home or Path.home()

    def _start(self, work: Callable[[], None]) -> None:
        self._pool.start(_Job(work))

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_progress(self) -> str:
        return self._progress

    progress = Property(str, _get_progress, notify=progressChanged)

    def _set_progress(self, text: str) -> None:
        self._progress = text
        try:
            self.progressChanged.emit()
        except RuntimeError:
            pass

    @Slot(str, result=bool)
    def isWindowsProgram(self, path: str) -> bool:
        return is_windows_program(path)

    def _checked(self, path: str) -> Path:
        """The real file, if it's a Windows program in a place Everstead may use."""
        item = ops.safe_existing(path, ops.allowed_roots(self._home))
        if not item.is_file() or not is_windows_program(item.name):
            raise ops.Refused("That isn't a Windows program Everstead can look at.")
        return item

    @Slot(str)
    def open(self, path: str) -> None:
        """Look at the file in the background, then cardReady shows the card."""
        def work() -> None:
            try:
                card = self.inspect(path)
            except Exception as error:   # never leave the user without an answer
                card = {"ok": False, "path": path, "message": f"Everstead couldn't look at this file. {error}"}
            try:
                self.cardReady.emit(card)
            except RuntimeError:
                pass

        self._start(work)

    def inspect(self, path: str) -> dict[str, Any]:
        """The card for a file (runs on a background thread)."""
        try:
            item = self._checked(path)
        except ops.Refused as error:
            return {"ok": False, "path": path, "message": str(error)}
        info = self._read_info(item)
        match = recognise(item.name, info, self._known)
        origin = self._origin(item, self._clock())
        setup = self._bottles.setup()
        steam_status = self._steam_check(item)
        return build_card(item, info, match, origin, setup, self._home_folder, steam_status)

    def _steam_check(self, item: Path) -> st.ProgramStatus | None:
        try:
            return self._steam_status(self._home_folder, item)
        except Exception:          # Steam's files must never stop the card from showing
            return None

    # ------------------------------------------------------------------
    # Open with Steam
    # ------------------------------------------------------------------

    @Slot(str)
    def prepareSteam(self, path: str) -> None:
        """Check again (Steam may have opened or closed), then steamReady
        brings the approval card, or the card's updated Steam part."""
        def work() -> None:
            try:
                answer = self._prepare_steam(path)
            except Exception:
                answer = {"path": path, "problem": "Everstead couldn't check Steam. Nothing was changed."}
            try:
                self.steamReady.emit(answer)
            except RuntimeError:
                pass

        self._start(work)

    def _prepare_steam(self, path: str) -> dict[str, Any]:
        try:
            item = self._checked(path)
        except ops.Refused as error:
            return {"path": path, "problem": str(error)}
        info = self._read_info(item)
        name = bottle_name(item.name, info, recognise(item.name, info, self._known))
        status = self._steam_check(item)
        part = steam_part(status, item, name, self._home_folder)
        if part["state"] != "ready" or status is None or status.setup.shortcuts is None:
            return {"path": str(item), "steam": part}
        token = secrets.token_hex(16)
        with self._lock:
            self._steam_plans.clear()
            self._steam_plans[token] = (str(item), part["name"], status.setup.shortcuts)
        card = steam_card(item, part["name"], status.setup.shortcuts, status.setup.kind)
        card.update(token=token, path=str(item), steam=part)
        return card

    @Slot(str)
    def cancelSteam(self, token: str) -> None:
        with self._lock:
            self._steam_plans.pop(token, None)

    @Slot(str, result=bool)
    def addToSteam(self, token: str) -> bool:
        """After Approve: add the program to Steam (in the background)."""
        with self._lock:
            plan = self._steam_plans.pop(token, None)
            if plan is None or self._busy:
                return False
            self._busy = True
        self.busyChanged.emit()
        self._set_progress("Adding it to Steam…")
        path, name, shortcuts = plan

        def work() -> None:
            result = self._add_steam(path, name, shortcuts)
            self._history.record(STEAM_HISTORY_ID, "Add a Windows program to Steam",
                                 "done" if result["ok"] else "failed", result["message"])
            with self._lock:
                self._busy = False
            try:
                self._set_progress("")
                self.busyChanged.emit()
                self.steamFinished.emit(result)
            except RuntimeError:
                pass

        self._start(work)
        return True

    def _add_steam(self, path: str, name: str, shortcuts: Path) -> dict[str, Any]:
        try:
            item = self._checked(path)
        except ops.Refused as error:
            return {"ok": False, "path": path, "added": False, "message": str(error)}
        try:
            result = self._add_to_steam(shortcuts, name, item)
        except st.SteamError as error:
            return {"ok": False, "path": path, "added": False,
                    "message": f"“{name}” wasn't added to Steam. {error}"}
        except Exception:
            return {"ok": False, "path": path, "added": False,
                    "message": f"“{name}” wasn't added to Steam. Something unexpected went wrong; nothing was changed."}
        if not result.added:
            return {"ok": True, "path": path, "added": False,
                    "message": f"It was already in your Steam library as “{result.name}”. Nothing was changed."}
        kept = f" Everstead kept a copy of Steam's old list: {Path(result.backup).name}." if result.backup else ""
        return {"ok": True, "path": path, "added": True,
                "message": f"“{result.name}” is in your Steam library now. Open Steam to find it.{kept}"}

    @Slot(str, str, bool, result=bool)
    def runWithBottles(self, path: str, name: str, copy_first: bool) -> bool:
        """Start the program in its own bottle (made first if needed).

        The card itself is the approval: it said what will happen. Returns
        False if another run is still starting.
        """
        with self._lock:
            if self._busy:
                return False
            self._busy = True
        self.busyChanged.emit()
        self._set_progress("Getting ready…")

        def work() -> None:
            result = self._run(path, name, copy_first)
            self._history.record(HISTORY_ID, "Run a Windows program", "done" if result["ok"] else "failed",
                                 result["message"])
            with self._lock:
                self._busy = False
            try:
                self._set_progress("")
                self.busyChanged.emit()
                self.bottlesFinished.emit(result)
            except RuntimeError:
                pass

        self._start(work)
        return True

    def _run(self, path: str, name: str, copy_first: bool) -> dict[str, Any]:
        try:
            item = self._checked(path)
        except ops.Refused as error:
            return {"ok": False, "path": path, "message": str(error)}
        if not bt.valid_bottle_name(name):
            return {"ok": False, "path": path, "message": "That isn't a name Everstead can give a bottle."}
        setup = self._bottles.setup()
        if not setup.installed:
            return {"ok": False, "path": path,
                    "message": "Bottles isn't installed any more. Install it from Install apps, then try again."}
        program = item
        try:
            if not bt.can_reach(item, setup.reachable):
                if not copy_first:
                    return {"ok": False, "path": path,
                            "message": "Bottles can't see that folder, so nothing was started."}
                self._set_progress(f"Copying “{item.name}” where Bottles can see it…")
                program = self._copy_for_bottles(item)
            if name not in setup.bottles:
                self._set_progress(f"Making a separate space for {name}… This can take a few minutes.")
                self._bottles.create(name)
            self._set_progress(f"Starting {name} in Bottles…")
            self._bottles.start(name, program)
        except (bt.BottlesError, OSError) as error:
            return {"ok": False, "path": path, "message": f"{name} couldn't be started with Bottles. {error}"}
        copied = f" Everstead copied it to “{program.parent.name}” in Bottles' folder first." if program != item else ""
        return {"ok": True, "path": path, "message":
                f"{name} is starting in Bottles. The first start can take a minute.{copied} "
                f"To open it again later, open Bottles and choose “{name}”."}

    def _copy_for_bottles(self, item: Path) -> Path:
        """Copy the program into Bottles' own folder (never over another file)."""
        inbox = bt.inbox_folder(self._home_folder)
        inbox.mkdir(parents=True, exist_ok=True)
        target = inbox / ops.free_name(inbox, item.name, False)
        shutil.copy2(item, target)
        return target
