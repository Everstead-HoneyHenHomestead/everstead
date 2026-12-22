# SPDX-License-Identifier: GPL-3.0-or-later
"""Tells Everstead when the screen locks, the PC goes to sleep or shuts down.

Used to lock the password vault. Desktops announce a locked screen in
different ways, so Everstead listens to all the well-known ones on D-Bus and
reacts to whichever speaks:

- GNOME (Zorin, Ubuntu), Cinnamon (Mint), MATE, XFCE (xfce4-screensaver:
  Zorin Lite, Xubuntu, Mint XFCE) and the freedesktop name used by KDE and
  others: the screensaver's ``ActiveChanged(true)`` signal.
- systemd-logind (every Ubuntu-family system, and COSMIC on Pop!_OS, whose
  lock screen is started by logind): a session's ``Lock`` signal, and
  ``PrepareForSleep(true)`` / ``PrepareForShutdown(true)``.

Logging out ends Everstead itself, which locks the vault on the way out
(main.py). Only signals are listened to; nothing is ever sent or called.

``lockDetected`` says whether a screen locker Everstead can hear is running.
When none is (an unknown desktop, or a locker that keeps quiet), the vault
relies on its own "not used for N minutes" timer, and Settings says so.
Sleep, shutdown and logging out still lock it either way.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from PySide6.QtCore import Property, QObject, Signal, Slot, SLOT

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
    Source(SESSION, "", "", "org.xfce.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SESSION, "", "", "org.freedesktop.ScreenSaver", "ActiveChanged", "active", "the screen locked"),
    Source(SYSTEM, "org.freedesktop.login1", "", "org.freedesktop.login1.Session", "Lock", "event",
           "the screen locked"),
    Source(SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
           "PrepareForSleep", "about", "the computer went to sleep"),
    Source(SYSTEM, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
           "PrepareForShutdown", "about", "the computer is shutting down"),
)


# Screen lockers that own this name on the session bus while they run, and
# announce the lock on it. Seeing one means Everstead will hear the lock.
# (org.freedesktop.ScreenSaver isn't here: on XFCE the power manager owns it
# only to stop the screen blanking, and it never announces a lock.)
LOCKER_NAMES: tuple[str, ...] = (
    "org.gnome.ScreenSaver",
    "org.cinnamon.ScreenSaver",
    "org.mate.ScreenSaver",
    "org.xfce.ScreenSaver",
)

# Desktops whose lock reaches Everstead without one of those names:
# COSMIC's lock screen starts from logind's Lock signal, and KDE announces
# on org.freedesktop.ScreenSaver.
LOCK_HEARD_DESKTOPS = frozenset({"cosmic", "kde"})


def lock_detectable(running: set[str] | frozenset[str], desktop: str) -> bool:
    """Will Everstead hear this desktop's screen lock? ``running`` holds the
    LOCKER_NAMES now on the session bus; ``desktop`` is XDG_CURRENT_DESKTOP."""
    if set(running) & set(LOCKER_NAMES):
        return True
    parts = {part.strip().lower() for part in desktop.split(":") if part.strip()}
    return bool(parts & LOCK_HEARD_DESKTOPS)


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


class _NameReceiver(QObject):
    """Hears names come and go on the session bus; re-checks for a locker."""

    def __init__(self, watcher: "ScreenLockWatcher") -> None:
        super().__init__(watcher)
        self._watcher = watcher

    @Slot(str, str, str)
    def onNameOwnerChanged(self, name: str, _old: str, _new: str) -> None:
        if name in LOCKER_NAMES:
            self._watcher.refresh()


class ScreenLockWatcher(QObject):
    """Emits ``lockRequested(reason)`` when the vault should lock."""

    lockRequested = Signal(str)
    lockDetectedChanged = Signal()

    def __init__(self, parent: QObject | None = None, session_bus=None, system_bus=None,
                 desktop: str | None = None) -> None:
        super().__init__(parent)
        self._buses = {SESSION: session_bus, SYSTEM: system_bus}
        self._receivers: list[_Receiver] = []
        self.connected: list[Source] = []
        self._desktop = os.environ.get("XDG_CURRENT_DESKTOP", "") if desktop is None else desktop
        self._session = None
        self._name_watcher = None
        self._detected = lock_detectable(set(), self._desktop)

    def _get_lock_detected(self) -> bool:
        return self._detected

    lockDetected = Property(bool, _get_lock_detected, notify=lockDetectedChanged)

    @Slot()
    def refresh(self) -> None:
        """Look again for a running screen locker (one may start after Everstead)."""
        running: set[str] = set()
        bus = self._session
        if bus is not None and bus.isConnected():
            interface = bus.interface()
            for name in LOCKER_NAMES:
                reply = interface.isServiceRegistered(name)
                if reply.isValid() and reply.value():
                    running.add(name)
        detected = lock_detectable(running, self._desktop)
        if detected != self._detected:
            self._detected = detected
            self.lockDetectedChanged.emit()

    def _watch_lockers(self, bus) -> None:
        """Re-check whenever a screen locker starts or stops (the bus's own
        NameOwnerChanged signal, listened to like the lock signals)."""
        self._session = bus
        self._name_watcher = _NameReceiver(self)
        bus.connect("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                    "NameOwnerChanged", self._name_watcher, SLOT("onNameOwnerChanged(QString,QString,QString)"))
        self.refresh()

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
        if buses[SESSION] is not None and buses[SESSION].isConnected():
            self._watch_lockers(buses[SESSION])
        return list(self.connected)
