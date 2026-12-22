# SPDX-License-Identifier: GPL-3.0-or-later

"""Safe personal-file browsing and search for Everstead."""

import itertools
import mimetypes
import os
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot, QUrl
from PySide6.QtGui import QDesktopServices

from horizon.file_operations import allowed_roots, inside
from horizon.windows_programs import OPEN_PREFIX as WINDOWS_PREFIX, is_windows_program


class FileManager(QObject):
    """Browse, search and open files in the home folder and on the user's drives."""

    MAX_SEARCH_RESULTS = 500

    # Folders that are never walked or shown in search results
    # (compared case-insensitively).
    EXCLUDED_FOLDER_NAMES = frozenset(
        name.casefold()
        for name in (
            ".git",
            "node_modules",
            "__pycache__",
            "snap",
            # Steam and other game libraries.
            "steamapps",
            "SteamLibrary",
            "Steam",
            "Heroic",
            "Lutris",
        )
    )

    # A folder containing any of these files is skipped entirely.
    EXCLUDED_FOLDER_MARKERS = (
        "pyvenv.cfg",            # Python virtual environment
        "libraryfolder.vdf",     # Steam library
        "libraryfolders.vdf",    # Steam library
    )

    # Emitted from a worker thread; delivered to QML on the GUI thread.
    searchFinished = Signal(int, "QVariant", arguments=["requestId", "result"])

    def __init__(self, windows_programs=None):
        super().__init__()
        self.home = Path.home().resolve()
        # Windows programs are never opened: they get the Windows-program card.
        self._windows_programs = windows_programs
        self._search_ids = itertools.count(1)
        self._search_lock = threading.Lock()
        self._active_searches = {}

    def _roots(self):
        """The home folder, plus drives the desktop opened for the user."""

        return allowed_roots(self.home)

    def _safe_path(self, path, roots=None):
        """Resolve a path and ensure it stays inside the home folder or a drive."""

        candidate = Path(path).expanduser().resolve(strict=True)

        if not inside(candidate, roots if roots is not None else self._roots()):
            raise ValueError("outside the allowed places")

        return candidate

    @Slot(str, result=str)
    def root_for(self, path):
        """The top folder ("Home" or a drive) that holds this folder, for Up."""

        try:
            candidate = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return str(self.home)

        roots = sorted(self._roots(), key=lambda root: len(root.parts), reverse=True)

        for root in roots:
            if inside(candidate, [root]):
                return str(root)

        return str(self.home)

    def _format_size(self, size):
        """Return a readable file size."""

        if size < 1024:
            return "{} bytes".format(size)

        units = ["KB", "MB", "GB", "TB"]
        value = float(size)

        for unit in units:
            value /= 1024

            if value < 1024 or unit == "TB":
                return "{:.1f} {}".format(value, unit)

        return "{} bytes".format(size)

    def _file_type(self, path, is_directory):
        """Return a friendly file type."""

        if is_directory:
            return "Folder"

        mime_type, _ = mimetypes.guess_type(str(path))

        if mime_type:
            category, subtype = mime_type.split("/", 1)

            if category == "image":
                return subtype.upper() + " image"

            if category == "video":
                return subtype.upper() + " video"

            if category == "audio":
                return subtype.upper() + " audio"

            if category == "text":
                return "Text document"

            if subtype == "pdf":
                return "PDF document"

        if path.suffix:
            return path.suffix[1:].upper() + " file"

        return "File"

    def _entry_info(self, path):
        """Build consistent information about a file or folder."""

        stat = path.stat()
        is_directory = path.is_dir()
        size = 0 if is_directory else stat.st_size

        return {
            "name": path.name,
            "path": str(path),
            "is_dir": is_directory,
            "size": size,
            "size_text": (
                "—" if is_directory else self._format_size(size)
            ),
            "type": self._file_type(path, is_directory),
            "modified": datetime.fromtimestamp(
                stat.st_mtime
            ).strftime("%b %d, %Y"),
        }

    @Slot(result=str)
    def home_directory(self):
        """Return the user's home directory."""

        return str(self.home)

    @Slot(result="QVariantList")
    def get_shortcuts(self):
        """Return commonly used personal folders that exist."""

        folders = [
            ("Documents", "Documents", "▤"),
            ("Pictures", "Pictures", "▧"),
            ("Videos", "Videos", "▷"),
            ("Music", "Music", "♫"),
            ("Downloads", "Downloads", "↓"),
            ("Desktop", "Desktop", "▣"),
        ]

        shortcuts = []

        for name, directory, symbol in folders:
            path = self.home / directory

            if path.is_dir():
                shortcuts.append({
                    "name": name,
                    "path": str(path),
                    "symbol": symbol,
                })

        return shortcuts

    @Slot(str, result="QVariant")
    def list_directory(self, path):
        """List visible files and folders in an approved directory."""

        try:
            roots = self._roots()
            directory = self._safe_path(path, roots)

            if not directory.is_dir():
                return {
                    "ok": False,
                    "message": "That location is not a folder.",
                    "entries": [],
                }

            entries = []

            for item in directory.iterdir():
                if item.name.startswith("."):
                    continue

                try:
                    resolved = self._safe_path(str(item), roots)
                    entries.append(self._entry_info(resolved))

                except (OSError, ValueError, RuntimeError):
                    continue

            entries.sort(
                key=lambda entry: (
                    not entry["is_dir"],
                    entry["name"].casefold(),
                )
            )

            return {
                "ok": True,
                "path": str(directory),
                "entries": entries,
                "message": "",
            }

        except (OSError, ValueError, RuntimeError):
            return {
                "ok": False,
                "message": "This folder cannot be accessed.",
                "entries": [],
            }

    def _is_excluded_folder(self, name, path):
        """Return True for folders that never belong in search results."""

        if name.casefold() in self.EXCLUDED_FOLDER_NAMES:
            return True

        return any(
            os.path.isfile(os.path.join(path, marker))
            for marker in self.EXCLUDED_FOLDER_MARKERS
        )

    def _search(self, query, cancel_event=None):
        """Walk the home directory for matching names.

        Runs on a worker thread; stops early if cancel_event is set.
        """

        query = query.strip().casefold()

        if not query:
            return {
                "ok": True,
                "results": [],
                "message": "",
                "truncated": False,
                "cancelled": False,
            }

        results = []
        directories = [self.home]
        # Search covers the home folder only; drives can be large and slow.
        roots = [self.home]
        truncated = False

        while directories:
            if cancel_event is not None and cancel_event.is_set():
                return {
                    "ok": False,
                    "results": [],
                    "message": "",
                    "truncated": False,
                    "cancelled": True,
                }

            current = directories.pop()

            try:
                with os.scandir(current) as items:
                    for item in items:
                        if item.name.startswith("."):
                            continue

                        try:
                            if item.is_symlink():
                                continue

                            if item.is_dir(follow_symlinks=False):
                                if self._is_excluded_folder(
                                    item.name, item.path
                                ):
                                    continue

                                path = Path(item.path)

                                if query in item.name.casefold():
                                    results.append(
                                        self._entry_info(path)
                                    )

                                directories.append(path)

                            elif item.is_file(follow_symlinks=False):
                                if query in item.name.casefold():
                                    path = self._safe_path(item.path, roots)
                                    results.append(
                                        self._entry_info(path)
                                    )

                            if len(results) > self.MAX_SEARCH_RESULTS:
                                truncated = True
                                directories.clear()
                                break

                        except (OSError, ValueError, RuntimeError):
                            continue

            except OSError:
                continue

        results.sort(key=lambda entry: entry["name"].casefold())
        results = results[:self.MAX_SEARCH_RESULTS]

        message = ""
        if truncated:
            message = "Showing the first 500 matches. Refine your search."

        return {
            "ok": True,
            "results": results,
            "message": message,
            "truncated": truncated,
            "cancelled": False,
        }

    @Slot(str, result="QVariant")
    def search_files(self, query):
        """Blocking search. Prefer start_search from the interface."""

        return self._search(query)

    @Slot(str, result=int)
    def start_search(self, query):
        """Search in the background; emits searchFinished(requestId, result)."""

        request_id = next(self._search_ids)
        cancel_event = threading.Event()

        with self._search_lock:
            self._active_searches[request_id] = cancel_event

        def run():
            try:
                result = self._search(query, cancel_event)
            except Exception:  # Never let a worker crash silently.
                result = {
                    "ok": False,
                    "results": [],
                    "message": "Search could not be completed.",
                    "truncated": False,
                    "cancelled": False,
                }

            with self._search_lock:
                self._active_searches.pop(request_id, None)

            if not cancel_event.is_set():
                self.searchFinished.emit(request_id, result)

        QThreadPool.globalInstance().start(run)
        return request_id

    @Slot(int)
    def cancel_search(self, request_id):
        """Stop a running background search; its result is never emitted."""

        with self._search_lock:
            cancel_event = self._active_searches.pop(request_id, None)

        if cancel_event is not None:
            cancel_event.set()

    @Slot()
    def cancel_all_searches(self):
        """Stop every running background search (used on shutdown)."""

        with self._search_lock:
            events = list(self._active_searches.values())
            self._active_searches.clear()

        for cancel_event in events:
            cancel_event.set()

    @Slot(str, result="QVariant")
    def get_file_details(self, path):
        """Return information about one approved file or folder."""

        try:
            target = self._safe_path(path)
            details = self._entry_info(target)
            details["location"] = str(target.parent)

            return {
                "ok": True,
                "details": details,
                "message": "",
            }

        except (OSError, ValueError, RuntimeError):
            return {
                "ok": False,
                "details": {},
                "message": "Details are unavailable for this item.",
            }

    @Slot(str, result=str)
    def open_file(self, path):
        """Open a file using its registered desktop application."""

        try:
            target = self._safe_path(path)

            if not target.is_file():
                return "This is not a file."

            if is_windows_program(target.name):
                # Never run a Windows program because it was opened: show the card.
                if self._windows_programs is not None:
                    self._windows_programs.open(str(target))
                return "{} {}".format(WINDOWS_PREFIX, target.name)

            opened = QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(target))
            )

            if opened:
                return "Opening: {}".format(target.name)

            return "Could not open: {}".format(target.name)

        except (OSError, ValueError, RuntimeError):
            return "This file cannot be accessed."
