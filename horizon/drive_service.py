# SPDX-License-Identifier: GPL-3.0-or-later
"""The Drives page's helper: finds drives and runs Open, Safely remove,
Rename and Format in the background, so the window never freezes.

QML only ever passes back an object path it was given by the last
discovery; anything else is refused (horizon/drives.py looks it up).
"""

from __future__ import annotations

import os
import secrets
import shutil
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon import drive_format, drive_help, drives
from horizon.actions.history import ActionHistory
from horizon.system import storage
from horizon.system.udisks import UDisksBus, UDisksError


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


def _free_space(mount_point: str) -> int | None:
    try:
        return shutil.disk_usage(mount_point).free
    except OSError:
        return None


def _top_names(mount_point: str) -> list[str]:
    try:
        with os.scandir(mount_point) as entries:
            return [entry.name for _, entry in zip(range(200), entries)]
    except OSError:
        return []


class DriveService(QObject):
    """Drives for QML: `cards`, `refresh()`, `open()`, `safelyRemove()`, `rename()`."""

    cardsChanged = Signal()
    homeDrivesChanged = Signal()
    homeEjectFinished = Signal("QVariant", arguments=["result"])
    busyChanged = Signal()
    # Emitted from worker threads; Qt delivers them on the GUI thread.
    _found = Signal(int, "QVariant", "QVariant", str)
    openFinished = Signal("QVariant", arguments=["result"])
    removeFinished = Signal("QVariant", arguments=["result"])
    renameFinished = Signal("QVariant", arguments=["result"])
    formatReady = Signal("QVariant", arguments=["result"])
    formatFinished = Signal("QVariant", arguments=["result"])
    formatStepChanged = Signal()
    _done = Signal()
    _step = Signal(str)

    def __init__(self, bus=None, applications=(), history: ActionHistory | None = None,
                 pool: QThreadPool | None = None, parent=None):
        super().__init__(parent)
        self._bus = bus or UDisksBus()
        self._pool = pool or QThreadPool.globalInstance()
        self._history = history or ActionHistory()
        self._snapshot = drives.Snapshot()
        self._home: list = []
        self._home_seen = False                 # Home shows "Looking…" until the first look
        self._cards: list = []
        self._message = ""
        self._checking = False          # a background look for drives
        self._working = False           # Open, Safely remove or Rename running
        self._generation = 0            # newer discoveries win over older ones
        self._applied = 0
        self._lock = threading.Lock()
        # Desktop file -> app name, for "An app is still using this drive: ...".
        self._desktop_names = {
            installation["source_file"]: app["name"]
            for app in applications
            for installation in app.get("installations", [])
            if installation.get("source_file")
        }
        self._program_names: dict[str, str] | None = None   # program -> app name (0.6.37)
        # Format: which file systems this computer can make (from the last
        # prepareFormat), and plans waiting for the approval card.
        self._missing: dict[str, str] = {}
        self._plans: dict[str, drive_format.Plan] = {}
        self._format_step = ""
        self._found.connect(self._on_found)
        self._done.connect(self._on_done)
        self._step.connect(self._on_step)

    # -- properties ---------------------------------------------------

    def _get_cards(self):
        return self._cards

    cards = Property("QVariantList", _get_cards, notify=cardsChanged)

    def _get_home(self):
        return self._home

    homeDrives = Property("QVariantList", _get_home, notify=homeDrivesChanged)

    def _get_home_seen(self):
        return self._home_seen

    homeLooked = Property(bool, _get_home_seen, notify=homeDrivesChanged)

    def _get_message(self):
        return self._message

    message = Property(str, _get_message, notify=cardsChanged)

    def _get_busy(self):
        return self._checking or self._working

    # True while looking for drives or doing something with one.
    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_working(self):
        return self._working

    # True only while Open, Safely remove or Rename is running.
    working = Property(bool, _get_working, notify=busyChanged)

    def _get_format_step(self):
        return self._format_step

    # While formatting: what's happening now ("Erasing the drive…"); else "".
    formatStep = Property(str, _get_format_step, notify=formatStepChanged)

    def _on_step(self, text: str) -> None:
        self._format_step = text
        self.formatStepChanged.emit()

    def _next_generation(self) -> int:
        with self._lock:
            self._generation += 1
            return self._generation

    # -- discovery ----------------------------------------------------

    def _discover(self) -> tuple[drives.Snapshot, list, str]:
        try:
            snapshot = drives.read_snapshot(self._bus.managed_objects())
        except UDisksError as error:
            return drives.Snapshot(), [], str(error)
        try:
            horizon_device = os.stat(Path(__file__).resolve()).st_dev
        except OSError:
            horizon_device = None
        drives.describe(snapshot, storage.timeshift_backup_uuids(), _top_names,
                        _free_space, horizon_device)
        cards = drives.as_cards(snapshot, storage.mount_bases(), drives.home_folder())
        # Home's drive answers (0.6.33): USB drives and discs in plain words.
        try:
            snapshot.home = drive_help.home_drives(snapshot, storage.mount_bases(), drives.home_folder())
        except Exception:
            snapshot.home = []
        return snapshot, cards, "" if cards else "No drives were found."

    @Slot()
    def refresh(self) -> None:
        """Look for drives again (in the background)."""
        with self._lock:
            if self._checking or self._working:
                return
            self._checking = True
        self.busyChanged.emit()

        def run():
            generation = self._next_generation()
            self._found.emit(generation, *self._discover())

        self._pool.start(_Job(run))

    def _on_found(self, generation, snapshot, cards, message) -> None:
        self._checking = False
        self.busyChanged.emit()
        if generation <= self._applied:
            return                              # an older look; a newer one is already shown
        self._applied = generation
        self._snapshot = snapshot
        home = getattr(snapshot, "home", [])
        if home != self._home or not self._home_seen:
            self._home = home
            self._home_seen = True
            self.homeDrivesChanged.emit()
        # Only redraw when something changed, so keyboard focus stays put
        # during the page's regular re-checks.
        if cards != self._cards or message != self._message:
            self._cards = cards
            self._message = message
            self.cardsChanged.emit()

    # -- actions ------------------------------------------------------

    def _on_done(self) -> None:
        self._working = False
        self.busyChanged.emit()

    def _look(self) -> drives.Snapshot:
        """A fresh look at the drives (to confirm a drive really closed and went away)."""
        return drives.read_snapshot(self._bus.managed_objects())

    def _find_users(self, mount_point: str) -> list[str]:
        found = storage.processes_using(mount_point)
        if self._program_names is None and any(desktop == "" for _pid, _name, desktop in found):
            try:                    # read the apps' launcher files once, when first needed
                self._program_names = drives.program_names_from(self._desktop_names)
            except Exception:
                self._program_names = {}
        return drives.app_names(found, self._desktop_names, self._program_names)

    def _act(self, work, finished: Signal, fresh: bool = False) -> bool:
        """Run one action in the background, then look for drives again."""
        with self._lock:
            if self._working:
                return False
            self._working = True
        self.busyChanged.emit()
        snapshot = self._snapshot

        def run():
            try:
                # Format works on a fresh look at the drives, never an old one.
                result = work(self._discover()[0] if fresh else snapshot)
            except Exception:                       # never leave the page stuck
                result = drives.Result(False, "Something went wrong. Nothing was changed.")
            generation = self._next_generation()
            found = self._discover()
            self._done.emit()
            finished.emit(result.__dict__)
            self._found.emit(generation, *found)

        self._pool.start(_Job(run))
        return True

    @Slot(str, result=bool)
    def open(self, part_path: str) -> bool:
        """Open (mounting first if needed). openFinished gives the folder to show."""
        def work(snap):
            result = drives.open_part(self._bus, snap, part_path, storage.mount_bases(), drives.home_folder())
            part = snap.parts.get(part_path)
            # A Windows drive that won't open: almost always Fast Startup (0.6.33).
            if not result.ok and part is not None and part.fs_type.lower() == "ntfs" and part.has_filesystem:
                result.message = drive_help.FAST_STARTUP_OPEN
            return result
        return self._act(work, self.openFinished)

    @Slot(str, result=bool)
    def ejectHome(self, drive_path: str) -> bool:
        """Home's Eject: opens a disc tray, or safely removes a USB drive. Never forced."""
        return self._act(
            lambda snap: drive_help.eject(self._bus, snap, drive_path, self._find_users, self._look),
            self.homeEjectFinished, fresh=True,     # a fresh look, never a remembered one (0.6.36)
        )

    @Slot(str, result=bool)
    def safelyRemove(self, drive_path: str) -> bool:
        return self._act(
            lambda snap: drives.safely_remove(self._bus, snap, drive_path, self._find_users, self._look),
            self.removeFinished, fresh=True,        # a fresh look, never a remembered one (0.6.36)
        )

    @Slot(str, str, result=bool)
    def rename(self, part_path: str, new_name: str) -> bool:
        def work(snap):
            old = snap.parts.get(part_path)
            old_name = old.label if old else ""
            result = drives.rename_part(self._bus, snap, part_path, new_name, self._find_users)
            if result.ok or not result.busy:
                self._history.record(
                    "drive_rename", "Rename a drive",
                    "done" if result.ok else "failed",
                    (f"“{old_name or 'No name'}” → " if result.ok else "") + result.message,
                )
            return result
        return self._act(work, self.renameFinished)

    @Slot(str, str, result="QVariant")
    def checkName(self, name: str, fs_type: str):
        """For the Rename dialog, as the user types: {problem, name}."""
        problem, final = drives.check_label(name, fs_type)
        return {"problem": problem, "name": final}

    @Slot(str, result=str)
    def nameHint(self, fs_type: str) -> str:
        return drives.label_hint(fs_type)

    # -- Format (step D2) ---------------------------------------------

    @Slot(str, result=bool)
    def prepareFormat(self, drive_path: str) -> bool:
        """Check the drive and look inside it. formatReady gives the dialog's data."""
        # The choices need to know which file systems can be made; prepare()
        # asks UDisks2 and the answer is kept for formatCard().
        def run(snap):
            missing = drive_format.available_formats(self._bus)
            self._missing = missing
            return drive_format.prepare(self._bus, snap, drive_path, storage.mount_bases(),
                                        self._find_users, missing)
        return self._act(run, self.formatReady, fresh=True)

    @Slot(str, str, str, str, result="QVariant")
    def formatCard(self, drive_path: str, fs_type: str, new_name: str, typed: str):
        """Check the choices and the typed name. Gives the approval card's data
        (with a one-time "token" for format()), or {"problem": why not}."""
        # 0.6.36: never offer the approval card while something uses the drive
        # (a Terminal opened after the Format window appeared, say).
        try:
            drive = self._look().drive(drive_path)
        except Exception:
            drive = None
        if drive is None:
            return {"problem": "That drive isn't connected any more. Nothing was changed."}
        users = drives.users_of(drive, self._find_users)
        if users is not None:
            return {"problem": drives.busy_message(users), "busy": True}
        plan, problem = drive_format.plan_format(
            self._snapshot, drive_path, fs_type, new_name, typed,
            storage.mount_bases(), self._missing)
        if plan is None:
            return {"problem": problem}
        self._plans.clear()                 # only the newest plan can be approved
        token = secrets.token_hex(16)
        self._plans[token] = plan
        info = drive_format.card_info(plan)
        info["token"] = token
        info["problem"] = ""
        return info

    @Slot(str)
    def cancelFormat(self, token: str) -> None:
        self._plans.pop(token, None)

    @Slot(str, result=bool)
    def format(self, token: str) -> bool:
        """Format, after the approval card. Checks everything again first."""
        plan = self._plans.pop(token, None)
        if plan is None:
            return False

        def work(snap):
            try:
                result = drive_format.format_drive(
                    self._bus, snap, plan, storage.mount_bases(), self._find_users,
                    self._step.emit)
            finally:
                self._step.emit("")
            if result.ok or not result.busy:
                choice = drive_format.CHOICES[plan.fs_type]
                self._history.record(
                    "drive_format", "Format a drive",
                    "done" if result.ok else "failed",
                    f"“{plan.drive_name}” ({drives.size_text(plan.size)}) as {choice.short}, "
                    f"named “{plan.label}”." if result.ok
                    else f"“{plan.drive_name}”: {result.message}",
                )
            return result
        return self._act(work, self.formatFinished, fresh=True)
