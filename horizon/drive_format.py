# SPDX-License-Identifier: GPL-3.0-or-later
"""Format a USB drive safely (Drives step D2, docs/design/DRIVES.md).

Formatting is the only action in Everstead that can't be undone, so this
module checks everything, more than once:

1. `prepare()` looks at the drive: who may format it (drives.format_refusal:
   removable drives only, never one the computer uses), whether an app is
   using it, what's on it (opening it read-only to look, then closing it),
   whether it looks like a backup drive, and which file systems this
   computer can make.
2. `plan_format()` checks the user's choices: the file system, the new name
   (the same rules as Rename) and the drive's current name typed exactly.
3. The approval card (`card_info()`) says what will happen; nothing runs
   until the user presses Approve.
4. `format_drive()` runs on a fresh look at the drives and checks it all
   again: the same drive, the same size, still allowed. Only then does it
   close the drive and ask UDisks2 to write a new partition table and file
   system, with a single-use FormatPermit for exactly that drive.

No Qt here, and nothing runs on its own: call these off the GUI thread.
"""

from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from horizon import drives
from horizon.actions.registry import RISK_TEXT, Risk
from horizon.system import missing_tools, storage
from horizon.system.udisks import (
    BLOCK,
    ENCRYPTED,
    FILESYSTEM,
    MANAGER,
    MANAGER_PATH,
    PARTITION_TABLE,
    FormatPermit,
    UDisksError,
)

# ----------------------------------------------------------------------
# The three choices (decision 3a)
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class FormatChoice:
    key: str                        # UDisks2's name for the file system
    title: str
    explanation: str
    short: str                      # in sentences: "exFAT"
    mbr_type: str                   # partition type on an MBR (dos) table
    gpt_type: str                   # partition type on a GPT table
    gpt: bool = False               # always use GPT
    take_ownership: bool = False    # make the user the owner (Linux file systems)


# Partition types: Microsoft basic data, and Linux file system.
GPT_BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
GPT_LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"

CHOICES: dict[str, FormatChoice] = {
    "exfat": FormatChoice(
        "exfat", "Use on any computer (exFAT)",
        "Works with Windows, Mac, Linux and most TVs.",
        "exFAT", "0x07", GPT_BASIC_DATA),
    "ext4": FormatChoice(
        "ext4", "Best for Linux backups (ext4)",
        "Linux only. Best for Timeshift and big files.",
        "ext4", "0x83", GPT_LINUX, gpt=True, take_ownership=True),
    "vfat": FormatChoice(
        "vfat", "Older devices (FAT32)",
        "For car stereos, cameras and older game consoles. Files larger than 4 GB can't be stored.",
        "FAT32", "0x0c", GPT_BASIC_DATA),
}

# Shown in this order; the first one that can be used is picked to start with.
ORDER = ("exfat", "ext4", "vfat")
DEFAULT_ORDER = ("exfat", "vfat", "ext4")

# An MBR (dos) partition table can't reach past 2 TiB, so bigger drives get
# GPT, and FAT32 isn't offered for them.
MBR_LIMIT = 2 * 1024**4

DEFAULT_NAME = "USB drive"


def table_for(choice: FormatChoice, size: int) -> str:
    """MBR for exFAT and FAT32 (works with the most devices), GPT for ext4."""
    return "gpt" if choice.gpt or size > MBR_LIMIT else "dos"


# ----------------------------------------------------------------------
# Which file systems this computer can make
# ----------------------------------------------------------------------


def available_formats(bus, which=None) -> dict[str, str]:
    """{file system: missing program ("" if it can be made)}.

    Asks UDisks2 (Manager.CanFormat, read-only). Older UDisks2 versions
    don't have that question; then Everstead looks for the program itself.
    """
    missing: dict[str, str] = {}
    for key in ORDER:
        program = storage.FORMAT_TOOLS[key][0]
        try:
            reply = bus.call(MANAGER_PATH, MANAGER, "CanFormat", key)
            ok, needed = reply[0]
            missing[key] = "" if ok else (str(needed) or program)
        except (UDisksError, TypeError, ValueError, IndexError):
            missing[key] = "" if storage.format_tool_installed(key, which) else program
    return missing


