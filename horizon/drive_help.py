"""USB drives and discs in plain words, for Home's answers (0.6.33).

Built on horizon/drives.py (which finds drives through UDisks2 and does
Open, Safely remove and Format). This module only looks: for each drive it
works out one plain state and the buttons that fit it.

- USB drives and memory cards: ready, not opened yet, read-only, read-only
  because Windows didn't shut down fully (Fast Startup), blank or unformatted,
  locked with BitLocker, locked with a password, or unreadable.
- CD/DVD drives: empty, blank disc, music CD, movie DVD or Blu-ray, or a
  data disc.

Nothing here repairs a drive. No Qt, and nothing runs by itself.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from horizon import drives
from horizon.system.udisks import UDisksError

# Windows "Fast Startup" (and hibernating) leaves NTFS drives marked as still
# in use, so Linux opens them read-only, or not at all. Never repaired here:
# the safe fix is on Windows.
FAST_STARTUP = (
    "This drive was last used on a Windows PC that didn't shut down fully, so your "
    "computer is keeping it read-only to protect your files. Windows does this when "
    "\"Fast Startup\" is on, or when the PC was hibernated.\n\n"
    "To fix it on Windows: plug the drive into the Windows PC, open it once, then "
    "click Start → Power → Shut down while holding the Shift key (a full shut "
    "down). To stop it happening again, turn off Fast Startup in Control Panel → "
    "Power Options → Choose what the power buttons do. Everstead won't try to "
    "repair the drive, because that can lose files Windows still has open.")

FAST_STARTUP_OPEN = ("Everstead couldn't open this Windows drive. " + FAST_STARTUP)

READ_ONLY_LOCK = ("This drive is write-protected. If it's a memory card or has a small "
                  "lock switch on its side, slide the switch to unlocked, then plug it in again.")

READ_ONLY = ("Your computer opened this drive read-only, so you can look at files but not "
             "save to it. Safely remove it, plug it in again, and try once more. If it stays "
             "read-only, the drive may be worn out: copy your files off it.")

UNFORMATTED = ("This drive is blank, or it's set up in a way your computer can't read. "
               "Formatting it makes it usable, but erases anything on it.")

NO_CARD = "There's no memory card in this reader. Push a card in, then look again."

BITLOCKER = ("This drive is locked with Windows BitLocker. Unlock it on the Windows PC "
             "(or turn BitLocker off for it there), then plug it in here again. If you have "
             "its recovery key, you can also click the drive in My Files and type the key.")

LOCKED = ("This drive is protected with a password. Click it on the left of My Files "
          "and type its password to open it.")

UNREADABLE = ("Your computer can see this drive, but can't read how it's set up{kind}. "
              "Open Disks to look at it more closely. Formatting it makes it usable here, "
              "but erases anything on it.")

NONE_FOUND = ("Everstead doesn't see any USB drive or memory card. Try another USB port "
              "(one on the back of a desktop PC, not a hub), and for an external hard drive "
              "try another cable. If it still doesn't show up, the drive may be faulty: "
              "Open Disks to check.")

# File systems that need a Mac or other system, named plainly.
FOREIGN = {"apfs": "a Mac", "hfsplus": "a Mac", "hfs": "a Mac", "zfs_member": "another kind of computer",
           "refs": "Windows Server"}

MOVIE_NOTE = ("Store-bought movie discs are often copy-protected. Playing them may need "
              "extra software that's legally restricted in some countries, so Everstead "
              "doesn't install it. Discs you made yourself play without it.")

# Apps for discs: AppStream id and name (the Home card offers Get if it's missing).
VIDEO_PLAYER = ("org.videolan.VLC", "VLC")
MUSIC_PLAYERS = (("org.gnome.Rhythmbox3", "Rhythmbox"), ("org.videolan.VLC", "VLC"))
RIPPERS = (("org.gnome.SoundJuicer", "Sound Juicer"), ("asunder", "Asunder"))
BURNER = ("org.gnome.Brasero", "Brasero")
DISKS = ("org.gnome.DiskUtility", "Disks")


def read_only_mounts(mountinfo: str) -> set[str]:
    """Mount points opened read-only, from /proc/self/mountinfo's text."""
    found = set()
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) > 5 and "ro" in fields[5].split(","):
            found.add(fields[4].replace("\\040", " "))
    return found


