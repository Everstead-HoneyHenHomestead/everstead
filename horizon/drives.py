# SPDX-License-Identifier: GPL-3.0-or-later
"""Drives in plain language, and the safe ways to use them (steps D1 and D2).

This module has no Qt and changes nothing by itself. It:

- turns UDisks2's list of objects into drives with plain labels
  ("This computer's main drive", "Backup drive", "SanDisk USB drive");
- decides what each drive allows (Open, Safely remove, Rename, Format);
- checks new drive names for each kind of file system;
- runs Open, Safely remove and Rename through a UDisks2 bus object, using
  only object paths from the last discovery.

How a drive is formatted is in horizon/drive_format.py; who may format is
decided here (can_format), next to the other rules.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from horizon.system import storage
from horizon.system.udisks import (
    BLOCK,
    DRIVE,
    ENCRYPTED,
    FILESYSTEM,
    PARTITION,
    SWAPSPACE,
    UDisksError,
)

# ----------------------------------------------------------------------
# What a drive is
# ----------------------------------------------------------------------


@dataclass
class Part:
    """One usable part of a drive (a partition, or the whole drive)."""

    path: str                       # UDisks2 object path of the block device
    fs_type: str = ""               # "ext4", "vfat", "exfat", "ntfs", "crypto_LUKS", ...
    label: str = ""
    uuid: str = ""
    size: int = 0
    mount_points: list[str] = field(default_factory=list)
    has_filesystem: bool = False    # UDisks2 can mount it
    swap: bool = False
    encrypted: bool = False         # an encrypted container
    cleartext: str = ""             # its unlocked contents (object path), if open
    free: int | None = None         # bytes free, when mounted
    device_number: int = 0
    hidden: bool = False            # UDisks2 says not to show it (e.g. the EFI part)

    @property
    def mounted(self) -> bool:
        return bool(self.mount_points)


@dataclass
class Drive:
    path: str                       # UDisks2 object path of the drive
    vendor: str = ""
    model: str = ""
    size: int = 0
    bus: str = ""
    media: str = ""
    removable: bool = False
    can_power_off: bool = False
    ejectable: bool = False
    parts: list[Part] = field(default_factory=list)
    block: str = ""                 # object path of the whole drive's block device
    read_only: bool = False         # the whole drive can't be written (e.g. a locked SD card)
    # CD/DVD drives (0.6.33): what's in the tray.
    optical: bool = False
    media_available: bool = False
    optical_blank: bool = False
    audio_tracks: int = 0
    data_tracks: int = 0
    # Worked out by describe():
    main: bool = False              # holds "/"
    system: bool = False            # holds "/", "/home", /boot, swap, ...
    holds_home: bool = False
    runs_horizon: bool = False
    backup: bool = False

    def filesystems(self) -> list[Part]:
        """Parts that hold files (unlocked encrypted parts count as their contents)."""
        return [part for part in self.parts
                if part.has_filesystem and not part.swap and not part.hidden]


@dataclass
class Snapshot:
    """The last discovery. Actions may only use paths found here."""

    drives: list[Drive] = field(default_factory=list)
    # Every part, by its object path, including unlocked encrypted contents.
    parts: dict[str, Part] = field(default_factory=dict)

    def drive(self, path: str) -> Drive | None:
        return next((drive for drive in self.drives if drive.path == path), None)

    def drive_of(self, part_path: str) -> Drive | None:
        for drive in self.drives:
            for part in drive.parts:
                if part.path == part_path or (part.cleartext and part.cleartext == part_path):
                    return drive
        return None


def _block_drive(interfaces: dict[str, dict[str, Any]]) -> str:
    return str(interfaces.get(BLOCK, {}).get("Drive", "/"))


def read_snapshot(objects: dict[str, dict[str, dict[str, Any]]]) -> Snapshot:
    """Build drives and their parts from UDisks2's GetManagedObjects reply."""
    drives: dict[str, Drive] = {}
    for path, interfaces in objects.items():
        props = interfaces.get(DRIVE)
        if props is None:
            continue
        drives[path] = Drive(
            path=path,
            vendor=str(props.get("Vendor", "")).strip(),
            model=str(props.get("Model", "")).strip(),
            size=int(props.get("Size", 0) or 0),
            bus=str(props.get("ConnectionBus", "")).lower(),
            media=str(props.get("Media", "")),
            removable=storage.is_removable(props),
            can_power_off=bool(props.get("CanPowerOff")),
            ejectable=bool(props.get("Ejectable")),
            optical=bool(props.get("Optical")) or str(props.get("Media", "")).startswith("optical")
            or any(str(kind).startswith("optical") for kind in props.get("MediaCompatibility", []) or []),
            media_available=bool(props.get("MediaAvailable")),
            optical_blank=bool(props.get("OpticalBlank")),
            audio_tracks=int(props.get("OpticalNumAudioTracks", 0) or 0),
            data_tracks=int(props.get("OpticalNumDataTracks", 0) or 0),
        )

    # Unlocked encrypted contents point back at their container.
    cleartext_of: dict[str, str] = {}
    for path, interfaces in objects.items():
        backing = str(interfaces.get(BLOCK, {}).get("CryptoBackingDevice", "/"))
        if backing != "/":
            cleartext_of[backing] = path

    def make_part(path: str) -> Part:
        interfaces = objects[path]
        block = interfaces.get(BLOCK, {})
        fs = interfaces.get(FILESYSTEM)
        part = Part(
            path=path,
            fs_type=str(block.get("IdType", "")),
            label=str(block.get("IdLabel", "")),
            uuid=str(block.get("IdUUID", "")).lower(),
            size=int(block.get("Size", 0) or 0),
            mount_points=list(fs.get("MountPoints", [])) if fs else [],
            has_filesystem=fs is not None,
            swap=SWAPSPACE in interfaces or block.get("IdType") == "swap",
            encrypted=ENCRYPTED in interfaces,
            device_number=int(block.get("DeviceNumber", 0) or 0),
            hidden=bool(block.get("HintIgnore")),
        )
        return part

    snapshot = Snapshot()
    for path in sorted(objects):
        interfaces = objects[path]
        block = interfaces.get(BLOCK)
        drive = drives.get(_block_drive(interfaces))
        if block is None or drive is None:
            continue
        if str(block.get("CryptoBackingDevice", "/")) != "/":
            continue                    # unlocked contents: joined to their container below
        is_partition = PARTITION in interfaces
        if not is_partition and not drive.block:
            drive.block = path          # the whole drive (Format writes here)
            drive.read_only = bool(block.get("ReadOnly"))
        whole_with_files = not is_partition and (FILESYSTEM in interfaces or ENCRYPTED in interfaces)
        if not (is_partition or whole_with_files):
            continue
        part = make_part(path)
        clear = cleartext_of.get(path)
        if part.encrypted and clear and clear in objects:
            inner = make_part(clear)
            part.cleartext = clear
            part.has_filesystem = inner.has_filesystem
            part.mount_points = inner.mount_points
            part.fs_type = inner.fs_type or part.fs_type
            part.label = inner.label or part.label
            snapshot.parts[clear] = part
        drive.parts.append(part)
        snapshot.parts[path] = part

    snapshot.drives = [drive for drive in drives.values() if drive.parts or drive.removable]
    return snapshot


