# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_printer_fix_window.py:
Home search "printer not working" -> Fix my printer -> the approval card for
setting a printer up again (0.6.17). CUPS is pretend (a Canon D570 after
an update lost its queue) and the fix commands are only recorded: nothing on
this computer is checked or changed.
Prints one JSON line. Usage: python tests/printer_fix_driver.py <settings> [shots]
"""

import gc
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QMetaObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}, "ran": []}


def pretend_scan():
    from horizon.system import printer_check as pc
    from tests.test_printer_check import LOST, Cups, usb_tree

    folder = Path(tempfile.mkdtemp())
    return pc.scan(run=Cups(**LOST).run, which=lambda name: f"/usr/bin/{name}",
                   usb_root=usb_tree(folder), in_admin_group=lambda: True)


def needs_driver_scan():
    from horizon.system import printer_check as pc
    from tests.test_printer_check import EMPTY, CupsWithDpkg, usb_printer

    folder = Path(tempfile.mkdtemp())
    return pc.scan(run=CupsWithDpkg(**EMPTY).run, which=lambda name: f"/usr/bin/{name}",
                   usb_root=usb_printer(folder, "03f0", "HP", "LaserJet 1020"), in_admin_group=lambda: True)


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    printers = engine.rootContext().contextProperty("printerService")
    printers.scan_fn = pretend_scan
    printers._which = lambda name: f"/usr/bin/{name}"
    printers._run = lambda argv, timeout=120: (report["ran"].append(argv), (0, ""))[1]

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

    def items(root=None):
        todo, found = [root or window.contentItem()], []
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found

    def visible(item):
        while item is not None:
            if not item.property("visible"):
                return False
            item = item.parentItem()
        return True

    def button(text, root=None):
        return next((o for o in items(root) if o.property("text") == text and visible(o)
                     and o.metaObject().indexOfSignal("clicked()") >= 0), None)

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name))

    def ask():
        assistant.ask("printer not working")
        QTimer.singleShot(1500, answered)

    def answered():
        answer = assistant.property("answer") or {}
        fix = button("Fix my printer")
        report["steps"]["home"] = {"intent": answer.get("intentId"), "button": fix is not None,
                                   "settings_button": button("Open Printers settings") is not None}
        shot("home-printer-not-working.png")
        if fix is None:
            return finish()
        QMetaObject.invokeMethod(fix, "clicked")
        QTimer.singleShot(1500, page)

    def page():
        cards = [o.objectName() for o in items() if o.objectName().startswith("printerFinding_") and visible(o)]
        setup = next((o for o in items() if o.objectName() == "printerFix_setup_driverless" and visible(o)), None)
        report["steps"]["page"] = {
            "page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
            "cards": cards,
            "setup_button": setup.property("text") if setup else "",
            "ran_before_card": list(report["ran"]),
        }
        shot("fix-my-printer.png")
        if setup is None:
            return finish()
        QMetaObject.invokeMethod(setup, "clicked")
        QTimer.singleShot(800, card)

    def card():
        popup = next((o for o in window.findChildren(object) if o.objectName() == "printerApproval"), None)
        info = popup.property("info") if popup else {}
        info = info.toVariant() if hasattr(info, "toVariant") else info
        report["steps"]["card"] = {
            "opened": bool(popup and popup.property("opened")),
            "title": (info or {}).get("title", ""),
            "risk": (info or {}).get("riskText", ""),
            "ran_before_approve": list(report["ran"]),
        }
        shot("fix-my-printer-card.png")
        approve = button("Approve", popup.property("contentItem")) if popup else None
        if approve is None:
            return finish()
        QMetaObject.invokeMethod(approve, "clicked")
        QTimer.singleShot(1500, done)

    def done():
        result = next((o for o in items() if o.objectName() == "printerLastResult"), None)
        report["steps"]["done"] = {"ran": list(report["ran"]),
                                   "message": result.property("text") if result else ""}
        shot("fix-my-printer-done.png")
        # A different maker that needs its own driver: the install button.
        printers.scan_fn = needs_driver_scan
        printers.check()
        QTimer.singleShot(1500, driver)

    def driver():
        install = next((o for o in items() if o.objectName() == "printerInstallDriver" and visible(o)), None)
        chip = next((o for o in items(install) if o.objectName() == "toolInstallButton"), None) if install else None
        report["steps"]["driver"] = {
            "cards": [o.objectName() for o in items() if o.objectName().startswith("printerFinding_") and visible(o)],
            "package": install.property("packageName") if install else "",
            "button": chip.property("text") if chip else "",
        }
        shot("fix-my-printer-needs-driver.png")
        finish()

    def finish():
        print(json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, ask)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
