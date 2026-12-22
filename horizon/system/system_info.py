# SPDX-License-Identifier: GPL-3.0-or-later
"""Detect what kind of system Everstead is running on.

Everything here is read-only and needs no admin rights. Nothing is
executed: facts come from plain files (/etc/os-release, /proc/meminfo,
/sys/class/drm) and environment variables, and tools are only looked
up on the PATH. Results are cached because none of this changes while
Everstead is running; call ``SystemInfo.refresh()`` to read again.

The class is free of Qt so it can be used from tests, worker threads
and (later) the root helper.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

# Tools Everstead may wrap. Only their presence is checked.
KNOWN_TOOLS: tuple[str, ...] = (
    "apt",
    "flatpak",
    "snap",
    "timeshift",
    "pkexec",
    "gtk-launch",
    "gnome-control-center",
)

# PCI vendor ids found in /sys/class/drm/cardN/device/vendor.
GPU_VENDORS: Mapping[str, str] = MappingProxyType({
    "0x10de": "NVIDIA",
    "0x1002": "AMD",
    "0x1022": "AMD",
    "0x8086": "Intel",
    "0x1af4": "Virtual (virtio)",
    "0x15ad": "Virtual (VMware)",
    "0x80ee": "Virtual (VirtualBox)",
    "0x1234": "Virtual (QEMU)",
    "0x1b36": "Virtual (QEMU)",
    "0x5143": "Qualcomm",
})

# XDG_CURRENT_DESKTOP entries mapped to a friendly name.
DESKTOP_NAMES: Mapping[str, str] = MappingProxyType({
    "gnome": "GNOME",
    "kde": "KDE Plasma",
    "x-cinnamon": "Cinnamon",
    "cinnamon": "Cinnamon",
    "xfce": "Xfce",
    "mate": "MATE",
    "budgie": "Budgie",
    "budgie-desktop": "Budgie",
    "lxqt": "LXQt",
    "lxde": "LXDE",
    "cosmic": "COSMIC",
    "unity": "Unity",
    "pantheon": "Pantheon",
})

_CARD_NAME = re.compile(r"^card\d+$")


@dataclass(frozen=True)
class Distro:
    """The Linux distribution, as described by os-release."""

    id: str = "linux"
    name: str = "Linux"
    pretty_name: str = "Linux"
    version: str = ""
    version_id: str = ""
    codename: str = ""
    ubuntu_codename: str = ""
    id_like: tuple[str, ...] = ()

    @property
    def is_ubuntu_family(self) -> bool:
        """True for Ubuntu itself and systems built on it (Zorin, Mint, Pop!_OS)."""
        return self.id == "ubuntu" or "ubuntu" in self.id_like

    @property
    def is_debian_family(self) -> bool:
        """True for Debian and anything built on it, Ubuntu included."""
        return self.id == "debian" or "debian" in self.id_like or self.is_ubuntu_family


@dataclass(frozen=True)
class GpuInfo:
    """One graphics card."""

    card: str          # e.g. "card1"
    vendor: str        # friendly name, e.g. "NVIDIA"
    vendor_id: str     # PCI id, e.g. "0x10de"


@dataclass(frozen=True)
class SystemSnapshot:
    """Everything SystemInfo detected, read once."""

    distro: Distro
    desktops: tuple[str, ...]
    desktop: str
    session_type: str  # "wayland", "x11" or "unknown"
    gpus: tuple[GpuInfo, ...]
    ram_bytes: int | None
    tools: Mapping[str, str | None] = field(default_factory=dict)

    @property
    def is_wayland(self) -> bool:
        """True when the desktop session uses Wayland."""
        return self.session_type == "wayland"

    @property
    def gpu_vendors(self) -> tuple[str, ...]:
        """Distinct GPU vendors, in card order."""
        return tuple(dict.fromkeys(gpu.vendor for gpu in self.gpus))

    @property
    def ram_gib(self) -> float | None:
        """Installed memory in GiB, rounded to one decimal place."""
        if self.ram_bytes is None:
            return None
        return round(self.ram_bytes / 1024**3, 1)

    def has_tool(self, name: str) -> bool:
        """True if the named tool was found on the PATH."""
        return bool(self.tools.get(name))

    def tool_path(self, name: str) -> str | None:
        """Absolute path of a tool, or None if it is not installed."""
        return self.tools.get(name)

    def as_dict(self) -> dict:
        """Plain dictionary form, suitable for QML or a details view."""
        return {
            "distro": {
                "id": self.distro.id,
                "name": self.distro.name,
                "pretty_name": self.distro.pretty_name,
                "version": self.distro.version,
                "version_id": self.distro.version_id,
                "codename": self.distro.codename,
                "ubuntu_codename": self.distro.ubuntu_codename,
                "id_like": list(self.distro.id_like),
                "is_ubuntu_family": self.distro.is_ubuntu_family,
            },
            "desktops": list(self.desktops),
            "desktop": self.desktop,
            "session_type": self.session_type,
            "gpus": [
                {"card": g.card, "vendor": g.vendor, "vendor_id": g.vendor_id}
                for g in self.gpus
            ],
            "gpu_vendors": list(self.gpu_vendors),
            "ram_bytes": self.ram_bytes,
            "tools": {name: bool(path) for name, path in self.tools.items()},
        }


# ----------------------------------------------------------------------
# Parsers (pure functions, easy to test)
# ----------------------------------------------------------------------

def parse_os_release(text: str) -> dict[str, str]:
    """Parse os-release text into a dictionary.

    Follows the os-release format: KEY=value lines, values optionally
    quoted, comments and blank lines ignored. Malformed lines are skipped.
    """
    values: dict[str, str] = {}

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, _, raw = line.partition("=")
        key = key.strip()
        if not key.isidentifier():
            continue

        try:
            parts = shlex.split(raw, comments=False, posix=True)
        except ValueError:
            continue

        values[key] = " ".join(parts)

    return values


def distro_from_os_release(values: Mapping[str, str]) -> Distro:
    """Build a Distro from parsed os-release values."""
    distro_id = values.get("ID", "linux").strip().lower() or "linux"
    name = values.get("NAME", "").strip() or "Linux"

    return Distro(
        id=distro_id,
        name=name,
        pretty_name=values.get("PRETTY_NAME", "").strip() or name,
        version=values.get("VERSION", "").strip(),
        version_id=values.get("VERSION_ID", "").strip(),
        codename=values.get("VERSION_CODENAME", "").strip(),
        ubuntu_codename=values.get("UBUNTU_CODENAME", "").strip(),
        id_like=tuple(
            item.lower() for item in values.get("ID_LIKE", "").split() if item
        ),
    )


def parse_desktops(environ: Mapping[str, str]) -> tuple[tuple[str, ...], str]:
    """Return (raw desktop names, friendly desktop name) from the environment."""
    raw = (
        environ.get("XDG_CURRENT_DESKTOP")
        or environ.get("XDG_SESSION_DESKTOP")
        or environ.get("DESKTOP_SESSION")
        or ""
    )
    desktops = tuple(item.strip() for item in raw.split(":") if item.strip())

    for item in desktops:
        friendly = DESKTOP_NAMES.get(item.lower())
        if friendly:
            return desktops, friendly

    return desktops, (desktops[0] if desktops else "Unknown")


def parse_session_type(environ: Mapping[str, str]) -> str:
    """Return "wayland", "x11" or "unknown"."""
    session = environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if session in ("wayland", "x11"):
        return session
    if environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def parse_meminfo(text: str) -> int | None:
    """Return total memory in bytes from /proc/meminfo text."""
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                multiplier = 1024 if (len(parts) < 3 or parts[2].lower() == "kb") else 1
                return int(parts[1]) * multiplier
    return None


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def detect_gpus(drm_dir: Path) -> tuple[GpuInfo, ...]:
    """List graphics cards from /sys/class/drm without running anything."""
    try:
        entries = sorted(
            (p for p in drm_dir.iterdir() if _CARD_NAME.match(p.name)),
            key=lambda p: int(p.name[4:]),
        )
    except OSError:
        return ()

    gpus = []
    for card in entries:
        vendor_id = (_read_text(card / "device" / "vendor") or "").strip().lower()
        if not vendor_id:
            continue
        gpus.append(GpuInfo(
            card=card.name,
            vendor=GPU_VENDORS.get(vendor_id, "Other"),
            vendor_id=vendor_id,
        ))
    return tuple(gpus)


# ----------------------------------------------------------------------
# Service
# ----------------------------------------------------------------------

class SystemInfo:
    """Read-only, cached description of the running system.

    Every source can be replaced for testing; by default the real
    system files, environment and PATH are used.
    """

    def __init__(
        self,
        os_release_paths: tuple[Path, ...] = (
            Path("/etc/os-release"),
            Path("/usr/lib/os-release"),
        ),
        meminfo_path: Path = Path("/proc/meminfo"),
        drm_dir: Path = Path("/sys/class/drm"),
        environ: Mapping[str, str] | None = None,
        which: Callable[[str], str | None] = shutil.which,
        tools: tuple[str, ...] = KNOWN_TOOLS,
    ) -> None:
        self._os_release_paths = tuple(Path(p) for p in os_release_paths)
        self._meminfo_path = Path(meminfo_path)
        self._drm_dir = Path(drm_dir)
        self._environ = environ
        self._which = which
        self._tools = tuple(tools)
        self._lock = threading.Lock()
        self._snapshot: SystemSnapshot | None = None

    def snapshot(self) -> SystemSnapshot:
        """Return the detected system facts, detecting them on first use."""
        with self._lock:
            if self._snapshot is None:
                self._snapshot = self._detect()
            return self._snapshot

    def refresh(self) -> SystemSnapshot:
        """Forget the cached facts and detect again."""
        with self._lock:
            self._snapshot = None
        return self.snapshot()

    # Convenience shortcuts -------------------------------------------

    @property
    def distro(self) -> Distro:
        """The Linux distribution."""
        return self.snapshot().distro

    def has_tool(self, name: str) -> bool:
        """True if the named tool is installed. Unknown names are looked up too."""
        snap = self.snapshot()
        if name in snap.tools:
            return snap.has_tool(name)
        return self._lookup(name) is not None

    # Detection ---------------------------------------------------------

    def _lookup(self, name: str) -> str | None:
        try:
            return self._which(name)
        except (OSError, ValueError):
            return None

    def _detect(self) -> SystemSnapshot:
        environ = os.environ if self._environ is None else self._environ

        os_release: dict[str, str] = {}
        for path in self._os_release_paths:
            text = _read_text(path)
            if text is not None:
                os_release = parse_os_release(text)
                break

        desktops, desktop = parse_desktops(environ)
        meminfo = _read_text(self._meminfo_path)

        return SystemSnapshot(
            distro=distro_from_os_release(os_release),
            desktops=desktops,
            desktop=desktop,
            session_type=parse_session_type(environ),
            gpus=detect_gpus(self._drm_dir),
            ram_bytes=parse_meminfo(meminfo) if meminfo else None,
            tools=MappingProxyType({name: self._lookup(name) for name in self._tools}),
        )


_shared: SystemInfo | None = None
_shared_lock = threading.Lock()


def system_info() -> SystemInfo:
    """Return the shared SystemInfo used by the whole app."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = SystemInfo()
        return _shared

