# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_send_file_window.py:
Home "send a big file" -> Send a big file -> both choices -> "Get LocalSend…"
opens Install apps (0.6.20). Nothing is installed or sent. The app list is
pretend: nothing installed except Zorin Connect. Prints one JSON line.
Usage: python tests/send_file_driver.py <settings> [shots]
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


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    service = engine.rootContext().contextProperty("sendFileService")
    # The app list names apps without ".desktop" (the 0.6.20 retest bug).
    service._known = lambda: ["zorin-connect"]
    service._dirs = lambda: []
    service._paired = lambda app: False
    service._firewall = lambda: True
    service._vpn = lambda: True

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

    def text_of(name):
        item = named(name)
        return item.property("text") if item else None

    def button(text):
        return next((o for o in items() if o.property("text") == text and visible(o)
                     and o.metaObject().indexOfSignal("clicked()") >= 0), None)

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name))

    def vague():
        assistant.ask("move video")
        QTimer.singleShot(1500, choices)

    def choices():
        answer = assistant.property("answer") or {}
        labels = [c.get("label") for c in answer.get("choices") or []]
        report["steps"]["vague"] = {"intent": answer.get("intentId"), "answer": answer.get("answer"),
                                    "labels": labels,
                                    "buttons": [button(label) is not None for label in labels]}
        send = button("Send it to another device or person")
        if send is None:
            return finish()
        # A real double click with the mouse, as a person might: the page must
        # still open at its question (0.6.24 retest: it opened on "same Wi-Fi").
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        centre = send.mapToScene(send.boundingRect().center()).toPoint()
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))
        QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))
        QTimer.singleShot(150, early)

    def early():
        # A quick extra click on "Here, on the same Wi-Fi" right after the page opens.
        near = named("sendNear")
        if near is not None:
            from PySide6.QtCore import QPoint, Qt
            from PySide6.QtTest import QTest
            centre = near.mapToScene(near.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))
        QTimer.singleShot(1000, chosen)

    def chosen():
        report["steps"]["chosen"] = {"page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
                                     "where": ev("stack.currentItem && stack.currentItem.where !== undefined "
                                                 "? stack.currentItem.where : 'none'"),
                                     "depth": ev("stack.depth")}
        ev("stack.pop()")
        QTimer.singleShot(800, ask)

    def ask():
        assistant.ask("send a big file")
        QTimer.singleShot(1500, answered)

    def answered():
        answer = assistant.property("answer") or {}
        page_button = button("Open Send a big file")
        report["steps"]["home"] = {"intent": answer.get("intentId"), "button": page_button is not None}
        if page_button is None:
            return finish()
        QMetaObject.invokeMethod(page_button, "clicked")
        QTimer.singleShot(1200, page)

    def page():
        report["steps"]["page"] = {"page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
                                   "near": named("sendNearCard") is not None,
                                   "far": named("sendFarCard") is not None}
        shot("send-question.png")
        QMetaObject.invokeMethod(named("sendFar"), "clicked")
        QTimer.singleShot(400, far)

    def far():
        report["steps"]["far"] = {"warp": text_of("sendWarp"), "internet": text_of("sendWarpInternet"),
                                  "restart": text_of("sendWarpRestart"), "near": named("sendNearCard") is not None}
        shot("send-far.png")
        QMetaObject.invokeMethod(named("sendNear"), "clicked")
        QTimer.singleShot(400, near)

    def near():
        report["steps"]["near"] = {"localsend": text_of("sendLocalSend"), "phone": text_of("sendPhoneLink"),
                                   "phoneText": (text_of("sendPhoneText") or "")[:60],
                                   "firewall": named("sendFirewall") is not None,
                                   "vpn": named("sendVpn") is not None,
                                   "fallback": text_of("sendLocalSendFallback"),
                                   "far": named("sendFarCard") is not None}
        shot("send-near.png")
        QMetaObject.invokeMethod(named("sendLocalSend"), "clicked")
        QTimer.singleShot(1200, install)

    def install():
        report["steps"]["install"] = {
            "page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
            "search": ev("stack.currentItem && stack.currentItem.initialSearch !== undefined "
                         "? stack.currentItem.initialSearch : ''"),
        }
        # LocalSend gets installed; going back shows "Open LocalSend".
        service._known = lambda: ["zorin-connect", "org.localsend.localsend_app"]
        ev("stack.pop()")
        QTimer.singleShot(1200, back)

    def back():
        report["steps"]["back"] = {"page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
                                   "localsend": text_of("sendLocalSend")}
        shot("send-back.png")
        finish()

    def finish():
        print(json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, vague)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