# ----------------------------------------------------------------------
# Plain words
# ----------------------------------------------------------------------


def size_text(size: int) -> str:
    """Sizes the way drives are sold: 8 TB, 64 GB, 512 MB."""
    for unit, scale in (("TB", 10**12), ("GB", 10**9), ("MB", 10**6)):
        if size >= scale * 0.95:
            value = size / scale
            text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
            return text.removesuffix(".0") + " " + unit
    return f"{max(size, 0) // 1000} KB"


BACKUP_WORDS = ("backup", "back-up", "timeshift")

MAIN_MOUNTS = frozenset({"/", "/boot", "/boot/efi", "/efi"})


def looks_like_backup(names: Iterable[str]) -> bool:
    """A drive's top folder holding Timeshift, git bundles or backup folders."""
    for name in names:
        lower = name.lower()
        if lower.endswith(".bundle") or any(word in lower for word in BACKUP_WORDS):
            return True
    return False


def describe(
    snapshot: Snapshot,
    timeshift_uuids: Iterable[str] = (),
    top_names: Callable[[str], list[str]] = lambda mount: [],
    free_space: Callable[[str], int | None] = lambda mount: None,
    horizon_device: int | None = None,
) -> Snapshot:
    """Work out which drive is which, free space and backup drives.

    The callables read the disk, so call this off the GUI thread.
    """
    timeshift_uuids = {uuid.lower() for uuid in timeshift_uuids}
    for drive in snapshot.drives:
        for part in drive.parts:
            points = set(part.mount_points)
            # The drive the computer starts from. On Pop!_OS "/" is inside an
            # encrypted container UDisks2 doesn't link back to the drive, so
            # /boot and /boot/efi count too.
            if points & MAIN_MOUNTS:
                drive.main = True
            if "/home" in points:
                drive.holds_home = True
            if points & storage.SYSTEM_MOUNTS or part.swap:
                drive.system = True
            if horizon_device is not None and part.device_number == horizon_device:
                drive.runs_horizon = True
            if part.mounted:
                part.free = free_space(part.mount_points[0])
            if part.uuid and part.uuid in timeshift_uuids:
                drive.backup = True
            elif "backup" in part.label.lower():
                drive.backup = True
            elif part.mounted and not (points & storage.SYSTEM_MOUNTS):
                if looks_like_backup(top_names(part.mount_points[0])):
                    drive.backup = True
    return snapshot


