# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and walks the pages, for
tests/test_navigation.py. Prints one JSON line with what happened.

Usage: python tests/navigation_driver.py <settings folder>
"""

import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QPoint, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {"steps": []}


def drive(app):
    import gc

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PySide6.QtTest import QTest

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        if isinstance(value, tuple):            # some PySide versions: (value, isUndefined)
            value = value[0]
        if expression.hasError():
            report.setdefault("errors", []).append(expression.error().toString())
        return value

    def where():
        return {"depth": ev("stack.depth"), "page": ev("stack.currentItem.objectName")}

    def click(name):
        current = ev("stack.currentItem")
        buttons = [b for b in current.findChildren(QObject, name) if b.property("visible")] if current else []
        if not buttons:
            report.setdefault("errors", []).append(f"no {name} on {where()['page']}")
            return
        button = buttons[0]
        centre = button.mapToScene(button.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))

    def alt_left():
        QTest.keyClick(window, Qt.Key_Left, Qt.AltModifier)

    def escape():
        QTest.keyClick(window, Qt.Key_Escape)

    def step(label, action=None):
        def run():
            if action:
                action()
            report["steps"].append([label, where()])
        return run

    window.requestActivate()
    plan = [
        step("start"),
        # Home -> Devices -> Drives (Storage Settings) -> My Files (Drives' Open)
        step("devices", lambda: ev("stack.push(devicesComponent)")),
        step("drives", lambda: ev("stack.push(stack.currentItem.drivesPage)")),
        step("my files", lambda: ev("stack.push(stack.currentItem.myFilesPage)")),
        step("home button on My Files", lambda: click("homeButton")),
        # Drives' Back goes one page; its Home goes all the way.
        step("devices again", lambda: ev("stack.push(devicesComponent)")),
        step("drives again", lambda: ev("stack.push(stack.currentItem.drivesPage)")),
        step("back button on Drives", lambda: click("backButton")),
        step("drives a third time", lambda: ev("stack.push(stack.currentItem.drivesPage)")),
        step("home button on Drives", lambda: click("homeButton")),
        # Alt+Left: back one page at a time; nothing on Home.
        step("alt: devices", lambda: ev("stack.push(devicesComponent)")),
        step("alt: drives", lambda: ev("stack.push(stack.currentItem.drivesPage)")),
        step("alt+left once", alt_left),
        step("alt+left twice", alt_left),
        step("alt+left on Home", alt_left),
        # Not while a dialog or a menu is open.
        step("alt: devices 2", lambda: ev("stack.push(devicesComponent)")),
        step("alt: drives 2", lambda: ev("stack.push(stack.currentItem.drivesPage)")),
        step("open rename dialog", lambda: ev(
            'stack.currentItem.askRename({title: "Test", label: "Test", renamePart: "", fsType: "ext4"}, null)')),
        step("alt+left in dialog", alt_left),
        step("close dialog", escape),
        step("open drive menu", lambda: ev(
            'stack.currentItem.showMenu({title: "Test", canOpen: false, canRemove: false, canFormat: false,'
            ' renamePart: "", system: true}, null, stack.currentItem, 100, 100)')),
        step("alt+left in menu", alt_left),
        step("close menu", escape),
        step("alt+left after closing", alt_left),
        step("home after alt", lambda: click("homeButton")),
        # Applications -> Install apps -> an app's details -> Home.
        step("install: applications", lambda: ev("stack.push(applicationsComponent)")),
        step("install: install apps", lambda: click("installAppsButton")),
        step("install: details", lambda: ev("stack.push(appDetailsComponent, {appId: \"\"})")),
        step("install: back", lambda: click("backButton")),
        step("install: details again", lambda: ev("stack.push(appDetailsComponent, {appId: \"\"})")),
        step("install: home", lambda: click("homeButton")),
        # Every other page with "← Home", one page deep.
    ]
    for component in ("applicationsComponent", "helpComponent", "settingsComponent",
                      "healthComponent", "devicesComponent", "myFilesComponent"):
        plan.append(step(f"open {component}", lambda c=component: ev(f"stack.push({c})")))
        plan.append(step(f"home from {component}", lambda: click("homeButton")))

    def finish():
        print("NAVIGATION " + json.dumps(report), flush=True)
        app.quit()

    # One step at a time: each starts the next once it's done (a mouse click
    # runs Qt's event loop briefly, so timers set up in advance could overtake it).
    def run(index):
        if index == len(plan):
            finish()
            return
        plan[index]()
        QTimer.singleShot(700, lambda: run(index + 1))

    QTimer.singleShot(2500, lambda: run(0))


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
