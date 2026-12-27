# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only hardware discovery for Everstead."""

import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Property, QThreadPool, Signal, Slot
from PySide6.QtGui import QGuiApplication

from horizon.system.settings_panels import (
    available_pages,
    detect_desktop,
    settings_for_device,
)


def screen_records():
    """Read the connected displays from Qt's own screen list.

    Works the same on Wayland and X11. QScreen objects belong to the
    GUI thread, so call this there and pass the plain result on.
    """

    app = QGuiApplication.instance()

    if app is None:
        return []

    primary = QGuiApplication.primaryScreen()
    records = []

    for screen in QGuiApplication.screens():
        size = screen.size()
        ratio = screen.devicePixelRatio() or 1.0

        records.append({
            "connector": screen.name(),
            "manufacturer": screen.manufacturer(),
            "model": screen.model(),
            "width": round(size.width() * ratio),
            "height": round(size.height() * ratio),
            "refresh_rate": screen.refreshRate(),
            "primary": screen == primary,
        })

    return records


# Monitors report their maker as a three-letter code. Common ones,
# mapped to the brand name people know.
DISPLAY_MAKERS = {
    "ACR": "Acer",
    "AOC": "AOC",
    "APP": "Apple",
    "AUO": "AU Optronics",
    "AUS": "ASUS",
    "BNQ": "BenQ",
    "BOE": "BOE",
    "CMN": "Innolux",
    "DEL": "Dell",
    "EIZ": "EIZO",
    "GBT": "Gigabyte",
    "GSM": "LG",
    "HPN": "HP",
    "HWP": "HP",
    "IVM": "iiyama",
    "LEN": "Lenovo",
    "LGD": "LG Display",
    "MSI": "MSI",
    "NEC": "NEC",
    "PHL": "Philips",
    "SAM": "Samsung",
    "SDC": "Samsung",
    "SHP": "Sharp",
    "SNY": "Sony",
    "VSC": "ViewSonic",
}


def describe_displays(records):
    """Turn screen records into device cards for the Devices page."""

    devices = []

    for record in records:
        maker = (record.get("manufacturer") or "").strip()
        maker = DISPLAY_MAKERS.get(maker.upper(), maker)
        model = (record.get("model") or "").strip()
        connector = (record.get("connector") or "").strip()

        if model and maker and not model.casefold().startswith(maker.casefold()):
            name = "{} {}".format(maker, model)
        else:
            name = model or maker or connector or "Display"

        description = "Connected display"

        width = record.get("width") or 0
        height = record.get("height") or 0

        if width > 0 and height > 0:
            description += " · {}x{}".format(width, height)

        rate = record.get("refresh_rate") or 0

        if rate > 0:
            description += " · {} Hz".format(round(rate))

        status = "Primary display" if record.get("primary") else "Connected"

        devices.append({
            "name": name,
            "description": description,
            "status": status,
            "kind": "display",
        })

    return devices


# Devices whose Settings button opens one of Everstead's own pages.
HORIZON_PAGES = {
    "storage": ("horizon:drives", "Drives"),
}


