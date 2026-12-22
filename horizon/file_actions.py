# SPDX-License-Identifier: GPL-3.0-or-later
"""The right-click menu's file actions, for QML.

Every action that touches the disk or runs a program happens on a background
thread and reports back with a signal, so Everstead never freezes. The rules
themselves (home folder only, Trash only, no silent overwrite) live in
horizon/file_operations.py.

The clipboard is the system's: Copy or Cut in Everstead puts the files there
in the formats file managers use (horizon/system/file_clipboard.py), so
Paste works in Files and Nemo, and files copied there paste in Everstead.
Plain text is never turned into paths, and only files in the allowed
places (home and the user's drives) are pasted. When another app pastes
files Everstead cut, that app moves them: Everstead deletes nothing itself.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon import file_operations as ops
from horizon.system import file_clipboard as fc
from horizon.system import open_with as open_with_module
from horizon.windows_programs import OPEN_PREFIX as WINDOWS_PREFIX, is_windows_program


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


def _size_text(size: int) -> str:
    if size < 1024:
        return "1 byte" if size == 1 else f"{size} bytes"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{size} bytes"


def trash_question(count: int) -> str:
    """The one approval line for moving several items to the Trash."""
    return "Move 1 item to the Trash?" if count == 1 else f"Move {count:,} items to the Trash?"


def _system_clipboard():
    """The application's clipboard, if there is a GUI application."""
    from PySide6.QtGui import QGuiApplication

    # Only a GUI application has a clipboard (tests run a plain QCoreApplication).
    return QGuiApplication.clipboard() if isinstance(QGuiApplication.instance(), QGuiApplication) else None


def _address(obj) -> int:
    """The C++ address of a Qt object (0 if there is none)."""
    if obj is None:
        return 0
    from shiboken6 import Shiboken

    try:
        return int(Shiboken.getCppPointer(obj)[0])
    except (RuntimeError, TypeError, IndexError):
        return 0


