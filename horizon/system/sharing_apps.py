# SPDX-License-Identifier: GPL-3.0-or-later
"""Apps that send big files (Dec 26, 0.6.20). Everstead doesn't send
files itself: it points to free apps that do, and offers to install them
through the usual Install apps approval card.

- LocalSend: same Wi-Fi, no internet or account (Flathub).
- Warp: anywhere, with a short code phrase (magic-wormhole; Flathub).
- The phone link the desktop already has. It differs per system: Zorin Connect
  (Zorin OS), GSConnect (GNOME on Ubuntu and Pop!_OS), KDE Connect (others).
  Only one that's installed is shown; Everstead never installs a phone link.

0.6.21: the app list names apps without ".desktop", so ids are
compared without it; desktop files are also looked for directly (system, user,
system and user Flatpak, Snap), so a just-installed app is seen at once; and
the phone link says whether a phone is paired yet.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional

UFW_CONF = Path("/etc/ufw/ufw.conf")


@dataclass(frozen=True)
class SharingApp:
    key: str
    name: str
    desktop_ids: tuple       # any of these, as the app list knows them
    install_id: str = ""     # Flathub id for Install apps ("" = not offered)
    search: str = ""
    paired_schema: str = ""  # phone links: the GSettings schema with its "devices" list


LOCALSEND = SharingApp("localsend", "LocalSend",
                       ("org.localsend.localsend_app.desktop", "localsend_app.desktop", "localsend.desktop",
                        "localsend_localsend.desktop"),
                       "org.localsend.localsend_app", "LocalSend")
WARP = SharingApp("warp", "Warp", ("app.drey.Warp.desktop",), "app.drey.Warp", "Warp")
# The first desktop id of a phone link opens its settings (where phones are paired).
PHONE_LINKS = (
    SharingApp("zorin_connect", "Zorin Connect", ("zorin-connect.desktop",
                                                  "org.gnome.Shell.Extensions.ZorinConnect.Preferences.desktop",
                                                  "org.gnome.Shell.Extensions.ZorinConnect.desktop"),
               paired_schema="org.gnome.Shell.Extensions.ZorinConnect"),
    SharingApp("gsconnect", "GSConnect", ("org.gnome.Shell.Extensions.GSConnect.Preferences.desktop",
                                          "org.gnome.Shell.Extensions.GSConnect.desktop"),
               paired_schema="org.gnome.Shell.Extensions.GSConnect"),
    SharingApp("kdeconnect", "KDE Connect", ("org.kde.kdeconnect.app.desktop", "org.kde.kdeconnect-settings.desktop",
                                             "kdeconnect-settings.desktop")),
)


def _bare(desktop_id: str) -> str:
    return desktop_id[:-len(".desktop")] if desktop_id.endswith(".desktop") else desktop_id


def desktop_dirs(environ=os.environ, home: Optional[Path] = None) -> list:
    """Every folder desktop files are installed in: the user's, the system's,
    system and user Flatpak, and Snap."""
    home = Path(home) if home else Path.home()
    data_home = Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    dirs = [data_home / "applications",
            home / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
            Path("/var/lib/flatpak/exports/share/applications"),
            Path("/var/lib/snapd/desktop/applications")]
    for d in (environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            dirs.append(Path(d) / "applications")
    seen, out = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def installed_desktop_id(app: SharingApp, known: Iterable[str], dirs: Iterable[Path] = ()) -> str:
    """The desktop id this app is installed as (with ".desktop"), or "".
    ``known`` is the app list's ids, with or without ".desktop"."""
    known = {_bare(k) for k in known}
    dirs = list(dirs)
    for desktop_id in app.desktop_ids:
        if _bare(desktop_id) in known:
            return desktop_id
        if any((d / desktop_id).is_file() for d in dirs):
            return desktop_id
    return ""


def phone_link(known: Iterable[str], dirs: Iterable[Path] = ()) -> tuple:
    """(app, desktop id) for the first installed phone link, or (None, "")."""
    known, dirs = list(known), list(dirs)
    for app in PHONE_LINKS:
        found = installed_desktop_id(app, known, dirs)
        if found:
            # Open its settings (the first id) when that one is installed too.
            first = installed_desktop_id(SharingApp(app.key, app.name, app.desktop_ids[:1]), known, dirs)
            return app, first or found
    return None, ""


def _parse_devices(text: str) -> Optional[bool]:
    text = text.strip()
    if text.startswith("@as"):
        text = text[3:].strip()
    if not (text.startswith("[") and text.endswith("]")):
        return None
    return bool(text[1:-1].strip())


def phone_paired(app: SharingApp, run: Optional[Callable] = None, home: Optional[Path] = None) -> Optional[bool]:
    """Has a phone been paired with this phone link? None = can't tell.
    Read only: GSettings for Zorin Connect and GSConnect, KDE Connect's
    trusted-devices file."""
    if app.paired_schema:
        gsettings = shutil.which("gsettings")
        if not gsettings and run is None:
            return None
        try:
            if run is None:
                out = subprocess.run([gsettings, "get", app.paired_schema, "devices"], capture_output=True,
                                     text=True, timeout=5, check=False)
                return _parse_devices(out.stdout) if out.returncode == 0 else None
            return _parse_devices(run(app.paired_schema))
        except (OSError, subprocess.SubprocessError):
            return None
    if app.key == "kdeconnect":
        home = Path(home) if home else Path.home()
        trusted = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "kdeconnect" / "trusted_devices"
        try:
            return "[" in trusted.read_text()
        except OSError:
            return None
    return None


NET = Path("/sys/class/net")
_VPN_NAMES = ("tun", "tap", "wg", "ppp", "ipsec", "vti", "zt")
_VPN_TYPES = {"65534", "512", "776", "778"}   # tun/WireGuard (no hardware), PPP, IPv6 tunnels


def vpn_active(net: Path = NET) -> bool:
    """Is a VPN connected? Read only: a network device that's switched on and
    is a tunnel (WireGuard, OpenVPN's tun, PPP; VPN apps' own WireGuard devices
    are tunnels too, whatever they're named). Everstead never changes the VPN."""
    try:
        devices = list(net.iterdir())
    except OSError:
        return False
    for device in devices:
        name = device.name.lower()
        if name == "lo":
            continue
        try:
            flags = int((device / "flags").read_text().strip(), 16)
            kind = (device / "type").read_text().strip()
        except (OSError, ValueError):
            continue
        if not flags & 0x1:                     # switched off
            continue
        if kind in _VPN_TYPES or name.startswith(_VPN_NAMES):
            return True
    return False


def firewall_on(conf: Path = UFW_CONF) -> bool:
    """Is the system firewall (ufw) switched on? Read from its settings file,
    which anyone can read. Everstead never changes the firewall."""
    try:
        text = conf.read_text()
    except OSError:
        return False
    for line in text.splitlines():
        if line.strip().upper().startswith("ENABLED="):
            return line.split("=", 1)[1].strip().strip('"').lower() == "yes"
    return False
