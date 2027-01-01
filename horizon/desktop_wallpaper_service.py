# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's own wallpaper, for Everstead's background (Settings -> Appearance ->
Background: "My desktop wallpaper").

Read-only: the setting is read with `gsettings get`, followed with
`gsettings monitor` and a file watch (Zorin keeps the picture at one path and
replaces the file), and never changed. The picture is checked off the GUI
thread: it must exist and be a still image. A missing file, a slideshow or a
moving picture gives a plain-language reason, and Everstead shows its own
scenery instead.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import (QFileSystemWatcher, QObject, QProcess, QThreadPool, QTimer, QUrl,
                            Property, Signal, Slot)
from PySide6.QtGui import QImageReader

from horizon.system import desktop_wallpaper as dw

REFRESH_DELAY_MS = 400

REASONS = {
    "no setting": "Your desktop doesn't share its wallpaper with apps, so Everstead is showing its own scenery.",
    "missing": "Your wallpaper's picture file can't be found, so Everstead is showing its own scenery.",
    "not a picture": "Your wallpaper is a slideshow or isn't a picture Everstead can show, so Everstead is showing its own scenery.",
    "moving": "Your wallpaper is a moving picture, so Everstead is showing its own scenery.",
    "unreadable": "Everstead couldn't open your wallpaper picture, so it's showing its own scenery.",
}

Runner = Callable[[list, Callable[[Optional[str]], None]], None]


def still_image(path: Optional[Path]) -> str:
    """"" if ``path`` is a still picture Everstead can show, else a reason key."""
    if path is None:
        return "no setting"
    if not path.is_file():
        return "missing"
    reader = QImageReader(str(path))
    reader.setDecideFormatFromContent(True)    # Zorin's copy has no file extension
    if not reader.canRead():
        return "not a picture"
    if reader.supportsAnimation() and reader.imageCount() > 1:
        return "moving"
    return ""


def _signature(path: Path) -> tuple:
    try:
        info = path.stat()
    except OSError:
        return (str(path),)
    return (str(path), info.st_mtime_ns, info.st_size)


def check_pictures(paths: dict) -> dict:
    """For each of "light"/"dark": (path, reason, signature). Touches the disk."""
    result = {}
    for name, path in paths.items():
        reason = still_image(path)
        result[name] = (path, reason, _signature(path) if path and not reason else None)
    return result


class _Bridge(QObject):
    """Carries a finished check back to the GUI thread. A child of the service, so
    the worker thread never holds the service's last reference."""
    done = Signal(int, object)


