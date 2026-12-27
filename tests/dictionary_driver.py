"""Runs the real Everstead window off-screen for tests/test_dictionary.py (0.6.35):
dictionary questions show "Look up … in the dictionary" with its internet note,
beside Search the web. Spelling uses a pretend spell checker; the button is
pressed with a pretend browser, so nothing is opened.
Prints one JSON line. Usage: python tests/dictionary_driver.py <settings> [shots]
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
report: dict = {"errors": [], "steps": {}, "opened": []}

QUESTIONS = [("define", "define serendipity"), ("spell", "how do you spell necesary"),
             ("other", "free up space")]


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    from horizon.system import spelling

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    assistant._open_url = lambda href: report["opened"].append(href) or True
    assistant._spell = lambda word: (spelling.Spelling(True, False, ["necessary"]) if word == "necesary"
                                     else spelling.Spelling(True, True))

    def items():
        todo, found = [window.contentItem()], []
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found

    def named(name):
        return [o for o in items() if o.objectName() == name]

    def visible_text(name):
        return next((o.property("text") for o in named(name)
                     if o.property("visible") and o.property("width") > 0), "")

    todo = list(QUESTIONS)

    def ask_next():
        if not todo:
            print(json.dumps(report), flush=True)
            app.quit()
            return
        assistant.ask(todo[0][1])
        QTimer.singleShot(1200, look)

    def look():
        key, _ = todo.pop(0)
        answer = assistant.property("answer") or {}
        step = {
            "intentId": answer.get("intentId"),
            "answer": answer.get("answer"),
            "button": visible_text("dictionaryButton"),
            "note": visible_text("dictionaryNote"),
            "web_search": visible_text("webSearchButton"),
            "opened_before_click": list(report["opened"]),
        }
        buttons = [o for o in named("dictionaryButton") if o.property("visible")]
        if buttons:
            QMetaObject.invokeMethod(buttons[0], "clicked")
            step["opened_after_click"] = list(report["opened"])
        report["opened"].clear()
        report["steps"][key] = step
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, f"home-dictionary-{key}.png"))
        QTimer.singleShot(200, ask_next)

    window.resize(1280, 800)
    QTimer.singleShot(2500, ask_next)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
