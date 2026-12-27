# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_newcomer_fixes.py
(0.6.38). A pretend UDisks2 with one USB stick that a Terminal is using, and a
pretend GNOME keyboard setting (nothing real is changed):
1. Settings → Keyboard offers "Make Ctrl+Alt+Del open the close-an-app list…".
2. Home's frozen-app answer shows the Ctrl+Alt+Del tip and its button.
3. Devices → Storage's Safely remove opens Drives and runs its checks on the
   stick, which refuse because it's in use (nothing is sent to the drive).
Prints one JSON line. Usage: python tests/newcomer_driver.py <settings> <stick folder>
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
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()

import horizon.drive_service as drive_service  # noqa: E402
from horizon.system import ctrl_alt_del  # noqa: E402
from horizon.system import storage  # noqa: E402
from horizon.system import udisks as u  # noqa: E402
from tests.test_drives import ServiceBus, usb_stick, zorin_pc  # noqa: E402


# The stick's folder is a real folder, and a real program has it as its working
# folder (like a Terminal after cd), so Everstead's real in-use check must find it
# (0.6.39: the Storage button with a busy stick).
import subprocess  # noqa: E402

STICK = sys.argv[2]
os.makedirs(STICK, exist_ok=True)
SLEEPER = subprocess.Popen(["sleep", "300"], cwd=STICK)


class PretendUDisks(ServiceBus):
    def __init__(self):
        machine = zorin_pc()
        _, part = usb_stick(machine)
        machine.objects[part][u.FILESYSTEM]["MountPoints"] = [STICK]
        super().__init__(machine)


drive_service.UDisksBus = PretendUDisks

# Devices → Storage lists the same stick (lsblk's view of it).
import horizon.device_discovery as device_discovery  # noqa: E402

device_discovery.DeviceDiscovery._storage = lambda self: [
    {"name": "SanDisk Ultra", "description": "64G · USB", "status": "In use", "kind": "storage",
     "removable": True, "device": "sdc"}]


class PretendShortcut:
    def status(self):
        return ctrl_alt_del.Status(True, False, before="open the Log Out window")


ctrl_alt_del.CtrlAltDel = lambda *a, **k: PretendShortcut()

original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    drives = engine.rootContext().contextProperty("driveService")
    removed = []
    drives.removeFinished.connect(lambda result: removed.append(dict(result)))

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

    def run_in(item, code):
        expression = QQmlExpression(QQmlEngine.contextForObject(item), item, code)
        value = expression.evaluate()
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

    def settings():
        run_in(window, "stack.push(settingsComponent)")
        QTimer.singleShot(2000, settings_read)

    def settings_read():
        report["steps"]["settings status"] = text("ctrlAltDelStatus")
        button = named("ctrlAltDelOn")
        report["steps"]["settings button"] = button.property("text") if button else None
        report["steps"]["settings undo shown"] = named("ctrlAltDelOff") is not None
        run_in(window, "Navigation.goHome(stack)")
        assistant.ask("close a frozen app")
        QTimer.singleShot(2500, home_read)

    def home_read():
        report["steps"]["intent"] = (assistant.property("answer") or {}).get("intentId")
        report["steps"]["tip"] = text("ctrlAltDelTip")
        report["steps"]["offered"] = list(assistant.property("offeredActions") or [])
        run_in(window, "stack.push(devicesComponent)")
        drives.refresh()
        QTimer.singleShot(3000, devices)

    def devices():
        page = named("devicesPage")
        card = next((c for c in (drives.property("cards") or []) if c.get("canRemove")), {})
        report["steps"]["stick device"] = card.get("device")
        if page is None or not card:
            return finish()
        button = named("deviceSafelyRemove")
        report["steps"]["storage button"] = button.property("text") if button else None
        if button is None:
            return finish()
        QMetaObject.invokeMethod(button, "clicked")
        QTimer.singleShot(5000, after)

    def after():
        report["steps"]["drives page"] = named("drivesPage") is not None
        report["steps"]["removed"] = [r.get("message") for r in removed]
        report["steps"]["bus calls"] = [list(c) for c in drives._bus.calls]
        finish()

    def finish():
        SLEEPER.kill()
        print("NEWCOMER " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, settings)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
