# SPDX-License-Identifier: GPL-3.0-or-later
"""Drivers & firmware page, firmware part (Dec 26, 0.6.19).

One device at a time, only after its approval card, never automatic, no
"Update all". Before installing, a restore point is made through the root
helper's fixed "create_update_restore_point" action, the same one Install
updates uses. The card says honestly that a restore point protects your system
files but can't undo firmware. Then ``fwupdmgr update <device id>`` runs as the
person. The id comes from fwupd's own list (never typed text) and is checked
again. fwupd asks for the password itself where its rules say so. Signed
firmware often installs without one, so this card is the real safeguard.
"""

from __future__ import annotations

import shutil
import threading
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon.actions.history import ActionHistory
from horizon.system import firmware

CARD_ID = "firmware_update"

KEEP_PLUGGED_IN = ("Plug in your laptop and don't turn off the computer while this runs. Losing power during "
                   "a firmware update can stop the device working.")
CANT_UNDO = ("A restore point protects your system files, but it can't undo a firmware update. Firmware "
             "updates come from the device's maker through fwupd.org.")


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


def _default_admin(action_id: str, report: Callable) -> tuple:
    from horizon.actions.runner import run_admin_via_helper

    return run_admin_via_helper(action_id, report)


def _default_setup():
    from horizon.actions.setup import read_setup_state

    return read_setup_state()


def mine(label: str) -> str:
    """"Your dock (USB-C Dock)" -> "your dock (USB-C Dock)"."""
    return "your " + label[5:] if label.startswith("Your ") else label


def update_target(label: str) -> str:
    """What gets updated, in a sentence: "your computer's main firmware (BIOS)" or
    "the firmware of your dock (USB-C Dock)"."""
    return mine(label) if "firmware" in label.lower() else "the firmware of " + mine(label)


def result_name(label: str) -> str:
    """"The update for your computer's main firmware (BIOS)", "The firmware update for your dock"."""
    return ("The update for " if "firmware" in label.lower() else "The firmware update for ") + mine(label)


def restart_text(update: firmware.FirmwareUpdate) -> str:
    if update.restart == "shutdown":
        return ("It installs the next time you shut down and start the computer again. Don't turn it off "
                "while you see the update screen.")
    if update.restart == "restart":
        return ("It installs the next time you restart. Don't turn the computer off while you see the "
                "update screen.")
    return "It installs straight away. The device may stop working for a minute while it updates."


def describe(report: firmware.FirmwareReport) -> dict:
    """What the page's firmware part shows."""
    if not report.tool:
        return {"state": "no_tool", "title": "Firmware updates",
                "text": "This system doesn't have the firmware update service (fwupd), so Everstead can't check "
                        "for firmware updates. Your computer's maker may offer updates on its website.",
                "updates": [], "devices": []}
    devices = [{"label": d.label, "version": d.version} for d in report.devices]
    updates = [{"label": u.device.label, "name": u.device.name, "from": u.device.version, "to": u.version,
                "summary": u.summary, "notes": firmware.plain_notes(u.notes, 4) if u.notes else "",
                "restart": restart_text(u)} for u in report.updates]
    if report.error and not updates:
        return {"state": "error", "title": "Couldn't check for firmware updates",
                "text": "The firmware update service didn't answer. Try again in a minute.",
                "updates": [], "devices": devices}
    if not updates:
        return {"state": "ok", "title": "Your firmware is up to date",
                "text": "No firmware updates are waiting. Your system checks for them by itself; you can also "
                        "check online now.", "updates": [], "devices": devices}
    count = len(updates)
    return {"state": "updates", "title": "A firmware update is available" if count == 1
            else f"{count} firmware updates are available",
            "text": "Firmware is the small program built into a device. Updates often fix problems and security "
                    "holes. Install them one at a time, with the computer plugged in.",
            "updates": updates, "devices": devices}


