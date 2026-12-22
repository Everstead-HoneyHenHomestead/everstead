# SPDX-License-Identifier: GPL-3.0-or-later
"""Tells Everstead when the screen locks, the PC goes to sleep or shuts down.

Used to lock the password vault. Desktops announce a locked screen in
different ways, so Everstead listens to all the well-known ones on D-Bus and
reacts to whichever speaks (it never needs to know which desktop it's on):

- GNOME (Zorin, Ubuntu), Cinnamon (Mint), MATE and the freedesktop name used
  by KDE and others: the screensaver's ``ActiveChanged(true)`` signal.
- systemd-logind (every Ubuntu-family system, and COSMIC on Pop!_OS, whose
  lock screen is started by logind): a session's ``Lock`` signal, and
  ``PrepareForSleep(true)`` / ``PrepareForShutdown(true)``.

Logging out ends Everstead itself, which locks the vault on the way out
(main.py). Only signals are listened to; nothing is ever sent or called.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal, Slot, SLOT

SESSION = "session"
SYSTEM = "system"


@dataclass(frozen=True)
class Source:
    """One D-Bus signal that can mean "lock now"."""

    bus: str              # SESSION or SYSTEM
    service: str          # "" = from any sender
    path: str             # "" = from any object
    interface: str
    signal: str
    kind: str             # "active" (bool: true = locked), "event" (no arguments), "about" (bool: true = about to)
    reason: str           # what Everstead says, e.g. "the screen locked"


SOURCES: tuple[Source, ...] = (
    Source(SESSION, "", "", "org.gnome.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SESSION, "", "", "org.cinnamon.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SESSION, "", "", "org.mate.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SESSION, "", "", "org.freedesktop.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SYSTEM, "org.freedesktop.login1", "", "org.freedesktop.login1.Session", "Lock", "event",
           "the screen locked"),
    Source(SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
           "PrepareForSleep", "about", "the computer went to sleep"),
    Source(SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
           "PrepareForShutdown", "about", "the computer is shutting down"),
)


def should_lock(kind: str, argument: bool | None = None) -> bool:
    """Does this signal mean the vault should lock now? (Unlocking the screen
    or waking up never unlocks the vault.)"""
    if kind == "event":
        return True
    return argument is True


class _Receiver(QObject):
    """One per source, so each signal knows what it means."""

    def __init__(self, watcher: "ScreenLockWatcher", source: Source) -> None:
        super().__init__(watcher)
        self._watcher = watcher
        self._source = source

    @Slot(bool)
    def onBool(self, value: bool) -> None:
        if should_lock(self._source.kind, bool(value)):
            self._watcher.lockRequested.emit(self._source.reason)

    @Slot()
    def onEvent(self) -> None:
        if should_lock(self._source.kind):
            self._watcher.lockRequested.emit(self._source.reason)


class ScreenLockWatcher(QObject):
    """Emits ``lockRequested(reason)`` when the vault should lock."""

    lockRequested = Signal(str)

    def __init__(self, parent: QObject | None = None, session_bus=None, system_bus=None) -> None:
        super().__init__(parent)
        self._buses = {SESSION: session_bus, SYSTEM: system_bus}
        self._receivers: list[_Receiver] = []
        self.connected: list[Source] = []

    def start(self) -> list[Source]:
        """Start listening. Returns the sources that could be listened to
        (none at all is fine: the vault still auto-locks on its timer)."""
        try:
            from PySide6.QtDBus import QDBusConnection
        except ImportError:
            return []
        buses = dict(self._buses)
        if buses[SESSION] is None:
            buses[SESSION] = QDBusConnection.sessionBus()
        if buses[SYSTEM] is None:
            buses[SYSTEM] = QDBusConnection.systemBus()
        for source in SOURCES:
            bus = buses[source.bus]
            if bus is None or not bus.isConnected():
                continue
            receiver = _Receiver(self, source)
            slot = SLOT("onEvent()") if source.kind == "event" else SLOT("onBool(bool)")
            if bus.connect(source.service, source.path, source.interface, source.signal, receiver, slot):
                self._receivers.append(receiver)
                self.connected.append(source)
            else:
                receiver.deleteLater()
        return list(self.connected)
