# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop notifications that report a click, through the freedesktop
Notifications service on the session D-Bus (GNOME, Cinnamon, COSMIC, KDE...).

Qt's tray icon sends its notifications with no "default" action, so on GNOME
(Zorin, Ubuntu) clicking one never tells Everstead (found Dec 20). This sends
its own, with a "default" action, and calls on_click when the person clicks it.

One connection, used only by one worker thread, both sends and listens: some
desktops send ActionInvoked only to the connection that sent the
notification. Local D-Bus only; nothing here uses the network.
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
        self._outbox: "queue.Queue[tuple[str, str, str, int]]" = queue.Queue()
        self._ids: set[int] = set()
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

    def notify(self, title: str, body: str, action_label: str, timeout_ms: int = 15000) -> bool:
        """Queue a notification. Returns False if the service isn't there."""
        if self._failed:
            return False
        self._outbox.put((title, body, action_label, timeout_ms))
        return True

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

    def _send_waiting(self, connection) -> None:
        from jeepney import DBusAddress, new_method_call

        address = DBusAddress(PATH, bus_name=SERVICE, interface=INTERFACE)
        while True:
            try:
                title, body, label, timeout_ms = self._outbox.get_nowait()
            except queue.Empty:
                return
            call = new_method_call(address, "Notify", "susssasa{sv}i", (
                self._app_name, 0, self._icon, title, body,
                [DEFAULT_ACTION, label],
                {"urgency": ("y", 1), "desktop-entry": ("s", self._icon)},
                timeout_ms))
            try:
                reply = connection.send_and_get_reply(call, timeout=5)
            except Exception:  # noqa: BLE001 - no notification service
                self._failed = True
                return
            if reply.body:
                self._ids.add(int(reply.body[0]))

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
            self._ids.discard(notification_id)
            self._on_click(notification_id)
        elif member == "NotificationClosed":
            self._ids.discard(notification_id)


def make_notifier(app_name: str, icon: str,
                  on_click: Callable[[int], None]) -> Optional[DesktopNotifier]:
    """A notifier, or None if Python's D-Bus library is missing."""
    try:
        import jeepney  # noqa: F401
    except ImportError:
        return None
    return DesktopNotifier(app_name, icon, on_click)
