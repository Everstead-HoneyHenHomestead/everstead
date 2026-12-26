# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware updates (Dec 26, 0.6.19): reading what fwupd knows.

Firmware is the small program built into a device (the computer's main board,
a drive, a dock, a keyboard). The system's firmware service (fwupd) keeps a
list of updates it downloaded from fwupd.org by itself; reading that list here
never goes online. "Check online" (refresh) is only run when the person asks.

Installing is one device at a time, only after an approval card, never
automatic (horizon/firmware_service.py). Only upgrades from fwupd's signed,
trusted list are offered: never downgrades, never unsigned or blocked firmware.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

TIMEOUT = 60
REFRESH_TIMEOUT = 180
INSTALL_TIMEOUT = 3600       # the firmware service itself does the work; it carries on if this stops waiting
DEVICE_ID_RE = re.compile(r"^[0-9a-f]{40}$")
# Never prompt, never upload reports, never change fwupd's settings or sources.
QUIET = ["--json", "--no-unreported-check", "--no-remote-check", "--no-security-fix"]
READ_FLAGS = QUIET + ["--no-metadata-check", "--no-authenticate"]
POWER_ROOT = Path("/sys/class/power_supply")


@dataclass
class FirmwareDevice:
    device_id: str
    name: str = ""
    vendor: str = ""
    version: str = ""
    plugin: str = ""
    flags: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return plain_device(self.name, self.vendor, self.plugin)

    @property
    def updatable(self) -> bool:
        return "updatable" in self.flags


@dataclass
class FirmwareUpdate:
    device: FirmwareDevice
    version: str
    summary: str = ""
    notes: str = ""
    size: int = 0

    @property
    def restart(self) -> str:
        """"restart", "shutdown" or "" (installs straight away)."""
        flags = self.device.flags
        return "shutdown" if "needs-shutdown" in flags else "restart" if "needs-reboot" in flags else ""


@dataclass
class FirmwareReport:
    tool: bool = True
    devices: list = field(default_factory=list)      # updatable devices
    updates: list = field(default_factory=list)
    error: str = ""


def plain_device(name: str, vendor: str, plugin: str = "") -> str:
    """"Your computer's main firmware (BIOS)", "Your drive (TEAM TM8FPW002T)"…"""
    low, plugin = (name or "").lower(), (plugin or "").lower()
    if low in ("system firmware", "uefi device firmware") or plugin == "uefi_capsule" and "system" in low:
        return "Your computer's main firmware (BIOS)"
    if "tpm" in low.split() or plugin == "tpm":
        return "Your computer's security chip (TPM)"
    if plugin in ("nvme", "ata", "scsi") or "ssd" in low.split():
        return f"Your drive ({name})" if name else "Your drive"
    if "usb4" in low or "thunderbolt" in low or plugin in ("thunderbolt", "usb4"):
        return "Your USB4 / Thunderbolt connection"
    if "dock" in low:
        return f"Your dock ({name})"
    if "embedded controller" in low or plugin == "ec":
        return "Your computer's power and keyboard controller"
    maker = (vendor or "").split(" ")[0].rstrip(",.")
    return f"Your {maker} {name}".replace("  ", " ").strip() if name else "A device"