def parse_input_devices(text):
    """Keyboards, mice and touchpads from /proc/bus/input/devices.

    Returns a list of (kind, name) with kind "keyboard", "mouse" or
    "touchpad". Power buttons, media keys and the extra keys many mice
    have ("Mouse X Keyboard") are left out; virtual devices are too.
    """
    blocks = []
    for block in text.split("\n\n"):
        info = {"name": "", "handlers": [], "sysfs": ""}
        for line in block.splitlines():
            if line.startswith("N: Name="):
                info["name"] = line[len("N: Name="):].strip().strip('"')
            elif line.startswith("H: Handlers="):
                info["handlers"] = line[len("H: Handlers="):].split()
            elif line.startswith("S: Sysfs="):
                info["sysfs"] = line[len("S: Sysfs="):].strip()
        if info["name"] and "/virtual/" not in info["sysfs"]:
            blocks.append(info)

    pointers = set()
    found = []
    for info in blocks:
        if any(handler.startswith("mouse") for handler in info["handlers"]):
            kind = "touchpad" if "touchpad" in info["name"].lower() else "mouse"
            pointers.add(info["name"])
            found.append((kind, info["name"]))

    for info in blocks:
        name, handlers = info["name"], info["handlers"]
        # A full keyboard has "kbd" and "sysrq"; buttons and media keys don't.
        if "kbd" not in handlers or "sysrq" not in handlers:
            continue
        if name.endswith(("Consumer Control", "System Control")):
            continue
        # "HT MS Keyboard" is the extra-buttons part of the "HT MS" mouse.
        if name.endswith(" Keyboard") and name[: -len(" Keyboard")] in pointers:
            continue
        found.append(("keyboard", name))

    seen, result = set(), []
    for kind, name in found:
        if (kind, name) not in seen:
            seen.add((kind, name))
            result.append((kind, name))
    return result


def bluetooth_adapters(sys_root=Path("/sys/class/bluetooth")):
    """Bluetooth adapters as (name, on) pairs, read from /sys."""
    adapters = []
    try:
        entries = sorted(Path(sys_root).iterdir())
    except OSError:
        return adapters
    for entry in entries:
        if not entry.name.startswith("hci") or ":" in entry.name:
            continue
        name = ""
        for parent in (entry / "device" / "..", entry / "device"):
            try:
                name = (parent / "product").read_text().strip()
            except OSError:
                continue
            if name:
                break
        on = True
        for rfkill in entry.glob("rfkill*"):
            try:
                if (rfkill / "soft").read_text().strip() == "1":
                    on = False
            except OSError:
                pass
        adapters.append((name.replace("_", " ") or "Bluetooth adapter", on))
    return adapters


def usb_kind(name):
    """Guess what a USB device is from its name, for the Settings button."""
    lower = name.lower()
    if "bluetooth" in lower:
        return "bluetooth"
    if "touchpad" in lower or "trackpad" in lower:
        return "touchpad"
    if "mouse" in lower:
        return "mouse"
    if "keyboard" in lower:
        return "keyboard"
    return "other"