def kind_text(drive: Drive) -> str:
    if drive.main:
        return "This computer's main drive"
    if drive.holds_home:
        return "Your home folder's drive"
    if drive.backup:
        return "Backup drive"
    if drive.removable:
        if drive.bus == "sdio" or drive.media.startswith("flash_sd") or "card" in drive.model.lower():
            return "Memory card"
        if drive.media.startswith("optical"):
            return "Disc drive"
        return "USB drive"
    return "Internal drive"


def title(drive: Drive) -> str:
    """The name shown in big letters: the drive's own name if it has one."""
    if drive.main or drive.holds_home:
        return kind_text(drive)
    labels = [part.label for part in drive.filesystems() if part.label]
    if labels:
        return labels[0]
    kind = kind_text(drive)
    if drive.removable and drive.vendor and kind == "USB drive":
        return f"{drive.vendor} USB drive"
    return kind


def free_of(drive: Drive) -> int | None:
    values = [part.free for part in drive.filesystems() if part.free is not None]
    return sum(values) if values else None


def summary(drive: Drive) -> str:
    """'USB drive · 64 GB · 41 GB free'."""
    bits = []
    kind = kind_text(drive)
    if not title(drive).endswith(kind):
        bits.append(kind)
    bits.append(size_text(drive.size or sum(part.size for part in drive.parts)))
    free = free_of(drive)
    if free is not None:
        bits.append(size_text(free) + " free")
    return " · ".join(bits)


def status(drive: Drive) -> str:
    parts = drive.filesystems()
    if not parts:
        if any(part.encrypted for part in drive.parts):
            return "Locked (encrypted)"
        if not drive.parts:
            return "No disk inside"
        return "Not formatted"
    if any(part.mounted for part in parts):
        return "Ready"
    return "Connected, not opened"


# ----------------------------------------------------------------------
# What each drive allows
# ----------------------------------------------------------------------


def home_folder() -> Path:
    return Path.home().resolve()


def folder_for(part: Part, bases: Sequence[Path], home: Path) -> Path | None:
    """Where My Files shows this part, or None if My Files can't show it."""
    for point in part.mount_points:
        if point in ("/", "/home"):
            return home
        path = Path(point)
        if path.parent in bases:
            return path
    return None


def can_open(part: Part, bases: Sequence[Path], home: Path) -> bool:
    if not part.has_filesystem or part.swap:
        return False
    if not part.mounted:
        return True                     # Everstead mounts it first
    return folder_for(part, bases, home) is not None


