# SPDX-License-Identifier: GPL-3.0-or-later
"""Drivers & firmware page, drivers part (Dec 26, 0.6.18).

Runs the read-only driver check (horizon/system/drivers.py) in the background
and says in plain words what it found. Installing is the registered admin
action "install_recommended_drivers" (approval card, restore point first),
run by actionRunner, never from here.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon.system import drivers
from horizon.system.debian_packages import read_os_release
from horizon.system.error_patterns import words_for

# The system's own drivers tool, where there is one: (command, arguments).
DRIVERS_TOOLS = (
    ("software-properties-gtk", ["--open-tab=4"]),     # Ubuntu, Zorin: Additional Drivers
    ("mintdrivers", []),                                # Linux Mint: Driver Manager
)


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


def drivers_tool(which: Callable = shutil.which) -> Optional[list]:
    for command, args in DRIVERS_TOOLS:
        path = which(command)
        if path:
            return [path] + args
    return None


def describe(report: drivers.DriverReport, tool_name: str) -> dict:
    """What the page shows, in plain words."""
    if not report.tool:
        return {"state": "no_tool", "title": "Extra drivers",
                "text": f"Most drivers come with your normal updates. To see extra drivers on this system, "
                        f"use {tool_name}.", "needed": [], "devices": [], "canInstall": False}
    needed = [{"label": d.label, "package": d.recommended.package,
               "free": d.recommended.free} for d in report.needed]
    devices = []
    for device in report.devices:
        choice = device.recommended
        if choice is None:
            continue
        state = ("Built into Linux" if choice.builtin else
                 "Installed" if report.installed.get(choice.package) else "Not installed yet")
        devices.append({"label": device.label, "state": state, "package": choice.package,
                        "inUse": in_use_text(device.in_use)})
    if not needed:
        return {"state": "ok", "title": "Your computer has the drivers it needs",
                "text": "Most drivers are part of Linux and update with your normal updates. Nothing extra is "
                        "recommended for this computer.", "needed": [], "devices": devices, "canInstall": False}
    names = " and ".join(n["label"].removeprefix("Your ").removeprefix("your ") for n in needed)
    text = (f"Your {names} works better with an extra driver your system recommends. It's free to install. "
            "Everstead makes a restore point first, and you'll need to restart afterwards.")
    if report.needs_secure_boot_key:
        return {"state": "secure_boot", "title": "An extra driver is recommended",
                "text": text.replace("It's free to install. Everstead makes a restore point first, and you'll "
                                     "need to restart afterwards.", "")
                + f"Because Secure Boot is on, this driver needs a Secure Boot password that Everstead can't ask "
                  f"for. Use {tool_name}: it asks for the password, and after restarting you'll see a blue screen: "
                  "choose “Enroll MOK” and type that password.",
                "needed": needed, "devices": devices, "canInstall": False}
    plan = list(report.plan)
    unknown = [p for p, v in plan if not v]
    if not plan or unknown:
        what = ", ".join(unknown) or "the recommended driver"
        return {"state": "no_version", "title": "An extra driver is recommended",
                "text": text.replace("It's free to install. Everstead makes a restore point first, and you'll "
                                     "need to restart afterwards.", "")
                + f"Everstead couldn't find which version of {what} would be installed, so it won't install "
                  "it. Check for updates on the Updates page, then press “Check again”.",
                "needed": needed, "devices": devices, "canInstall": False, "plan": [], "planText": ""}
    return {"state": "needed", "title": "An extra driver is recommended", "text": text,
            "needed": needed, "devices": devices, "canInstall": True,
            "plan": [{"package": p, "version": v} for p, v in plan],
            "planText": drivers.plan_text(plan),
            "cardText": card_text(devices, plan)}


def in_use_text(driver: str) -> str:
    return f"Uses “{driver}” now" if driver else "No driver in use now"


def card_text(devices: list, plan: list) -> str:
    """The approval card's exact list: what each device uses now, then what gets installed."""
    lines = [f"{d['label']}: {d['inUse'][0].lower() + d['inUse'][1:]}."
             for d in devices if d.get("state") == "Not installed yet"]
    lines.append("Will install exactly:")
    lines += [f"• {p} version {v}" for p, v in sorted(plan)]
    return "\n".join(lines)


class DriversService(QObject):
    """For QML: ``driversService``."""

    changed = Signal()
    _scanned = Signal(int, object)

    def __init__(self, scan: Callable = drivers.scan, which: Callable = shutil.which,
                 os_release: Callable = read_os_release, pool: Optional[QThreadPool] = None,
                 popen: Callable = subprocess.Popen, parent=None):
        super().__init__(parent)
        self.scan_fn = scan
        self._which = which
        self._popen = popen
        self._pool = pool or QThreadPool.globalInstance()
        try:
            distro = os_release().get("ID", "")
        except Exception:
            distro = ""
        self._tool_name = words_for(distro).get("drivers_tool", "your system's driver settings")
        self._status: dict = {}
        self._checking = False
        self._generation = 0
        self._scanned.connect(self._on_scanned)

    def _get_status(self):
        return self._status

    status = Property("QVariant", _get_status, notify=changed)

    def _get_checking(self):
        return self._checking

    checking = Property(bool, _get_checking, notify=changed)

    def _get_tool_name(self):
        return self._tool_name

    toolName = Property(str, _get_tool_name, constant=True)

    def _get_can_open_tool(self):
        return drivers_tool(self._which) is not None

    canOpenTool = Property(bool, _get_can_open_tool, constant=True)

    @Slot(result=bool)
    def check(self) -> bool:
        self._generation += 1
        generation = self._generation
        self._checking = True
        self.changed.emit()
        scan, tool_name = self.scan_fn, self._tool_name

        def work():
            try:
                status = describe(scan(), tool_name)
            except Exception:
                status = {"state": "error", "title": "Couldn't check your drivers",
                          "text": f"Something went wrong while checking. You can use {tool_name} instead.",
                          "needed": [], "devices": [], "canInstall": False}
            try:
                self._scanned.emit(generation, status)
            except RuntimeError:
                pass

        self._pool.start(_Job(work))
        return True

    @Slot(int, object)
    def _on_scanned(self, generation: int, status) -> None:
        if generation != self._generation:
            return
        self._status = status
        self._checking = False
        self.changed.emit()

    @Slot(result=str)
    def openDriversTool(self) -> str:
        argv = drivers_tool(self._which)
        if argv is None:
            return f"Open {self._tool_name} from your apps."
        try:
            self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        start_new_session=True)
        except OSError:
            return f"Couldn't open {self._tool_name}."
        return f"Opening {self._tool_name}…"
