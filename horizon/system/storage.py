# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive facts that can differ between distros (CLAUDE.md principle 6).

- Where the desktop mounts drives for the user: /media/<user> on Ubuntu,
  Zorin, Mint and Pop!_OS; /run/media/<user> on some others.
- Which mount points belong to the running system (Pop!_OS adds /recovery).
- Where Timeshift keeps its settings, to spot its backup drive.
- How a drive counts as "removable" (UDisks2 reports it in several ways).
- Which of the user's apps are using a drive, for the "busy" message.
- Which programs and packages make each file system, for Format.

Everything here only reads files. Nothing changes the system.
"""

from __future__ import annotations

import json
import os
import pwd
import shutil
from pathlib import Path
from typing import Any, Iterable, Sequence

# Mount points that mean "this drive runs the computer".
SYSTEM_MOUNTS = frozenset({"/", "/boot", "/boot/efi", "/efi", "/home", "/recovery", "/usr", "/var"})

# Timeshift's settings: the current place first, then the older one.
TIMESHIFT_CONFIGS = (Path("/etc/timeshift/timeshift.json"), Path("/etc/timeshift.json"))

# How drives are connected, in UDisks2's words, that mean "unplug me".
REMOVABLE_BUSES = frozenset({"usb", "sdio", "ieee1394"})


def user_name() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except (KeyError, OSError):
        return os.environ.get("USER", "")


def mount_bases(user: str | None = None) -> list[Path]:
    """Folders where drives are mounted for this user."""
    user = user or user_name()
    if not user:
        return []
    return [Path("/media") / user, Path("/run/media") / user]


def _unescape(field: str) -> str:
    # /proc/self/mountinfo writes spaces and similar as \040 etc.
    out, i = [], 0
    while i < len(field):
        if field[i] == "\\" and i + 3 < len(field) and field[i + 1:i + 4].isdigit():
            out.append(chr(int(field[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(field[i])
            i += 1
    return "".join(out)


def mount_points(mountinfo: str) -> list[str]:
    """All mount points listed in /proc/self/mountinfo text."""
    points = []
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) > 4:
            points.append(_unescape(fields[4]))
    return points


def user_drive_mounts(mountinfo: str | None = None, bases: Sequence[Path] | None = None) -> list[Path]:
    """Drives mounted for the user, directly inside one of the mount bases.

    These are the only places outside the home folder that My Files shows.
    """
    if mountinfo is None:
        try:
            mountinfo = Path("/proc/self/mountinfo").read_text(errors="replace")
        except OSError:
            return []
    bases = [Path(base) for base in (mount_bases() if bases is None else bases)]
    found = []
    for point in mount_points(mountinfo):
        path = Path(point)
        if path.parent in bases and path not in found:
            found.append(path)
    return found


def timeshift_backup_uuids(configs: Iterable[Path] = TIMESHIFT_CONFIGS) -> set[str]:
    """The file system ids of Timeshift's backup drive, if it has one."""
    uuids = set()
    for config in configs:
        try:
            data = json.loads(Path(config).read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for key in ("backup_device_uuid", "parent_device_uuid"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                uuids.add(value.strip().lower())
    return uuids


def is_removable(drive: dict[str, Any]) -> bool:
    """True for USB sticks, memory cards and other drives meant to be unplugged."""
    if drive.get("Removable") or drive.get("MediaRemovable") or drive.get("Ejectable"):
        return True
    return str(drive.get("ConnectionBus", "")).lower() in REMOVABLE_BUSES


def _inside(target: str, folder: str) -> bool:
    return target == folder or target.startswith(folder.rstrip("/") + "/")


# Set by the desktop when it starts an app from its menu; it points at the
# app's .desktop file, which gives the app's real name.
LAUNCH_VARIABLES = (b"GIO_LAUNCHED_DESKTOP_FILE=", b"BAMF_DESKTOP_FILE_HINT=")


def launched_from(process: Path) -> str:
    """The desktop file a process was started from, if the desktop recorded it."""
    try:
        environment = (Path(process) / "environ").read_bytes()
    except OSError:
        return ""
    for item in environment.split(b"\0"):
        for prefix in LAUNCH_VARIABLES:
            if item.startswith(prefix):
                return item[len(prefix):].decode("utf-8", "replace")
    return ""


def processes_using(mount_point: str, uid: int | None = None,
                    proc_root: Path = Path("/proc")) -> list[tuple[int, str, str]]:
    """The user's own processes with a file or folder open on this drive.

    Returns (process id, program name, desktop file it was started from or
    ""). Other users' processes can't be looked at.
    """
    uid = os.getuid() if uid is None else uid
    found = []
    try:
        entries = list(Path(proc_root).iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            using = False
            for link in ("cwd", "root"):
                try:
                    if _inside(os.readlink(entry / link), mount_point):
                        using = True
                except OSError:
                    pass
            if not using:
                try:
                    for fd in (entry / "fd").iterdir():
                        try:
                            if _inside(os.readlink(fd), mount_point):
                                using = True
                                break
                        except OSError:
                            continue
                except OSError:
                    pass
            if not using:
                # A program (or library) running from the drive (0.6.34).
                try:
                    for line in (entry / "maps").read_text(errors="replace").splitlines():
                        fields = line.split(None, 5)
                        if len(fields) == 6 and _inside(fields[5].removesuffix(" (deleted)"), mount_point):
                            using = True
                            break
                except OSError:
                    pass
            if using:
                name = (entry / "comm").read_text().strip()
                found.append((int(entry.name), name, launched_from(entry)))
        except OSError:
            continue
    return sorted(found)


# ----------------------------------------------------------------------
# Format (step D2): the programs UDisks2 needs to make each file system
# ----------------------------------------------------------------------

# File system -> (the program UDisks2 runs, the package that has it on
# Ubuntu-family systems: Ubuntu, Zorin, Mint and Pop!_OS use the same names).
FORMAT_TOOLS: dict[str, tuple[str, str]] = {
    "exfat": ("mkfs.exfat", "exfatprogs"),
    "vfat": ("mkfs.vfat", "dosfstools"),
    "ext4": ("mkfs.ext4", "e2fsprogs"),
}

# mkfs programs live in sbin, which isn't always on a desktop user's PATH.
TOOL_FOLDERS = "/usr/sbin:/sbin:/usr/bin:/bin"


def format_package(program: str) -> str:
    """The package to install for a missing mkfs program ("" if unknown)."""
    for tool, package in FORMAT_TOOLS.values():
        if tool == program:
            return package
    return ""


def format_tool_installed(fs_type: str, which=None) -> bool:
    """Fallback when UDisks2 can't tell (versions before 2.10): is the program there?"""
    tool = FORMAT_TOOLS.get(fs_type)
    if tool is None:
        return False
    which = which or (lambda name: shutil.which(name, path=TOOL_FOLDERS))
    return bool(which(tool[0]))