def plain_notes(description: str, limit: int = 0) -> str:
    """fwupd's release notes are small bits of HTML: plain text, one line per point."""
    text = re.sub(r"<\s*(li)[^>]*>", "\n• ", description or "", flags=re.I)
    text = re.sub(r"<\s*(p|br|ul|ol)[^>]*>", "\n", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    lines = [line for line in lines if line and line != "•"]
    if limit and len(lines) > limit:
        lines = lines[:limit] + ["…"]
    return "\n".join(lines)


def _device(raw: dict) -> FirmwareDevice:
    return FirmwareDevice(str(raw.get("DeviceId", "")), raw.get("Name") or "", raw.get("Vendor") or "",
                          raw.get("Version") or "", raw.get("Plugin") or "", list(raw.get("Flags") or []))


def safe_release(release: dict) -> bool:
    """An upgrade from the signed, trusted list, not blocked."""
    flags = set(release.get("Flags") or [])
    if "is-upgrade" not in flags or flags & {"is-downgrade", "blocked-version", "blocked-approval"}:
        return False
    return bool(flags & {"trusted-payload", "trusted-metadata"})


def parse_devices(text: str) -> list[FirmwareDevice]:
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    return [d for d in (_device(raw) for raw in data.get("Devices", [])) if d.updatable and d.name]


def parse_updates(text: str) -> list[FirmwareUpdate]:
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    updates = []
    for raw in data.get("Devices", []):
        device = _device(raw)
        if not DEVICE_ID_RE.match(device.device_id):
            continue
        release = next((r for r in raw.get("Releases", []) if safe_release(r)), None)
        if release is None:
            continue
        updates.append(FirmwareUpdate(device, str(release.get("Version", "")), release.get("Summary") or "",
                                      plain_notes(release.get("Description") or ""),
                                      int(release.get("Size") or 0)))
    return updates


def on_battery(root: Path = POWER_ROOT) -> bool:
    """A laptop running on its battery (no charger plugged in)."""
    try:
        supplies = list(root.iterdir())
    except OSError:
        return False
    battery = mains = False
    for supply in supplies:
        try:
            kind = (supply / "type").read_text().strip()
        except OSError:
            continue
        if kind == "Battery":
            try:
                scope = (supply / "scope").read_text().strip()
            except OSError:
                scope = "System"
            battery = battery or scope != "Device"      # not a wireless mouse's battery
        elif kind in ("Mains", "USB", "USB_C", "USB_PD"):
            try:
                mains = mains or (supply / "online").read_text().strip() == "1"
            except OSError:
                pass
    return battery and not mains


def _env() -> dict:
    env = dict(os.environ)
    env["LANG"] = env["LC_ALL"] = "C"
    return env


def default_run(argv: list, timeout: int = TIMEOUT) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=_env(),
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def scan(run: Callable = default_run, which: Callable = shutil.which) -> FirmwareReport:
    """Read-only, no internet. Slow (a few seconds): background threads only."""
    tool = which("fwupdmgr")
    if not tool:
        return FirmwareReport(tool=False)
    report = FirmwareReport()
    _code, out = run([tool, "get-devices"] + READ_FLAGS)
    report.devices = parse_devices(_json_part(out))
    code, out = run([tool, "get-updates"] + READ_FLAGS)
    report.updates = parse_updates(_json_part(out))
    if code != 0 and not report.updates and "Devices" not in out and "No updat" not in out \
            and "No updatable" not in out:
        report.error = "unavailable"
    return report


def _json_part(out: str) -> str:
    start = out.find("{")
    return out[start:] if start >= 0 else ""


def refresh_command(which: Callable = shutil.which) -> list | None:
    tool = which("fwupdmgr")
    return [tool, "refresh"] + QUIET if tool else None


def update_command(device_id: str, which: Callable = shutil.which) -> list | None:
    """``fwupdmgr update <id>``: only a 40-character id from fwupd's own list."""
    tool = which("fwupdmgr")
    if not tool or not DEVICE_ID_RE.match(device_id or ""):
        return None
    return [tool, "update", device_id, "--no-reboot-check"] + QUIET


def explain_failure(output: str) -> str:
    low = (output or "").lower()
    if "ac power" in low or "not on ac" in low or "power supply" in low:
        return "The computer needs to be plugged in to update firmware. Plug in the charger, then try again."
    if "battery" in low:
        return "The battery is too low to update firmware safely. Charge it, then try again."
    if "not authorized" in low or "dismissed" in low or "cancel" in low:
        return "The update was cancelled, so nothing was changed."
    if any(text in low for text in ("resolve", "network", "connection", "timed out", "download")):
        return "Couldn't download the firmware: check your internet connection, then try again."
    return "The firmware update didn't finish. Try again later, or ask the device's maker for help."
