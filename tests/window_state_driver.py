# SPDX-License-Identifier: GPL-3.0-or-later
"""Starts the real Everstead window off-screen for tests/test_window_state.py and
reports how it opened. Then, by the action given:
  make-windowed     un-maximise it and make it 1000 x 700 (as a person would);
  choose-maximised  Settings -> Appearance -> When Everstead opens: Maximised;
  look              nothing.
Prints one JSON line. Usage: python tests/window_state_driver.py <settings> <action>
"""

import gc
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QMetaObject, QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QWindow  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done(windowed=False)
ACTION = sys.argv[2]
original_exec = QGuiApplication.exec
report: dict = {"errors": []}
NAMES = {QWindow.Visibility.Maximized: "maximised", QWindow.Visibility.Windowed: "windowed",
         QWindow.Visibility.FullScreen: "full screen", QWindow.Visibility.Hidden: "hidden",
         QWindow.Visibility.Minimized: "minimised", QWindow.Visibility.AutomaticVisibility: "automatic"}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    state = engine.rootContext().contextProperty("windowState")

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value[0] if isinstance(value, tuple) else value

    def items():
        todo, found = [window.contentItem()], []
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found

    def opened():
        report["opened"] = NAMES.get(window.visibility(), str(window.visibility()))
        report["width"], report["height"] = window.width(), window.height()
        report["mode"] = state.property("openMode")
        if ACTION == "make-windowed":
            window.showNormal()
            window.resize(1000, 700)
            QTimer.singleShot(1500, settings_page)
        elif ACTION == "choose-maximised":
            settings_page()
        else:
            finish()

    def settings_page():
        ev("stack.push(settingsComponent)")
        QTimer.singleShot(1000, look_settings)

    def look_settings():
        row = [o for o in items() if o.objectName() == "windowOpenRow"]
        buttons = [o for o in (row[0].childItems() if row else []) if o.objectName().startswith("windowOpen_")]
        report["settings_row"] = bool(row) and bool(row[0].property("visible"))
        report["buttons"] = [b.property("text") for b in buttons]
        if ACTION == "choose-maximised":
            chosen = [b for b in buttons if b.objectName() == "windowOpen_maximised"]
            if chosen:
                QMetaObject.invokeMethod(chosen[0], "clicked")
        finish()

    def finish():
        QSettings().sync()
        print(json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, opened)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
