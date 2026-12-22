# SPDX-License-Identifier: GPL-3.0-or-later
"""What the system's package database says about apt packages, read from
its status file (no apt or dpkg command is run), and which packages
Everstead must never offer to remove on each Ubuntu-family distro.

Everything distro-specific about "packages the system needs" lives here
(CLAUDE.md principle 6). Protecting a package a distro doesn't have is
harmless, so each distro's list also includes the common core.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

STATUS_FILE = Path("/var/lib/dpkg/status")
PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]{0,127}$")


@dataclass(frozen=True)
class PackageFacts:
    name: str
    installed: bool = False
    essential: bool = False
    priority: str = ""            # required, important, standard, optional, extra

    @property
    def system_needs_it(self) -> bool:
        """Marked essential or required: removing it can stop the computer working."""
        return self.essential or self.priority == "required"


def parse_status(text: str, wanted: Iterable[str] | None = None) -> dict[str, PackageFacts]:
    """The status file's stanzas -> {name: PackageFacts} (installed ones only)."""
    names = set(wanted) if wanted is not None else None
    facts: dict[str, PackageFacts] = {}
    for stanza in text.split("\n\n"):
        fields: dict[str, str] = {}
        for line in stanza.splitlines():
            if line[:1] in (" ", "\t") or ":" not in line:
                continue
            key, _, value = line.partition(":")
            if key in ("Package", "Status", "Essential", "Priority"):
                fields[key] = value.strip()
        name = fields.get("Package", "")
        if not name or (names is not None and name not in names):
            continue
        installed = fields.get("Status", "").split()[-1:] == ["installed"]
        if not installed:
            continue
        facts[name] = PackageFacts(name, True, fields.get("Essential", "").lower() == "yes",
                                   fields.get("Priority", "").lower())
    return facts