class FileActions(QObject):
    """Open with, Cut, Copy, Paste, Rename, Move to Trash and Properties."""

    clipboardChanged = Signal()
    busyChanged = Signal()
    # A paste would clash with existing names: ask Replace / Keep both / Cancel.
    # (For several clashing names the dialog asks one by one, with "Do this for the rest".)
    pasteNeedsChoice = Signal(str, "QVariantList", arguments=["folder", "names"])
    pasteProgress = Signal(float, str, arguments=["fraction", "text"])
    # ok, message, folder that changed, and the pasted paths.
    pasteFinished = Signal("QVariant", arguments=["result"])
    renameFinished = Signal("QVariant", arguments=["result"])
    trashFinished = Signal("QVariant", arguments=["result"])
    propertiesReady = Signal("QVariant", arguments=["details"])
    openWithReady = Signal(str, "QVariantList", arguments=["path", "apps"])

    def __init__(self, applications=(), home: Path | None = None,
                 pool: QThreadPool | None = None, parent=None, windows_programs=None,
                 clipboard="system"):
        super().__init__(parent)
        self._home = home
        # Windows programs are never opened with an app: they get the Windows-program card.
        self._windows_programs = windows_programs
        self.set_applications(applications)
        self._pool = pool or QThreadPool.globalInstance()
        # Everstead's own copy of what it put on the clipboard (used when there
        # is no system clipboard, e.g. in tests).
        self._clipboard: list[str] = []
        self._clipboard_mode = ops.COPY
        # The system clipboard (QClipboard): read and written on the GUI thread only.
        self._system = _system_clipboard() if clipboard == "system" else clipboard
        if self._system is not None:
            try:
                self._system.dataChanged.connect(self.clipboardChanged)
            except (AttributeError, RuntimeError):
                pass
        self.pasteFinished.connect(self._after_paste)
        self._our_data = 0          # the address of the clipboard data Everstead made
        # The paste waiting for the user's choice: (folder, sources, mode, note).
        self._pending: tuple[str, list[str], str, str] | None = None
        self._busy = False
        self._cancel = threading.Event()
        self._last_progress = 0.0

    def set_applications(self, applications) -> None:
        """Use a new list of installed apps (after installing or uninstalling one)."""
        self._applications = list(applications)
        # Only desktop files Everstead discovered itself can be used to open files.
        self._desktop_files = {
            installation["desktop_id"]: installation["source_file"]
            for app in self._applications
            for installation in app.get("installations", [])
        }

    @property
    def _roots(self) -> list[Path]:
        # Asked afresh each time: drives are opened and removed while Everstead runs.
        return ops.allowed_roots(self._home)

    def _start(self, work) -> None:
        self._pool.start(_Job(work))

    # Clipboard ---------------------------------------------------------

    def _system_formats(self) -> dict[str, bytes] | None:
        """The system clipboard's file formats ({} if it holds something
        else), or None if there is no system clipboard to read."""
        if self._system is None:
            return None
        try:
            data = self._system.mimeData()
        except RuntimeError:
            return None
        if data is None:
            return None
        formats = {}
        for name in (fc.GNOME_FILES, fc.URI_LIST, fc.KDE_CUT):
            if data.hasFormat(name):
                formats[name] = bytes(data.data(name))
        # Plain text only in older Files' exact form; other text is never read as files.
        for name in fc.TEXT_FORMATS:
            if data.hasFormat(name):
                text = bytes(data.data(name))
                if fc.nautilus_text(text) is not None:
                    formats[name] = text
        if not formats and not list(data.formats()):
            return None          # an empty clipboard: fall back to Everstead's own list
        return formats

    def _current(self) -> fc.ClipboardFiles:
        """What Paste would get right now (GUI thread)."""
        formats = self._system_formats()
        if formats is None:
            return fc.ClipboardFiles(mode=self._clipboard_mode, paths=[Path(p) for p in self._clipboard],
                                     has_files=bool(self._clipboard))
        return fc.decode(formats)

    @Property(int, notify=clipboardChanged)
    def clipboardCount(self):
        current = self._current()
        return len(current.paths) + current.refused

    @Property(str, notify=clipboardChanged)
    def clipboardMode(self):
        return self._current().mode

    @Property("QVariantList", notify=clipboardChanged)
    def clipboardPaths(self):
        return [str(path) for path in self._current().paths]

    @Slot("QVariantList", str)
    def setClipboard(self, paths, mode):
        if mode not in (ops.COPY, ops.CUT):
            return
        self._clipboard = [str(path) for path in paths if isinstance(path, str) and path]
        self._clipboard_mode = mode
        if self._system is not None and self._clipboard:
            from PySide6.QtCore import QMimeData

            data = QMimeData()
            for name, value in fc.encode(self._clipboard, mode).items():
                data.setData(name, value)
            try:
                self._system.setMimeData(data)
                self._our_data = _address(data)
            except RuntimeError:
                pass
        self.clipboardChanged.emit()

    @Slot()
    def releaseClipboard(self):
        """When Everstead quits: take Everstead's own files off the clipboard.

        The clipboard data was made from Python; if Qt still held it after
        Python has shut down, Everstead would crash on its way out. (The files
        would leave the clipboard anyway when Everstead closes, as they do
        when any app that copied them closes, unless a clipboard manager
        keeps a copy.)"""
        if self._system is None or not self._our_data:
            return
        try:
            if _address(self._system.mimeData()) == self._our_data:
                self._system.clear()
        except RuntimeError:
            pass
        self._our_data = 0

    @Slot()
    def clearClipboard(self):
        self._clipboard = []
        self.clipboardChanged.emit()

    # Paste -------------------------------------------------------------

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busyChanged.emit()

    @Slot(str)
    def paste(self, folder):
        """Paste the clipboard into folder; asks first (pasteNeedsChoice) if names clash.

        The clipboard is read here (GUI thread); the files are checked and
        copied in the background."""
        if self._busy:
            return
        formats = self._system_formats()
        current = self._current()
        if formats is not None and not current.has_files:
            self.pasteFinished.emit({"ok": False, "folder": folder, "paths": [], "message":
                "There are no files on the clipboard to paste. Copy or cut files first."})
            return
        if not current.paths and not current.refused:
            self.pasteFinished.emit({"ok": False, "folder": folder, "paths": [], "message":
                "There's nothing to paste. Copy or cut files first."})
            return
        candidates, mode, refused = [str(p) for p in current.paths], current.mode, current.refused
        roots = self._roots

        def work():
            sources, outside = [], refused
            for source in candidates:
                try:
                    ops.safe_existing(source, roots)
                    sources.append(source)
                except ops.Refused:
                    outside += 1
            note = ""
            if outside:
                thing = "item was" if outside == 1 else "items were"
                note = (f"{outside} {thing} left out: Everstead only pastes files from your home "
                        "folder and your drives.")
            if not sources:
                self.pasteFinished.emit({"ok": False, "folder": folder, "paths": [], "message":
                    note or "The copied files can't be found any more."})
                return
            try:
                destination = ops.safe_folder(folder, roots)
                names = ops.find_conflicts(sources, destination, roots)
            except ops.Refused as error:
                self.pasteFinished.emit({"ok": False, "message": str(error), "folder": folder, "paths": []})
                return
            if names:
                self._pending = (str(destination), sources, mode, note)
                self.pasteNeedsChoice.emit(str(destination), names)
            else:
                self._paste_now(str(destination), ops.KEEP_BOTH, sources, mode, note)

        self._start(work)

    @Slot(str, str)
    def pasteWithChoice(self, folder, policy):
        """After the question: one policy ("replace" or "keep_both") for every clash."""
        if policy in ops.POLICIES:
            self._continue_paste(folder, policy)

    @Slot(str, "QVariantMap")
    def pasteWithChoices(self, folder, choices):
        """After the question, name by name: {name: "replace" or "keep_both"}."""
        choices = {str(k): str(v) for k, v in dict(choices or {}).items()}
        if all(value in ops.POLICIES for value in choices.values()):
            self._continue_paste(folder, choices)

    @Slot()
    def cancelPendingPaste(self):
        self._pending = None

    def _continue_paste(self, folder, policy) -> None:
        pending, self._pending = self._pending, None
        if self._busy or pending is None or pending[0] != folder:
            return
        _folder, sources, mode, note = pending
        self._start(lambda: self._paste_now(folder, policy, sources, mode, note))

    def _paste_now(self, folder: str, policy, sources: list[str], mode: str, note: str = "") -> None:
        """Runs on a background thread."""
        self._cancel = threading.Event()
        cancel = self._cancel
        self._set_busy(True)
        verb = "Moving" if mode == ops.CUT else "Copying"

        def report(progress: ops.Progress) -> None:
            now = time.monotonic()
            if now - self._last_progress < 0.1:
                return
            self._last_progress = now
            fraction = progress.done / progress.total if progress.total else 0.0
            text = f"{verb} {progress.current}…" if progress.current else f"{verb}…"
            if progress.total:
                text += f" {_size_text(progress.done)} of {_size_text(progress.total)}"
            self.pasteProgress.emit(min(fraction, 1.0), text)

        try:
            result = ops.paste(sources, folder, mode, self._roots, policy, report, cancel)
        except Exception:
            result = ops.PasteResult(problems=["Something went wrong while pasting."])

        cut_done = mode == ops.CUT and bool(result.pasted) and not result.cancelled
        if cut_done:
            self._clipboard = []

        count = len(result.pasted)
        thing = "item" if count == 1 else "items"
        if result.cancelled:
            message = f"Stopped. {count} {thing} finished before you cancelled; the unfinished one was removed."
            ok = True
        elif result.problems:
            message = " ".join(result.problems)
            if count:
                message = f"{count} {thing} pasted. " + message
            ok = False
        else:
            message = f"{'Moved' if mode == ops.CUT else 'Copied'} {count} {thing}."
            ok = True
        if note:                       # some items were left out: say so, not "success"
            message = f"{message} {note}"
            ok = False
        self._set_busy(False)
        self.pasteFinished.emit({
            "ok": ok, "message": message, "folder": folder,
            "paths": [str(path) for path in result.pasted],
            "cutSources": sources if cut_done else [],
        })

    @Slot("QVariant")
    def _after_paste(self, result):
        """After pasting cut files (GUI thread): the old places are gone, so
        take them off the clipboard if it still lists them, as file managers do."""
        sources = (result or {}).get("cutSources") or []
        if not sources:
            return
        formats = self._system_formats()
        if formats:
            current = fc.decode(formats)
            if current.mode == fc.CUT and {str(p) for p in current.paths} <= {str(s) for s in sources}:
                try:
                    self._system.clear()
                except RuntimeError:
                    pass
        self.clipboardChanged.emit()

    @Slot()
    def cancelPaste(self):
        self._cancel.set()

    # Rename ------------------------------------------------------------

    @Slot(str, result=str)
    def nameProblem(self, name):
        """Quick check while typing (no disk access): "" if the name looks fine."""
        if not name.strip():
            return "Please type a name."
        if "/" in name:
            return 'Names can\'t contain "/".'
        if name != name.strip():
            return "Names can't start or end with a space."
        if name in (".", ".."):
            return "That name isn't allowed."
        return ""

    @Slot(str, str)
    def rename(self, path, new_name):
        roots = self._roots

        def work():
            try:
                target = ops.rename(path, new_name, roots)
                self.renameFinished.emit({
                    "ok": True, "message": f'Renamed to "{target.name}".',
                    "path": str(target), "folder": str(target.parent),
                })
            except ops.Refused as error:
                self.renameFinished.emit({"ok": False, "message": str(error), "path": path, "folder": ""})

        self._start(work)

    # Trash -------------------------------------------------------------

    @Slot("QVariantList")
    def moveToTrash(self, paths):
        roots = self._roots
        items = [str(path) for path in paths if isinstance(path, str)]

        def work():
            done, problems = ops.trash(items, roots)
            if done and not problems:
                name = done[0].name if len(done) == 1 else f"{len(done)} items"
                message = f'Moved "{name}" to the Trash. You can get it back from the Trash.' \
                    if len(done) == 1 else f"Moved {name} to the Trash. You can get them back from the Trash."
            else:
                message = " ".join(problems) or "Nothing was moved to the Trash."
            self.trashFinished.emit({
                "ok": bool(done) and not problems, "message": message,
                "paths": [str(item) for item in done],
                "folders": sorted({str(item.parent) for item in done}),
            })

        self._start(work)

    # Properties --------------------------------------------------------

    @Slot(str)
    def properties(self, path):
        roots = self._roots

        def work():
            try:
                item = ops.safe_existing(path, roots)
                info = item.stat()
            except (ops.Refused, OSError) as error:
                self.propertiesReady.emit({"ok": False, "message": str(error) or "Details are unavailable.", "path": path})
                return
            is_dir = item.is_dir()
            kinds = open_with_module.file_kinds(item) if not is_dir else []
            details = {
                "ok": True,
                "path": str(item),
                "name": item.name,
                "isDir": is_dir,
                "type": "Folder" if is_dir else _kind_text(item, kinds),
                "location": str(item.parent),
                "modified": datetime.fromtimestamp(info.st_mtime).strftime("%-d %B %Y, %H:%M"),
                "size": "" if is_dir else _size_text(info.st_size),
            }
            if is_dir:
                count, size, complete = ops.folder_contents(item)
                things = "item" if count == 1 else "items"
                details["size"] = f"{count:,} {things}, {_size_text(size)}" + ("" if complete else " or more")
            self.propertiesReady.emit(details)

        self._start(work)

    @Slot("QVariantList")
    def propertiesOf(self, paths):
        """Properties of several items: how many, and their total size."""
        roots = self._roots
        items = [str(path) for path in paths if isinstance(path, str)]

        def work():
            self.propertiesReady.emit(selection_details(items, roots))

        self._start(work)

    @Slot(int, result=str)
    def trashQuestion(self, count):
        return trash_question(count)

    # Open with ---------------------------------------------------------

    @Slot(str)
    def openWithChoices(self, path):
        roots, applications = self._roots, self._applications

        def work():
            try:
                item = ops.safe_existing(path, roots)
            except ops.Refused:
                self.openWithReady.emit(path, [])
                return
            kinds = open_with_module.file_kinds(item)
            self.openWithReady.emit(str(item), open_with_module.apps_for(kinds, applications))

        self._start(work)

    @Slot(str, str, result=str)
    def openWith(self, path, desktop_id):
        """Open path with one of the discovered apps. Returns what to tell the user."""
        source_file = self._desktop_files.get(desktop_id)
        if not source_file:
            return "That app isn't in Everstead's list of installed apps."
        try:
            item = ops.safe_existing(path, self._roots)
        except ops.Refused as error:
            return str(error)
        if not (item.is_file() or item.is_dir()):
            return "That item can't be opened."
        if item.is_file() and is_windows_program(item.name):
            if self._windows_programs is not None:
                self._windows_programs.open(str(item))
            return f"{WINDOWS_PREFIX} {item.name}"
        if open_with_module.open_with(source_file, str(item)):
            return f'Opening "{item.name}"…'
        return f'Couldn\'t open "{item.name}" with that app.'


