# SPDX-License-Identifier: GPL-3.0-or-later
"""Horizon became Everstead (0.6.0, Dec 19): move a person's things across.

Runs at every start, before anything else reads its files; each part happens
once and is skipped after that. Nothing is ever lost:

- Each Horizon folder (~/.config/horizon, ~/.local/share/horizon,
  ~/.local/state/horizon, ~/.cache/horizon) is copied to its Everstead name in
  one step: copied into a hidden folder first, renamed into place at the end.
  Until then Everstead keeps using the Horizon folder (horizon/brand.py).
- Big encrypted files (private folders) and the rescue download are hard links:
  no extra disk space, and the Horizon copy stays as it was.
- If a private folder is open (unlocked) from the Horizon folder, that folder
  waits until the next start, so nothing written to it is left behind.
- Paths inside the copied settings and records are pointed at the new folders.
- The app's settings, online-AI keys in the keyring and the start-up entry are
  copied too. The Horizon folders, settings and keys stay until the person
  removes them in Settings ("Remove files from an older version (Horizon)",
  an approval card, shown only while an old file is really there).
- One line goes in History.
- If Tracker Shield was on when Horizon was replaced, the Shield page offers to
  turn it back on (the old package's uninstall switched it off; that was
  decided Dec 19).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

from horizon import brand

KINDS = ("config", "data", "state", "cache")
# Hard-linked rather than copied (relative to the folder of that kind).
LINKED = {"data": ("private",), "cache": ("rescue",)}
# Only small text files get their paths updated.
TEXT_SUFFIXES = {".json", ".jsonl", ".conf", ".ini", ".txt", ".toml", ".desktop", ""}
TEXT_LIMIT = 4 * 1024 * 1024
MARKER_NAME = "renamed-from-horizon.json"
SHIELD_RENAMED = "renamed"     # tracker_shield state "fell_back" value

HISTORY_TITLE = "Horizon is now called Everstead"
HISTORY_MESSAGE = ("Your settings, vault, history and records were copied to Everstead's folders. "
                   "The old Horizon folders are kept until you remove them in Settings.")


@dataclass
class Result:
    copied: list[str] = field(default_factory=list)       # kinds copied this time
    waiting: list[str] = field(default_factory=list)      # plain-language reasons
    settings: bool = False
    keys: str = ""                                        # "copied", "later" or ""
    autostart: bool = False
    shield_offer: bool = False

    @property
    def anything(self) -> bool:
        return bool(self.copied or self.settings or self.keys == "copied" or self.autostart)


# ----------------------------------------------------------------------
# Folders
# ----------------------------------------------------------------------

def open_private_folders(old_private: Path, mountinfo: Optional[str] = None) -> list[str]:
    """Private folders unlocked from the Horizon folder (gocryptfs mounts whose
    encrypted folder is inside it)."""
    if mountinfo is None:
        try:
            mountinfo = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
    prefix = str(old_private).rstrip("/") + "/"
    found = []
    for line in mountinfo.splitlines():
        before, _sep, after = line.partition(" - ")
        tail = after.split()
        if len(tail) < 2 or "gocryptfs" not in tail[0]:
            continue
        source = tail[1].replace("\\040", " ")
        if source.startswith(prefix) or source == prefix.rstrip("/"):
            found.append(source)
    return found


def _copy_tree(source: Path, target: Path, linked: Iterable[str]) -> None:
    """Copy ``source`` to ``target`` (which mustn't exist): files copied with their
    times and permissions, links kept as links, and files under the ``linked``
    top-level folders hard-linked (copied if that isn't possible)."""
    linked = set(linked)
    target.mkdir(mode=0o700)
    for folder, dirs, files in os.walk(source, followlinks=False):
        here = Path(folder)
        relative = here.relative_to(source)
        top = relative.parts[0] if relative.parts else ""
        out = target / relative
        for name in list(dirs):
            src = here / name
            if src.is_symlink():
                os.symlink(os.readlink(src), out / name)
                dirs.remove(name)
            else:
                (out / name).mkdir()
        for name in files:
            src, dst = here / name, out / name
            if src.is_symlink():
                os.symlink(os.readlink(src), dst)
            elif (top or name) in linked:
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
            else:
                shutil.copy2(src, dst)
    # Folder permissions and times last (files inside change them while copying).
    for folder, dirs, _files in os.walk(source, topdown=False, followlinks=False):
        here = Path(folder)
        for name in dirs + ([""] if here == source else []):
            src = here / name if name else here
            if src.is_symlink():
                continue
            try:
                shutil.copystat(src, target / src.relative_to(source))
            except OSError:
                pass


def path_pairs(home: Optional[Path] = None,
               environ: Optional[Mapping[str, str]] = None) -> list[tuple[str, str]]:
    """(old prefix, new prefix) for every kind, longest first."""
    pairs = [(str(brand.old_dir(kind, home, environ)) + "/", str(brand.new_dir(kind, home, environ)) + "/")
             for kind in KINDS]
    return sorted(pairs, key=lambda pair: -len(pair[0]))


def rewrite_paths(text: str, pairs: list[tuple[str, str]]) -> str:
    for old, new in pairs:
        text = text.replace(old, new)
        # JSON written with escaped slashes.
        text = text.replace(old.replace("/", "\\/"), new.replace("/", "\\/"))
    return text


def _rewrite_tree(root: Path, pairs: list[tuple[str, str]], linked: Iterable[str]) -> None:
    linked = set(linked)
    for folder, dirs, files in os.walk(root, followlinks=False):
        relative = Path(folder).relative_to(root)
        if relative.parts and relative.parts[0] in linked:
            dirs[:] = []
            continue
        for name in files:
            path = Path(folder) / name
            if name in linked or path.is_symlink() or path.suffix not in TEXT_SUFFIXES:
                continue
            try:
                if path.stat().st_size > TEXT_LIMIT:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            changed = rewrite_paths(text, pairs)
            if changed != text:
                mode = path.stat().st_mode & 0o7777
                temporary = path.with_name("." + name + ".everstead-new")
                temporary.write_text(changed, encoding="utf-8")
                os.chmod(temporary, mode)
                os.replace(temporary, path)


def copy_folder(kind: str, home: Optional[Path] = None,
                environ: Optional[Mapping[str, str]] = None,
                mountinfo: Optional[str] = None) -> str:
    """Copy one Horizon folder to its Everstead name. Returns "copied", "" (nothing
    to do) or a plain-language reason it waits until the next start."""
    old = brand.old_dir(kind, home, environ)
    new = brand.new_dir(kind, home, environ)
    try:
        if new.exists() or new.is_symlink() or not old.is_dir() or old.is_symlink():
            return ""
    except OSError:
        return ""
    if kind == "data":
        busy = open_private_folders(old / "private", mountinfo)
        if busy:
            return ("A private folder is open, so Everstead will move your Horizon files when "
                    "it's locked again. Until then it keeps using them where they are.")
    linked = LINKED.get(kind, ())
    temporary = new.with_name(f".{brand.DIR}.copying-{os.getpid()}")
    try:
        if temporary.exists():
            shutil.rmtree(temporary)
        _copy_tree(old, temporary, linked)
        _rewrite_tree(temporary, path_pairs(home, environ), linked)
        if new.exists():
            raise FileExistsError(str(new))
        os.rename(temporary, new)
    except OSError:
        shutil.rmtree(temporary, ignore_errors=True)
        return ("Everstead couldn't copy your Horizon files just now (is your disk full?). "
                "It keeps using them where they are and tries again next time.")
    return "copied"


# ----------------------------------------------------------------------
# App settings (QSettings), keyring, start-up entry
# ----------------------------------------------------------------------

def settings_files(home: Optional[Path] = None) -> tuple[Path, Path]:
    """(Horizon's settings file, Everstead's), where QSettings keeps them. For any
    home folder but the real one, the files under that folder (tests)."""
    if home is not None and Path(home) != Path.home():
        base = Path(home) / ".config"
        return (base / brand.OLD_SETTINGS_ORG / (brand.OLD_SETTINGS_APP + ".conf"),
                base / brand.SETTINGS_ORG / (brand.SETTINGS_APP + ".conf"))
    from PySide6.QtCore import QSettings

    def file_of(org: str, app: str) -> Path:
        return Path(QSettings(QSettings.NativeFormat, QSettings.UserScope, org, app).fileName())

    return (file_of(brand.OLD_SETTINGS_ORG, brand.OLD_SETTINGS_APP),
            file_of(brand.SETTINGS_ORG, brand.SETTINGS_APP))


def copy_settings(pairs: list[tuple[str, str]], files: Optional[tuple[Path, Path]] = None,
                  home: Optional[Path] = None) -> bool:
    old, new = files or settings_files(home)
    try:
        if new.exists() or not old.is_file():
            return False
        text = rewrite_paths(old.read_text(encoding="utf-8", errors="replace"), pairs)
        new.parent.mkdir(parents=True, exist_ok=True)
        temporary = new.with_name("." + new.name + ".everstead-new")
        temporary.write_text(text, encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, new)
    except OSError:
        return False
    return True


def move_autostart(environ: Optional[Mapping[str, str]] = None,
                   icon: Optional[Path] = None) -> bool:
    """Horizon's own start-up entry (horizon.desktop), if it was on, becomes
    Everstead's. Only an entry Horizon wrote itself is touched."""
    from horizon.system import autostart

    old = autostart.autostart_folder(environ) / autostart.OLD_FILE_NAME
    try:
        if old.is_symlink() or not old.is_file() or not autostart.is_ours(old):
            return False
        lines = old.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    was_on = "Hidden=true" not in lines and "X-GNOME-Autostart-enabled=false" not in lines
    if was_on and autostart.entry_path(environ).exists() is False:
        if autostart.enable(icon or autostart.default_icon(), environ=environ):
            return False                       # couldn't write the new one: keep the old
    try:
        old.unlink()
    except OSError:
        return False
    return True


# ----------------------------------------------------------------------
# The whole move
# ----------------------------------------------------------------------

def marker_path(home: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None) -> Path:
    """In whichever config folder is in use: writing it must never create the
    Everstead folder early (that would hide a Horizon folder not copied yet)."""
    return brand.app_dir("config", home, environ) / MARKER_NAME


def _read_marker(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_marker(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name("." + path.name + ".new")
        temporary.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


SHIELD_ACTIONS = {"turn_on_tracker_shield", "turn_off_tracker_shield", "remove_tracker_shield"}


def shield_was_on(history_path: Optional[Path] = None) -> bool:
    """Was Tracker Shield on before the upgrade? Its last on/off in History says.
    (The old package's uninstall switches it off without writing to History.)"""
    from horizon.actions.history import ActionHistory

    try:
        entries = ActionHistory(history_path).entries(limit=2000)
    except Exception:  # noqa: BLE001
        return False
    for entry in entries:                       # newest first
        if entry.action_id in SHIELD_ACTIONS and entry.result == "done":
            return entry.action_id == "turn_on_tracker_shield"
    return False


def offer_shield(state_paths=None, history_path: Optional[Path] = None) -> bool:
    """Tracker Shield was on before Horizon was replaced, and it's off now: put the
    Shield page's "Turn it back on" note up (once)."""
    from horizon.system import tracker_shield as shield

    if not shield_was_on(history_path):
        return False
    paths = state_paths or shield.ShieldPaths()
    try:
        if shield.shield_files_present(paths):
            return False                       # still (or again) on
    except Exception:  # noqa: BLE001 - an odd system file never stops Everstead starting
        pass
    state = shield.load_state(paths)
    state.fell_back = SHIELD_RENAMED
    try:
        shield.save_state(paths, state)
    except OSError:
        return False
    return True


def migrate(home: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None,
            history=None, keys=None, mountinfo: Optional[str] = None,   # history: object or factory
            settings: Optional[tuple[Path, Path]] = None,
            shield_offer: Callable[[], bool] = offer_shield) -> Result:
    """Everything above, at start-up. Never raises."""
    result = Result()
    old_present = any(brand.old_dir(kind, home, environ).is_dir() for kind in KINDS)
    for kind in KINDS:
        outcome = copy_folder(kind, home, environ, mountinfo)
        if outcome == "copied":
            result.copied.append(kind)
        elif outcome:
            result.waiting.append(outcome)
    pairs = path_pairs(home, environ)
    try:
        result.settings = copy_settings(pairs, settings, home)
    except Exception:  # noqa: BLE001
        result.settings = False
    # The start-up entry: only for the real home, or a test's own config folder.
    if home is None or Path(home) == Path.home() or (environ or {}).get("XDG_CONFIG_HOME"):
        try:
            result.autostart = move_autostart(environ)
        except Exception:  # noqa: BLE001
            result.autostart = False

    marker = marker_path(home, environ)
    data = _read_marker(marker)
    # Horizon's keys: looked for only while Horizon's files are still there, and
    # never again once found or not found (0.6.49: a fresh PC got the system's
    # "create a new keyring" window at every start). "later" (locked) tries again.
    if keys is not None and old_present and data.get("keys") not in ("copied", "none"):
        try:
            result.keys = keys.copy_old_keys()
        except Exception:  # noqa: BLE001 - a keyring problem never stops Everstead
            result.keys = "later"
        data["keys"] = result.keys or "none"
    if not data.get("shield_offered") and (old_present or result.anything):
        try:
            result.shield_offer = shield_offer()
        except Exception:  # noqa: BLE001
            result.shield_offer = False
        data["shield_offered"] = True
    if result.anything and not data.get("history_note"):
        if history is not None:
            try:
                if isinstance(history, type) or not hasattr(history, "record"):
                    history = history()        # made now, so it writes to the new folder
                history.record("rename_to_everstead", HISTORY_TITLE, "done", HISTORY_MESSAGE)
            except Exception:  # noqa: BLE001
                pass
        data["history_note"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if data and (old_present or result.anything or marker.exists()):
        _write_marker(marker, data)
    return result


# ----------------------------------------------------------------------
# "Remove files from an older version (Horizon)" (Settings; an approval card)
# ----------------------------------------------------------------------

def old_files(home: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None,
              settings: Optional[tuple[Path, Path]] = None) -> list[Path]:
    """Horizon folders and settings that have been copied to Everstead (only
    those: a folder still in use is never offered for removal)."""
    found = []
    for kind in KINDS:
        old, new = brand.old_dir(kind, home, environ), brand.new_dir(kind, home, environ)
        try:
            if old.is_dir() and not old.is_symlink() and new.is_dir():
                found.append(old)
        except OSError:
            continue
    try:
        old_settings, new_settings = settings or settings_files(home)
        if old_settings.is_file() and new_settings.is_file():
            found.append(old_settings)
    except Exception:  # noqa: BLE001
        pass
    return found


def _holds_a_file(path: Path, limit: int = 10_000) -> bool:
    """True if ``path`` is a file, or a folder with at least one file somewhere
    inside (links aren't followed). Empty folders alone don't count."""
    try:
        if path.is_file():
            return True
        seen = 0
        for _root, _dirs, files in os.walk(path, followlinks=False):
            if files:
                return True
            seen += 1
            if seen > limit:
                return True                # a huge tree: assume something's there
    except OSError:
        return False
    return False


def old_files_to_show(home: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None,
                      settings: Optional[tuple[Path, Path]] = None) -> list[Path]:
    """The old files worth telling the person about: ``old_files`` that really
    hold something. Settings shows its section only when this isn't empty (the
    removal itself still tidies empty old folders too)."""
    return [path for path in old_files(home, environ, settings) if _holds_a_file(path)]


def remove_old_files(home: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None,
                     keys=None, mountinfo: Optional[str] = None,
                     settings: Optional[tuple[Path, Path]] = None) -> tuple[bool, str]:
    """Delete the copied Horizon folders, the old settings file and the old
    keyring entries. Returns (done, plain-language message)."""
    targets = old_files(home, environ, settings)
    busy = open_private_folders(brand.old_dir("data", home, environ) / "private", mountinfo)
    if busy:
        return False, ("A private folder is still open from the older version's files. "
                       "Lock it first, then try again.")
    problems = []
    for path in targets:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
                try:
                    path.parent.rmdir()               # "Project Horizon" folder, if empty
                except OSError:
                    pass
        except OSError:
            problems.append(path.name)
    if keys is not None:
        try:
            keys.remove_old_keys()
        except Exception:  # noqa: BLE001
            problems.append("keyring")
    if problems:
        return False, "Some files from the older version couldn't be removed. Your Everstead files are fine."
    if not targets:
        return True, "There were no files from the older version left to remove."
    return True, "Files from the older version removed. Everything is in Everstead's own folders."