def default_part(drive: Drive, bases: Sequence[Path], home: Path) -> Part | None:
    """The part Open and Rename use on the drive's card: the biggest one that opens."""
    choices = [part for part in drive.filesystems() if can_open(part, bases, home)]
    if drive.main:
        choices = [part for part in choices if "/" in part.mount_points or "/home" in part.mount_points] or choices
    return max(choices, key=lambda part: part.size, default=None)


def can_remove(drive: Drive) -> bool:
    return drive.removable and not drive.system and not drive.runs_horizon


# Parts of a storage group (LVM, software RAID) the system may be using.
SHARED_STORAGE = frozenset({"LVM2_member", "linux_raid_member", "zfs_member", "bcache"})


def format_refusal(drive: Drive, bases: Sequence[Path]) -> str:
    """Why this drive can't be formatted, in plain language ("" if it can).

    docs/design/DRIVES.md, "Format safety": only USB and other removable
    drives, never one the computer uses. A busy drive is refused when
    formatting starts (an app may open a file at any moment).
    """
    if drive.main or drive.system or drive.holds_home:
        return "This drive runs your computer, so it can't be formatted."
    if drive.runs_horizon:
        return "Everstead itself runs from this drive, so it can't be formatted."
    if not drive.removable:
        return "Only USB drives and memory cards can be formatted in Everstead."
    if not drive.block or not drive.size:
        return "There's no disk in this drive."
    if drive.read_only:
        return "This drive is write-protected. If it has a lock switch, slide it off."
    for part in drive.parts:
        if part.swap or part.fs_type in SHARED_STORAGE:
            return "Your computer is using this drive, so it can't be formatted."
        for point in part.mount_points:
            if Path(point).parent not in bases:
                return f"Your computer is using this drive (at {point}), so it can't be formatted."
    return ""


def can_format(drive: Drive, bases: Sequence[Path]) -> bool:
    return format_refusal(drive, bases) == ""


# File systems Everstead can rename, with their rules (docs/design/DRIVES.md).
@dataclass(frozen=True)
class LabelRule:
    name: str                       # in plain words
    limit: int
    unit: str                       # "bytes" (UTF-8), "chars" (UTF-16 units) or "ascii"
    forbidden: str = ""
    upper: bool = False             # shown in capitals
    needs_unmount: bool = False     # can't be renamed while open


LABEL_RULES: dict[str, LabelRule] = {
    "vfat": LabelRule("FAT32", 11, "ascii", '"*/:<>?\\|+,.;=[]', upper=True, needs_unmount=True),
    "exfat": LabelRule("exFAT", 15, "chars", '"*/:<>?\\|', needs_unmount=True),
    "ntfs": LabelRule("NTFS", 128, "chars", '"*/:<>?\\|', needs_unmount=True),
    "ext2": LabelRule("ext2", 16, "bytes"),
    "ext3": LabelRule("ext3", 16, "bytes"),
    "ext4": LabelRule("ext4", 16, "bytes"),
    "btrfs": LabelRule("Btrfs", 255, "bytes"),
    "xfs": LabelRule("XFS", 12, "bytes", " ", needs_unmount=True),
}


def can_rename(drive: Drive, part: Part | None) -> bool:
    if part is None or drive.system or drive.runs_horizon:
        return False
    if part.encrypted:
        return False                    # renaming the contents of a locked drive: later
    return part.fs_type in LABEL_RULES


def check_label(name: str, fs_type: str) -> tuple[str, str]:
    """(problem, the name that will be used). problem is "" when it's fine."""
    rule = LABEL_RULES.get(fs_type)
    if rule is None:
        return "Everstead can't rename this kind of drive.", ""
    if not isinstance(name, str) or not name.strip():
        return "Please type a name.", ""
    if name != name.strip():
        return "Names can't start or end with a space.", ""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        return "That name contains a character that isn't allowed.", ""
    bad = sorted({ch for ch in name if ch in rule.forbidden})
    if bad:
        shown = " ".join("space" if ch == " " else ch for ch in bad)
        return f"{rule.name} drive names can't contain: {shown}", ""
    if rule.unit == "ascii":
        if not name.isascii():
            return f"{rule.name} drive names can only use plain letters (A to Z), numbers and spaces.", ""
        length = len(name)
    elif rule.unit == "chars":
        length = len(name.encode("utf-16-le")) // 2
    else:
        length = len(name.encode("utf-8"))
    if length > rule.limit:
        unit = "characters" if rule.unit != "bytes" or name.isascii() else "letters (fewer for accented letters)"
        return f"{rule.name} drive names can be at most {rule.limit} {unit}.", ""
    return "", name.upper() if rule.upper else name


