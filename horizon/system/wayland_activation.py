# SPDX-License-Identifier: GPL-3.0-or-later
"""Get a Wayland activation token, so another app may bring its window forward.

On Wayland the compositor (mutter on GNOME) refuses to raise a window unless
the request carries an xdg-activation token made from the user's latest click
in the app asking for it. Qt makes such tokens only through its private C++
API, so Everstead asks the compositor itself, using the same connection Qt
already has (QNativeInterface.QWaylandApplication: display, seat, last input
serial) and Everstead's own window surface (QWindow.winId() is the wl_surface on
Wayland).

Everything happens on a private event queue, so Qt's own Wayland events are
never touched. Returns "" whenever anything is missing (X11, no
xdg_activation_v1 global, old libwayland): callers then fall back to an
ordinary launch, which still works where focus stealing isn't blocked.

Call it on the GUI thread, straight after the user's click.
"""

from __future__ import annotations

import ctypes
import re
from typing import Optional

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_.:/+=-]{1,200}$")
MARSHAL_FLAG_DESTROY = 1


class _Message(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("signature", ctypes.c_char_p),
                ("types", ctypes.POINTER(ctypes.c_void_p))]


class _Interface(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("version", ctypes.c_int),
                ("method_count", ctypes.c_int), ("methods", ctypes.POINTER(_Message)),
                ("event_count", ctypes.c_int), ("events", ctypes.POINTER(_Message))]


_GLOBAL = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                           ctypes.c_char_p, ctypes.c_uint32)
_GLOBAL_REMOVE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
_DONE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)


class _RegistryListener(ctypes.Structure):
    _fields_ = [("glob", _GLOBAL), ("remove", _GLOBAL_REMOVE)]


class _TokenListener(ctypes.Structure):
    _fields_ = [("done", _DONE)]


class _Protocol:
    """The xdg-activation-v1 protocol description, built once (kept alive here)."""

    def __init__(self, lib: ctypes.CDLL) -> None:
        surface = ctypes.c_void_p.in_dll(lib, "wl_surface_interface")
        seat = ctypes.c_void_p.in_dll(lib, "wl_seat_interface")
        self.token = _Interface()
        self.activation = _Interface()

        def types(*items):
            array = (ctypes.c_void_p * max(len(items), 1))(*[
                ctypes.addressof(i) if i is not None else None for i in items])
            self._keep.append(array)
            return ctypes.cast(array, ctypes.POINTER(ctypes.c_void_p))

        def messages(*items):
            array = (_Message * len(items))(*[_Message(n, s, t) for n, s, t in items])
            self._keep.append(array)
            return array

        self._keep: list = []
        token_requests = messages(
            (b"set_serial", b"uo", types(None, seat)),
            (b"set_app_id", b"s", types(None)),
            (b"set_surface", b"o", types(surface)),
            (b"commit", b"", types()),
            (b"destroy", b"", types()),
        )
        token_events = messages((b"done", b"s", types(None)))
        self.token.name, self.token.version = b"xdg_activation_token_v1", 1
        self.token.method_count, self.token.methods = 5, token_requests
        self.token.event_count, self.token.events = 1, token_events

        activation_requests = messages(
            (b"destroy", b"", types()),
            (b"get_activation_token", b"n", types(self.token)),
            (b"activate", b"so", types(None, surface)),
        )
        self.activation.name, self.activation.version = b"xdg_activation_v1", 1
        self.activation.method_count, self.activation.methods = 3, activation_requests
        self.activation.event_count, self.activation.events = 0, None


_lib: Optional[ctypes.CDLL] = None
_protocol: Optional[_Protocol] = None


def _library() -> tuple[ctypes.CDLL, _Protocol]:
    global _lib, _protocol
    if _lib is None:
        lib = ctypes.CDLL("libwayland-client.so.0")
        lib.wl_display_create_queue.restype = ctypes.c_void_p
        lib.wl_display_create_queue.argtypes = [ctypes.c_void_p]
        lib.wl_event_queue_destroy.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_create_wrapper.restype = ctypes.c_void_p
        lib.wl_proxy_create_wrapper.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_wrapper_destroy.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_set_queue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.wl_proxy_get_version.restype = ctypes.c_uint32
        lib.wl_proxy_get_version.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_get_class.restype = ctypes.c_char_p
        lib.wl_proxy_get_class.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_add_listener.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.wl_proxy_destroy.argtypes = [ctypes.c_void_p]
        lib.wl_proxy_marshal_flags.restype = ctypes.c_void_p
        lib.wl_display_roundtrip_queue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _protocol = _Protocol(lib)
        _lib = lib
    return _lib, _protocol


