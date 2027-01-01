# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive health: one Health card per drive, from the drive's own SMART data.

Read-only. Everything comes from UDisks2 (the system's drive service), which
already collects SMART data on its own schedule, so Everstead never wakes a
sleeping drive and never starts a self-test. Link resets come from the
kernel's messages since start-up, when this account may read them.

The plain language separates two different things:
- a connection problem (UDMA CRC errors, link resets): usually a loose or
  faulty cable; the drive itself may be fine;
- a drive wearing out (reallocated, pending or unreadable sectors, NVMe media
  errors or used-up spare space): back up and plan to replace it.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from horizon.health.models import CheckResult, Status, worse
from horizon.system import udisks
from horizon.system.drive_links import (  # noqa: F401 (link_problems is used by tests too)
    CRC_FRESH_DAYS, is_hiccup, link_problems, needs_attention,
)

CHECK_ID = "drive_health"
TITLE = "Drive health"
KERNEL_LOG_TIMEOUT = 15

# ATA attribute ids (the same on every SATA drive).
REALLOCATED, REALLOCATED_EVENTS, PENDING, UNCORRECTABLE, UDMA_CRC = 5, 196, 197, 198, 199

SELFTEST_TEXT = {
    "success": "passed",
    "aborted": "was stopped",
    "interrupted": "was interrupted",
    "fatal": "failed",
    "error_unknown": "failed",
    "error_electrical": "failed (electrical)",
    "error_servo": "failed (servo)",
    "error_read": "failed (read errors)",
    "error_handling": "failed",
    "inprogress": "is running",
}

NVME_WARNINGS = {
    "spare": "its spare space is running out",
    "temperature": "it is too hot",
    "degraded": "its reliability is degraded",
    "readonly": "it has switched itself to read-only to protect your files",
    "volatile_mem": "its backup memory has failed",
    "pmr_readonly": "part of it has become read-only",
}

_state_lock = threading.Lock()


@dataclass
class Drive:
    """One drive UDisks2 can report SMART data for."""

    path: str                       # UDisks2 object path
    key: str                        # last part of the path (model and serial)
    device: str                     # "sda", "nvme0n1"
    model: str
    size: int
    kind: str                       # "hard drive", "SSD", "drive"
    is_main: bool
    ata: dict = field(default_factory=dict)
    nvme: dict = field(default_factory=dict)
    # False: an internal NVMe drive this system's UDisks2 can't read
    # (older than 2.10, e.g. Pop!_OS 22.04). It gets a card that says so.
    readable: bool = True


# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------


def size_text(size: int) -> str:
    """8001563222016 -> "8 TB", 2048408248320 -> "2 TB", 500107862016 -> "500 GB"."""
    if size >= 10**12:
        tb = size / 10**12
        return f"{tb:.0f} TB" if abs(tb - round(tb)) < 0.15 else f"{tb:.1f} TB"
    return f"{size / 10**9:.0f} GB"


def celsius(kelvin: Any) -> float | None:
    try:
        value = float(kelvin) - 273.15
    except (TypeError, ValueError):
        return None
    return value if -20 < value < 150 else None


def temp_text(value: float) -> str:
    return f"{value:.0f}°C ({value * 9 / 5 + 32:.0f}°F)"


def use_text(hours: float) -> str:
    """How long the drive has been switched on, in plain words."""
    days = hours / 24
    if days < 2:
        return "less than 2 days of use"
    if days < 60:
        return f"about {days:.0f} days of use"
    months = days / 30.44
    if months < 24:
        return f"about {months:.0f} months of use"
    years = months / 12
    return f"about {years:.1f} years of use".replace(".0 years", " years")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ----------------------------------------------------------------------
# Reading UDisks2, /sys and the kernel's messages
# ----------------------------------------------------------------------


def list_drives(objects: dict) -> list[Drive]:
    """Drives with SMART data: SATA drives with SMART switched on, and NVMe drives."""
    main_drives = set()
    devices: dict[str, str] = {}
    for _path, ifaces in objects.items():
        block = ifaces.get(udisks.BLOCK, {})
        drive_path = block.get("Drive", "/")
        if drive_path == "/":
            continue
        mounts = ifaces.get(udisks.FILESYSTEM, {}).get("MountPoints") or []
        if "/" in mounts:
            main_drives.add(drive_path)
        if udisks.PARTITION not in ifaces:
            device = str(block.get("PreferredDevice") or block.get("Device") or "")
            devices.setdefault(drive_path, os.path.basename(device))
    found = []
    for path, ifaces in sorted(objects.items()):
        info = ifaces.get(udisks.DRIVE)
        if info is None:
            continue
        ata = ifaces.get(udisks.ATA, {})
        nvme = ifaces.get(udisks.NVME_CONTROLLER, {})
        device = devices.get(path, "")
        readable = True
        if not nvme and not (ata.get("SmartSupported") and ata.get("SmartEnabled")):
            internal_nvme = (device.startswith("nvme") and not info.get("Removable")
                             and info.get("ConnectionBus") != "usb")
            if not internal_nvme:
                continue                 # USB sticks, card readers, optical drives
            readable = False
        rotation = int(info.get("RotationRate") or -1)
        kind = "SSD" if nvme or device.startswith("nvme") or rotation == 0 else "hard drive" if rotation > 0 else "drive"
        model = " ".join(str(part).strip() for part in (info.get("Vendor"), info.get("Model")) if part)
        found.append(Drive(
            path=path, key=path.rsplit("/", 1)[-1], device=device,
            model=model.strip() or "Unknown model", size=int(info.get("Size") or 0), kind=kind,
            is_main=path in main_drives, ata=dict(ata), nvme=dict(nvme), readable=readable,
        ))
    return found


def port_of(device: str, sys_dir: Path = Path("/sys")) -> str:
    """The kernel's name for the drive's connection: "ata3" for sda, "nvme0" for nvme0n1."""
    match = re.match(r"^(nvme\d+)n\d+$", device or "")
    if match:
        return match.group(1)
    if not re.match(r"^[a-z]+$", device or ""):
        return ""
    try:
        real = os.path.realpath(sys_dir / "block" / device)
    except OSError:
        return ""
    found = re.findall(r"/(ata\d+)/", real + "/")
    return found[-1] if found else ""


KERNEL_GREP = "(^|[^a-z])(ata[0-9]+|nvme[0-9]+)"


def read_kernel_log(ctx) -> str | None:
    """The kernel's drive messages since start-up, or None if this account can't read them.

    journalctl filters them itself (--grep), because the whole kernel log can
    run to many megabytes. Where journalctl was built without pattern support
    the whole log is read instead, and filtered here.
    """
    from horizon.system.problem_logs import can_read_system_journal

    journalctl = ctx.which("journalctl")
    if not journalctl or not can_read_system_journal():
        return None
    base = [journalctl, "--no-pager", "--quiet", "-k", "-b", "-o", "cat"]
    output = ctx.run(base + [f"--grep={KERNEL_GREP}"], KERNEL_LOG_TIMEOUT)
    if output is not None and output.returncode == 0:
        return output.stdout
    if output is not None and output.returncode == 1 and not output.stdout.strip() \
            and "pattern" not in output.stderr.lower():
        return ""                        # --grep found nothing
    output = ctx.run(base, KERNEL_LOG_TIMEOUT)
    if output is None or output.returncode != 0:
        return None
    pattern = re.compile(KERNEL_GREP)
    return "\n".join(line for line in output.stdout.splitlines() if pattern.search(line))


def _state_file(ctx) -> Path:
    return Path(ctx.state_path).with_name("drive_health.json")


def connection_errors(ctx, key: str, count: int, now: float) -> tuple[bool, str]:
    """Remember each drive's UDMA CRC count. Returns (new errors this week, note).

    The count never goes down, so an old count from a cable fixed long ago
    must not keep the card yellow: only an increase does, for a week.
    """
    path = _state_file(ctx)
    with _state_lock:
        try:
            state = json.loads(path.read_text())
            if not isinstance(state, dict):
                state = {}
        except (OSError, ValueError):
            state = {}
        crc = state.setdefault("crc", {})
        seen = crc.get(key)
        if not isinstance(seen, dict) or not isinstance(seen.get("count"), int):
            crc[key] = {"count": count, "changed": 0.0}
        elif count > seen["count"]:
            crc[key] = {"count": count, "changed": now}
        elif count < seen["count"]:         # a different drive with the same name
            crc[key] = {"count": count, "changed": 0.0}
        changed = float(crc[key].get("changed") or 0.0)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_text(json.dumps(state))
            os.replace(temporary, path)
        except OSError:
            pass
    fresh = bool(changed) and now - changed < CRC_FRESH_DAYS * 86400
    if not count:
        return False, ""
    if fresh:
        return True, "New ones appeared in the last week."
    return False, "None are new since Everstead started watching."


# ----------------------------------------------------------------------
# Judging one drive
# ----------------------------------------------------------------------


def _attributes(raw: Any) -> dict[int, int]:
    """ATA attributes from SmartGetAttributes: id -> the drive's own count."""
    found = {}
    for item in raw or []:
        try:
            found[int(item[0])] = int(item[6])
        except (TypeError, ValueError, IndexError):
            continue
    return found


def _nvme_value(raw: dict, key: str) -> Any:
    value = (raw or {}).get(key)
    if isinstance(value, dict) and "data" in value:      # busctl's {"type", "data"}
        value = value["data"]
    return value


def drive_title(drive: Drive, duplicate: bool = False) -> str:
    name = f"{size_text(drive.size)} {drive.kind}"
    if duplicate:
        name += f" ({drive.model})"
    if drive.is_main:
        name += ", your main drive"
    return f"{TITLE}: {name}"


def assess_ata(drive: Drive, raw_attributes: Any, link_count: int | None,
               crc_fresh: bool, crc_note: str, title: str, now: float) -> CheckResult:
    """Judge a SATA drive from its SMART data."""
    ata = drive.ata
    attrs = _attributes(raw_attributes)
    status = Status.OK
    wear: list[str] = []
    connection: list[str] = []
    other: list[str] = []

    reallocated = attrs.get(REALLOCATED, 0)
    pending = attrs.get(PENDING, 0)
    unreadable = max(pending, attrs.get(UNCORRECTABLE, 0))
    if not attrs:                        # the detailed values couldn't be read
        unreadable = int(ata.get("SmartNumBadSectors") or 0)
    crc = attrs.get(UDMA_CRC, 0)
    temp = celsius(ata.get("SmartTemperature"))
    hours = float(ata.get("SmartPowerOnSeconds") or 0) / 3600

    if ata.get("SmartFailing"):
        status = Status.PROBLEM
        wear.append("The drive itself reports that it's failing. Back up your files now and replace it soon.")
    if unreadable:
        status = Status.PROBLEM
        wear.append(f"It has {_count(unreadable, 'area', 'areas')} it couldn't read. "
                    "That's a sign the drive is wearing out: back up your files now.")
    if reallocated:
        status = worse(status, Status.PROBLEM if reallocated >= 100 else Status.ATTENTION)
        wear.append(f"It has replaced {_count(reallocated, 'worn-out area', 'worn-out areas')} with "
                    "spare ones. Back up your files and keep an eye on it.")
    if int(ata.get("SmartNumAttributesFailing") or 0) > 0 and not ata.get("SmartFailing"):
        status = worse(status, Status.PROBLEM)
        wear.append("One of the drive's own health values is below its safe limit. Back up your files now.")
    # The shared rule (horizon/system/drive_links.py), as in Recent problems.
    if crc_fresh:
        status = worse(status, Status.ATTENTION)
        connection.append(f"There were new connection errors between the drive and your PC "
                          f"({crc} in total).")
    hiccup = ""
    if link_count and needs_attention(link_count, crc_fresh):
        status = worse(status, Status.ATTENTION)
        connection.append(f"The connection to it failed and was reset "
                          f"{_count(link_count, 'time', 'times')} since you switched on.")
    elif link_count and is_hiccup(link_count, crc_fresh):
        hiccup = ("There was one brief connection hiccup since you switched on. Nothing to do "
                  "unless it happens again.")
    if connection:
        connection.append("That usually means a loose or faulty cable, not a worn-out drive: check "
                          "its data and power cables are pushed in firmly, or try another cable.")
    if temp is not None:
        hot, too_hot = (55, 60) if drive.kind == "hard drive" else (70, 80)
        if temp >= hot:
            status = worse(status, Status.PROBLEM if temp >= too_hot else Status.ATTENTION)
            other.append(f"It's running hot ({temp_text(temp)}). Make sure air can flow around your PC.")

    if status is Status.OK:
        parts = ["No signs of wear."]
        if temp is not None:
            parts.append(f"{temp_text(temp)}.")
        if hours:
            parts.append(f"{use_text(hours)[0].upper()}{use_text(hours)[1:]}.")
        summary = " ".join(parts + ([hiccup] if hiccup else []))
    else:
        summary = " ".join(wear + connection + other)

    details = [
        f"Model: {drive.model} ({size_text(drive.size)} {drive.kind}"
        + (f", /dev/{drive.device}" if drive.device else "") + ")",
        f"Overall: {'the drive reports it is failing' if ata.get('SmartFailing') else 'the drive reports it is healthy'}",
        f"Reallocated sectors: {reallocated}",
        f"Pending sectors: {pending}",
        f"Offline uncorrectable sectors: {attrs.get(UNCORRECTABLE, 0)}",
        f"UDMA CRC errors (connection): {crc}" + (f". {crc_note}" if crc_note else ""),
        ("Connection failures or link resets since start-up: " + (str(link_count) if link_count is not None
                                            else "not checked (Everstead can't read the system's messages)")),
    ]
    if not attrs:
        details.append("The detailed values couldn't be read this time; the counts above may be missing.")
    if temp is not None:
        details.append(f"Temperature: {temp_text(temp)}")
    if hours:
        details.append(f"Switched on for {hours:,.0f} hours ({use_text(hours)})")
    details += _common_details(ata.get("SmartSelftestStatus"), ata.get("SmartSelftestPercentRemaining"),
                               ata.get("SmartUpdated"), now)
    page = "recentProblems" if status is not Status.OK or hiccup else ""
    return CheckResult(f"{CHECK_ID}:{drive.key}", title, status, summary, "\n".join(details), page=page)


def assess_nvme(drive: Drive, raw: dict, link_count: int | None, title: str, now: float) -> CheckResult:
    """Judge an NVMe drive from its SMART/health log."""
    nvme = drive.nvme
    status = Status.OK
    wear: list[str] = []
    connection: list[str] = []
    other: list[str] = []

    warnings = [w for w in (nvme.get("SmartCriticalWarning") or []) if isinstance(w, str)]
    used = _nvme_value(raw, "percent_used")
    spare = _nvme_value(raw, "avail_spare")
    spare_limit = _nvme_value(raw, "spare_thresh")
    media_errors = int(_nvme_value(raw, "media_errors") or 0)
    temp = celsius(nvme.get("SmartTemperature"))
    warn_temp = celsius(_nvme_value(raw, "wctemp")) if _nvme_value(raw, "wctemp") else None
    crit_temp = celsius(_nvme_value(raw, "cctemp")) if _nvme_value(raw, "cctemp") else None
    hours = float(nvme.get("SmartPowerOnHours") or 0)

    if warnings:
        status = Status.PROBLEM
        reasons = [NVME_WARNINGS.get(w, w) for w in warnings]
        wear.append("The drive warns that " + " and ".join(reasons) + ". Back up your files now.")
    if media_errors:
        status = worse(status, Status.ATTENTION if media_errors < 10 else Status.PROBLEM)
        wear.append(f"It had {_count(media_errors, 'error', 'errors')} reading or writing your data. "
                    "Back up your files and keep an eye on it.")
    if isinstance(used, int) and used >= 90:
        status = worse(status, Status.PROBLEM if used >= 100 else Status.ATTENTION)
        wear.append(f"It has used {used}% of its expected life. Plan to replace it.")
    if isinstance(spare, int) and isinstance(spare_limit, int) and spare <= spare_limit and "spare" not in warnings:
        status = worse(status, Status.PROBLEM)
        wear.append("Its spare space is used up. Back up your files now.")
    if link_count and needs_attention(link_count, False):
        status = worse(status, Status.ATTENTION)
        connection.append(f"It stopped answering and had to be reset "
                          f"{_count(link_count, 'time', 'times')} since you switched on. That's "
                          "often fixed by a firmware or system update, or by reseating the drive.")
    hiccup = ""
    if link_count and is_hiccup(link_count, False):
        hiccup = ("It stopped answering once since you switched on and was reset. Nothing to do "
                  "unless it happens again.")
    if temp is not None and "temperature" not in warnings:
        hot = warn_temp or 70
        too_hot = crit_temp or 80
        if temp >= hot:
            status = worse(status, Status.PROBLEM if temp >= too_hot else Status.ATTENTION)
            other.append(f"It's running hot ({temp_text(temp)}). Make sure air can flow around your PC.")

    if status is Status.OK:
        parts = ["No signs of wear"]
        if isinstance(used, int):
            parts[0] += f": {used}% of its expected life used"
        parts[0] += "."
        if temp is not None:
            parts.append(f"{temp_text(temp)}.")
        if hours:
            parts.append(f"{use_text(hours)[0].upper()}{use_text(hours)[1:]}.")
        summary = " ".join(parts + ([hiccup] if hiccup else []))
    else:
        summary = " ".join(wear + connection + other)

    details = [
        f"Model: {drive.model} ({size_text(drive.size)} NVMe SSD"
        + (f", /dev/{drive.device}" if drive.device else "") + ")",
        "Overall: " + ("warnings: " + ", ".join(warnings) if warnings else "no warnings from the drive"),
        f"Life used: {used}%" if isinstance(used, int) else "Life used: not reported",
        (f"Spare space: {spare}% (warning below {spare_limit}%)" if isinstance(spare, int)
         else "Spare space: not reported"),
        f"Media and data errors: {media_errors}",
        f"Unsafe shutdowns (power lost or forced off): {_nvme_value(raw, 'unsafe_shutdowns') or 0}",
        ("Resets since start-up: " + (str(link_count) if link_count is not None
                                      else "not checked (Everstead can't read the system's messages)")),
    ]
    if temp is not None:
        details.append(f"Temperature: {temp_text(temp)}"
                       + (f" (warning at {temp_text(warn_temp)})" if warn_temp else ""))
    if hours:
        details.append(f"Switched on for {hours:,.0f} hours ({use_text(hours)})")
    details += _common_details(nvme.get("SmartSelftestStatus"), nvme.get("SmartSelftestPercentRemaining"),
                               nvme.get("SmartUpdated"), now)
    page = "recentProblems" if status is not Status.OK or hiccup else ""
    return CheckResult(f"{CHECK_ID}:{drive.key}", title, status, summary, "\n".join(details), page=page)


def _common_details(selftest: Any, remaining: Any, updated: Any, now: float) -> list[str]:
    lines = []
    if selftest:
        text = SELFTEST_TEXT.get(str(selftest), str(selftest))
        if selftest == "inprogress" and isinstance(remaining, int) and remaining >= 0:
            text += f" ({remaining}% left)"
        lines.append(f"Last self-test: {text}")
    if updated:
        when = time.strftime("%b %-d, %H:%M", time.localtime(float(updated)))
        lines.append(f"Health data read by your system on {when}")
    lines.append("Everstead only reads this information. It never starts a test on the drive.")
    return lines


# ----------------------------------------------------------------------
# The check
# ----------------------------------------------------------------------


def check_drive_health(ctx) -> list[CheckResult] | CheckResult | None:
    """One result per drive. None (hidden) when no drive reports SMART data."""
    if ctx.drive_bus is not None:
        bus = ctx.drive_bus
    else:
        bus = udisks.UDisksBus()
        bus.which = ctx.which            # the context's tools, like every other check
    now = ctx.clock()
    try:
        objects = bus.managed_objects()
    except udisks.UDisksError:
        return CheckResult(CHECK_ID, TITLE, Status.UNKNOWN,
                           "Everstead couldn't reach your system's drive service, so it couldn't "
                           "check your drives.")
    drives = list_drives(objects)
    if not drives:
        return None
    kernel = ctx.kernel_log() if ctx.kernel_log is not None else read_kernel_log(ctx)
    titles = [f"{size_text(d.size)} {d.kind}" for d in drives]
    results = []
    for drive in drives:
        title = drive_title(drive, duplicate=titles.count(f"{size_text(drive.size)} {drive.kind}") > 1)
        links = None if kernel is None else link_problems(kernel, port_of(drive.device, ctx.sys_dir))
        if not drive.readable:
            results.append(CheckResult(
                f"{CHECK_ID}:{drive.key}", title, Status.UNKNOWN,
                "Your system can't report this drive's health. A system update may add it.",
                f"Model: {drive.model}\nThis system's drive service (UDisks2) is older than "
                "version 2.10, which first reads NVMe drives' health."))
            continue
        if not drive.ata.get("SmartUpdated") and not drive.nvme.get("SmartUpdated"):
            results.append(CheckResult(
                f"{CHECK_ID}:{drive.key}", title, Status.UNKNOWN,
                "This drive hasn't reported its health yet. It may be asleep: Everstead doesn't "
                "wake it. Check again later.", f"Model: {drive.model}"))
            continue
        interface = udisks.NVME_CONTROLLER if drive.nvme else udisks.ATA
        try:
            raw = bus.read_smart(drive.path, interface)
        except udisks.UDisksError:
            raw = None
        if drive.nvme:
            results.append(assess_nvme(drive, raw if isinstance(raw, dict) else {}, links, title, now))
        else:
            crc = _attributes(raw).get(UDMA_CRC, 0)
            fresh, note = connection_errors(ctx, drive.key, crc, now)
            results.append(assess_ata(drive, raw, links, fresh, note, title, now))
    return results
