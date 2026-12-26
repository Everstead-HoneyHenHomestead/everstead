# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix my printer (Dec 26, 0.6.17): runs the check in the background and
the fixes the person approves.

The check is horizon/system/printer_check.py (read-only). A fix is always for
one of the check's own findings, picked by its number in the list: printer
names and addresses only ever come from CUPS's own lists, never from text on
the screen. Each fix shows an approval card first and goes in History.

The fixes use CUPS's own tools as the person, which CUPS allows for members of
the "lpadmin" group (on Ubuntu-family systems, everyone who can approve admin
changes). Without that, the card says an administrator is needed and offers
Printers settings. Starting a stopped print service is the one admin step: it
goes through Everstead's root helper (action "start_print_service").
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon.actions.history import ActionHistory
from horizon.system import printer_check

FIX_TIMEOUT = 120
TEST_PAGE = Path("/usr/share/cups/data/testprint")


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


def default_run(argv: list, timeout: int = FIX_TIMEOUT) -> tuple[int, str]:
    env = dict(os.environ)
    env["LANG"] = env["LC_ALL"] = "C"
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, "It took too long to answer."
    except OSError as error:
        return 1, str(error)
    return done.returncode, (done.stdout + done.stderr).strip()


def plan_commands(fix: str, name: str, uri: str, which: Callable = shutil.which,
                  test_page: Path = TEST_PAGE) -> Optional[list]:
    """The exact commands for a fix, or None if it can't be done here."""
    if not printer_check.valid_name(name):
        return None

    def tool(command):
        return which(command)

    if fix == "resume":
        enable, accept = tool("cupsenable"), tool("cupsaccept")
        return [[enable, name], [accept, name]] if enable and accept else None
    if fix == "clear_jobs":
        cancel = tool("cancel")
        return [[cancel, "-a", name]] if cancel else None
    if fix == "setup_driverless":
        lpadmin, lpoptions = tool("lpadmin"), tool("lpoptions")
        if not (lpadmin and lpoptions and printer_check.valid_uri(uri)):
            return None
        return [[lpadmin, "-p", name, "-E", "-v", uri, "-m", "everywhere"], [lpoptions, "-d", name]]
    if fix == "set_default":
        lpoptions = tool("lpoptions")
        return [[lpoptions, "-d", name]] if lpoptions else None
    if fix == "test_page":
        lp = tool("lp")
        if not lp:
            return None
        return [[lp, "-d", name, "-t", "Everstead test page", str(test_page)]] if test_page.exists() \
            else [[lp, "-d", name, "-t", "Everstead test page", "{text}"]]
    return None


CARDS = {
    "resume": ("low", "Switch {label} back on",
               "Lets {label} print again and accept new print jobs.",
               "Nothing to undo. You can pause it again in Printers settings.", "A few seconds"),
    "clear_jobs": ("low", "Clear the waiting print jobs",
                   "Cancels every print job waiting for {label}, so the printer can start fresh. "
                   "You'll need to print those documents again.",
                   "Cancelled print jobs can't be brought back: print the documents again.", "A few seconds"),
    "setup_driverless": ("medium", "Set up {label} without a separate driver",
                         "Sets up {label} again using the way of printing built into the printer itself "
                         "(no separate driver needed), and makes it your main printer.",
                         "If it doesn't print well, remove it in Printers settings and add it again there.",
                         "Up to a minute"),
    "set_default": ("low", "Make {label} your main printer",
                    "Apps will print to {label} unless you choose another printer.",
                    "Choose another main printer in Printers settings at any time.", "A few seconds"),
}