def request_token(display: int, seat: int, serial: int, surface: int, app_id: str = "") -> str:
    """Ask the compositor for an activation token. "" if it can't be had."""
    if not (display and seat and surface and serial):
        return ""
    try:
        lib, protocol = _library()
    except (OSError, AttributeError, ValueError):
        return ""
    if lib.wl_proxy_get_class(surface) != b"wl_surface" or lib.wl_proxy_get_class(seat) != b"wl_seat":
        return ""
    registry_interface = ctypes.c_void_p.in_dll(lib, "wl_registry_interface")
    queue = lib.wl_display_create_queue(display)
    wrapper = lib.wl_proxy_create_wrapper(display)
    if not queue or not wrapper:
        return ""
    found: dict = {}
    proxies: list = []
    try:
        lib.wl_proxy_set_queue(wrapper, queue)
        registry = lib.wl_proxy_marshal_flags(
            ctypes.c_void_p(wrapper), ctypes.c_uint32(1), ctypes.byref(registry_interface),
            ctypes.c_uint32(lib.wl_proxy_get_version(wrapper)), ctypes.c_uint32(0), None)
        if not registry:
            return ""
        proxies.append(("registry", registry))

        def on_global(_data, _registry, name, interface, version):
            if interface == b"xdg_activation_v1":
                found["name"] = name

        listener = _RegistryListener(_GLOBAL(on_global), _GLOBAL_REMOVE(lambda *a: None))
        lib.wl_proxy_add_listener(registry, ctypes.addressof(listener), None)
        if lib.wl_display_roundtrip_queue(display, queue) < 0 or "name" not in found:
            return ""
        activation = lib.wl_proxy_marshal_flags(
            ctypes.c_void_p(registry), ctypes.c_uint32(0), ctypes.byref(protocol.activation),
            ctypes.c_uint32(1), ctypes.c_uint32(0), ctypes.c_uint32(found["name"]),
            ctypes.c_char_p(b"xdg_activation_v1"), ctypes.c_uint32(1), None)
        if not activation:
            return ""
        proxies.append(("activation", activation))
        token = lib.wl_proxy_marshal_flags(
            ctypes.c_void_p(activation), ctypes.c_uint32(1), ctypes.byref(protocol.token),
            ctypes.c_uint32(1), ctypes.c_uint32(0), None)
        if not token:
            return ""
        proxies.append(("token", token))

        def on_done(_data, _token, text):
            found["token"] = (text or b"").decode("utf-8", "replace")

        token_listener = _TokenListener(_DONE(on_done))
        lib.wl_proxy_add_listener(token, ctypes.addressof(token_listener), None)

        def send(opcode, *args):
            lib.wl_proxy_marshal_flags(ctypes.c_void_p(token), ctypes.c_uint32(opcode), None,
                                       ctypes.c_uint32(1), ctypes.c_uint32(0), *args)

        send(0, ctypes.c_uint32(serial), ctypes.c_void_p(seat))
        if app_id:
            send(1, ctypes.c_char_p(app_id.encode()))
        send(2, ctypes.c_void_p(surface))
        send(3)
        for _attempt in range(5):
            if "token" in found or lib.wl_display_roundtrip_queue(display, queue) < 0:
                break
    except (OSError, ctypes.ArgumentError):
        return ""
    finally:
        for kind, proxy in reversed(proxies):
            if kind == "token":
                lib.wl_proxy_marshal_flags(ctypes.c_void_p(proxy), ctypes.c_uint32(4), None,
                                           ctypes.c_uint32(1), ctypes.c_uint32(MARSHAL_FLAG_DESTROY))
            elif kind == "activation":
                lib.wl_proxy_marshal_flags(ctypes.c_void_p(proxy), ctypes.c_uint32(0), None,
                                           ctypes.c_uint32(1), ctypes.c_uint32(MARSHAL_FLAG_DESTROY))
            else:
                lib.wl_proxy_destroy(proxy)
        lib.wl_proxy_wrapper_destroy(wrapper)
        lib.wl_event_queue_destroy(queue)
    token_text = found.get("token", "")
    return token_text if TOKEN_PATTERN.match(token_text) else ""


try:
    from PySide6.QtCore import QEvent, QObject
except ImportError:          # pragma: no cover - PySide6 is always there in Everstead
    QEvent = QObject = None


PRESS_EVENTS = ("MouseButtonPress", "MouseButtonDblClick", "TouchBegin", "KeyPress")


class PressSerialTracker(QObject):
    """Remembers the Wayland serial of the user's latest press.

    A button acts when the mouse is released, and by then Qt's lastInputSerial()
    is the release's serial. Mutter only accepts the serial of the press that
    started the click (or of a key press), so Everstead notes it at press time.
    """

    def __init__(self, native, parent=None) -> None:
        super().__init__(parent)
        self._native = native
        self._types = {getattr(QEvent.Type, name) for name in PRESS_EVENTS}
        self.serial = 0
        self.seat = 0

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt's name)
        if event.type() in self._types:
            try:
                self.serial = int(self._native.lastInputSerial())
                self.seat = int(self._native.lastInputSeat() or 0)
            except Exception:
                pass
        return False


_tracker: Optional[PressSerialTracker] = None


def start_tracking(app) -> bool:
    """Watch presses (call once at start-up). False when not on Wayland."""
    global _tracker
    try:
        if _tracker is not None or app.platformName() != "wayland":
            return _tracker is not None
        _tracker = PressSerialTracker(app.nativeInterface(), app)
        app.installEventFilter(_tracker)
        return True
    except Exception:
        return False


def token_for_window(window, app=None) -> str:
    """A token for Everstead's window, made from the user's latest press. "" if none."""
    try:
        from PySide6.QtGui import QGuiApplication

        app = app or QGuiApplication.instance()
        if app is None or app.platformName() != "wayland" or window is None:
            return ""
        native = app.nativeInterface()
        display = int(native.display() or 0)
        if _tracker is not None and _tracker.serial:
            serial, seat = _tracker.serial, _tracker.seat
        else:
            serial, seat = int(native.lastInputSerial()), int(native.lastInputSeat() or 0)
        seat = seat or int(native.seat() or 0)
        surface = int(window.winId())
    except Exception:
        return ""
    return request_token(display, seat, serial, surface)
