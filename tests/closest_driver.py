"""Runs the real Everstead window off-screen for tests/test_closest_window.py:
plain-language search with the real model (0.6.26): a sure answer, "Closest
matches" and clicking one, the "didn't understand" list, and About's credit.
Prints one JSON line.  Usage: python tests/closest_driver.py <settings>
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
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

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

    def button(text):
        return next((o for o in items() if o.property("text") == text and visible(o)
                     and o.metaObject().indexOfSignal("clicked()") >= 0), None)

    waited = [0]

    def wait_ready():
        status = assistant.property("closestStatus") or ""
        if "is on" in status or waited[0] > 60:
            report["steps"]["status"] = status
            assistant.setNotUnderstood(True)
            assistant.ask("hard drive making clicking noise")
            return QTimer.singleShot(1500, sure)
        waited[0] += 1
        QTimer.singleShot(500, wait_ready)

    def sure():
        answer = assistant.property("answer") or {}
        report["steps"]["sure"] = {"intent": answer.get("intentId"), "confident": answer.get("confident")}
        assistant.ask("computer weird")
        QTimer.singleShot(1500, close)

    def close():
        answer = assistant.property("answer") or {}
        labels = [c.get("label") for c in answer.get("choices") or []]
        report["steps"]["close"] = {"intent": answer.get("intentId"), "answer": answer.get("answer"),
                                    "labels": labels, "buttons": [button(l) is not None for l in labels]}
        first = button(labels[0]) if labels else None
        if first is None:
            return finish()
        QMetaObject.invokeMethod(first, "clicked")
        QTimer.singleShot(1500, clicked)

    def clicked():
        answer = assistant.property("answer") or {}
        report["steps"]["clicked"] = {"intent": answer.get("intentId"), "question": answer.get("question")}
        assistant.ask("flibbertigibbet wobblegong")
        QTimer.singleShot(1500, not_sure)

    def not_sure():
        answer = assistant.property("answer") or {}
        report["steps"]["not_sure"] = {"confident": answer.get("confident")}
        QTimer.singleShot(500, listed)

    def listed():
        text = assistant.notUnderstoodText()
        report["steps"]["list"] = {"computer weird": "computer weird  (closest matches" in text,
                                   "clicked": "clicked: " in text,
                                   "flibbertigibbet": "flibbertigibbet wobblegong  (not sure)" in text,
                                   "understood kept": "hard drive" in text}
        assistant.ask("make it look like windows")
        QTimer.singleShot(1500, windows_look)

    def windows_look():
        report["steps"]["windows_look"] = {
            "intent": (assistant.property("answer") or {}).get("intentId"),
            "zorin_appearance": button("Open Zorin Appearance") is not None,
            "settings": button("Open Appearance settings") is not None,
            "installed": os.path.exists("/usr/share/applications/zorin-appearance.desktop"),
        }
        assistant.ask("app frozen")
        QTimer.singleShot(1500, close_list)

    def close_list():
        lead = named("appCloseListLead")
        report["steps"]["close_list"] = {
            "intent": (assistant.property("answer") or {}).get("intentId"),
            "lead": lead.property("text") if lead else None,
        }
        assistant.ask("close everstead")
        QTimer.singleShot(1500, close_self)

    def close_self():
        message = named("appCloseMessage")
        report["steps"]["close_self"] = message.property("text") if message else None
        report["steps"]["close_self_cancel"] = button("OK") is not None
        assistant.ask("kill flibbertyapp")
        QTimer.singleShot(1500, close_unknown)

    def close_unknown():
        message = named("appCloseMessage")
        report["steps"]["close_unknown"] = message.property("text") if message else None
        assistant.ask("where's my usb")
        QTimer.singleShot(3000, usb_where)

    def drive_card():
        lead = named("driveHelpLead")
        return {
            "intent": (assistant.property("answer") or {}).get("intentId"),
            "card": named("driveHelpCard") is not None,
            "lead": lead.property("text") if lead else None,
            "rows": named("driveHelpRow_0") is not None,
        }

    def usb_where():
        report["steps"]["usb_where"] = drive_card()
        assistant.ask("my cd drive")
        QTimer.singleShot(3000, disc)

    def disc():
        report["steps"]["disc"] = drive_card()
        # Straight after another topic (0.6.48): the message, not the list.
        assistant.ask("How do I close Everstead")
        QTimer.singleShot(1500, close_self_after_other)

    def close_self_after_other():
        message = named("appCloseMessage")
        report["steps"]["close_self_after_other"] = {
            "message": message.property("text") if message else None,
            "list": named("appCloseListLead") is not None,
        }
        ev("stack.push(settingsComponent)")
        QTimer.singleShot(1500, about)

    def about():
        credit = named("aboutClosestCredit")
        status = named("aboutClosestStatus")
        switch = named("notUnderstoodSwitch")
        report["steps"]["about"] = {
            "credit": credit.property("text") if credit else None,
            "status": status.property("text") if status else None,
            "switch": switch.property("checked") if switch else None,
        }
        finish()

    def finish():
        print(json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, wait_ready)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
