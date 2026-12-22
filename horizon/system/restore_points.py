# SPDX-License-Identifier: GPL-3.0-or-later
"""Restore points before updates: what Everstead can see without a password.

Timeshift's settings are only read, never changed. Making and removing
restore points is done by the root helper (create_update_restore_point).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional
from horizon import brand

TIMESHIFT_CONFIG = Path("/etc/timeshift/timeshift.json")
DISKS_BY_UUID = Path("/dev/disk/by-uuid")
UPDATE_POINT_TAG = "Everstead: before updates"   # the same text the helper uses
# Made by Horizon before it was renamed Everstead; still counted and kept the same way.
OLD_UPDATE_POINT_TAG = "Horizon: before updates"
KEPT = 3
TIMESHIFT_BUSY = "Timeshift is open or busy. Close it (or wait for its snapshot to finish), then try again."   # the same text as the helper's


def timeshift_running(proc: Path = Path("/proc")) -> str:
    """The name of a running Timeshift program (its window or a snapshot), or "".
    (Process names start with "timeshift": timeshift, timeshift-gtk, timeshift-launcher.)
    Read-only: Everstead never closes it (it runs with administrator rights)."""
    try:
        entries = sorted(Path(proc).iterdir())
    except OSError:
        return ""
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            name = (entry / "comm").read_text(errors="replace").strip()
        except OSError:
            continue
        if name.startswith("timeshift"):
            return name
    return ""


def drive_check(proc: Path = Path("/proc"), config: Path = TIMESHIFT_CONFIG,
                by_uuid: Path = DISKS_BY_UUID) -> tuple[str, str]:
    """("ok" | "busy" | "missing" | "not_set_up", plain message) for "Check again"."""
    running = timeshift_running(proc)
    if running:
        return "busy", (
            f"Timeshift is running right now ({running}). Its window or a snapshot is using the "
            "drive your restore points are saved on. Close Timeshift's window, or wait for its "
            "snapshot to finish, then check again. Everstead can't close it for you: it runs with "
            "administrator rights.")
    present = backup_drive_present(config, by_uuid)
    if present is None:
        return "not_set_up", ("Restore points aren't set up yet: Timeshift doesn't know where to "
                              "save them. Open Timeshift to choose a drive.")
    if not present:
        return "missing", ("The drive your restore points are saved on isn't connected or "
                           "switched on. Connect it, then check again.")
    return "ok", ("Timeshift isn't busy, and the drive your restore points are saved on is "
                  "connected. Restore points should work now.")


HOW_TO_GO_BACK = (
    "To go back: open Timeshift, pick the restore point called “Everstead: before updates” "
    "(older ones are called “Horizon: before updates”) from before the problem, and choose Restore. If your PC won't start, see “If your PC "
    "won't start” in Help."
)


def backup_drive_present(config: Path = TIMESHIFT_CONFIG,
                         by_uuid: Path = DISKS_BY_UUID) -> Optional[bool]:
    """Is the drive Timeshift saves to connected? None if that can't be told."""
    try:
        data = json.loads(Path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    uuid = str(data.get("backup_device_uuid", "")).strip() if isinstance(data, dict) else ""
    if not uuid or "/" in uuid or uuid.startswith("."):
        return None
    return os.path.lexists(Path(by_uuid) / uuid)


def times_file(home: Path) -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path(home) / ".local/share")
    return brand.pick(Path(base)) / "restore-point-time.json"


def last_seconds(path: Path) -> Optional[float]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8")).get("seconds")
    except (OSError, ValueError, AttributeError):
        return None
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def remember_seconds(path: Path, seconds: float) -> None:
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"seconds": round(seconds)}) + "\n", encoding="utf-8")
    except OSError:
        pass


def estimate_text(seconds: Optional[float]) -> str:
    """A plain time estimate for the card."""
    if seconds is None:
        return "Usually a few minutes (the first restore point can take much longer)"
    minutes = max(1, round(seconds / 60))
    return f"About {minutes} minute{'s' if minutes != 1 else ''} last time, then the update tool opens"
