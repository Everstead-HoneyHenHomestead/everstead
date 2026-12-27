# SPDX-License-Identifier: GPL-3.0-or-later
"""One Everstead at a time (Dec 13).

Closing Everstead's window keeps it running in the tray, so starting it again
used to run a second copy beside the first, and the older one often stayed
in front. Now the first copy listens on a local socket (only this user can
reach it). A new launch says which code version it has:
- the same or older: the running copy brings its window forward and the new
  launch exits;
- newer (the code on disk changed since the running copy started): the
  running copy quits the normal way (vault locked, fixes finished) and the
  new launch starts fresh.

The version is the newest change time of Everstead's own source files.
Only a version number is ever sent; nothing else is accepted.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

REPLACED = "Everstead: replaced an older running copy"
STILL_RUNNING = ("Everstead: an older copy is still running (it may be finishing a change). "
                 "Try again in a moment.")


def server_name() -> str:
    """Tests give each run its own name (tests/page_env.py), so they never reach a real Everstead."""
    return os.environ.get("HORIZON_INSTANCE_NAME") or f"project-horizon-{os.getuid()}"


def enabled() -> bool:
    """Off for an off-screen window that has no private name (a test without page_env)."""
    return bool(os.environ.get("HORIZON_INSTANCE_NAME")) or os.environ.get("QT_QPA_PLATFORM") != "offscreen"


def code_version(project_dir: Path) -> int:
    """Newest change time (ns) of main.py and Everstead's Python, QML and JSON files."""
    newest = 0
    files = [project_dir / "main.py"]
    for folder, patterns in (("horizon", ("*.py", "*.json")), ("qml", ("*.qml", "*.js"))):
        for pattern in patterns:
            files.extend((project_dir / folder).rglob(pattern))
    for path in files:
        try:
            newest = max(newest, path.stat().st_mtime_ns)
        except OSError:
            pass
    return newest


# What a new launch may ask the running copy to show (one fixed word each).
# "closeApp": Ctrl+Alt+Del's close-an-app list ("everstead --close-app", 0.6.38).
SHOW_PAGES = frozenset({"closeApp"})


def ask_running(version: int, name: str | None = None, wait_quit: float = 30.0,
                tester: bool = False, show: str = "") -> str:
    """Talk to a running copy. Returns "none", "raised", "replaced" or "busy".
    tester: this launch is "everstead --tester"; a normal running copy makes way for it.
    show: one of SHOW_PAGES for the running copy to open, or ""."""
    name = name or server_name()
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(1000):
        return "none"
    message = {"version": int(version), "tester": bool(tester)}
    if show in SHOW_PAGES:
        message["show"] = show
    socket.write((json.dumps(message) + "\n").encode())
    socket.flush()
    reply = ""
    if socket.waitForReadyRead(3000):
        reply = bytes(socket.readLine()).decode("utf-8", "replace").strip()
    socket.disconnectFromServer()
    if reply != "quit":
        return "raised"
    deadline = time.monotonic() + wait_quit
    while time.monotonic() < deadline:
        probe = QLocalSocket()
        probe.connectToServer(name)
        if not probe.waitForConnected(300):
            return "replaced"
        probe.disconnectFromServer()
        time.sleep(0.3)
    return "busy"


class InstanceServer(QObject):
    """The running copy's side: answers new launches."""

    raiseRequested = Signal()
    quitRequested = Signal()
    showRequested = Signal(str)      # one of SHOW_PAGES

    def __init__(self, version: int, name: str | None = None, parent: QObject | None = None,
                 tester: bool = False):
        super().__init__(parent)
        self._version = int(version)
        self._tester = bool(tester)
        self._name = name or server_name()
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)

    def listen(self) -> bool:
        """Start listening. Only call this after ask_running() found no one."""
        if self._server.listen(self._name):
            return True
        QLocalServer.removeServer(self._name)     # a leftover from a crashed copy
        return self._server.listen(self._name)

    def close(self) -> None:
        self._server.close()

    def _on_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._on_message(s))

    def _on_message(self, socket: QLocalSocket) -> None:
        if not socket.canReadLine():
            return
        line = bytes(socket.readLine(200)).decode("utf-8", "replace")
        try:
            message = json.loads(line)
            version = int(message.get("version", 0))
            wants_tester = message.get("tester") is True
            show = message.get("show") if message.get("show") in SHOW_PAGES else ""
        except (ValueError, TypeError, AttributeError):
            version, wants_tester, show = 0, False, ""
        # Newer code replaces this copy, and so does "everstead --tester" when this
        # copy is the normal app (the Tester's guide needs its own start; Dec 14).
        newer = version > self._version or (wants_tester and not self._tester)
        socket.write(b"quit\n" if newer else b"raise\n")
        socket.flush()
        socket.waitForBytesWritten(1000)
        socket.disconnectFromServer()
        if newer:
            self.quitRequested.emit()   # the name is freed when Everstead has really quit
        elif show:
            self.showRequested.emit(show)
        else:
            self.raiseRequested.emit()
