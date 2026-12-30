# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen, opens every page, scrolls it to
the bottom and checks that Home and Back are still on screen, not covered and
clickable (0.6.49), for tests/test_scroll_nav.py. Prints one JSON line.

Usage: python tests/scroll_nav_driver.py <settings folder>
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
report: dict = {"pages": {}}
PAGES = ["applicationsComponent", "installAppsComponent", "myFilesComponent", "devicesComponent",
         "drivesComponent", "settingsComponent", "healthComponent", "errorExplainerComponent",
         "trackerShieldComponent", "printerFixComponent", "driversComponent", "sendFileComponent",
         "privacyComponent", "vaultComponent", "helpComponent", "appDetailsComponent"]


def drive(app):
    import gc

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PySide6.QtTest import QTest

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        if isinstance(value, tuple):
            value = value[0]
        if expression.hasError():
            report.setdefault("errors", []).append(code[:60] + ": " + expression.error().toString())
        return value

    window.resize(1100, 700)
    available = [p for p in PAGES if ev(f"typeof {p} !== 'undefined'")]

    def with_button(name, use):
        """Calls use(button) with the page's visible button, while the page is held."""
        page = ev("stack.currentItem")
        for button in (page.findChildren(QObject, name) if page else []):
            try:
                if button.property("visible"):
                    return use(button)
            except RuntimeError:            # a copy already thrown away
                continue
        return None

    def measure(name):
        def use(button):
            rect = button.mapRectToScene(button.boundingRect())
            band = ev("scrolledTopBand.visible ? scrolledTopBand.height * 0.65 : 0") or 0
            band_left = ev("scrolledTopBand.x") or 0
            return {"top": rect.top(), "bottom": rect.bottom(), "height": window.height(),
                    "covered": bool(band and rect.top() < band and rect.right() > band_left),
                    "onScreen": rect.top() >= 0 and rect.bottom() <= window.height()}
        return with_button(name, use)

    plan = [(lambda: report.__setitem__("quit", {
        "visible": bool(ev("quitButton.visible")), "text": ev("quitButton.text"),
        "calls": "root.quitHorizon()" in open("qml/Main.qml", encoding="utf-8").read()}), 50)]
    for page in available:
        def open_page(p=page):
            ev("stack.pop(null)")
            ev(f"stack.push({p})")

        def scroll(p=page):
            ev("if (root.pageFlickable) root.pageFlickable.contentY = Math.max(root.pageFlickable.originY,"
               " root.pageFlickable.originY + root.pageFlickable.contentHeight - root.pageFlickable.height)")

        def look(p=page):
            shots = os.environ.get("SCROLLNAV_SHOTS", "")
            if shots:
                window.grabWindow().save(os.path.join(shots, p + ".png"))
            report["pages"][p] = {"scrolls": bool(ev("root.pageScrolls")),
                                  "scrolledDown": bool(ev("root.pageScrolledDown")),
                                  "home": measure("homeButton"), "back": measure("backButton"),
                                  "menuButton": bool(ev("scrollMenuButton.visible"))}

        def click_home(p=page):
            def use(button):
                centre = button.mapToScene(button.boundingRect().center()).toPoint()
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))
            with_button("homeButton", use)

        def after(p=page):
            report["pages"][p]["homeWorked"] = ev("stack.depth") == 1

        plan += [(open_page, 900), (scroll, 500), (look, 50), (click_home, 500), (after, 50)]

    def finish():
        print("SCROLLNAV " + json.dumps(report), flush=True)
        app.quit()

    def run(index):
        if index == len(plan):
            finish()
            return
        action, wait = plan[index]
        action()
        QTimer.singleShot(wait, lambda: run(index + 1))

    QTimer.singleShot(2500, lambda: run(0))


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
