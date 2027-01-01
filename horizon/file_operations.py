# SPDX-License-Identifier: GPL-3.0-or-later
"""File actions for right-click menus: rename, copy, move, paste and Trash.

Safety rules (every function here follows them):

- Only paths inside the allowed places are touched. Today that is the
  user's home folder, the only place My Files shows. A path is checked
  after following any symlinks, so a link can never lead outside.
- Copies never follow symlinks: a link is copied as a link, so nothing
  outside the allowed places is ever read through one.
- Nothing is deleted permanently. "Move to Trash" uses `gio trash`, and
  "Replace" in a paste sends the old item to the Trash first. The only
  thing ever removed for good is a half-finished copy that this module
  itself made, when the user cancels it.
- Paste never overwrites silently: the caller asks first, using
  find_conflicts(), and passes the user's choice.

No Qt here, so everything can be tested without a display. The Qt side
is horizon/file_actions.py.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from horizon.system import storage

# Longest file name most Linux file systems allow, in bytes.
MAX_NAME_BYTES = 255
CHUNK = 1024 * 1024

REPLACE = "replace"
KEEP_BOTH = "keep_both"
POLICIES = (REPLACE, KEEP_BOTH)

COPY = "copy"
CUT = "cut"


class Refused(Exception):
    """An action Everstead won't do, with a plain-language reason."""


class Cancelled(Exception):
    """The user pressed Cancel."""


# ----------------------------------------------------------------------
# Where Everstead may act
# ----------------------------------------------------------------------


def allowed_roots(home: Path | None = None,
                  drive_mounts: Sequence[Path] | None = None) -> list[Path]:
    """The places file actions may touch: the home folder and the user's drives.

    Drives count only when the desktop mounted them for this user, directly
    inside /media/<user> (or /run/media/<user>); see horizon/system/storage.py.
    Drives come and go, so ask again each time rather than keeping the list.
    """
    roots = [Path(home or Path.home()).resolve()]
    mounts = storage.user_drive_mounts() if drive_mounts is None else drive_mounts
    for mount in mounts:
        try:
            real = Path(mount).resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if real not in roots and real != Path("/"):
            roots.append(real)
    return roots