def choices_for(drive: drives.Drive, missing: dict[str, str]) -> list[dict[str, Any]]:
    """The choices for the Format dialog, with why one can't be used."""
    out = []
    for key in ORDER:
        choice = CHOICES[key]
        why = ""
        package = ""
        if missing.get(key):
            package = storage.format_package(missing[key]) or missing[key]
            if missing_tools.tool(package) is not None:
                why = (f"Not available yet: this computer needs the free “{package}” package. "
                       "Press “Install it” below to add it.")
            else:
                package = ""
                why = (f"Not available yet: this computer needs the free “{storage.format_package(missing[key]) or missing[key]}” "
                       "package. Install it from your software app, then try again.")
        elif key == "vfat" and drive.size > MBR_LIMIT:
            why = "Not available: this drive is too big for FAT32."
        out.append({
            "key": key,
            "title": choice.title,
            "explanation": choice.explanation,
            "available": not why,
            "why": why,
            "package": package,           # "Install missing tools" can add it

            "hint": drives.label_hint(key).replace(
                " Everstead closes the drive for a moment to rename it.", ""),
        })
    return out


def default_choice(choices: list[dict[str, Any]]) -> str:
    usable = {c["key"] for c in choices if c["available"]}
    return next((key for key in DEFAULT_ORDER if key in usable), "")


# ----------------------------------------------------------------------
# What's on the drive
# ----------------------------------------------------------------------

# Names that every drive has and that mean nothing to the user.
HIDDEN_NAMES = frozenset({"lost+found", "System Volume Information", "$RECYCLE.BIN"})


@dataclass
class Contents:
    looked: bool = True             # False: Everstead couldn't look inside (some of) it
    files: int = 0
    size: int = 0
    names: list[str] = field(default_factory=list)
    complete: bool = True           # False: more than Everstead had time to count


def count_files(root: str, seconds: float = 8.0, limit: int = 500_000,
                clock: Callable[[], float] = time.monotonic) -> tuple[int, int, bool]:
    """(files, bytes, complete) under root. Never follows links or leaves the drive.

    Raises OSError if root itself can't be read.
    """
    device = os.lstat(root).st_dev
    os.scandir(root).close()
    deadline = clock() + seconds
    files = size = 0
    folders = [root]
    while folders:
        if clock() > deadline or files >= limit:
            return files, size, False
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if info.st_dev == device:
                            folders.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        files += 1
                        size += info.st_size
        except OSError:
            continue
    return files, size, True


def top_level_names(root: str) -> list[str]:
    """The drive's top folder, as the user would see it (no hidden names)."""
    try:
        with os.scandir(root) as entries:
            names = [entry.name for _, entry in zip(range(500), entries)]
    except OSError:
        return []
    shown = [name for name in names if not name.startswith(".") and name not in HIDDEN_NAMES
             and not name.startswith(".Trash")]
    return sorted(shown, key=str.casefold)


def look_inside(bus, drive: drives.Drive,
                counter: Callable[[str], tuple[int, int, bool]] = count_files,
                lister: Callable[[str], list[str]] = top_level_names) -> Contents:
    """Count what's on the drive. A part that isn't open is opened read-only
    to look, then closed again."""
    contents = Contents()
    for part in drive.parts:
        if part.swap or part.hidden:
            continue
        if not part.has_filesystem:
            if part.encrypted or part.fs_type:
                contents.looked = False             # locked, or something Everstead can't read
            continue
        root = part.mount_points[0] if part.mounted else ""
        opened_here = False
        if not root:
            try:
                reply = bus.call(part.cleartext or part.path, FILESYSTEM, "Mount",
                                 options={"options": "ro"})
                root = reply[0] if isinstance(reply, list) and reply else ""
            except UDisksError:
                root = ""
            if not isinstance(root, str) or not root:
                contents.looked = False
                continue
            opened_here = True
        try:
            files, size, complete = counter(root)
            contents.files += files
            contents.size += size
            contents.complete = contents.complete and complete
            contents.names += lister(root)
        except OSError:
            contents.looked = False
        finally:
            if opened_here:
                try:
                    bus.call(part.cleartext or part.path, FILESYSTEM, "Unmount")
                except UDisksError:
                    pass
    return contents


def _count(number: int, word: str) -> str:
    return f"{number:,} {word}" + ("" if number == 1 else "s")


def contents_text(contents: Contents) -> str:
    """'1,204 files, 38 GB, including “Project-Everstead-backups”.'"""
    if (not contents.looked or not contents.complete) and not contents.files:
        return "Everstead couldn't look inside this drive. Formatting erases whatever is on it."
    if not contents.files and not contents.names:
        text = "This drive looks empty."
    else:
        files = _count(contents.files, "file")
        if not contents.complete:
            files = "More than " + files
        text = f"{files}, {drives.size_text(contents.size)}"
        names = contents.names[:3]
        if names:
            shown = ", ".join(f"“{name}”" for name in names)
            more = len(contents.names) - len(names)
            if more:
                shown += f" and {_count(more, 'other')}"
            text += f", including {shown}"
        text += "."
    if not contents.looked:
        text += " Everstead couldn't look inside part of it."
    return text + " Formatting erases everything on it."