# ----------------------------------------------------------------------
# Busy drives
# ----------------------------------------------------------------------

SHELLS = {"bash", "sh", "zsh", "fish", "dash", "tmux", "screen"}


# File managers (0.6.37): "nautilus" means a Files window open on the drive.
FILE_MANAGERS = {"nautilus", "nemo", "caja", "thunar", "pcmanfm", "pcmanfm-qt", "dolphin", "konqueror",
                 "spacefm", "org.gnome.nautilus"}
FILES_WINDOW = "a Files window showing this drive"
# Programs that run under a different name from their app (an open LibreOffice
# document is "soffice.bin").
PROGRAM_ALIASES = {"soffice.bin": "LibreOffice", "soffice": "LibreOffice", "oosplash": "LibreOffice"}
TERMINAL_WINDOW = "a Terminal window"
COMM_LENGTH = 15                    # the system shortens program names to 15 characters


def _program_keys(text: str) -> set[str]:
    key = text.strip().lower()
    return {key, key[:COMM_LENGTH]} if key else set()


def program_names_from(desktop_files: dict[str, str],
                       read: Callable[[str], str] | None = None) -> dict[str, str]:
    """Program name -> the app's display name, from installed apps' launcher
    (.desktop) files: the program each one runs, its window class and its file
    name. So "gnome-text-editor" is shown as "Text Editor". Reads files: call
    off the GUI thread."""
    def default_read(path: str) -> str:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    read = read or default_read
    found: dict[str, str] = {}
    for path, name in desktop_files.items():
        if not path or not name:
            continue
        keys: set[str] = set()
        stem = Path(path).stem
        keys |= _program_keys(stem)
        keys |= _program_keys(stem.split(".")[-1])
        try:
            text = read(path)
        except (OSError, ValueError):
            text = ""
        in_entry = False
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                in_entry = line == "[Desktop Entry]"
                continue
            if not in_entry or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key == "StartupWMClass":
                keys |= _program_keys(value)
            elif key == "Exec":
                words = [w for w in value.split() if "=" not in w and not w.startswith("%")]
                if words and Path(words[0]).name == "env":
                    words = words[1:]
                if words:
                    keys |= _program_keys(Path(words[0].strip('"')).name)
        for key in keys:
            found.setdefault(key, name)
    return found


def app_names(processes: Iterable[tuple[int, str, str]],
              desktop_names: dict[str, str],
              program_names: dict[str, str] | None = None) -> list[str]:
    """Plain names for the apps in storage.processes_using(): file managers and
    shells in plain words, other apps by their display name, else the program."""
    program_names = program_names or {}
    names: list[str] = []
    for _pid, program, desktop_file in processes:
        lowered = (program or "").lower()
        if lowered in FILE_MANAGERS or lowered[:COMM_LENGTH] in {f[:COMM_LENGTH] for f in FILE_MANAGERS}:
            name = FILES_WINDOW
        elif lowered in SHELLS:
            name = TERMINAL_WINDOW
        else:
            # Never look up "" (0.6.34: it matched an app with no file of its own
            # and named the wrong app).
            name = desktop_names.get(desktop_file, "") if desktop_file else ""
            if not name:
                name = (program_names.get(lowered, "") or program_names.get(lowered[:COMM_LENGTH], "")
                        or PROGRAM_ALIASES.get(lowered, ""))
            if not name and desktop_file:
                name = Path(desktop_file).stem.split(".")[-1].replace("-", " ").title()
            if not name:
                name = program
        if name and name not in names:
            names.append(name)
    return names