def inside(path: Path, roots: Sequence[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def safe_existing(path: str | os.PathLike, roots: Sequence[Path]) -> Path:
    """The real location of an existing item, if it is inside the allowed places.

    Symlinks are followed first, so a link pointing outside is refused.
    The home folder itself is refused too: it can't be renamed or trashed.
    """
    try:
        real = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise Refused("That item can't be found any more.")
    if not inside(real, roots):
        raise Refused("Everstead only works with files in your home folder and on your drives.")
    if real in roots:
        raise Refused("Your home folder and your drives themselves can't be changed here.")
    return real


def safe_folder(path: str | os.PathLike, roots: Sequence[Path]) -> Path:
    """An existing folder inside the allowed places (the home folder counts)."""
    try:
        real = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise Refused("That folder can't be found any more.")
    if not inside(real, roots):
        raise Refused("Everstead only works with files in your home folder and on your drives.")
    if not real.is_dir():
        raise Refused("That isn't a folder.")
    return real


# ----------------------------------------------------------------------
# Names
# ----------------------------------------------------------------------


def check_new_name(name: str, folder: Path, current: str | None = None) -> str:
    """Why this name can't be used in this folder, or "" if it's fine."""
    if not isinstance(name, str) or not name.strip():
        return "Please type a name."
    if name != name.strip():
        return "Names can't start or end with a space."
    if "/" in name:
        return 'Names can\'t contain "/".'
    if "\0" in name:
        return "That name contains a character that isn't allowed."
    if name in (".", ".."):
        return "That name isn't allowed."
    if len(name.encode("utf-8", "surrogateescape")) > MAX_NAME_BYTES:
        return "That name is too long."
    if name != current and os.path.lexists(folder / name):
        return f'There\'s already something called "{name}" here.'
    return ""


def split_name(name: str, is_dir: bool) -> tuple[str, str]:
    """("report", ".pdf"); folders and dot-files keep their whole name."""
    if is_dir:
        return name, ""
    # Keep ".tar.gz" together.
    for double in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst"):
        if name.lower().endswith(double) and len(name) > len(double):
            return name[: -len(double)], name[-len(double):]
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        return name, ""
    return stem, "." + ext


def free_name(folder: Path, name: str, is_dir: bool) -> str:
    """A name not used in folder: "report.pdf", then "report (2).pdf", ..."""
    if not os.path.lexists(folder / name):
        return name
    stem, ext = split_name(name, is_dir)
    number = 2
    while True:
        candidate = f"{stem} ({number}){ext}"
        if not os.path.lexists(folder / candidate):
            return candidate
        number += 1


def rename(path: str, new_name: str, roots: Sequence[Path]) -> Path:
    """Rename an item in its own folder. Raises Refused with the reason."""
    item = safe_existing(path, roots)
    if new_name == item.name:
        return item
    problem = check_new_name(new_name, item.parent, current=item.name)
    if problem:
        raise Refused(problem)
    target = item.parent / new_name
    try:
        # rename() would silently replace a file that appeared just now;
        # link-then-unlink can't, so use it where it works for files.
        if item.is_file() and not item.is_symlink():
            try:
                os.link(item, target)
                os.unlink(item)
                return target
            except OSError as error:
                if error.errno == errno.EEXIST:
                    raise Refused(f'There\'s already something called "{new_name}" here.')
        if os.path.lexists(target):
            raise Refused(f'There\'s already something called "{new_name}" here.')
        os.rename(item, target)
    except Refused:
        raise
    except PermissionError:
        raise Refused("You don't have permission to rename this.")
    except OSError:
        raise Refused("That couldn't be renamed.")
    return target


# ----------------------------------------------------------------------
# Trash
# ----------------------------------------------------------------------


Runner = Callable[[Sequence[str]], int]


def _run(argv: Sequence[str]) -> int:
    try:
        return subprocess.run(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=120, check=False,
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return -1


def trash(
    paths: Iterable[str],
    roots: Sequence[Path],
    which: Callable[[str], str | None] = shutil.which,
    run: Runner = _run,
) -> tuple[list[Path], list[str]]:
    """Move items to the Trash with `gio trash`. Never deletes for good.

    Returns (trashed items, problems in plain language).
    """
    gio = which("gio")
    if not gio:
        return [], ["The Trash tool (gio) isn't installed, so nothing was moved."]
    done, problems = [], []
    for path in paths:
        try:
            item = safe_existing(path, roots)
        except Refused as error:
            problems.append(str(error))
            continue
        # "--" so a name starting with "-" is never read as an option.
        if run([gio, "trash", "--", str(item)]) == 0 and not os.path.lexists(item):
            done.append(item)
        else:
            problems.append(f'"{item.name}" couldn\'t be moved to the Trash.')
    return done, problems


# ----------------------------------------------------------------------
# Paste: copy or move, with conflicts decided up front
# ----------------------------------------------------------------------


def find_conflicts(sources: Iterable[str], folder: Path, roots: Sequence[Path]) -> list[str]:
    """Names that already exist in folder (pasting there would clash)."""
    names = []
    for source in sources:
        try:
            item = safe_existing(source, roots)
        except Refused:
            continue
        if item.parent == folder:
            continue                    # pasting into its own folder: "Keep both"
        if os.path.lexists(folder / item.name):
            names.append(item.name)
    return names


@dataclass
class Progress:
    total: int = 0
    done: int = 0
    current: str = ""


@dataclass
class PasteResult:
    pasted: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    cancelled: bool = False


def _size_of(path: Path) -> int:
    """Bytes to copy, without following symlinks."""
    try:
        info = path.lstat()
    except OSError:
        return 0
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return info.st_size if stat.S_ISREG(info.st_mode) else 0
    total = 0
    for base, dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                entry = os.lstat(os.path.join(base, name))
            except OSError:
                continue
            if stat.S_ISREG(entry.st_mode):
                total += entry.st_size
    return total


def _copy_file(source: Path, target: Path, progress: Progress,
               report: Callable[[Progress], None], cancel: threading.Event) -> None:
    with open(source, "rb") as reader, open(target, "xb") as writer:
        while True:
            if cancel.is_set():
                raise Cancelled()
            chunk = reader.read(CHUNK)
            if not chunk:
                break
            writer.write(chunk)
            progress.done += len(chunk)
            report(progress)
    try:
        shutil.copystat(source, target)
    except OSError:
        pass


def _copy_item(source: Path, target: Path, progress: Progress,
               report: Callable[[Progress], None], cancel: threading.Event) -> None:
    """Copy a file, folder or link; links are copied as links, never followed."""
    if cancel.is_set():
        raise Cancelled()
    progress.current = source.name
    if source.is_symlink():
        os.symlink(os.readlink(source), target)
    elif source.is_dir():
        os.mkdir(target)
        for child in sorted(source.iterdir()):
            _copy_item(child, target / child.name, progress, report, cancel)
        try:
            shutil.copystat(source, target)
        except OSError:
            pass
    elif source.is_file():
        _copy_file(source, target, progress, report, cancel)
    # Anything else (sockets, devices) is skipped.


def _remove_partial(target: Path) -> None:
    """Remove a half-finished copy that this module made itself."""
    try:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif os.path.lexists(target):
            target.unlink()
    except OSError:
        pass


def paste(
    sources: Sequence[str],
    folder: str,
    mode: str,
    roots: Sequence[Path],
    policy: str | Mapping[str, str] = KEEP_BOTH,
    report: Callable[[Progress], None] = lambda progress: None,
    cancel: threading.Event | None = None,
    trash_fn: Callable[[list[str]], tuple[list[Path], list[str]]] | None = None,
) -> PasteResult:
    """Copy (mode COPY) or move (mode CUT) items into folder.

    When a name already exists there: policy REPLACE sends the existing item
    to the Trash first; KEEP_BOTH gives the new one a free name. policy can
    also be a {name: REPLACE or KEEP_BOTH} choice per clashing name (names
    not in it get KEEP_BOTH, so nothing is ever overwritten by mistake).
    Runs for as long as copying takes: call it off the GUI thread.
    """
    cancel = cancel or threading.Event()
    trash_fn = trash_fn or (lambda paths: trash(paths, roots))
    result = PasteResult()
    choices = dict(policy) if isinstance(policy, Mapping) else None
    if choices is not None and any(value not in POLICIES for value in choices.values()):
        result.problems.append("That paste isn't possible.")
        return result
    if mode not in (COPY, CUT) or (choices is None and policy not in POLICIES):
        result.problems.append("That paste isn't possible.")
        return result
    try:
        destination = safe_folder(folder, roots)
    except Refused as error:
        result.problems.append(str(error))
        return result

    items = []
    for source in sources:
        try:
            items.append(safe_existing(source, roots))
        except Refused as error:
            result.problems.append(str(error))

    progress = Progress(total=sum(_size_of(item) for item in items if mode == COPY))
    report(progress)

    for item in items:
        if cancel.is_set():
            result.cancelled = True
            break
        if item.is_dir() and not item.is_symlink() and (
            destination == item or item in destination.parents
        ):
            result.problems.append(f'"{item.name}" can\'t be put inside itself.')
            continue
        if mode == CUT and item.parent == destination:
            continue                    # moving to where it already is: nothing to do

        name = item.name
        target = destination / name
        if os.path.lexists(target):
            choice = choices.get(name, KEEP_BOTH) if choices is not None else policy
            if choice == REPLACE and item.parent != destination:
                _trashed, problems = trash_fn([str(target)])
                if problems:
                    result.problems.append(
                        f'"{name}" was skipped: the old one couldn\'t be moved to the Trash.'
                    )
                    continue
            else:
                name = free_name(destination, name, item.is_dir())
                target = destination / name

        try:
            if mode == CUT:
                _move(item, target, progress, report, cancel)
            else:
                _copy_item(item, target, progress, report, cancel)
            result.pasted.append(target)
        except Cancelled:
            _remove_partial(target)
            result.cancelled = True
            break
        except FileExistsError:
            result.problems.append(f'"{name}" appeared at the same time, so it was skipped.')
        except PermissionError:
            _remove_partial(target)
            result.problems.append(f'You don\'t have permission to put "{name}" here.')
        except OSError:
            _remove_partial(target)
            result.problems.append(f'"{name}" couldn\'t be pasted.')
    return result


def _move(item: Path, target: Path, progress: Progress,
          report: Callable[[Progress], None], cancel: threading.Event) -> None:
    """Move within one drive by renaming; across drives, copy then remove the original."""
    if os.path.lexists(target):
        raise FileExistsError(target)
    try:
        os.rename(item, target)
        return
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
    progress.total += _size_of(item)
    _copy_item(item, target, progress, report, cancel)
    # The copy is complete, so the original is moved, not lost.
    if item.is_dir() and not item.is_symlink():
        shutil.rmtree(item)
    else:
        item.unlink()


# ----------------------------------------------------------------------
# Properties
# ----------------------------------------------------------------------


def folder_contents(path: Path, cancel: threading.Event | None = None,
                    limit: int = 200_000) -> tuple[int, int, bool]:
    """(items, bytes, complete) inside a folder, without following links."""
    items = size = 0
    for base, dirs, files in os.walk(path, followlinks=False):
        if cancel is not None and cancel.is_set():
            return items, size, False
        items += len(dirs) + len(files)
        for name in files:
            try:
                entry = os.lstat(os.path.join(base, name))
            except OSError:
                continue
            if stat.S_ISREG(entry.st_mode):
                size += entry.st_size
        if items > limit:
            return items, size, False
    return items, size, True
