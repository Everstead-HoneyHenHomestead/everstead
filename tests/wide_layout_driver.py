# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_wide_layout.py
(0.6.40): at a given window width, opens each capped page (and a Home answer)
and measures every visible card. Prints one JSON line.
Usage: python tests/wide_layout_driver.py <settings> <width> [shots folder]
"""

import gc
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
WIDTH = int(sys.argv[2])
SHOTS = sys.argv[3] if len(sys.argv) > 3 else ""
PAGES = ["devices", "drives", "settings", "health", "drivers", "printerFix", "privacy", "sendFile",
         "trackerShield", "help"]
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "pages": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    limit = engine.rootContext().contextProperty("horizonTheme").property("contentMaxWidth")
    report["limit"] = limit
    report["page count"] = len(PAGES)

    def run_in(item, code):
        expression = QQmlExpression(QQmlEngine.contextForObject(item), item, code)
        value = expression.evaluate()
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value[0] if isinstance(value, tuple) else value

    def visible(item):
        while item is not None:
            if not item.property("visible") or item.property("opacity") == 0:
                return False
            item = item.parentItem()
        return True

    def measure(name, root):
        # Everything on the page except full-width backgrounds and scroll areas
        # (as wide as the page itself) must fit within the limit.
        cards, widest = [], 0
        page_width = WIDTH if root.objectName() == "homeAnswerPanel" else (root.property("width") or WIDTH)
        todo = [root]
        while todo:
            item = todo.pop()
            todo.extend(item.childItems())
            if item is root or not visible(item):
                continue
            width = item.property("width") or 0
            if width >= page_width - 1:
                continue
            widest = max(widest, width)
            if width > limit + 1:
                cards.append(f"{item.metaObject().className()} {item.objectName()} {round(width)}")
        report["pages"][name] = {"widest card": round(widest), "too wide": cards}
        print("measured", name, file=sys.stderr, flush=True)
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, f"{name}-{WIDTH}.png"))

    def page(index=0):
        if index >= len(PAGES):
            return home()
        name = PAGES[index]
        run_in(window, "Navigation.goHome(stack); stack.push(%sComponent)" % name)
        QTimer.singleShot(1800, lambda: (measure(name, run_in(window, "stack.currentItem")), page(index + 1)))

    def home():
        run_in(window, "Navigation.goHome(stack)")
        assistant.ask("are there updates")
        QTimer.singleShot(3000, home_measure)

    def home_measure():
        # Home itself keeps its full-width tiles; its answer panel is capped.
        todo, panel = [window.contentItem()], None
        while todo and panel is None:
            item = todo.pop()
            if item.objectName() == "homeAnswerPanel":
                panel = item
            todo.extend(item.childItems())
        report["home panel width"] = round(panel.property("width")) if panel else None
        if panel is not None:
            measure("home answer", panel)
        finish()

    def finish():
        print("WIDE " + json.dumps(report, default=str), flush=True)
        app.quit()

    window.setProperty("visibility", 2)        # Windowed
    window.setWidth(WIDTH)
    window.setHeight(1000)
    QTimer.singleShot(2500, page)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
