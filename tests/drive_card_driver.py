"""Runs the real Everstead window off-screen for tests/test_drive_help.py, with a
pretend UDisks2 that has one USB stick (0.6.34): Home's "format usb" card, then
Format… on it must open the Drives page and its Format window. Also "eject usb"
while something uses the stick. Prints one JSON line.
Usage: python tests/drive_card_driver.py <settings> <busy: 0|1>
"""

import gc
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QMetaObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
BUSY = sys.argv[2] == "1"
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()

# A pretend UDisks2: this PC's usual drives plus one USB stick.
import horizon.drive_service as drive_service  # noqa: E402
from horizon.system import storage  # noqa: E402
from horizon.system import udisks as u  # noqa: E402
from tests.test_drives import ServiceBus, usb_stick, zorin_pc  # noqa: E402


class PretendUDisks(ServiceBus):
    def __init__(self):
        machine = zorin_pc()
        _, part = usb_stick(machine)
        # Opened in this computer's own media folder, like a real stick.
        machine.objects[part][u.FILESYSTEM]["MountPoints"] = [f"{storage.mount_bases()[0]}/SANDISK"]
        super().__init__(machine)


drive_service.UDisksBus = PretendUDisks
# The stick's folder doesn't exist here; say who's "using" it.
storage.processes_using = (lambda point, uid=None, proc_root=None:
                           [(4242, "bash", "")] if BUSY else [])

original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    drives = engine.rootContext().contextProperty("driveService")

    def items():
        todo, found = [window.contentItem()], []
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

    def named(name):
        return next((o for o in items() if o.objectName() == name and visible(o)), None)

    def text(name):
        found = named(name)
        return found.property("text") if found else None

    ready = []
    drives.formatReady.connect(lambda result: ready.append(dict(result)))

    def run_in(item, code):
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        expression = QQmlExpression(QQmlEngine.contextForObject(item), item, code)
        value = expression.evaluate()
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

    def start():
        if os.environ.get("DIRECT_FORMAT"):
            run_in(window, "stack.push(drivesComponent)")
            return QTimer.singleShot(3000, direct)
        assistant.ask("eject usb" if BUSY else "format usb")
        QTimer.singleShot(3000, listed)

    def direct():
        page = named("drivesPage")
        run_in(page, "askFormat(driveService.cards[driveService.cards.length - 1])")
        QTimer.singleShot(6000, after)

    def listed():
        report["steps"]["intent"] = (assistant.property("answer") or {}).get("intentId")
        report["steps"]["home"] = [d.get("title") for d in (drives.property("homeDrives") or [])]
        report["steps"]["title"] = text("driveHelpTitle")
        button = named("driveHelpEject" if BUSY else "driveHelpFormat")
        report["steps"]["button"] = button.property("text") if button else None
        if button is None:
            return finish()
        QMetaObject.invokeMethod(button, "clicked")
        QTimer.singleShot(6000 if not BUSY else 3500, after)

    def after():
        if BUSY:
            report["steps"]["result"] = text("driveHelpResult")
            report["steps"]["calls"] = [list(c) for c in drives._bus.calls]
        else:
            report["steps"]["page"] = named("drivesPage") is not None
            from PySide6.QtCore import QObject
            dialog = window.findChild(QObject, "formatDialog")
            report["steps"]["dialog"] = bool(dialog and (dialog.property("visible") or dialog.property("opened")))
            report["steps"]["problem"] = next((o.property("text") for o in items()
                                               if o.objectName() == "driveProblemText" and visible(o)), None)
            report["steps"]["contents"] = text("formatContents")
            report["steps"]["ready"] = [{k: r.get(k) for k in ("ok", "message", "busy")} for r in ready]
            report["steps"]["working"] = drives.property("working")
            page = named("drivesPage")
            if page is not None:
                report["steps"]["pageState"] = {k: page.property(k) for k in
                                                ("formatOnOpen", "lookingDrive", "problemText", "problemDrive")}
            notes = engine.rootContext().contextProperty("notificationManager")
            report["steps"]["notes"] = [n.get("message") for n in (notes.property("history") or [])][:3]
        finish()

    def finish():
        print("DRIVECARD " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, start)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
