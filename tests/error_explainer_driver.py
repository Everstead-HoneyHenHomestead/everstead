# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen through the Error explainer, for
tests/test_error_explainer_page.py:

1. Home: paste a multi-line error into the command bar -> the hint, then
   Enter opens "Explain an error" with Everstead's reading (bar cleared).
2. "Copy for a help forum": the preview dialog, then Copy.
3. An unknown message: "I don't recognise this one".
4. "what went wrong?" in the command bar: recent problems in the answer,
   and Explain on one of them.
5. Health shows Recent problems; Help has "Explain an error…".

The PC's records and the clipboard are pretend: a fixed list of messages
is "read", and copying is recorded instead of touching the clipboard.
Prints one JSON line. Usage: python tests/error_explainer_driver.py <settings> [screenshots]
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
report: dict = {"errors": [], "steps": {}, "copied": []}

TRACEBACK = "\n".join([
    "Traceback (most recent call last):",
    '  File "/home/alex/tools/sync.py", line 3, in <module>',
    "    import requests",
    "ModuleNotFoundError: No module named 'requests'",
])


def drive(app):
    import time

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.system import problem_logs as pl

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    explainer = ctx.contextProperty("errorExplainer")
    theme = ctx.contextProperty("horizonTheme")
    now = time.time()
    lines = (["ata3.00: failed command: WRITE FPDMA QUEUED", "ata3.00: status: { DRDY }"] * 6
             + ["usb 1-12: device descriptor read/64, error -110"] * 3
             + ["sap-server: Operation not permitted (1)"])
    entries = [pl.LogEntry(now - 600 + i, "kernel", line, "journal") for i, line in enumerate(lines)]
    entries.append(pl.LogEntry(now - 60, "Battle.net.exe", "Battle.net.exe has crashed", "crash"))
    explainer._read_logs = lambda: pl.ProblemLog(entries=entries, system_readable=True)
    explainer._copy = lambda text: report["copied"].append(text) or True
    explainer._details = lambda: __import__("horizon.system.forum_copy", fromlist=["x"]).PersonalDetails(
        user="alex", home="/home/alex", hostname="alex-desktop")

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def visible(name):
        return [o for o in named(name) if o.property("visible")]

    def text_of(name):
        found = visible(name)
        return found[0].property("text") if found else None

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name + ".png"))

    def home():
        return named("homePage")[0]

    def stack_top():
        return ev("stack.currentItem.objectName", window)

    def s1():
        ev(f"homeSearchField.text = {json.dumps(TRACEBACK)}", home())
        report["steps"]["hint"] = ev("homeSearchMessage", home())
        shot("1-home-hint")
        ev("askAssistant(homeSearchField.text)", home())

    def s2():
        report["steps"]["page after paste"] = stack_top()
        report["steps"]["bar cleared"] = ev("homeSearchField.text", home()) == ""
        report["steps"]["reading"] = {"title": text_of("explanationTitle"), "seriousness": text_of("seriousnessLabel")}
        shot("2-explained")
        ev("clicked()", visible("forumButton")[0])

    def s3():
        dialog = named("forumDialog")[0]
        preview = named("forumPreviewText")[0].property("text")
        report["steps"]["forum dialog"] = {"open": bool(dialog.property("opened")), "preview": preview}
        shot("3-forum-preview")
        ev("clicked()", named("forumCopyButton")[0])

    def s4():
        report["steps"]["dialog closed"] = not named("forumDialog")[0].property("opened")
        area = named("errorPasteArea")[0]
        ev('pasteArea.text = "csd-media-keys[1234]: Failed to grab accelerator for keybinding settings:hibernate"', area)
        ev("explainerPage.explainPasted()", area)

    def s5():
        report["steps"]["unknown"] = {"title": text_of("explanationTitle"), "seriousness": text_of("seriousnessLabel")}
        shot("4-unknown")
        ev("stack.pop(null)", window)

    def s6():
        report["steps"]["explainer forgot"] = explainer.property("result") in ({}, None)
        ev('homeSearchField.text = "what went wrong?"; askAssistant(homeSearchField.text)', home())

    def s7():
        answer = visible("answerRecentProblems")
        report["steps"]["answer list"] = bool(answer)
        report["steps"]["recent titles"] = [g["title"] for g in explainer.property("recent")]
        report["steps"]["hidden"] = explainer.property("recentHidden")
        shot("5-what-went-wrong")
        answer_list = visible("answerRecentProblems")[0] if visible("answerRecentProblems") else None
        buttons, todo = [], [answer_list]
        while todo:                       # the visual tree under the answer's list
            item = todo.pop(0)
            if item is None:
                continue
            if item.objectName() == "explainProblemButton" and item.property("visible"):
                buttons.append(item)
            todo.extend(item.childItems())
        report["steps"]["answer buttons"] = len(buttons)
        if buttons:
            ev("clicked()", buttons[0])

    def s8():
        report["steps"]["from answer"] = {"page": stack_top(), "title": text_of("explanationTitle"),
                                          "seriousness": text_of("seriousnessLabel")}
        shot("6-recent-explained")
        ev("stack.pop(null); assistant.clear(); stack.push(healthComponent)", window)

    def s9():
        report["steps"]["health list"] = bool(visible("healthRecentProblems"))
        report["steps"]["health explain button"] = bool(visible("explainAnErrorButton"))
        inside = visible("healthRecentProblems")[0]
        ev("parent.parent.parent.contentY = Math.max(0, y - 60)", inside)
        shot("7-health")
        theme.setTheme("Dark")
        ev("stack.pop(); stack.push(helpComponent)", window)

    def s10():
        report["steps"]["help button"] = bool(visible("helpExplainErrorButton"))
        ev("clicked()", visible("helpExplainErrorButton")[0])

    def s11():
        report["steps"]["from help"] = stack_top()
        area = named("errorPasteArea")[0]
        ev(f"pasteArea.text = {json.dumps('E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 2211 (unattended-upgr)')}", area)
        ev("explainerPage.explainPasted()", area)

    def s12():
        report["steps"]["dark reading"] = text_of("explanationTitle")
        shot("8-dark")
        theme.setTheme("Light")
        print("EXPLAINER " + json.dumps(report, default=str), flush=True)
        app.quit()

    # Each step waits until the window shows what it needs (Dec 11: a fixed
    # timetable failed now and then when the real window was slow, e.g. on
    # the Health page). A step that waits longer than 20 s runs anyway, so a
    # real fault still shows up as a failed check, not a hang.
    def dialog_open():
        found = named("forumDialog")
        return bool(found) and bool(found[0].property("opened"))

    first_title = "A Python program is missing a part"
    plan = [
        (lambda: stack_top() == "homePage", s1),
        (lambda: stack_top() == "errorExplainerPage" and bool(text_of("explanationTitle")), s2),
        (dialog_open, s3),
        (lambda: not dialog_open(), s4),
        (lambda: text_of("explanationTitle") not in (None, first_title), s5),
        # The page forgets the pasted text when it's destroyed, after its exit animation.
        (lambda: stack_top() == "homePage" and not named("errorPasteArea"), s6),
        (lambda: bool(visible("answerRecentProblems")) and bool(explainer.property("recent")), s7),
        (lambda: stack_top() == "errorExplainerPage" and bool(text_of("explanationTitle")), s8),
        (lambda: stack_top() == "healthPage" and bool(visible("healthRecentProblems"))
         and bool(visible("explainAnErrorButton")) and bool(explainer.property("recentLoaded"))
         and not explainer.property("recentLoading"), s9),
        (lambda: bool(visible("helpExplainErrorButton")), s10),
        # Only once the earlier explainer page is gone, so the paste goes to this one.
        (lambda: stack_top() == "errorExplainerPage" and len(named("errorPasteArea")) == 1, s11),
        (lambda: text_of("explanationTitle") not in (None, state.get("title before")), s12),
    ]
    state = {}

    def run_next(started=None):
        if not plan:
            return
        ready, step = plan[0]
        now = time.monotonic()
        started = started or now
        try:
            ok = ready()
        except Exception:
            ok = False
        if not ok and now - started < 20:
            QTimer.singleShot(100, lambda: run_next(started))
            return
        plan.pop(0)
        if not ok:
            report["steps"].setdefault("waited too long", []).append(step.__name__)
        if step is s11:
            state["title before"] = text_of("explanationTitle")
        step()
        QTimer.singleShot(400, run_next)        # let page animations finish

    QTimer.singleShot(2500, run_next)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
