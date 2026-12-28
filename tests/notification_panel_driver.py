# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_notification_panel.py
(0.6.44): five entries like the tester's (an old warning, four newer long
successes), opens Notification History and reports what's at the top.
Usage: python tests/notification_panel_driver.py <settings>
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
original_exec = QGuiApplication.exec
report: dict = {"errors": []}
LONG = ("Tracker Shield is on. Ads and trackers are blocked for every app on this computer, "
        "and Everstead checks that websites still load.")


def find(item, name):
    todo = [item]
    while todo:
        current = todo.pop()
        if current.objectName() == name:
            return current
        todo.extend(current.childItems())
    return None


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    notifications = engine.rootContext().contextProperty("notificationManager")
    notifications.record("Not done: Make a restore point. You cancelled the password prompt, so nothing "
                         "was changed.", "warning")
    for _ in range(4):
        notifications.record(LONG, "success")
    window.setWidth(1366)
    window.setHeight(768)
    window.setProperty("notificationCenterOpen", True)

    def always_on(bar):
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        if bar is None:
            return None
        value = QQmlExpression(QQmlEngine.contextForObject(bar), bar, "policy === ScrollBar.AlwaysOn").evaluate()
        return bool(value[0] if isinstance(value, tuple) else value)

    def look():
        try:
            listing = find(window.contentItem(), "notificationHistoryList")
            bar = find(window.contentItem(), "notificationHistoryScrollBar")
            count = find(window.contentItem(), "notificationHistoryCount")
            model = notifications.property("historyForView")
            report.update(first=model[0]["type"] if model else None,
                          overflow=bool(listing and listing.property("contentHeight") > listing.property("height")),
                          bar_policy=always_on(bar),
                          bar_visible=bool(bar and bar.property("visible")),
                          count_text=count.property("text") if count else None)
        except Exception as error:          # report, never hang
            report["errors"].append(repr(error))
        print("PANEL " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, look)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