def read_status(wanted: Iterable[str] | None = None, path: Path = STATUS_FILE) -> dict[str, PackageFacts]:
    """Installed packages from the status file ({} if it can't be read)."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    return parse_status(text, wanted)


def installed_packages(names: Iterable[str], path: Path = STATUS_FILE) -> set[str]:
    """Which of these packages are installed."""
    wanted = {n for n in names if PACKAGE.match(n or "")}
    return set(read_status(wanted, path)) if wanted else set()


# ----------------------------------------------------------------------
# Packages never offered for removal
# ----------------------------------------------------------------------

# On every Ubuntu-family system: the package tools, the login screen and
# desktop basics, the network, sound, polkit, booting, restore points, and
# the services Everstead itself is built on.
CORE = frozenset({
    "apt", "dpkg", "packagekit", "policykit-1", "polkitd", "pkexec", "sudo", "systemd",
    "systemd-sysv", "dbus", "dbus-user-session", "udisks2", "network-manager", "netplan.io",
    "xorg", "xwayland", "xserver-xorg", "gdm3", "lightdm", "sddm", "pipewire", "pipewire-pulse",
    "wireplumber", "pulseaudio", "timeshift", "flatpak", "appstream", "python3", "python3-gi",
    "xdg-utils", "xdg-desktop-portal", "shim-signed", "linux-firmware", "cups", "bluez",
    "plymouth", "initramfs-tools", "locales", "tzdata", "ca-certificates", "gnome-keyring",
})

# Kept on every desktop, each with its own reason.
TERMINALS = frozenset({"gnome-terminal", "gnome-console", "cosmic-term", "xfce4-terminal", "konsole",
                       "mate-terminal", "xterm"})
SOFTWARE_APPS = frozenset({"gnome-software", "mintinstall", "pop-shop", "cosmic-store", "plasma-discover",
                           "software-properties-gtk", "software-properties-common", "update-manager"})
CORE_PREFIXES = ("linux-image-", "linux-modules-", "linux-generic", "linux-signed-", "grub", "systemd-")

# The desktop itself, by desktop (XDG_CURRENT_DESKTOP, lower case).
DESKTOP = {
    "gnome": frozenset({"gnome-shell", "mutter", "gnome-session", "gnome-session-bin",
                        "gnome-settings-daemon", "gnome-control-center", "nautilus"}),
    "x-cinnamon": frozenset({"cinnamon", "cinnamon-core", "cinnamon-session", "cinnamon-desktop-data",
                             "cinnamon-settings-daemon", "cinnamon-control-center", "muffin", "nemo",
                             "slick-greeter"}),
    "cosmic": frozenset({"cosmic-session", "cosmic-comp", "cosmic-panel", "cosmic-launcher",
                         "cosmic-settings", "cosmic-settings-daemon", "cosmic-greeter", "cosmic-files"}),
    "xfce": frozenset({"xfce4", "xfce4-session", "xfwm4", "xfce4-panel", "xfdesktop4", "thunar"}),
    "kde": frozenset({"plasma-desktop", "plasma-workspace", "kwin-x11", "kwin-wayland", "dolphin"}),
    "mate": frozenset({"mate-desktop-environment-core", "mate-session-manager", "marco", "caja",
                       "mate-panel"}),
}

# Each distro's own desktop (os-release ID).
DISTRO = {
    "zorin": frozenset({"zorin-os-desktop", "zorin-desktop-session", "zorin-os-default-settings",
                        "zorin-appearance", "zorin-os-artwork"}),
    "ubuntu": frozenset({"ubuntu-desktop", "ubuntu-desktop-minimal", "ubuntu-session", "ubuntu-settings",
                         "yaru-theme-gtk"}),
    "linuxmint": frozenset({"mint-meta-core", "mint-meta-cinnamon", "mint-meta-xfce", "mint-meta-mate",
                            "mint-themes"}),
    "pop": frozenset({"pop-desktop", "pop-default-settings", "pop-session", "pop-shell", "pop-gtk-theme"}),
}

# Each distro's own system tools (updates, power, safety).
DISTRO_SYSTEM = {
    "zorin": frozenset({"zorin-exec-guard"}),
    "ubuntu": frozenset({"ubuntu-minimal", "ubuntu-standard", "update-manager", "update-notifier"}),
    "linuxmint": frozenset({"mintsystem", "mintupdate", "mint-common", "mintsources"}),
    "pop": frozenset({"pop-system-updater", "system76-power", "system76-driver"}),
}
DISTRO_PREFIXES = {"zorin": ("zorin-os-",), "linuxmint": ("mint-meta-",), "pop": ("pop-desktop",),
                   "ubuntu": ("ubuntu-desktop",)}

# Everstead itself.
HORIZON = frozenset({"horizon", "project-horizon", "everstead"})   # Everstead itself (and its old name)

# Plain names for the reasons.
REASON_DESKTOP = "it's part of your desktop"
REASON_SYSTEM = "your computer needs it to start up and work"
REASON_HORIZON = "it's Everstead itself"
REASON_TERMINAL = "the Terminal always stays available"
REASON_SOFTWARE = "it's how your computer installs and updates software"


@dataclass(frozen=True)
class Protection:
    """Which packages are never removed here, for this computer."""

    names: frozenset
    prefixes: tuple
    desktop: frozenset

    def reason(self, name: str, facts: PackageFacts | None = None) -> str:
        """Why `name` is never removed ("" if it may be)."""
        if name in HORIZON:
            return REASON_HORIZON
        if name in TERMINALS:
            return REASON_TERMINAL
        if name in SOFTWARE_APPS:
            return REASON_SOFTWARE
        if name in self.desktop:
            return REASON_DESKTOP
        if name in self.names or name.startswith(self.prefixes):
            return REASON_SYSTEM
        if facts is not None and facts.system_needs_it:
            return REASON_SYSTEM
        return ""


def protection_for(os_release: Mapping[str, str], environ: Mapping[str, str] | None = None) -> Protection:
    """The protected packages for this distro and desktop."""
    environ = os.environ if environ is None else environ
    ids = [os_release.get("ID", "").lower(), *os_release.get("ID_LIKE", "").lower().split()]
    names = set(CORE)
    prefixes = list(CORE_PREFIXES)
    for distro in ids:
        names |= DISTRO.get(distro, frozenset()) | DISTRO_SYSTEM.get(distro, frozenset())
        prefixes += DISTRO_PREFIXES.get(distro, ())
    desktop: set[str] = set()
    raw = environ.get("XDG_CURRENT_DESKTOP", "") or environ.get("XDG_SESSION_DESKTOP", "")
    for part in raw.lower().split(":"):
        for key, packages in DESKTOP.items():
            if part == key or (key == "gnome" and part in ("ubuntu", "zorin", "pop")):
                desktop |= packages
    # Unknown desktop: protect every desktop's own pieces.
    if not desktop:
        for packages in DESKTOP.values():
            desktop |= packages
    desktop |= DISTRO.get(os_release.get("ID", "").lower(), frozenset())
    return Protection(frozenset(names), tuple(prefixes), frozenset(desktop))


def read_os_release(path: Path = Path("/etc/os-release")) -> dict[str, str]:
    """os-release as a dict ({} if missing)."""
    from horizon.system.system_info import parse_os_release
    try:
        return parse_os_release(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return {}
