# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_drivers_window.py:
Home search "nvidia" -> Drivers & firmware -> the driver approval card (0.6.18),
then a firmware update card (0.6.19). ubuntu-drivers and fwupd are pretend (an
NVIDIA card without its driver, a BIOS update waiting) and no card is ever
approved: nothing is installed. Prints one JSON line.
Usage: python tests/drivers_driver.py <settings> [shots]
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
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def pretend_scan():
    from horizon.system import drivers as dr
    from tests.test_drivers import NVIDIA, Tools

    return dr.scan(run=Tools(NVIDIA).run, which=lambda name: f"/usr/bin/{name}")


def pretend_firmware():
    from horizon.system import firmware as fw
    from tests.test_firmware import Fwupd

    return fw.scan(run=Fwupd().run, which=lambda name: f"/usr/bin/{name}")


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    service = engine.rootContext().contextProperty("driversService")
    service.scan_fn = pretend_scan
    engine.rootContext().contextProperty("firmwareService").scan_fn = pretend_firmware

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

    def named(name):
        return next((o for o in items() if o.objectName() == name and visible(o)), None)

    def button(text):
        return next((o for o in items() if o.property("text") == text and visible(o)
                     and o.metaObject().indexOfSignal("clicked()") >= 0), None)

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name))

    def ask():
        assistant.ask("nvidia")
        QTimer.singleShot(1500, answered)

    def answered():
        answer = assistant.property("answer") or {}
        page_button = button("Open Drivers & firmware")
        report["steps"]["home"] = {"intent": answer.get("intentId"), "button": page_button is not None}
        shot("home-nvidia.png")
        if page_button is None:
            return finish()
        QMetaObject.invokeMethod(page_button, "clicked")
        QTimer.singleShot(1800, page)

    def page():
        title, text, install = named("driversTitle"), named("driversText"), named("driversInstall")
        report["steps"]["page"] = {
            "page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
            "title": title.property("text") if title else "",
            "text": text.property("text") if text else "",
            "install": install.property("text") if install else "",
        }
        shot("drivers.png")
        if install is None:
            return finish()
        QMetaObject.invokeMethod(install, "clicked")
        QTimer.singleShot(800, card)

    def card():
        popup = next((o for o in window.findChildren(object) if o.objectName() == "driversApproval"), None)
        info = popup.property("info") if popup else {}
        info = info.toVariant() if hasattr(info, "toVariant") else (info or {})
        report["steps"]["card"] = {"opened": bool(popup and popup.property("opened")),
                                   "title": info.get("title", ""), "what": info.get("whatItDoes", ""),
                                   "notes": info.get("notes", [])}
        shot("drivers-card.png")
        QMetaObject.invokeMethod(popup, "close")
        QTimer.singleShot(500, firmware)

    def firmware():
        title, update = named("firmwareTitle"), named("firmwareUpdate_0")
        report["steps"]["firmware"] = {"title": title.property("text") if title else "",
                                       "button": update.property("text") if update else ""}
        shot("firmware.png")
        if update is None:
            return finish()
        QMetaObject.invokeMethod(update, "clicked")
        QTimer.singleShot(800, firmware_card)

    def firmware_card():
        popup = next((o for o in window.findChildren(object) if o.objectName() == "firmwareApproval"), None)
        info = popup.property("info") if popup else {}
        info = info.toVariant() if hasattr(info, "toVariant") else (info or {})
        report["steps"]["firmwareCard"] = {"opened": bool(popup and popup.property("opened")),
                                           "title": info.get("title", ""), "warnings": info.get("warnings", []),
                                           "operation": info.get("operation", "")}
        shot("firmware-card.png")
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
