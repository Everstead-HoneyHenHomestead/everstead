# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop notifications that report a click, through the freedesktop
Notifications service on the session D-Bus (GNOME, Cinnamon, COSMIC, KDE...).

Qt's tray icon sends its notifications with no "default" action, so on GNOME
(Zorin, Ubuntu) clicking one never tells Everstead (found Dec 20). This sends
its own, with a "default" action, and calls on_click when the person clicks it.

One connection, used only by one worker thread, both sends and listens: some
desktops send ActionInvoked only to the connection that sent the
notification. Local D-Bus only; nothing here uses the network.

A notification can have a key (one per alert episode, Dec 31): a new one
with the same key takes the old one down first, close(key) takes it down when
things calm down, and update(key) changes its text in place, but only on
desktops that do that silently (QUIET_REPLACE_SERVERS). Once the person
dismisses or clicks it, its key is forgotten, so nothing brings it back.
"""

from __future__ import annotations

import queue
import threading
from typing import Callable, Optional

SERVICE = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTERFACE = "org.freedesktop.Notifications"
DEFAULT_ACTION = "default"
POLL_SECONDS = 0.5

# Notification servers (GetServerInformation's name) that replace a notification
# in place without showing it again. GNOME Shell does show it again: replacing
# one sets "acknowledged" back to false and asks for its banner (checked in GNOME
# Shell 46's notificationDaemon.js and messageTray.js, Dec 31). No desktop has
# been checked to be silent yet, so refreshes are skipped everywhere for now;
# add a server here once it has been checked by hand.
QUIET_REPLACE_SERVERS: frozenset[str] = frozenset()


def _open_connection():
    from jeepney.io.blocking import open_dbus_connection

    return open_dbus_connection(bus="SESSION")


class DesktopNotifier:
    """Send desktop notifications; call on_click(id) when one is clicked.

    on_click runs on the worker thread: hand it to a Qt signal."""

    def __init__(self, app_name: str, icon: str, on_click: Callable[[int], None],
                 connect: Callable[[], object] = _open_connection) -> None:
        self._app_name = app_name
        self._icon = icon
        self._on_click = on_click
        self._connect = connect
        self._outbox: "queue.Queue[tuple]" = queue.Queue()
        self._ids: set[int] = set()
        self._keys: dict[str, int] = {}          # key -> the notification showing it now
        self.server = ""                         # the desktop's notification server
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._failed = False
        self._thread = threading.Thread(target=self._run, name="desktop-notify", daemon=True)
        self._thread.start()

    @property
    def available(self) -> bool:
        """False once the desktop's notification service can't be reached."""
        return not self._failed

    def wait_ready(self, timeout: float = 2.0) -> bool:
        return self._ready.wait(timeout)

    def notify(self, title: str, body: str, action_label: str, timeout_ms: int = 15000,
               key: str = "") -> bool:
        """Queue a notification (with a key, it takes down the key's last one
        first). Returns False if the service isn't there."""
        if self._failed:
            return False
        self._outbox.put(("notify", key, title, body, action_label, timeout_ms))
        return True

    def update(self, key: str, title: str, body: str, action_label: str) -> bool:
        """Change the key's notification in place, silently. Skipped (False) on
        desktops that would show it again, and once it has gone or been dismissed."""
        if self._failed or not self.quiet_replace:
            return False
        self._outbox.put(("update", key, title, body, action_label, 0))
        return True

    def close(self, key: str) -> None:
        """Take the key's notification down, if it is still there."""
        if not self._failed:
            self._outbox.put(("close", key))

    @property
    def quiet_replace(self) -> bool:
        return self.server in QUIET_REPLACE_SERVERS

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    # ------------------------------------------------------------------

    def _run(self) -> None:
        try:
            from jeepney import MatchRule
            from jeepney.bus_messages import message_bus

            connection = self._connect()
            rule = MatchRule(type="signal", interface=INTERFACE, path=PATH)
            connection.send_and_get_reply(message_bus.AddMatch(rule), timeout=5)
        except Exception:  # noqa: BLE001 - no session bus, no jeepney
            self._failed = True
            self._ready.set()
            return
        self.server = self._server_name(connection)
        self._ready.set()
        try:
            with connection.filter(rule) as signals:
                while not self._stop.is_set():
                    self._send_waiting(connection)
                    try:
                        message = connection.recv_until_filtered(signals, timeout=POLL_SECONDS)
                    except TimeoutError:
                        continue
                    self._handle(message)
        except Exception:  # noqa: BLE001 - the bus went away
            self._failed = True
        finally:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _server_name(connection) -> str:
        from jeepney import DBusAddress, new_method_call

        call = new_method_call(DBusAddress(PATH, bus_name=SERVICE, interface=INTERFACE),
                               "GetServerInformation")
        try:
            reply = connection.send_and_get_reply(call, timeout=5)
        except Exception:  # noqa: BLE001 - an old or odd server: refreshes stay off
            return ""
        return str(reply.body[0]) if reply.body else ""

    def _send_waiting(self, connection) -> None:
        from jeepney import DBusAddress, new_method_call

        address = DBusAddress(PATH, bus_name=SERVICE, interface=INTERFACE)
        while True:
            try:
                job = self._outbox.get_nowait()
            except queue.Empty:
                return
            op, key = job[0], job[1]
            if op == "close" or (op == "notify" and key):
                old = self._keys.pop(key, None)
                if old is not None:
                    self._ids.discard(old)
                    try:
                        connection.send_and_get_reply(new_method_call(
                            address, "CloseNotification", "u", (old,)), timeout=5)
                    except Exception:  # noqa: BLE001 - it was gone already
                        pass
                if op == "close":
                    continue
            replaces = 0
            hints = {"urgency": ("y", 1), "desktop-entry": ("s", self._icon)}
            if op == "update":
                replaces = self._keys.get(key, 0)
                if not replaces or not self.quiet_replace:
                    continue                    # gone, dismissed, or this desktop would pop it up
                hints["suppress-sound"] = ("b", True)
            title, body, label, timeout_ms = job[2:]
            call = new_method_call(address, "Notify", "susssasa{sv}i", (
                self._app_name, replaces, self._icon, title, body,
                [DEFAULT_ACTION, label], hints, timeout_ms if op == "notify" else -1))
            try:
                reply = connection.send_and_get_reply(call, timeout=5)
            except Exception:  # noqa: BLE001 - no notification service
                self._failed = True
                return
            if reply.body:
                notification_id = int(reply.body[0])
                self._ids.add(notification_id)
                if key:
                    self._keys[key] = notification_id

    def _forget(self, notification_id: int) -> None:
        self._ids.discard(notification_id)
        for key, value in list(self._keys.items()):
            if value == notification_id:
                del self._keys[key]

    def _handle(self, message) -> None:
        from jeepney import HeaderFields

        member = message.header.fields.get(HeaderFields.member)
        body = message.body or ()
        if not body:
            return
        notification_id = int(body[0])
        if notification_id not in self._ids:
            return  # another app's notification
        if member == "ActionInvoked":
            self._forget(notification_id)
            self._on_click(notification_id)
        elif member == "NotificationClosed":
            self._forget(notification_id)       # dismissed, clicked or expired: never brought back


def make_notifier(app_name: str, icon: str,
                  on_click: Callable[[int], None]) -> Optional[DesktopNotifier]:
    """A notifier, or None if Python's D-Bus library is missing."""
    try:
        import jeepney  # noqa: F401
    except ImportError:
        return None
    return DesktopNotifier(app_name, icon, on_click)