def selection_details(paths: list[str], roots) -> dict:
    """{"name": "12 items", "type": "3 folders, 9 files", "size": total, ...}
    for several items (folders counted with everything inside them)."""
    found: list[Path] = []
    for path in paths:
        try:
            item = ops.safe_existing(path, roots)
        except ops.Refused:
            continue
        if item not in found:
            found.append(item)
    if not found:
        return {"ok": False, "message": "These items can't be found any more.", "paths": paths}
    folders = [item for item in found if item.is_dir() and not item.is_symlink()]
    files = [item for item in found if item not in folders]
    total, complete = 0, True
    for item in files:
        try:
            total += item.lstat().st_size if item.is_file() and not item.is_symlink() else 0
        except OSError:
            pass
    for folder in folders:
        _count, size, done = ops.folder_contents(folder)
        total += size
        complete = complete and done
    kinds = []
    if folders:
        kinds.append("1 folder" if len(folders) == 1 else f"{len(folders):,} folders")
    if files:
        kinds.append("1 file" if len(files) == 1 else f"{len(files):,} files")
    places = {str(item.parent) for item in found}
    return {
        "ok": True,
        "paths": [str(item) for item in found],
        "count": len(found),
        "name": f"{len(found):,} items" if len(found) != 1 else found[0].name,
        "type": ", ".join(kinds),
        "size": _size_text(total) + ("" if complete else " or more")
        + (" in total" if len(found) > 1 else ""),
        "location": places.pop() if len(places) == 1 else "Several folders",
        "modified": "",
    }


def _kind_text(item: Path, kinds: list[str]) -> str:
    from PySide6.QtCore import QMimeDatabase
    if kinds:
        comment = QMimeDatabase().mimeTypeForName(kinds[0]).comment()
        if comment:
            return comment[0].upper() + comment[1:]
    return f"{item.suffix[1:].upper()} file" if item.suffix else "File"