def busy_message(names: Sequence[str]) -> str:
    """Why a drive can't be removed yet. Never forced, so nothing is lost (0.6.34)."""
    if not names:
        return ("Something is still using this drive: a Terminal window or a file from it may be "
                "open, or a copy is still running. Close it and try again. Everstead won't force "
                "it, so nothing is lost.")
    if len(names) == 1:
        shown = names[0]
    else:
        shown = ", ".join(names[:-1]) + " and " + names[-1]
    return (f"Something is still using this drive: {shown}. Close it (and let any copying "
            "finish), then try again. Everstead won't force it, so nothing is lost.")


# ----------------------------------------------------------------------
# Doing things (call off the GUI thread)
# ----------------------------------------------------------------------


@dataclass
class Result:
    ok: bool
    message: str
    folder: str = ""                # Open: where to show the drive in My Files
    busy: bool = False              # Safely remove / Rename: an app is in the way


def plain_error(error: UDisksError, doing: str) -> str:
    if error.name == "NotAuthorized":
        return f"Your computer didn't allow Everstead to {doing} this drive."
    if error.name == "Cancelled":
        return "Canceled. Nothing was changed."
    if error.name == "Gone":
        return "That drive isn't connected any more."
    return f"Everstead couldn't {doing} this drive. The system said: {error}"


def _filesystem_path(part: Part) -> str:
    """The object that has the Filesystem interface (the unlocked contents if encrypted)."""
    return part.cleartext or part.path


def open_part(bus, snapshot: Snapshot, part_path: str,
              bases: Sequence[Path], home: Path) -> Result:
    part = snapshot.parts.get(part_path)
    if part is None or snapshot.drive_of(part_path) is None:
        return Result(False, "That drive isn't connected any more. Press Refresh.")
    if not part.has_filesystem or part.swap:
        if part.encrypted:
            return Result(False, "This drive is locked. Unlocking drives comes in a later version of Everstead.")
        return Result(False, "This drive has nothing Everstead can open.")
    if not part.mounted:
        try:
            reply = bus.call(_filesystem_path(part), FILESYSTEM, "Mount")
        except UDisksError as error:
            if error.name == "AlreadyMounted":
                return Result(False, "This drive is already open. Press Refresh.")
            return Result(False, plain_error(error, "open"))
        point = reply[0] if isinstance(reply, list) and reply else ""
        if not isinstance(point, str) or not point:
            return Result(False, "The drive was opened, but Everstead couldn't tell where. Press Refresh.")
        part.mount_points = [point]
    folder = folder_for(part, bases, home)
    if folder is None:
        return Result(False, f"This drive is open at {part.mount_points[0]}, which My Files can't show yet.")
    return Result(True, "Opening the drive in My Files.", str(folder))


def _unmount(bus, part: Part, find_users: Callable[[str], list[str]]) -> Result | None:
    """Unmount one part. None if that worked, otherwise what went wrong."""
    if not part.mounted:
        return None
    try:
        bus.call(_filesystem_path(part), FILESYSTEM, "Unmount")
    except UDisksError as error:
        if error.name == "NotMounted":
            return None
        if error.name == "DeviceBusy":
            names: list[str] = []
            for point in part.mount_points:
                for name in find_users(point):
                    if name not in names:
                        names.append(name)
            return Result(False, busy_message(names), busy=True)
        return Result(False, plain_error(error, "close"))
    part.mount_points = []
    return None


def users_of(drive: Drive, find_users: Callable[[str], list[str]]) -> list[str] | None:
    """Apps using any opened part of this drive (open files, a Terminal's folder,
    a program running from it), or None if nothing is. Checked before Safely
    remove touches the drive, so a busy drive is never closed under an app."""
    names: list[str] = []
    busy = False
    for part in drive.parts:
        for point in part.mount_points:
            found = find_users(point)
            if found:
                busy = True
                for name in found:
                    if name not in names:
                        names.append(name)
    return names if busy else None


def _kernel_mounts() -> dict[str, list[str]]:
    """Mount points by device ("8:17"), from the kernel's own list (0.6.39)."""
    try:
        text = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    found: dict[str, list[str]] = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) > 4:
            found.setdefault(fields[2], []).append(fields[4].replace("\\040", " "))
    return found