class FirmwareService(QObject):
    """For QML: ``firmwareService``."""

    changed = Signal()
    finished = Signal("QVariant")
    _scanned = Signal(int, object)
    _done = Signal(object)
    _progressed = Signal(str)

    def __init__(self, scan: Callable = firmware.scan, run: Callable = firmware.default_run,
                 which: Callable = shutil.which, admin: Callable = _default_admin,
                 setup: Callable = _default_setup, battery: Callable = firmware.on_battery,
                 history: Optional[ActionHistory] = None, pool: Optional[QThreadPool] = None, parent=None):
        super().__init__(parent)
        self.scan_fn = scan
        self._run = run
        self._which = which
        self._admin = admin
        self._setup = setup
        self._battery = battery
        self._history = history or ActionHistory()
        self._pool = pool or QThreadPool.globalInstance()
        self._report = firmware.FirmwareReport()
        self._status: dict = {}
        self._checking = self._busy = False
        self._progress = ""
        self._last: dict = {}
        self._pending: Optional[firmware.FirmwareUpdate] = None
        self._generation = 0
        self._scanned.connect(self._on_scanned)
        self._done.connect(self._on_done)
        self._progressed.connect(self._on_progress)

    # --- properties -------------------------------------------------------
    def _get_status(self):
        return self._status

    status = Property("QVariant", _get_status, notify=changed)

    def _get_checking(self):
        return self._checking

    checking = Property(bool, _get_checking, notify=changed)

    def _get_busy(self):
        return self._busy

    busy = Property(bool, _get_busy, notify=changed)

    def _get_progress(self):
        return self._progress

    progress = Property(str, _get_progress, notify=changed)

    def _get_last(self):
        return self._last

    lastResult = Property("QVariant", _get_last, notify=changed)

    # --- checking ---------------------------------------------------------
    @Slot(result=bool)
    def check(self) -> bool:
        """Read the list the system already has (no internet)."""
        return self._start_check(online=False)

    @Slot(result=bool)
    def checkOnline(self) -> bool:
        """Download the latest list from fwupd.org first (the person asked; uses the internet)."""
        return self._start_check(online=True)

    def _start_check(self, online: bool, keep_result: bool = False) -> bool:
        if self._busy:
            return False
        self._generation += 1
        generation = self._generation
        self._checking = True
        if not keep_result:
            self._last = {}
        self.changed.emit()
        scan, run, which = self.scan_fn, self._run, self._which

        def work():
            note = ""
            if online:
                command = firmware.refresh_command(which)
                if command:
                    code, out = run(command, firmware.REFRESH_TIMEOUT)
                    if code != 0 and "--force" not in out and "up to date" not in out.lower():
                        note = "Couldn't reach fwupd.org: check your internet connection. Showing the last list."
            try:
                report = scan()
            except Exception:
                report = firmware.FirmwareReport(error="unavailable")
            try:
                self._scanned.emit(generation, (report, note))
            except RuntimeError:
                pass

        self._pool.start(_Job(work))
        return True

    @Slot(int, object)
    def _on_scanned(self, generation: int, result) -> None:
        if generation != self._generation:
            return
        report, note = result
        self._report = report
        self._status = describe(report)
        if note:
            self._last = {"ok": False, "message": note}
        self._checking = False
        self.changed.emit()

    # --- installing (one device, after its card) --------------------------
    def _update(self, index: int) -> Optional[firmware.FirmwareUpdate]:
        updates = self._report.updates
        return updates[index] if 0 <= index < len(updates) else None

    @Slot(int, result="QVariant")
    def prepareUpdate(self, index: int):
        """The approval card for update ``index`` ({} if there's none)."""
        update = self._update(index)
        self._pending = None
        if update is None:
            return {}
        command = firmware.update_command(update.device.device_id, self._which)
        label = update.device.label
        info = {
            "id": CARD_ID,
            "title": f"Make a restore point, then update {update_target(label)}",
            "whatItDoes": f"Makes a restore point first, then downloads and installs firmware version "
                          f"{update.version} for {mine(label)} (it has version {update.device.version} now). "
                          + restart_text(update),
            "risk": "medium",
            "riskText": "Medium risk",
            "notes": ["A restore point is made first.", "This uses the internet."],
            "warnings": [KEEP_PLUGGED_IN, CANT_UNDO],
            "undoHint": "Firmware can't be put back to the old version from here. If the device stops working "
                        "properly, contact its maker.",
            "estimatedTime": "Usually a few minutes, plus the restore point",
            "operation": "fwupdmgr update " + update.device.device_id,
            "details": [line.removeprefix("• ") for line in ([update.summary] + update.notes.splitlines())
                        if line.strip()],
            "detailsTitle": "What's new in this firmware",
            "canApprove": True,
        }
        blockers = []
        if command is None:
            blockers.append("The firmware update service isn't available, so Everstead can't install this.")
        if self._battery():
            blockers.append("Your laptop is running on its battery. Plug in the charger, then open this again.")
        try:
            setup = self._setup()
            from horizon.actions.setup import HELPER_READY, TIMESHIFT_READY
            if setup.timeshift != TIMESHIFT_READY:
                blockers.append("Restore points aren't set up yet, so Everstead won't update firmware. Set up "
                                "restore points first (Health → Restore points).")
            elif setup.helper != HELPER_READY:
                blockers.append("Everstead's admin helper isn't set up, so it can't make a restore point.")
        except Exception:
            blockers.append("Couldn't check whether restore points are set up.")
        if blockers:
            info["canApprove"] = False
            info["warnings"] = blockers + info["warnings"]
        else:
            self._pending = update
        return info

    @Slot(str)
    def cancelUpdate(self, card_id: str) -> None:
        self._pending = None

    @Slot(str, result=bool)
    def approveUpdate(self, card_id: str) -> bool:
        """Install only the update whose card was just approved."""
        update, self._pending = self._pending, None
        if update is None or card_id != CARD_ID or self._busy or self._checking:
            return False
        command = firmware.update_command(update.device.device_id, self._which)
        if command is None:
            return False
        self._busy = True
        self._last = {}
        self._progress = "Making a restore point first…"
        self.changed.emit()
        admin, run, history = self._admin, self._run, self._history
        title = "Update " + update_target(update.device.label)

        def work():
            outcome, _made = admin("create_update_restore_point", lambda line: None)
            made = outcome.status == "done"
            if not made:
                result = {"ok": False, "message": outcome.message.rstrip(".") + ". The firmware wasn't changed."}
            else:
                self._say("Installing the firmware. Keep the computer plugged in and switched on…")
                code, out = run(command, firmware.INSTALL_TIMEOUT)
                if code == 0:
                    after = {"shutdown": " Shut down and start your computer again to finish: don't turn it off "
                                         "while you see the update screen.",
                             "restart": " Restart your computer to finish: don't turn it off while you see the "
                                        "update screen."}.get(update.restart, "")
                    result = {"ok": True, "message": f"{result_name(update.device.label)} is "
                                                     f"{'ready' if after else 'installed'}.{after}"}
                else:
                    result = {"ok": False, "message": firmware.explain_failure(out)
                              + " A restore point was made first."}
            history.record(CARD_ID, title, "done" if result["ok"] else "failed", result["message"],
                           restore_point=made)
            try:
                self._done.emit(result)
            except RuntimeError:
                pass

        self._pool.start(_Job(work))
        return True

    def _say(self, text: str) -> None:
        try:
            self._progressed.emit(text)
        except RuntimeError:
            pass

    @Slot(str)
    def _on_progress(self, text: str) -> None:
        self._progress = text
        self.changed.emit()

    @Slot(object)
    def _on_done(self, result) -> None:
        self._busy = False
        self._progress = ""
        self._last = result
        self.changed.emit()
        self.finished.emit(result)
        self._start_check(online=False, keep_result=True)