def own_read_only_mounts() -> set[str]:
    try:
        return read_only_mounts(Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return set()


def _is_dir(path: str) -> bool:
    try:
        return os.path.isdir(path)
    except OSError:
        return False


def disc_kind(drive: drives.Drive, is_dir: Callable[[str], bool] = _is_dir) -> str:
    """empty | blank | music | movieDvd | movieBluray | data."""
    if not drive.media_available:
        return "empty"
    if drive.optical_blank:
        return "blank"
    if drive.audio_tracks and not drive.data_tracks:
        return "music"
    for part in drive.parts:
        for point in part.mount_points:
            if is_dir(os.path.join(point, "VIDEO_TS")) or is_dir(os.path.join(point, "video_ts")):
                return "movieDvd"
            if is_dir(os.path.join(point, "BDMV")):
                return "movieBluray"
    if drive.audio_tracks:
        return "music"
    return "data"


DISC_TEXT = {
    "empty": "The drive is empty. Eject opens the tray so you can put a disc in.",
    "blank": "There's a blank disc in the drive, ready to burn.",
    "music": "There's a music CD in the drive.",
    "movieDvd": "There's a movie DVD in the drive. " + MOVIE_NOTE,
    "movieBluray": "There's a Blu-ray movie disc in the drive. " + MOVIE_NOTE,
    "data": "There's a disc with files on it in the drive.",
}


def _usb_state(drive: drives.Drive, read_only: set[str]) -> tuple[str, str]:
    """The plain state of a USB drive or memory card, and what to say."""
    files = drive.filesystems()
    if not drive.parts:
        if not drive.size:
            return "noCard", NO_CARD
        return "unformatted", UNFORMATTED
    for part in drive.parts:
        if part.fs_type.lower() in ("bitlocker", "bitlk"):
            return "bitlocker", BITLOCKER
    for part in drive.parts:
        if part.encrypted and not part.cleartext:
            return "locked", LOCKED
    if not files:
        kinds = {part.fs_type.lower() for part in drive.parts if part.fs_type}
        foreign = next((FOREIGN[k] for k in sorted(kinds) if k in FOREIGN), "")
        kind = f" (it was set up on {foreign})" if foreign else ""
        return "unreadable", UNREADABLE.format(kind=kind)
    if drive.read_only:
        return "readOnly", READ_ONLY_LOCK
    for part in files:
        if any(point in read_only for point in part.mount_points):
            if part.fs_type.lower() == "ntfs":
                return "fastStartup", FAST_STARTUP
            return "readOnly", READ_ONLY
    if any(part.mounted for part in files):
        return "ready", ""
    return "notOpened", ""


def describe(drive: drives.Drive, bases: Sequence[Path], home: Path,
             read_only: set[str], is_dir: Callable[[str], bool] = _is_dir) -> dict[str, Any]:
    """Plain data for one drive on Home's drive card."""
    main = drives.default_part(drive, bases, home)
    free = drives.free_of(drive)
    sizes = [drives.size_text(drive.size)] if drive.size else []
    if free is not None:
        sizes.append(drives.size_text(free) + " free")
    info: dict[str, Any] = {
        "path": drive.path,
        "title": drives.title(drive),
        "sizeText": " · ".join(sizes),
        "openPart": main.path if main else "",
        "canEject": drives.can_remove(drive),
        "canFormat": drives.can_format(drive, bases),
        "optical": drive.optical,
        "removable": drive.removable,
        "internal": not drive.removable or drive.system,
    }
    if drive.optical:
        kind = disc_kind(drive, is_dir)
        info.update(state="disc", disc=kind, message=DISC_TEXT[kind],
                    canOpen=kind in ("data", "movieDvd", "movieBluray") and main is not None,
                    canFormat=False, title=_disc_title(drive))
        return info
    state, message = _usb_state(drive, read_only)
    info.update(state=state, disc="", message=message,
                canOpen=main is not None and state in ("ready", "notOpened", "readOnly", "fastStartup"),
                mounted=state not in ("notOpened",))
    return info


def _disc_title(drive: drives.Drive) -> str:
    media = (drive.media or "").lower()
    if "bd" in media:
        return "Blu-ray drive"
    if "dvd" in media or "dvd" in (drive.model or "").lower():
        return "DVD drive"
    return "CD/DVD drive"


def home_drives(snapshot: drives.Snapshot, bases: Sequence[Path], home: Path,
                read_only: set[str] | None = None,
                is_dir: Callable[[str], bool] = _is_dir) -> list[dict[str, Any]]:
    """Every removable drive and disc drive, for Home. Internal drives are left out."""
    ro = own_read_only_mounts() if read_only is None else read_only
    found = []
    for drive in snapshot.drives:
        if drive.optical:
            found.append(describe(drive, bases, home, ro, is_dir))
        elif drive.removable and not drive.system and not drive.runs_horizon:
            found.append(describe(drive, bases, home, ro, is_dir))
    found.sort(key=lambda d: (d["optical"], d["title"].casefold()))
    return found


def busy_text(names: Iterable[str]) -> str:
    """Why a drive can't be removed yet, in plain words. It's never forced."""
    names = list(names)
    if names:
        shown = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return (f"Not yet: {shown} is still using this drive. A copy may still be running, "
                "or a file from the drive is open. Let copies finish and close those files, "
                "then press Eject again. Everstead won't force it, so nothing is lost.")
    return ("Not yet: something is still using this drive. A copy may still be running, or a "
            "file from the drive is open. Let copies finish and close those files, then press "
            "Eject again. Everstead won't force it, so nothing is lost.")


def eject(bus, snapshot: drives.Snapshot, drive_path: str,
          find_users: Callable[[str], list[str]]) -> drives.Result:
    """Eject a disc (opens the tray, also with no disc in) or safely remove a USB
    drive. If something is still using it, say so plainly and stop: never forced."""
    drive = snapshot.drive(drive_path)
    if drive is None:
        return drives.Result(False, "That drive isn't connected any more.")
    if not drive.optical and not drives.can_remove(drive):
        return drives.Result(False, "This drive is part of your computer, so it can't be ejected.")
    for part in drive.parts:
        if not part.mounted:
            continue
        try:
            bus.call(drives._filesystem_path(part), drives.FILESYSTEM, "Unmount")
        except UDisksError as error:
            if error.name == "NotMounted":
                pass
            elif error.name == "DeviceBusy":
                names: list[str] = []
                for point in part.mount_points:
                    for name in find_users(point):
                        if name not in names:
                            names.append(name)
                return drives.Result(False, busy_text(names), busy=True)
            else:
                return drives.Result(False, drives.plain_error(error, "eject"))
        part.mount_points = []
    if drive.optical:
        try:
            bus.call(drive.path, drives.DRIVE, "Eject")
        except UDisksError as error:
            return drives.Result(False, drives.plain_error(error, "eject"))
        return drives.Result(True, "The disc tray is opening.")
    return drives.safely_remove(bus, snapshot, drive_path, find_users)
