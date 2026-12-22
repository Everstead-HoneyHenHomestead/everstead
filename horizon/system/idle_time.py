# SPDX-License-Identifier: GPL-3.0-or-later
"""How long since the person last used the keyboard or mouse (Health's
background app watch only alerts while they're mostly idle, Dec 20).

Asked over the session D-Bus, from the desktop's own idle monitor. Which one
depends on the desktop:

- GNOME (Zorin OS, Ubuntu, Pop!_OS 22.04): Mutter's IdleMonitor.
- Cinnamon (Linux Mint): Muffin's IdleMonitor, Mutter's renamed copy.

Others (COSMIC on Pop!_OS 24.04, KDE, …) aren't known yet: ``idle_ms`` then
returns None, and the watch says so plainly instead of guessing.
Only a number of milliseconds is read; nothing is changed or recorded.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Optional


@dataclass(frozen=True)
class IdleSource:
    desktop: str
    service: str
    path: str
    interface: str
    method: str = "GetIdletime"


MUTTER = IdleSource("GNOME", "org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                    "org.gnome.Mutter.IdleMonitor")
MUFFIN = IdleSource("Cinnamon", "org.cinnamon.Muffin.IdleMonitor",
                    "/org/cinnamon/Muffin/IdleMonitor/Core", "org.cinnamon.Muffin.IdleMonitor")


def sources_for(environ: Mapping[str, str]) -> tuple[IdleSource, ...]:
    """The idle monitors to try on this desktop, most likely first."""
    desktop = (environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    if "cinnamon" in desktop:
        return (MUFFIN, MUTTER)
    if "gnome" in desktop or "unity" in desktop:
        return (MUTTER,)
    return ()


def _jeepney_call(source: IdleSource, timeout: float) -> Optional[int]:
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    address = DBusAddress(source.path, bus_name=source.service, interface=source.interface)
    connection = open_dbus_connection(bus="SESSION")
    try:
        reply = connection.send_and_get_reply(new_method_call(address, source.method), timeout=timeout)
    finally:
        connection.close()
    value = reply.body[0] if reply.body else None
    return int(value) if isinstance(value, int) and value >= 0 else None


class IdleTime:
    """Remembers which idle monitor answers, so later calls are quick."""

    def __init__(self, environ: Optional[Mapping[str, str]] = None,
                 call: Callable[[IdleSource, float], Optional[int]] = _jeepney_call) -> None:
        import os

        self._sources = sources_for(os.environ if environ is None else environ)
        self._call = call
        self._working: Optional[IdleSource] = None

    @property
    def supported(self) -> bool:
        return bool(self._sources)

    def idle_ms(self, timeout: float = 2.0) -> Optional[int]:
        """Milliseconds since the last keyboard or mouse use, or None if unknown.
        Blocks briefly: call it off the GUI thread."""
        order = ([self._working] if self._working else []) + [
            s for s in self._sources if s is not self._working]
        for source in order:
            try:
                value = self._call(source, timeout)
            except Exception:  # noqa: BLE001 - no bus, no service, no jeepney
                value = None
            if value is not None:
                self._working = source
                return value
        return None
