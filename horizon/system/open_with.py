# SPDX-License-Identifier: GPL-3.0-or-later
"""Open with…: which installed apps can open a file, and opening it with one.

Each app's desktop file lists the kinds of file it can open (its MimeType
line). Everstead matches the file's kind, including the more general kinds it
belongs to (a Python script is also plain text), and offers those apps.
Opening uses `gio launch <desktop file> <file>`: an argument list, never a
shell, and only desktop files Everstead itself discovered.

Why not the desktop's own chooser (the "OpenURI" portal with ask=true)?
On Zorin 18 it sometimes skipped the chooser and opened the file straight
away (Dec 4, 2026), so Everstead builds the list itself from the same data.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable, Iterable, Sequence

from PySide6.QtCore import QMimeDatabase

_MIME_DB = None


def _db() -> QMimeDatabase:
    global _MIME_DB
    if _MIME_DB is None:
        _MIME_DB = QMimeDatabase()
    return _MIME_DB


def file_kinds(path: str | Path) -> list[str]:
    """The file's kind and every more general kind, most specific first."""
    mime = _db().mimeTypeForFile(str(path))
    if not mime.isValid():
        return []
    kinds = [mime.name()] + list(mime.aliases()) + list(mime.allAncestors())
    seen, result = set(), []
    for kind in kinds:
        if kind not in seen:
            seen.add(kind)
            result.append(kind)
    return result


def apps_for(kinds: Sequence[str], applications: Iterable[dict]) -> list[dict]:
    """Apps that can open one of these kinds, best match first, then by name.

    Each app is Everstead's grouped app dict; its installations carry
    "mime_types" and "source_file". The catch-all kind
    "application/octet-stream" alone never qualifies an app.
    """
    useful = [kind for kind in kinds if kind != "application/octet-stream"]
    matches = []
    for app in applications:
        for installation in app.get("installations", []):
            declared = set(installation.get("mime_types", []))
            ranks = [index for index, kind in enumerate(useful) if kind in declared]
            if ranks:
                matches.append((min(ranks), app["name"].casefold(), {
                    "name": app["name"],
                    "desktop_id": installation["desktop_id"],
                }))
                break
    matches.sort(key=lambda item: (item[0], item[1]))
    return [entry for _rank, _name, entry in matches]


def launch_command(
    source_file: str, path: str, which: Callable[[str], str | None] = shutil.which,
) -> list[str] | None:
    """The argument list that opens path with this app, or None without gio."""
    gio = which("gio")
    if not gio:
        return None
    return [gio, "launch", str(source_file), str(path)]


def open_with(source_file: str, path: str,
              which: Callable[[str], str | None] = shutil.which) -> bool:
    """Start the app on the file without waiting for it. False if it couldn't start."""
    argv = launch_command(source_file, path, which)
    if not argv:
        return False
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError:
        return False
    # Collect it when it ends, so no finished process is left behind.
    threading.Thread(target=process.wait, name="open-with-wait", daemon=True).start()
    return True