def _with_kernel_points(drive: Drive, kernel_mounts: Callable[[], dict[str, list[str]]]) -> None:
    """Add any mount point the kernel knows and UDisks2 hasn't reported yet (just
    after plugging in, for example), so the in-use check never looks at nothing."""
    try:
        mounts = kernel_mounts()
    except Exception:
        return
    for part in drive.parts:
        if not part.device_number:
            continue
        key = f"{os.major(part.device_number)}:{os.minor(part.device_number)}"
        for point in mounts.get(key, []):
            if point not in part.mount_points:
                part.mount_points.append(point)


def _trace(message: str) -> None:
    """One line in the system journal for each Safely remove (0.6.39), so what was
    checked can be traced afterwards. Drive names and app names only."""
    import sys
    print(f"Everstead drives: {message}", file=sys.stderr, flush=True)


def _mounted_now() -> set[str]:
    """Every mount point on this computer right now (from the kernel's own list)."""
    try:
        text = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return {line.split()[4].replace("\\040", " ") for line in text.splitlines() if len(line.split()) > 4}


NOT_CLOSED = ("Everstead couldn't close this drive completely, so it isn't safe to unplug yet. "
              "Close any windows or files from it, then try again.")


def safely_remove(bus, snapshot: Snapshot, drive_path: str,
                  find_users: Callable[[str], list[str]],
                  look: Callable[[], Snapshot],
                  mounted_now: Callable[[], set[str]] = _mounted_now,
                  sleep: Callable[[float], None] = time.sleep, wait: float = 4.0,
                  kernel_mounts: Callable[[], dict[str, list[str]]] = _kernel_mounts,
                  trace: Callable[[str], None] = _trace) -> Result:
    """Close every part, switch the drive off, and only then say it's safe.

    0.6.34 (tester report, Dec 27: with a Terminal open in the drive, Safely remove said
    "safe to unplug"). Never forced, and nothing is assumed:
    1. Anything using the drive? Stop and say so, before touching it.
    2. Close each part normally (UDisks2's plain Unmount; never "force" or lazy).
    3. Look again: if any part is still open, it isn't safe.
    4. Switch it off, and check that it really went away.
    """
    drive = snapshot.drive(drive_path)
    if drive is None:
        return Result(False, "That drive isn't connected any more. Press Refresh.")
    if not can_remove(drive):
        return Result(False, "This drive is part of your computer and can't be removed safely from here.")
    name = title(drive)
    _with_kernel_points(drive, kernel_mounts)
    points = [point for part in drive.parts for point in part.mount_points]
    names = users_of(drive, find_users)
    trace(f"Safely remove {name}: open at {points or 'nothing'}; "
          f"in use by {', '.join(names) if names else 'nothing found'}")
    if names is not None:
        return Result(False, busy_message(names), busy=True)
    for part in drive.parts:
        problem = _unmount(bus, part, find_users)
        if problem:
            trace(f"Safely remove {name}: not closed ({problem.message})")
            return problem
    for part in drive.parts:
        if part.encrypted and part.cleartext:
            try:
                bus.call(part.path, ENCRYPTED, "Lock")
            except UDisksError as error:
                return Result(False, plain_error(error, "lock"))
            part.cleartext = ""
    # Really closed? Ask UDisks2 again, and the kernel's own list of mounts.
    try:
        fresh = look()
    except Exception:
        return Result(False, NOT_CLOSED)
    again = fresh.drive(drive_path)
    if again is not None and any(part.mount_points for part in again.parts):
        return Result(False, NOT_CLOSED)
    if set(points) & mounted_now():
        return Result(False, NOT_CLOSED)
    # Closed. Now switch it off, and only call it safe once it has gone.
    off = f"{name} is closed. Everstead couldn't switch it off, so wait until its light stops blinking, then unplug it."
    try:
        if drive.can_power_off:
            bus.call(drive.path, DRIVE, "PowerOff")
        elif drive.ejectable:
            bus.call(drive.path, DRIVE, "Eject")
        else:
            return Result(True, off)
    except UDisksError:
        return Result(True, off)
    waited = 0.0
    while True:
        try:
            gone = look().drive(drive_path)
        except Exception:
            gone = drive
        if gone is None or not drive.can_power_off and not any(p.mount_points for p in gone.parts):
            trace(f"Safely remove {name}: closed, switched off and gone")
            return Result(True, f"{name} is safe to unplug.")
        if waited >= wait:
            return Result(True, off)
        sleep(0.25)
        waited += 0.25