class PrinterService(QObject):
    """For QML: ``printerService``."""

    changed = Signal()
    fixFinished = Signal("QVariant", arguments=["result"])
    _scanned = Signal(int, object)
    _fixed = Signal(object)

    def __init__(self, scan: Callable = printer_check.scan, run: Callable = default_run,
                 which: Callable = shutil.which, history: Optional[ActionHistory] = None,
                 pool: Optional[QThreadPool] = None, parent=None):
        super().__init__(parent)
        self.scan_fn = scan
        self._run = run
        self._which = which
        self._history = history or ActionHistory()
        self._pool = pool or QThreadPool.globalInstance()
        self._report: Optional[printer_check.Report] = None
        self._findings: list = []
        self._checking = False
        self._fixing = False
        self._generation = 0
        self._pending: Optional[printer_check.Finding] = None
        self._lock = threading.Lock()
        self._scanned.connect(self._on_scanned)
        self._fixed.connect(self._on_fixed)

    # -- properties ----------------------------------------------------------

    def _get_findings(self):
        return [finding.as_dict() for finding in self._findings]

    findings = Property("QVariantList", _get_findings, notify=changed)

    def _get_checking(self):
        return self._checking

    checking = Property(bool, _get_checking, notify=changed)

    def _get_fixing(self):
        return self._fixing

    fixing = Property(bool, _get_fixing, notify=changed)

    def _get_checked(self):
        return self._report is not None

    checked = Property(bool, _get_checked, notify=changed)

    def _get_printers(self):
        """The printers set up, in plain words, for the page's list."""
        if self._report is None:
            return []
        rows = []
        for queue in self._report.queues:
            how = {"usb": "Plugged in by USB", "usb-driverless": "Plugged in by USB, no driver needed",
                   "automatic": "Added by your system by itself", "network": "On your network"}.get(queue.kind, "")
            state = ("Paused" if not (queue.enabled and queue.accepting)
                     else "Driver not working" if queue.driver_broken else "Ready")
            rows.append({"name": queue.name, "label": queue.label, "how": how, "state": state,
                         "main": queue.default})
        return rows

    printers = Property("QVariantList", _get_printers, notify=changed)

    # -- checking ------------------------------------------------------------

    @Slot(result=bool)
    def check(self) -> bool:
        """Run the check in the background (up to ~20 seconds)."""
        if self._fixing:
            return False
        self._generation += 1
        generation = self._generation
        self._checking = True
        self.changed.emit()
        scan = self.scan_fn

        def work():
            try:
                report = scan()
            except Exception:  # never leave the page spinning
                report = printer_check.Report(tools=False, running=False)
            try:
                self._scanned.emit(generation, report)
            except RuntimeError:
                pass   # Everstead is closing

        self._pool.start(_Job(work))
        return True

    @Slot(int, object)
    def _on_scanned(self, generation: int, report) -> None:
        if generation != self._generation:
            return
        self._report = report
        self._findings = printer_check.diagnose(report)
        self._checking = False
        self.changed.emit()

    # -- fixing --------------------------------------------------------------

    def _finding(self, index: int) -> Optional[printer_check.Finding]:
        if 0 <= index < len(self._findings):
            return self._findings[index]
        return None

    @Slot(int, result="QVariant")
    def prepareFix(self, index: int):
        """The approval card for finding ``index`` (or {} if there's nothing to approve)."""
        finding = self._finding(index)
        if finding is None or finding.fix not in CARDS:
            self._pending = None
            return {}
        risk, title, what, undo, time_text = CARDS[finding.fix]
        label = printer_check.friendly_name(finding.printer)
        if finding.fix in ("setup_driverless",) and finding.title:
            label = finding.fix_label.removeprefix("Set up ").strip() or label
        commands = plan_commands(finding.fix, finding.printer, finding.uri, self._which)
        info = {
            "id": "printer_" + finding.fix,
            "title": title.format(label=label),
            "whatItDoes": what.format(label=label),
            "risk": risk,
            "riskText": "Low risk" if risk == "low" else "Medium risk",
            "undoHint": undo,
            "estimatedTime": time_text,
            "operation": "\n".join(" ".join(_shown(part) for part in command) for command in commands or []),
            "notes": [],
            "canApprove": True,
        }
        if commands is None:
            info["canApprove"] = False
            info["warnings"] = ["A printing tool this needs isn't installed, so Everstead can't do this here. "
                                "Use Printers settings instead."]
        elif self._report is not None and not self._report.can_change:
            info["canApprove"] = False
            info["warnings"] = ["Changing printers needs an administrator account. Ask the person who looks "
                                "after this computer, or use Printers settings."]
        if finding.fix == "setup_driverless":
            info["notes"] = ["Make sure the printer is switched on"]
        self._pending = finding if info["canApprove"] else None
        return info

    @Slot(str, result=bool)
    def approveFix(self, card_id: str) -> bool:
        """Run the fix whose card was just approved (only that one)."""
        finding = self._pending
        self._pending = None
        if finding is None or card_id != "printer_" + finding.fix or self._fixing:
            return False
        commands = plan_commands(finding.fix, finding.printer, finding.uri, self._which)
        if not commands:
            return False
        self._fixing = True
        self.changed.emit()
        run, history = self._run, self._history
        title = CARDS[finding.fix][1].format(label=printer_check.friendly_name(finding.printer))

        def work():
            output, ok = "", True
            for command in commands:
                code, output = run(command)
                if code != 0:
                    ok = False
                    break
            message = _result_message(finding, ok)
            history.record("printer_" + finding.fix, title, "done" if ok else "failed", message)
            try:
                self._fixed.emit({"ok": ok, "message": message, "details": output[-1500:] if not ok else "",
                                  "fix": finding.fix})
            except RuntimeError:
                pass

        self._pool.start(_Job(work))
        return True

    @Slot(str)
    def cancelFix(self, card_id: str) -> None:
        if self._pending is not None and card_id == "printer_" + self._pending.fix:
            self._pending = None

    @Slot(object)
    def _on_fixed(self, result) -> None:
        self._fixing = False
        self.changed.emit()
        self.fixFinished.emit(result)
        self.check()

    @Slot(int, result=str)
    def printTestPage(self, index: int) -> str:
        """Send a test page to the printer of finding ``index`` (its own button: no card)."""
        finding = self._finding(index)
        if finding is None or finding.fix != "test_page":
            return "Choose Check again first."
        commands = plan_commands("test_page", finding.printer, "", self._which)
        if not commands:
            return "Printing isn't available on this computer."
        command = commands[0]
        cleanup = None
        if command[-1] == "{text}":
            handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
            handle.write("Everstead test page\n\nIf you can read this, your printer works.\n")
            handle.close()
            cleanup = handle.name
            command = command[:-1] + [handle.name]
        code, _output = self._run(command, 30)
        if cleanup:
            try:
                os.unlink(cleanup)
            except OSError:
                pass
        label = printer_check.friendly_name(finding.printer)
        return f"Test page sent to {label}." if code == 0 else f"Couldn't send a test page to {label}."


def _shown(part: str) -> str:
    return f"'{part}'" if any(ch in part for ch in " ()") else part


def _result_message(finding: printer_check.Finding, ok: bool) -> str:
    label = printer_check.friendly_name(finding.printer)
    if finding.fix == "resume":
        return f"{label} is switched back on." if ok else f"Couldn't switch {label} back on."
    if finding.fix == "clear_jobs":
        return "The waiting print jobs were cleared. Print your document again." if ok \
            else "Couldn't clear the waiting print jobs."
    if finding.fix == "setup_driverless":
        return (f"{label} is set up and is now your main printer. Print a test page to check it." if ok
                else f"Couldn't set up {label}. Check it's switched on and plugged in, then try again.")
    if finding.fix == "set_default":
        return f"{label} is now your main printer." if ok else f"Couldn't make {label} your main printer."
    return "Done." if ok else "That didn't work."
