# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_windows_app_answers.py:
Home search answers Windows app names with the Linux app to use (0.6.14).

Zorin's list is a small pretend one given here, never this PC's real file. The
website button is pressed with a pretend browser: nothing is opened.
Prints one JSON line. Usage: python tests/windows_app_answer_driver.py <settings> [shots]
"""

import gc
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}, "opened": []}

QUESTIONS = [("word", "Microsoft Word"), ("photoshop", "install photoshop"),
             ("freeoffice", "FreeOffice"), ("teamspeak", "TeamSpeak"), ("count", "word count")]


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    from horizon.system.zorin_app_db import ZorinApp
    from horizon.windows_app_answers import WindowsAppAnswers

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    assistant = engine.rootContext().contextProperty("assistant")
    pretend_zorin = [
        ZorinApp(name="FreeOffice", web_href="https://www.freeoffice.com/linux",
                 web_message="You can download FreeOffice for Linux from its website"),
        ZorinApp(name="TeamSpeak", flatpak_id="com.teamspeak.TeamSpeak"),
        ZorinApp(name="Microsoft Office", web_href="https://www.office.com"),   # ours wins
    ]
    assistant._windows_apps = WindowsAppAnswers(zorin_loader=lambda: pretend_zorin)
    assistant._open_url = lambda href: report["opened"].append(href) or True

    def items():
        todo, found = [window.contentItem()], []
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found

    def named(name):
        return [o for o in items() if o.objectName() == name]

    def shown(name):
        return any(o.property("visible") for o in named(name))

    todo = list(QUESTIONS)

    def ask_next():
        if not todo:
            print(json.dumps(report), flush=True)
            app.quit()
            return
        key, question = todo[0]
        assistant.ask(question)
        QTimer.singleShot(900, look)

    def look():
        key, question = todo.pop(0)
        answer = assistant.property("answer") or {}
        windows = answer.get("windowsApp") or {}
        step = {
            "intentId": answer.get("intentId"),
            "answer": answer.get("answer"),
            "kind": windows.get("kind"),
            "source": windows.get("source"),
            "panel": shown("windowsAppAnswer"),
            "choices": [o.property("text") for o in named("windowsAppChoice") if o.property("visible")],
            "website_button": shown("windowsAppWebsite"),
            "website_note": next((o.property("text") for o in named("windowsAppWebsiteNote")
                                  if o.property("visible")), ""),
            "source_note": next((o.property("text") for o in named("windowsAppSource")
                                 if o.property("visible")), ""),
        }
        if step["website_button"]:
            step["clicked"] = assistant.openWindowsAppWebsite()
        report["steps"][key] = step
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, f"home-windows-app-{key}.png"))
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