def rename_part(bus, snapshot: Snapshot, part_path: str, new_name: str,
                find_users: Callable[[str], list[str]]) -> Result:
    part = snapshot.parts.get(part_path)
    drive = snapshot.drive_of(part_path)
    if part is None or drive is None:
        return Result(False, "That drive isn't connected any more. Press Refresh.")
    if not can_rename(drive, part):
        return Result(False, "This drive can't be renamed.")
    problem, label = check_label(new_name, part.fs_type)
    if problem:
        return Result(False, problem)
    rule = LABEL_RULES[part.fs_type]
    reopen = rule.needs_unmount and part.mounted
    if reopen:
        stopped = _unmount(bus, part, find_users)
        if stopped:
            return stopped
    try:
        bus.call(_filesystem_path(part), FILESYSTEM, "SetLabel", label)
    except UDisksError as error:
        message = plain_error(error, "rename")
    else:
        part.label = label
        message = ""
    if reopen:
        try:
            bus.call(_filesystem_path(part), FILESYSTEM, "Mount")
        except UDisksError:
            if not message:
                return Result(True, f"Renamed to “{label}”. Press Open to use the drive again.")
    if message:
        return Result(False, message)
    return Result(True, f"Renamed to “{label}”.")


# ----------------------------------------------------------------------
# For the page
# ----------------------------------------------------------------------


def as_cards(snapshot: Snapshot, bases: Sequence[Path], home: Path) -> list[dict[str, Any]]:
    """Plain data for the Drives page, one entry per drive."""
    cards = []
    for drive in snapshot.drives:
        main_part = default_part(drive, bases, home)
        parts = []
        files = drive.filesystems()
        if len(files) > 1:
            for number, part in enumerate(files, 1):
                parts.append({
                    "path": part.path,
                    "name": part.label or f"Part {number}",
                    "detail": " · ".join(bit for bit in (
                        size_text(part.size),
                        size_text(part.free) + " free" if part.free is not None else "",
                        "Ready" if part.mounted else "Not opened",
                    ) if bit),
                    "canOpen": can_open(part, bases, home),
                    "canRename": can_rename(drive, part),
                    "label": part.label,
                    "fsType": part.fs_type,
                })
        cards.append({
            "path": drive.path,
            "title": title(drive),
            "summary": summary(drive),
            "status": status(drive),
            "kind": kind_text(drive),
            "removable": drive.removable,
            # "sdb": the Devices page's Safely remove finds the card by it (0.6.38).
            "device": drive.block.rsplit("/", 1)[-1] if drive.block else "",
            "system": drive.system,
            "backup": drive.backup,
            "partsText": f"{len(files)} parts" if len(files) > 1 else "",
            "parts": parts,
            "openPart": main_part.path if main_part else "",
            # The main drive and the home folder's drive open the home folder.
            "openHome": drive.main or drive.holds_home,
            "canOpen": main_part is not None or drive.main or drive.holds_home,
            "canRemove": can_remove(drive),
            "canFormat": can_format(drive, bases),
            "renamePart": main_part.path if main_part and can_rename(drive, main_part) else "",
            "label": main_part.label if main_part else "",
            "fsType": main_part.fs_type if main_part else "",
        })
    # Main drive first, then internal, then removable; each by name.
    order = {"This computer's main drive": 0, "Your home folder's drive": 1}
    cards.sort(key=lambda card: (order.get(card["kind"], 3 if card["removable"] else 2),
                                 card["title"].casefold()))
    return cards


def label_hint(fs_type: str) -> str:
    """Shown under the name box in the Rename dialog."""
    rule = LABEL_RULES.get(fs_type)
    if rule is None:
        return ""
    text = f"Up to {rule.limit} characters."
    if rule.upper:
        text += " FAT32 drives show names in capitals."
    if rule.needs_unmount:
        text += " Everstead closes the drive for a moment to rename it."
    return text