class DesktopWallpaper(QObject):
    """lightUrl / darkUrl of the desktop's wallpaper, or "" with a ``reason``."""

    changed = Signal()

    def __init__(self, desktop: Optional[str] = None, run: Optional[Runner] = None,
                 check: Optional[Callable[[dict, Callable[[dict], None]], None]] = None,
                 start_monitor: Optional[Callable[[list, Callable[[], None]], None]] = None,
                 which=shutil.which, parent=None):
        super().__init__(parent)
        self._desktop = os.environ.get("XDG_CURRENT_DESKTOP", "") if desktop is None else desktop
        self._which = which
        self._run = run or self._run_with_qprocess
        self._check = check or self._check_in_pool
        self._start_monitor = start_monitor or self._monitor_with_qprocess
        self._urls = {"light": "", "dark": ""}
        self._signatures: dict = {}
        self._versions = {"light": 0, "dark": 0}
        self._reason = ""
        self._read_once = False
        self._generation = 0
        self._monitor: Optional[QProcess] = None
        self._bridge = _Bridge(self)
        self._bridge.done.connect(self._checked)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(lambda _path: self.refreshSoon())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh)

    # For QML / the theme -------------------------------------------------

    @Property(bool, notify=changed)
    def available(self) -> bool:
        return bool(self._urls["light"] or self._urls["dark"])

    @Property(bool, notify=changed)
    def checked(self) -> bool:
        """True once the setting has been read at least once."""
        return self._read_once

    @Property(str, notify=changed)
    def lightUrl(self) -> str:
        return self._urls["light"] or self._urls["dark"]

    @Property(str, notify=changed)
    def darkUrl(self) -> str:
        return self._urls["dark"] or self._urls["light"]

    @Property(str, notify=changed)
    def reason(self) -> str:
        """Why the wallpaper can't be shown, in plain language ("" when it can)."""
        return REASONS.get(self._reason, "")

    def url(self, dark: bool) -> str:
        return self.darkUrl if dark else self.lightUrl

    @Slot(str)
    def markUnreadable(self, url: str) -> None:
        """The window couldn't load this picture after all: fall back to scenery."""
        # The window gives the address back in its own (decoded) spelling.
        names = [name for name, value in self._urls.items() if value and QUrl(value) == QUrl(url)]
        if not names:
            return
        for name in names:
            self._urls[name] = ""
        if not self.available:
            self._reason = "unreadable"
        self.changed.emit()

    # Reading -------------------------------------------------------------

    def start(self) -> None:
        """Reads the setting now and follows it from then on."""
        self.refresh()
        command = dw.monitor_command(self._desktop, self._which)
        if command:
            self._start_monitor(command, self.refreshSoon)

    def stop(self) -> None:
        if self._monitor is not None:
            self._monitor.kill()
            self._monitor.waitForFinished(1000)
            self._monitor = None

    @Slot()
    def refreshSoon(self) -> None:
        self._timer.start()

    @Slot()
    def refresh(self) -> None:
        self._generation += 1
        generation = self._generation
        commands = dw.read_commands(self._desktop, self._which)
        if not commands:
            self._apply(generation, {"light": (None, "no setting", None), "dark": (None, "no setting", None)})
            return
        answers: dict = {}

        def got(name, output):
            answers[name] = dw.parse_uri(output)
            if len(answers) == len(commands) and generation == self._generation:
                self._check(answers, lambda result: self._bridge.done.emit(generation, result))

        for name, command in commands.items():
            self._run(command, lambda output, name=name: got(name, output))

    @Slot(int, object)
    def _checked(self, generation: int, result: dict) -> None:
        self._apply(generation, result)

    def _apply(self, generation: int, result: dict) -> None:
        if generation != self._generation:
            return                                  # a newer read is on its way
        urls, reasons, watch = {}, [], []
        for name in ("light", "dark"):
            path, reason, signature = result.get(name, (None, "no setting", None))
            if reason:
                urls[name] = ""
                reasons.append(reason)
                continue
            if signature != self._signatures.get(name):
                self._signatures[name] = signature
                self._versions[name] += 1           # same path, new picture: reload it
            # The ?v= part makes the window load the file again; it isn't part of the path.
            # Fully encoded, so a name with a space, '#' or '?' stays one path.
            url = QUrl.fromLocalFile(str(path))
            url.setQuery(f"v={self._versions[name]}")
            urls[name] = url.toString(QUrl.FullyEncoded)
            watch.append(str(path))
        reason = "" if any(urls.values()) else (reasons[0] if reasons else "no setting")
        self._watch(watch)
        if urls != self._urls or reason != self._reason or not self._read_once:
            self._urls, self._reason, self._read_once = urls, reason, True
            self.changed.emit()

    def _watch(self, paths: list) -> None:
        current = set(self._watcher.files())
        wanted = set(paths)
        if current - wanted:
            self._watcher.removePaths(list(current - wanted))
        # A replaced file drops out of the watch: add it again.
        missing = [p for p in wanted if p not in current]
        if missing:
            self._watcher.addPaths(missing)

    # Defaults: QProcess and the thread pool (never blocking the window) ----

    def _run_with_qprocess(self, command: list, done: Callable[[Optional[str]], None]) -> None:
        process = QProcess(self)

        def finished(*_):
            if process.property("answered"):
                return
            process.setProperty("answered", True)
            ok = process.exitStatus() == QProcess.NormalExit and process.exitCode() == 0
            output = bytes(process.readAllStandardOutput()).decode(errors="replace") if ok else None
            process.deleteLater()
            done(output)

        process.finished.connect(finished)
        process.errorOccurred.connect(lambda _e: process.state() == QProcess.NotRunning and finished())
        process.start(command[0], command[1:])
        QTimer.singleShot(3000, process, process.kill)

    def _check_in_pool(self, paths: dict, done: Callable[[dict], None]) -> None:
        def work():
            try:
                result = check_pictures(paths)
            except Exception:
                result = {name: (path, "not a picture", None) for name, path in paths.items()}
            try:
                done(result)
            except RuntimeError:
                pass                                # the service has gone (Everstead closing)

        QThreadPool.globalInstance().start(work)

    def _monitor_with_qprocess(self, command: list, changed: Callable[[], None]) -> None:
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.readyReadStandardOutput.connect(lambda: (process.readAllStandardOutput(), changed()))
        process.start(command[0], command[1:])
        self._monitor = process
