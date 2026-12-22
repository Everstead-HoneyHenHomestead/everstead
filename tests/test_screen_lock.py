# SPDX-License-Identifier: GPL-3.0-or-later
"""The screen-lock signal (horizon/system/screen_lock.py) on each desktop.

A private D-Bus bus is started for the test, so the real session is never
touched. Each distro's desktop announces a locked screen its own way; the
watcher must hear all of them, and only "locked", "going to sleep" and
"shutting down" lock the vault (unlocking the screen never unlocks it).
"""

from __future__ import annotations

import gc
import shutil
import subprocess
import time

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.system import screen_lock
from horizon.system.system_info import distro_from_os_release, parse_desktops, parse_os_release

OS_RELEASE = {
    "zorin": 'NAME="Zorin OS"\nVERSION="18"\nID=zorin\nID_LIKE="ubuntu debian"\nVERSION_ID="18"\n',
    "linuxmint": 'NAME="Linux Mint"\nVERSION="22 (Wilma)"\nID=linuxmint\nID_LIKE="ubuntu debian"\n'
                 'VERSION_ID="22"\n',
    "ubuntu": 'NAME="Ubuntu"\nVERSION="24.04.1 LTS (Noble Numbat)"\nID=ubuntu\nID_LIKE=debian\n'
              'VERSION_ID="24.04"\n',
    "pop": 'NAME="Pop!_OS"\nVERSION="24.04 LTS"\nID=pop\nID_LIKE="ubuntu debian"\nVERSION_ID="24.04"\n',
}

# What each desktop sends when its screen locks: (desktop env, sender name, path, interface, signal, args).
LOCK_SIGNALS = {
    "zorin": ("zorin:GNOME", None, "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged", [True]),
    "linuxmint": ("X-Cinnamon", None, "/org/cinnamon/ScreenSaver", "org.cinnamon.ScreenSaver",
                  "ActiveChanged", [True]),
    "ubuntu": ("ubuntu:GNOME", None, "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged", [True]),
    # COSMIC's lock screen is started by logind's Lock signal.
    "pop": ("COSMIC", "org.freedesktop.login1", "/org/freedesktop/login1/session/_32",
            "org.freedesktop.login1.Session", "Lock", []),
}


@pytest.fixture(scope="module")
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def private_bus(qt_app):
    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon isn't installed")
    from PySide6.QtDBus import QDBusConnection
    daemon = subprocess.Popen([shutil.which("dbus-daemon"), "--session", "--nofork", "--print-address"],
                              stdout=subprocess.PIPE, text=True)
    address = daemon.stdout.readline().strip()
    names = []

    def connect(name):
        names.append(name)
        return QDBusConnection.connectToBus(address, name)

    yield connect
    # Tidy up on the main thread, in order: the watchers first, then the
    # connections, then Python's own clean-up. Left to chance, Python could
    # free Qt objects from D-Bus's own thread, which crashes now and then.
    while WATCHERS:
        WATCHERS.pop().deleteLater()
    pump(0.1)
    for name in names:
        QDBusConnection.disconnectFromBus(name)
    pump(0.1)
    gc.collect()
    pump(0.1)
    daemon.terminate()
    daemon.wait(timeout=5)


def pump(seconds: float = 0.6) -> None:
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def send(bus, path, interface, name, args):
    from PySide6.QtDBus import QDBusMessage
    message = QDBusMessage.createSignal(path, interface, name)
    if args:
        message.setArguments(list(args))
    assert bus.send(message)


WATCHERS: list = []


def watch(connect):
    bus = connect("watcher")
    watcher = screen_lock.ScreenLockWatcher(session_bus=bus, system_bus=bus)
    heard: list[str] = []
    watcher.lockRequested.connect(heard.append)
    assert len(watcher.start()) == len(screen_lock.SOURCES)
    WATCHERS.append(watcher)
    return watcher, heard


@pytest.mark.parametrize("distro_id", sorted(LOCK_SIGNALS))
def test_each_desktops_screen_lock_is_heard(private_bus, distro_id):
    distro = distro_from_os_release(parse_os_release(OS_RELEASE[distro_id]))
    assert distro.id == distro_id
    desktop_env, sender_name, path, interface, signal, args = LOCK_SIGNALS[distro_id]
    parse_desktops({"XDG_CURRENT_DESKTOP": desktop_env})          # the desktop fixture parses
    watcher, heard = watch(private_bus)
    sender = private_bus("sender")
    if sender_name:
        assert sender.registerService(sender_name)
    pump(0.2)
    send(sender, path, interface, signal, args)
    pump()
    assert heard == ["the screen locked"]


def test_unlocking_the_screen_or_waking_never_locks(private_bus):
    watcher, heard = watch(private_bus)
    sender = private_bus("sender")
    assert sender.registerService("org.freedesktop.login1")
    pump(0.2)
    send(sender, "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged", [False])
    send(sender, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", [False])
    pump()
    assert heard == []
    send(sender, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", [True])
    send(sender, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForShutdown", [True])
    pump()
    assert heard == ["the computer went to sleep", "the computer is shutting down"]


def test_logind_signals_are_only_believed_from_logind(private_bus):
    watcher, heard = watch(private_bus)
    stranger = private_bus("stranger")
    pump(0.2)
    send(stranger, "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PrepareForSleep", [True])
    pump()
    assert heard == []


def test_should_lock():
    assert screen_lock.should_lock("event")
    assert screen_lock.should_lock("active", True) and not screen_lock.should_lock("active", False)
    assert screen_lock.should_lock("about", True) and not screen_lock.should_lock("about", False)


def test_sources_cover_every_supported_desktop():
    interfaces = {source.interface for source in screen_lock.SOURCES}
    assert {"org.gnome.ScreenSaver", "org.cinnamon.ScreenSaver", "org.freedesktop.ScreenSaver",
            "org.freedesktop.login1.Session", "org.freedesktop.login1.Manager"} <= interfaces


def test_no_bus_at_all_is_fine(qt_app):
    class NoBus:
        def isConnected(self):
            return False
    watcher = screen_lock.ScreenLockWatcher(session_bus=NoBus(), system_bus=NoBus())
    assert watcher.start() == []
    watcher.deleteLater()
