# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen at its smallest size, for
tests/test_scroll_menu.py (Dec 26, 0.6.20): the round button at the
bottom right of pages that scroll, its menu (Back to top, Back, Home), the
keys (Home, Alt+Home), and that it never sits over the page.
Prints one JSON line. Usage: python tests/scroll_menu_driver.py <settings> [shots]
"""

import gc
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

welcome_already_done(windowed=True)
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}, "pages": {}}
PAGES = ["settingsComponent", "healthComponent", "helpComponent", "privacyComponent", "driversComponent",
         "sendFileComponent", "devicesComponent", "errorExplainerComponent", "installAppsComponent",
         "applicationsComponent", "printerFixComponent", "trackerShieldComponent"]


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PySide6.QtTest import QTest

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(code[:60] + ": " + expression.error().toString())
        return value

    def button():
        return window.findChild(QObject, "scrollMenuButton")

    def menu_item(name):
        return window.findChild(QObject, name)

    def click(item):
        centre = item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))

    def state():
        b = button()
        top = b.mapToScene(b.boundingRect().topLeft())
        return {
            "page": ev("stack.currentItem.objectName"),
            "depth": ev("stack.depth"),
            "scrolls": ev("root.pageScrolls"),
            "button": bool(b.property("visible")),
            "padding": ev("stack.currentItem.bottomPadding"),
            # The page's own area ends above the button: nothing of the page under it.
            "clear": ev("stack.currentItem.contentItem.mapToItem(null, 0, "
                        "stack.currentItem.contentItem.height).y") <= top.y() + 0.5,
            "inWindow": top.y() + b.property("height") <= window.height() and top.x() >= 0,
        }

    def scroll(where):
        ev("root.pageFlickable.contentY = " + ("root.pageFlickable.originY + root.pageFlickable.contentHeight"
                                               " - root.pageFlickable.height" if where == "bottom"
                                               else "root.pageFlickable.originY + 200"))

    steps = []

    def later(ms, fn):
        steps.append((ms, fn))

    def run_steps():
        if not steps:
            print(json.dumps(report), flush=True)
            app.quit()
            return
        ms, fn = steps.pop(0)
        try:
            fn()
        except Exception as error:                      # noqa: BLE001
            report["errors"].append(repr(error))
        QTimer.singleShot(ms, run_steps)

    window.setWidth(int(window.property("minimumWidth")))
    window.setHeight(int(window.property("minimumHeight")))
    window.requestActivate()

    # Settings: hidden at the top; shown once scrolled; the menu; Back to top.
    later(900, lambda: ev("stack.push(settingsComponent)"))
    later(200, lambda: report["steps"].__setitem__("at top", state()))
    later(300, lambda: scroll("middle"))
    later(200, lambda: report["steps"].__setitem__("scrolled", state()))
    later(10, lambda: SHOTS and window.grabWindow().save(os.path.join(SHOTS, "scroll-button.png")))
    later(400, lambda: click(button()))

    def menu_open():
        items = [menu_item(n) for n in ("scrollMenuTop", "scrollMenuBack", "scrollMenuHome")]
        report["steps"]["menu"] = {"open": bool(menu_item("scrollMenu").property("visible")),
                                   "items": [[i.property("text"), bool(i.property("visible")), i.property("height")]
                                             for i in items]}
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, "scroll-menu.png"))
        click(items[0])
    later(600, menu_open)
    later(200, lambda: report["steps"].__setitem__("after back to top", state()))
    # Home key: top of the page.
    later(300, lambda: scroll("middle"))
    later(300, lambda: QTest.keyClick(window, Qt.Key_Home))
    later(200, lambda: report["steps"].__setitem__("after Home key", state()))
    # Menu: Back (Settings -> Home).
    later(300, lambda: scroll("middle"))
    later(300, lambda: click(button()))
    later(500, lambda: click(menu_item("scrollMenuBack")))
    later(200, lambda: report["steps"].__setitem__("after menu Back", state()))
    # Menu: Home from three pages deep.
    later(700, lambda: ev("stack.push(devicesComponent)"))
    later(700, lambda: ev("stack.push(helpComponent)"))
    later(300, lambda: scroll("middle"))
    later(200, lambda: report["steps"].__setitem__("three deep, scrolled", state()))
    later(300, lambda: click(button()))
    later(500, lambda: click(menu_item("scrollMenuHome")))
    later(200, lambda: report["steps"].__setitem__("after menu Home", state()))
    # Move the mouse off the pages' buttons: a tooltip closing under it counts as
    # "a popup just closed", when keys are ignored for a moment (as for Alt+Left).
    later(10, lambda: QTest.mouseMove(window, QPoint(5, window.height() - 5)))
    # Alt+Home.
    later(700, lambda: ev("stack.push(devicesComponent)"))
    later(700, lambda: ev("stack.push(settingsComponent)"))
    later(1200, lambda: QTest.keyClick(window, Qt.Key_Home, Qt.AltModifier))
    later(300, lambda: report["steps"].__setitem__("after Alt+Home", state()))
    # Typing in a search box: Home stays in the box (start of the line); Alt+Home still goes Home.
    later(900, lambda: ev("stack.push(installAppsComponent)"))
    later(400, lambda: [QTest.keyClick(window, getattr(Qt, "Key_" + c.upper()), Qt.NoModifier) for c in "zzq"])
    later(300, lambda: QTest.keyClick(window, Qt.Key_Home))

    def in_box():
        box = window.findChild(QObject, "installSearchField")
        report["steps"]["Home in a search box"] = {"cursor": box.property("cursorPosition"),
                                                   "text": box.property("text"), "depth": ev("stack.depth")}
        QTest.keyClick(window, Qt.Key_Home, Qt.AltModifier)
    later(1200, in_box)
    later(400, lambda: report["steps"].__setitem__("Alt+Home from a search box", state()))
    # Every page, scrolled to the bottom at the smallest size: the button is
    # in the free strip, never over the page.
    for name in PAGES:
        later(900, lambda name=name: ev(f"stack.push({name})"))
        later(1400, lambda: scroll("bottom") if ev("root.pageFlickable !== null") else None)

        def record(name=name):
            report["pages"][name] = state()
            ev("stack.pop(null)")
        later(400, record)

    QTimer.singleShot(2500, run_steps)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