class DeviceDiscovery(QObject):
    """Discover connected hardware using existing Linux utilities."""

    # Emitted from a worker thread; delivered to QML on the GUI thread.
    devicesDiscovered = Signal("QVariant", arguments=["result"])
    checkingChanged = Signal()

    def __init__(self):
        super().__init__()
        self._checking = False
        self._lock = threading.Lock()
        # Deliver the finished flag on the GUI thread.
        self.devicesDiscovered.connect(self._on_discovered)

    def _get_checking(self):
        return self._checking

    checking = Property(bool, _get_checking, notify=checkingChanged)

    def _on_discovered(self, _result):
        self._checking = False
        self.checkingChanged.emit()

    @Slot(result=bool)
    def refresh(self):
        """Scan in the background; emits devicesDiscovered(result).

        Returns False if a scan is already running (its result will
        still be delivered through devicesDiscovered).
        """

        with self._lock:
            if self._checking:
                return False
            self._checking = True

        self.checkingChanged.emit()

        # Screens must be read here, on the GUI thread.
        try:
            screens = screen_records()
        except Exception:
            screens = []

        def run():
            try:
                result = self._discover(screens)
            except Exception:  # Never leave the page stuck "checking".
                result = {
                    "categories": [],
                    "total": 0,
                    "message": "Devices could not be checked.",
                }

            self.devicesDiscovered.emit(result)

        QThreadPool.globalInstance().start(run)
        return True

    def _run(self, utility, arguments=None, timeout=8):
        """Run an available system utility safely."""

        executable = shutil.which(utility)

        if not executable:
            return None

        try:
            result = subprocess.run(
                [executable] + (arguments or []),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )

            if result.returncode != 0:
                return None

            return result.stdout.strip()

        except (OSError, subprocess.TimeoutExpired):
            return None

    def _device(self, name, description, status="Detected", kind="other"):
        # "kind" picks the Settings button (horizon/system/settings_panels.py).
        return {
            "name": name,
            "description": description,
            "status": status,
            "kind": kind,
        }

    def _storage(self):
        devices = []

        output = self._run(
            "lsblk",
            [
                "-J",
                "-o",
                "NAME,PATH,TYPE,SIZE,MODEL,TRAN,RM,MOUNTPOINTS",
            ],
        )

        if not output:
            return devices

        try:
            data = json.loads(output)
        except (ValueError, TypeError):
            return devices

        for drive in data.get("blockdevices", []):
            if drive.get("type") != "disk":
                continue

            name = drive.get("model") or drive.get("name", "Storage drive")
            size = drive.get("size") or "Unknown capacity"
            transport = drive.get("tran") or "Internal or external drive"

            mountpoints = []

            for partition in drive.get("children", []):
                mountpoints.extend(
                    point for point in (partition.get("mountpoints") or [])
                    if point
                )

            status = "In use" if mountpoints else "Not mounted"

            device = self._device(
                name,
                "{} · {}".format(size, transport.upper()),
                status,
                "storage",
            )
            # A USB stick or memory card gets its own Safely remove button
            # (0.6.38). Never one the computer runs from; the Drives page
            # checks again before anything is done.
            system = any(point in ("/", "/boot", "/boot/efi", "/home", "[SWAP]")
                         for point in mountpoints)
            removable = drive.get("rm") in (True, 1, "1") or drive.get("tran") in ("usb", "mmc")
            device["removable"] = bool(removable and not system)
            device["device"] = str(drive.get("name") or "")
            devices.append(device)

        return devices

    def _network(self):
        devices = []

        output = self._run(
            "nmcli",
            [
                "-t",
                "--escape",
                "no",
                "-f",
                "DEVICE,TYPE,STATE,CONNECTION",
                "device",
                "status",
            ],
        )

        if output is None:
            return devices

        for line in output.splitlines():
            parts = line.split(":", 3)

            if len(parts) < 3:
                continue

            name, device_type, state = parts[:3]

            if device_type == "loopback":
                continue

            friendly_type = {
                "ethernet": "Wired network connection",
                "wifi": "Wireless network connection",
                "wifi-p2p": "Wireless peer-to-peer connection",
                "bluetooth": "Bluetooth network connection",
            }.get(device_type, "Network device")

            if state.startswith("connected"):
                status = "Connected"
            elif state == "disconnected":
                status = "Available · Disconnected"
            else:
                status = state.replace("-", " ").capitalize()

            kind = {
                "wifi": "wifi",
                "wifi-p2p": "wifi",
                "bluetooth": "bluetooth",
            }.get(device_type, "wired")

            devices.append(
                self._device(name, friendly_type, status, kind)
            )

        return devices

    def _audio(self):
        devices = []
        output = self._run("wpctl", ["status"])

        if output is None:
            return devices

        section = None

        for line in output.splitlines():
            stripped = line.strip().lstrip("│").strip()

            if stripped.endswith("Devices:"):
                section = "Devices"
                continue

            if stripped.endswith("Sinks:"):
                section = "Sinks"
                continue

            if stripped.endswith("Sources:"):
                section = "Sources"
                continue

            if stripped.startswith(("├─", "└─")):
                section = None
                continue

            if section not in ("Devices", "Sinks", "Sources"):
                continue

            is_default = stripped.startswith("*")
            entry = stripped.lstrip("*").strip()

            if "." not in entry:
                continue

            number, separator, name = entry.partition(".")

            if not separator or not number.strip().isdigit():
                continue

            name = name.split(" [", 1)[0].strip()

            if not name:
                continue

            if section == "Devices":
                description = "Audio hardware"
            elif section == "Sinks":
                description = "Sound output"
            else:
                description = "Microphone or sound input"

            status = "Default" if is_default else "Available"
            devices.append(self._device(name, description, status, "audio"))

        return devices

    def _printers(self):
        devices = []
        output = self._run("lpstat", ["-a"])

        if output is None:
            return devices

        for line in output.splitlines():
            parts = line.split()

            if not parts:
                continue

            name = parts[0]
            status = "Accepting print jobs"

            if "not" in parts and "accepting" in parts:
                status = "Not accepting print jobs"

            devices.append(
                self._device(name, "Printer", status, "printer")
            )

        return devices

    def _usb(self):
        devices = []
        output = self._run("lsusb")

        if output is None:
            return devices

        for line in output.splitlines():
            match = re.match(
                r"Bus\s+\d+\s+Device\s+\d+:\s+ID\s+\S+\s+(.+)",
                line,
            )

            if not match:
                continue

            name = match.group(1).strip()

            if "root hub" in name.lower():
                continue

            devices.append(
                self._device(name, "USB-connected device", kind=usb_kind(name))
            )

        return devices

    def _bluetooth(self):
        return [
            self._device(name, "Bluetooth adapter", "On" if on else "Off", "bluetooth")
            for name, on in bluetooth_adapters()
        ]

    def _input_devices(self):
        try:
            text = Path("/proc/bus/input/devices").read_text(errors="replace")
        except OSError:
            return [], []
        keyboards, pointers = [], []
        for kind, name in parse_input_devices(text):
            if kind == "keyboard":
                keyboards.append(self._device(name, "Keyboard", "Connected", kind))
            else:
                pointers.append(self._device(
                    name, "Touchpad" if kind == "touchpad" else "Mouse", "Connected", kind))
        return keyboards, pointers

    @Slot(result="QVariant")
    def discover_devices(self):
        """Return a fresh snapshot of connected hardware (GUI thread only)."""

        return self._discover(screen_records())

    def _discover(self, screens):
        """Build the device snapshot. Safe to run on a worker thread."""

        keyboards, pointers = self._input_devices()
        categories = [
            {
                "name": "Storage",
                "description": "Drives and storage devices",
                "symbol": "▤",
                "devices": self._storage(),
            },
            {
                "name": "Displays",
                "description": "Connected monitors",
                "symbol": "▣",
                "devices": describe_displays(screens),
            },
            {
                "name": "Audio",
                "description": "Speakers and microphones",
                "symbol": "♫",
                "devices": self._audio(),
            },
            {
                "name": "Network",
                "description": "Wired and wireless connections",
                "symbol": "⌁",
                "devices": self._network(),
            },
            {
                "name": "Bluetooth",
                "description": "Bluetooth adapters",
                "symbol": "✱",
                "devices": self._bluetooth(),
            },
            {
                "name": "Printers",
                "description": "Available printers",
                "symbol": "▧",
                "devices": self._printers(),
            },
            {
                "name": "Keyboards",
                "description": "Connected keyboards",
                "symbol": "⌨",
                "devices": keyboards,
            },
            {
                "name": "Mice & touchpads",
                "description": "Pointing devices",
                "symbol": "➚",
                "devices": pointers,
            },
            {
                "name": "Other Devices",
                "description": "USB-connected equipment",
                "symbol": "▣",
                "devices": self._usb(),
            },
        ]

        # Give each device its Settings button, but only for settings pages
        # that really exist on this desktop.
        pages = available_pages(detect_desktop())
        for category in categories:
            for device in category["devices"]:
                kind = device.get("kind", "other")
                if kind in HORIZON_PAGES:
                    # Opens a page inside Everstead, not the system's settings.
                    device["settings"], device["settingsName"] = HORIZON_PAGES[kind]
                    continue
                page_id = settings_for_device(kind, pages)
                device["settings"] = page_id
                device["settingsName"] = pages[page_id].name if page_id else ""

        total = sum(
            len(category["devices"])
            for category in categories
        )

        return {
            "categories": categories,
            "total": total,
            "message": (
                "{} devices detected".format(total)
                if total
                else "No devices could be detected."
            ),
        }