BACKUP_WARNING = "This looks like a backup drive. Formatting it deletes your backups."


# ----------------------------------------------------------------------
# Getting ready: what the Format dialog shows
# ----------------------------------------------------------------------


def confirm_name(drive: drives.Drive) -> str:
    """What the user types to confirm: the drive's name, or the maker's model name."""
    labels = [part.label for part in drive.filesystems() if part.label]
    if labels:
        return labels[0]
    return drive.model or drive.vendor or drives.title(drive)


def confirmed(typed: str, drive: drives.Drive) -> bool:
    """Exactly the name, nothing else (no trimming, no capitals ignored)."""
    return isinstance(typed, str) and typed == confirm_name(drive)


@dataclass
class Check:
    """What prepare() found, for the Format dialog."""

    ok: bool
    message: str = ""
    busy: bool = False
    drivePath: str = ""
    title: str = ""
    sizeText: str = ""
    contentsText: str = ""
    backupWarning: str = ""
    confirmName: str = ""
    choices: list = field(default_factory=list)
    defaultChoice: str = ""
    suggestedName: str = ""


def prepare(bus, snapshot: drives.Snapshot, drive_path: str, bases: Sequence[Path],
            find_users: Callable[[str], list[str]],
            missing: dict[str, str] | None = None,
            counter=count_files, lister=top_level_names) -> Check:
    """Check the drive and look inside, before the Format dialog opens."""
    drive = snapshot.drive(drive_path)
    if drive is None:
        return Check(False, "That drive isn't connected any more. Press Refresh.")
    refusal = drives.format_refusal(drive, bases)
    if refusal:
        return Check(False, refusal)
    users: list[str] = []
    for part in drive.parts:
        for point in part.mount_points:
            for name in find_users(point):
                if name not in users:
                    users.append(name)
    if users:
        return Check(False, drives.busy_message(users), busy=True)
    contents = look_inside(bus, drive, counter, lister)
    choices = choices_for(drive, available_formats(bus) if missing is None else missing)
    start = default_choice(choices)
    if not start:
        return Check(False, "This computer can't make any of the drive types Everstead offers. "
                            "Install “exfatprogs” or “dosfstools” from your software app.")
    suggested = next((part.label for part in drive.filesystems() if part.label), "") or DEFAULT_NAME
    if drives.check_label(suggested, start)[0]:
        suggested = DEFAULT_NAME
    backup = drive.backup or drives.looks_like_backup(contents.names)
    return Check(
        True,
        drivePath=drive.path,
        title=drives.title(drive),
        sizeText=drives.size_text(drive.size),
        contentsText=contents_text(contents),
        backupWarning=BACKUP_WARNING if backup else "",
        confirmName=confirm_name(drive),
        choices=choices,
        defaultChoice=start,
        suggestedName=suggested,
    )


# ----------------------------------------------------------------------
# The plan, checked, and the approval card
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    drive_path: str
    block_path: str
    size: int
    drive_name: str                 # as the user knows it, for messages
    fs_type: str
    label: str                      # the checked new name
    table: str                      # "dos" (MBR) or "gpt"
    part_type: str
    take_ownership: bool


def plan_format(snapshot: drives.Snapshot, drive_path: str, fs_type: str, new_name: str,
                typed: str, bases: Sequence[Path], missing: dict[str, str]) -> tuple[Plan | None, str]:
    """(plan, "") when every check passes, otherwise (None, why not)."""
    drive = snapshot.drive(drive_path)
    if drive is None:
        return None, "That drive isn't connected any more. Press Refresh."
    refusal = drives.format_refusal(drive, bases)
    if refusal:
        return None, refusal
    choice = CHOICES.get(fs_type)
    if choice is None:
        return None, "Please choose how the drive will be used."
    available = {c["key"]: c for c in choices_for(drive, missing)}
    if not available[fs_type]["available"]:
        return None, available[fs_type]["why"]
    problem, label = drives.check_label(new_name, fs_type)
    if problem:
        return None, problem
    if not confirmed(typed, drive):
        return None, f"Type “{confirm_name(drive)}” exactly to confirm."
    table = table_for(choice, drive.size)
    return Plan(
        drive_path=drive.path,
        block_path=drive.block,
        size=drive.size,
        drive_name=drives.title(drive),
        fs_type=fs_type,
        label=label,
        table=table,
        part_type=choice.gpt_type if table == "gpt" else choice.mbr_type,
        take_ownership=choice.take_ownership,
    ), ""


