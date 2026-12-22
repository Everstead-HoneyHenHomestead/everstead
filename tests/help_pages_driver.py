# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen on Help, for tests/test_help_pages.py.

1. Help opened on the Tracker Shield topic shows "Open Tracker Shield" beside
   "Read more", without expanding anything.
2. Clicking it opens the Tracker Shield page, where the on/off switch is.
3. Every topic with a page gets its button; the others don't.

Prints one JSON line. Usage: python tests/help_pages_driver.py <settings folder>
"""

import gc
import json
import os
import runpy
import sys
import tempfile

sys.path.insert(0, os.getcwd())

STATE = os.environ.get("XDG_STATE_HOME", "")
if not STATE or not os.path.realpath(STATE).startswith(os.path.realpath(tempfile.gettempdir())):
    print("HELP " + json.dumps({"errors": ["XDG_STATE_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    steps = report["steps"]

    def items():
        """Every item on screen, by walking the visual tree: items a Repeater
        makes have no QObject parent, so findChildren misses them."""
        found, todo = [], [window.contentItem()]
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found + window.findChildren(QObject)

    def named(name):
        return [o for o in items() if o.objectName() == name]

    def visible(name):
        return [o for o in named(name) if o.property("visible")]

    def ev(code, item):
        expression = QQmlExpression(engine.contextForObject(item), item, code)
        value = expression.evaluate()
        if expression.hasError():
            report["errors"].append(f"{code}: {expression.error().toString()}")
        return value

    def open_help():
        try:
            ev('stack.push(helpComponent, { initialTopic: "Tracker Shield" })', named("homePage")[0])
        except Exception as error:   # noqa: BLE001 - reported, never a hang
            report["errors"].append(repr(error))
        QTimer.singleShot(1500, on_help)

    def on_help():
        buttons = visible("helpTopicOpenPage")
        steps["buttons"] = [b.property("text") for b in buttons]
        steps["read more"] = [b.property("text") for b in visible("helpTopicReadMore")]
        steps["switch before"] = bool(visible("shieldSwitch"))
        shield = [b for b in buttons if b.property("text") == "Open Tracker Shield"]
        if shield:
            ev("clicked()", shield[0])
        QTimer.singleShot(1500, on_shield)

    def on_shield():
        steps["switch after"] = bool(visible("shieldSwitch"))
        steps["state"] = [o.property("text") for o in visible("shieldState")]
        topics = engine.rootContext().contextProperty("assistant").property("helpTopics")
        steps["topic pages"] = {t["title"]: t["pageTitle"] for t in topics}
        print("HELP " + json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, open_help)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
