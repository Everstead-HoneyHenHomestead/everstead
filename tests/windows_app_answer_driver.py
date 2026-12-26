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

from PySide6.QtCore import QMetaObject, QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}, "opened": []}

QUESTIONS = [("word", "Microsoft Word"), ("photoshop", "install photoshop"),
             ("freeoffice", "FreeOffice"), ("teamspeak", "TeamSpeak"), ("count", "word count"),
             ("email", "check my email"), ("sticky", "sticky notes"), ("photos", "photos"),
             ("generic", "install software")]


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
    # A pretend computer for task words: Thunderbird and Image Viewer, no sticky notes app.
    from horizon.task_apps import TaskApps
    pretend_apps = {"thunderbird.desktop": "Thunderbird", "org.gnome.Loupe.desktop": "Image Viewer"}
    assistant._task_apps = TaskApps(
        default_for=lambda mime: "",
        installed=lambda ids: next(((i, pretend_apps[i]) for i in ids if i in pretend_apps), ("", "")),
        is_browser=lambda i: False)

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

    def search_field():
        # Home's command bar (its class name depends on the style).
        return next(o for o in items() if "Ask Everstead" in str(o.property("placeholderText") or ""))

    todo = list(QUESTIONS)

    def ask_next():
        if not todo:
            print(json.dumps(report), flush=True)
            app.quit()
            return
        key, question = todo[0]
        if key == "generic":
            # Typed into Home search and Enter pressed, like a person would.
            field = search_field()
            field.setProperty("text", question)
            QMetaObject.invokeMethod(field, "accepted")
            QTimer.singleShot(1500, look_generic)
            return
        assistant.ask(question)
        QTimer.singleShot(900, look)

    def look_generic():
        todo.pop(0)
        from PySide6.QtQml import QQmlEngine, QQmlExpression

        def ev(code):
            expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
            value = expression.evaluate()
            value = value[0] if isinstance(value, tuple) else value
            if expression.hasError():
                report["errors"].append(expression.error().toString())
            return value

        field = search_field()
        report["steps"]["generic"] = {
            "page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
            "depth": ev("stack.depth"),
            "answer_cleared": not (assistant.property("answer") or {}),
            "search_text": field.property("text"),
        }
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, "home-install-software.png"))
        ev("stack.pop(null); stack.push(settingsComponent)")
        QTimer.singleShot(1200, lambda: look_settings(ev))

    def look_settings(ev):
        buttons = [o for o in items() if o.objectName().startswith("webSearchEngine_")]
        startpage = [b for b in buttons if b.objectName() == "webSearchEngine_startpage"]
        if startpage:
            QMetaObject.invokeMethod(startpage[0], "clicked")
        report["steps"]["settings"] = {
            "card": shown("privacySettingsCard"),
            "engines": sorted(b.property("text") for b in buttons),
            "chosen": assistant.property("webSearchEngine"),
            "note": assistant.property("webSearchNote"),
        }
        if SHOTS:
            card = named("privacySettingsCard")
            flicks = [o for o in items() if o.metaObject().className() == "QQuickFlickable"
                      and o.property("contentHeight") and o.property("visible")]
            if card and flicks:
                y = card[0].mapToItem(flicks[0].property("contentItem"), 0, 0).y()
                flicks[0].setProperty("contentY", max(0, y - 120))
            QTimer.singleShot(400, lambda: window.grabWindow().save(os.path.join(SHOTS, "settings-privacy.png")))
        QTimer.singleShot(600, lambda: (assistant.setWebSearchEngine("duckduckgo"), ask_next()))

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
            "task_panel": shown("taskAppAnswer"),
            "task_buttons": [o.property("text") for o in named("taskAppOpen") + named("taskAppGet")
                             if o.property("visible")],
            "page": answer.get("page"),
            "web_search_unsure": shown("webSearchUnsure"),
            "web_search_extra": shown("webSearchExtra"),
            "web_search_text": next((o.property("text") for o in named("webSearchButton")
                                     if o.property("visible") and o.property("width") > 0), ""),
            "web_search_note": next((o.property("text") for o in named("webSearchNote")
                                     if o.property("visible") and o.property("width") > 0), ""),
        }
        if key == "count":
            step["opened_before_click"] = list(report["opened"])
            step["searched"] = assistant.searchWeb()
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