def _partition_name(plan: Plan) -> str:
    # GPT partitions have a name of their own; MBR ones can't.
    return plan.label if plan.table == "gpt" else ""


def _format_options(plan: Plan) -> dict[str, Any]:
    options: dict[str, Any] = {"label": plan.label}
    if plan.take_ownership:
        options["take-ownership"] = True
    return options


def operation_text(plan: Plan) -> str:
    """The exact UDisks2 calls, for "Show what will run"."""
    table = "MBR (dos)" if plan.table == "dos" else "GPT"
    ownership = ", take-ownership" if plan.take_ownership else ""
    return (
        f"UDisks2 Filesystem.Unmount on every part of the drive\n"
        f"UDisks2 Block.Format(\"{plan.table}\") on {plan.block_path}   # new {table} table\n"
        f"UDisks2 PartitionTable.CreatePartitionAndFormat(whole drive, type {plan.part_type}, "
        f"\"{plan.fs_type}\", label \"{plan.label}\"{ownership}) on {plan.block_path}"
    )


def card_info(plan: Plan) -> dict[str, Any]:
    """What the normal approval card shows for this format."""
    choice = CHOICES[plan.fs_type]
    return {
        "id": "drive_format",
        "title": f"Format “{plan.drive_name}”?",
        "whatItDoes": (f"Erases everything on {plan.drive_name} ({drives.size_text(plan.size)}) "
                       f"and sets it up as {choice.short}, named “{plan.label}”."),
        "risk": Risk.HIGH.value,
        "riskText": RISK_TEXT[Risk.HIGH],
        "notes": ["Everything on the drive is erased."],
        "undoHint": "None. Formatting can't be undone.",
        "estimatedTime": "Usually under a minute; big or slow drives take longer.",
        "operation": operation_text(plan),
        "needsAdmin": False,
        "canApprove": True,
    }


# ----------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------


def format_drive(bus, snapshot: drives.Snapshot, plan: Plan, bases: Sequence[Path],
                 find_users: Callable[[str], list[str]],
                 progress: Callable[[str], None] = lambda step: None) -> drives.Result:
    """Format the drive in `plan`. `snapshot` must be a fresh look at the drives."""
    drive = snapshot.drive(plan.drive_path)
    if drive is None:
        return drives.Result(False, "That drive isn't connected any more. Nothing was changed.")
    if drive.block != plan.block_path or drive.size != plan.size:
        return drives.Result(False, "This drive changed since you checked it. Nothing was changed. "
                                    "Please choose Format again.")
    refusal = drives.format_refusal(drive, bases)
    if refusal:
        return drives.Result(False, refusal + " Nothing was changed.")

    # In use (a Terminal in its folder, an open file)? Never format it (0.6.36): stop
    # before touching anything, rather than relying on the system refusing.
    users = drives.users_of(drive, find_users)
    if users is not None:
        return drives.Result(False, drives.busy_message(users) + " Nothing was changed.", busy=True)

    progress("Closing the drive…")
    for part in drive.parts:
        stopped = drives._unmount(bus, part, find_users)
        if stopped:
            return stopped
    for part in drive.parts:
        if part.encrypted and part.cleartext:
            try:
                bus.call(part.path, ENCRYPTED, "Lock")
            except UDisksError as error:
                return drives.Result(False, drives.plain_error(error, "close"))
            part.cleartext = ""

    return _write_layout(bus, plan, progress)


def _write_layout(bus, plan: Plan, progress: Callable[[str], None]) -> drives.Result:
    """The two calls that erase: a new partition table, then one partition
    with the file system. Only format_drive() calls this, after every check
    (the loop-device test calls it directly, on an image file it made)."""
    permit = FormatPermit(plan.block_path)
    choice = CHOICES[plan.fs_type]
    progress("Erasing the drive…")
    try:
        bus.format_call(permit, plan.block_path, BLOCK, "Format", plan.table)
    except UDisksError as error:
        return drives.Result(False, drives.plain_error(error, "format"))

    progress(f"Setting it up as {choice.short}…")
    try:
        bus.format_call(permit, plan.block_path, PARTITION_TABLE, "CreatePartitionAndFormat",
                        0, 0, plan.part_type, _partition_name(plan), {}, plan.fs_type,
                        options=_format_options(plan))
    except UDisksError as error:
        return drives.Result(False, "The drive was erased, but setting it up didn't finish. "
                                    "Try Format again. The system said: " + str(error))
    return drives.Result(True, f"Done. “{plan.label}” is formatted and ready. Press Open to use it.")
