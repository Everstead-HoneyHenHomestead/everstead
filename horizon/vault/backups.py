# SPDX-License-Identifier: GPL-3.0-or-later
"""Encrypted backups of the vault (VAULT.md decision 4a).

After each change, the vault file exactly as saved (still encrypted with the
Recovery Key) is copied to a folder the user chose, named with the date and
time. Each copy is checked after writing (size, KDBX header and SHA-256).
The last 10 are kept; older ones go to the Trash, never deleted for good.

The backup folder follows the same rule as My Files: inside the home folder
or on a drive the desktop mounted for the user. The unlock file is never
backed up: the Recovery Key is what opens a backup.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from horizon import file_operations

from . import kdbx

KEEP = 10
PREFIX = "Everstead vault "
NAME_PATTERN = re.compile(r"^Everstead vault (\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2})( \(\d{1,3}\))?\.kdbx$")

Trasher = Callable[[Sequence[str], Sequence[Path]], tuple[list[Path], list[str]]]


class FolderMissing(Exception):
    """The backup folder isn't there (e.g. the drive isn't connected)."""


class BackupFailed(Exception):
    """The copy couldn't be written or didn't check out. The message is plain language."""


@dataclass
class BackupResult:
    path: Path
    trashed: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def backup_name(when: float, attempt: int = 0) -> str:
    """'Everstead vault 2026-12-05 14-30-12.kdbx' (local time), ' (2)' and up if taken."""
    stamp = time.strftime("%Y-%m-%d %H-%M-%S", time.localtime(when))
    suffix = f" ({attempt + 1})" if attempt else ""
    return f"{PREFIX}{stamp}{suffix}.kdbx"


def stamp_of(name: str) -> str | None:
    """The date-and-time part of a backup's name, or None if it isn't one."""
    found = NAME_PATTERN.match(name)
    return found.group(1) if found else None


def check_folder(folder: str | os.PathLike, vault_folder: Path,
                 roots: Sequence[Path] | None = None) -> Path:
    """The real backup folder, or a plain-language refusal (file_operations.Refused)."""
    roots = file_operations.allowed_roots() if roots is None else roots
    real = file_operations.safe_folder(folder, roots)
    vault_real = Path(vault_folder).resolve()
    if real == vault_real or vault_real in real.parents:
        raise file_operations.Refused("Choose a folder outside Everstead's own vault folder.")
    if not os.access(real, os.W_OK | os.X_OK):
        raise file_operations.Refused("Everstead can't save into that folder. Choose another one.")
    return real


def same_drive(folder: Path, vault_folder: Path) -> bool:
    """True if the backup folder is on the same drive as the vault itself."""
    try:
        return os.stat(folder).st_dev == os.stat(vault_folder).st_dev
    except OSError:
        return False


def existing(folder: Path) -> list[Path]:
    """Everstead's backups in ``folder``, oldest first (plain files only)."""
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        path = Path(folder) / name
        if stamp_of(name) and path.is_file() and not path.is_symlink():
            found.append(path)
    return sorted(found, key=lambda p: (stamp_of(p.name), p.name))


def _trash(paths: Sequence[str], roots: Sequence[Path]) -> tuple[list[Path], list[str]]:
    return file_operations.trash(paths, roots)


def write(folder: Path, data: bytes, when: float, keep: int = KEEP,
          trash: Trasher = _trash) -> BackupResult:
    """Copy ``data`` (the saved vault) into ``folder``, check it, keep the last ``keep``."""
    folder = Path(folder)
    if not folder.is_dir():
        raise FolderMissing()
    if not kdbx.looks_like_kdbx4(data):
        raise BackupFailed("Everstead didn't make a backup because the vault didn't look right.")
    target = None
    for attempt in range(100):
        candidate = folder / backup_name(when, attempt)
        if not os.path.lexists(candidate):
            target = candidate
            break
    if target is None:
        raise BackupFailed("Everstead couldn't find a free name for the backup.")
    temporary = folder / f".everstead-vault-backup-{secrets.token_hex(6)}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(temporary, target)
    except OSError as error:
        _remove(temporary)
        if not folder.is_dir():
            raise FolderMissing() from error
        raise BackupFailed("Everstead couldn't save the backup there. Is the drive full or read-only?") from error
    if not verify(target, data):
        _remove(target)
        raise BackupFailed("The backup didn't check out after saving, so Everstead removed it. "
                           "The drive may be failing.")
    result = BackupResult(path=target)
    older = existing(folder)[:-keep] if keep > 0 else []
    if older:
        result.trashed, result.problems = trash([str(p) for p in older], [folder.resolve()])
    return result


def verify(path: Path, data: bytes) -> bool:
    """The copy on disk is the same size, has a KDBX 4 header and the same SHA-256."""
    try:
        if os.path.getsize(path) != len(data):
            return False
        with open(path, "rb") as handle:
            written = handle.read(len(data) + 1)
    except OSError:
        return False
    return (kdbx.looks_like_kdbx4(written)
            and hashlib.sha256(written).digest() == hashlib.sha256(data).digest())


def older_than(folder: Path, stamp: str) -> list[Path]:
    """Backups made before ``stamp`` ('YYYY-MM-DD HH-MM-SS')."""
    return [p for p in existing(folder) if (stamp_of(p.name) or "") < stamp]


def _remove(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
