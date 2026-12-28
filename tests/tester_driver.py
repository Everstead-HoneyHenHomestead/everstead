# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen with --tester, a pretend hand-off
folder and pretend results folder, for tests/test_tester_kit.py. Clicks
through the Tester's guide like a person. Nothing is changed on the system.
Prints one JSON line.
Usage: python tests/tester_driver.py <settings folder> <pretend media folder> <results folder>
"""

import gc
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.getcwd())

STATE = os.environ.get("XDG_STATE_HOME", "")
if not STATE or not os.path.realpath(STATE).startswith(os.path.realpath(tempfile.gettempdir())):
    print("TESTER " + json.dumps({"errors": ["XDG_STATE_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from horizon.system import tester_kit  # noqa: E402
from tests.page_env import welcome_already_done  # noqa: E402

SETTINGS, MEDIA, RESULTS = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, SETTINGS)
welcome_already_done()
tester_kit.drive_folders = lambda user=None: [MEDIA]
tester_kit.results_folder = lambda home=None: RESULTS
tester_kit.installed_version = lambda run=None: "0.5.2"
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    tester = ctx.contextProperty("tester")
    runner = ctx.contextProperty("actionRunner")
    started = []
    original_start = runner._start

    def watch_start(action):
        started.append(action.id)
        return original_start(action)

    runner._start = watch_start
    modal = []

    def watchdog():
        blocking = QGuiApplication.modalWindow() or QApplication.activeModalWidget()
        if blocking is not None:
            modal.append(type(blocking).__name__)
            blocking.close()

    guard = QTimer()
    guard.setInterval(100)
    guard.timeout.connect(watchdog)
    guard.start()

    def items():
        """Every object: QML children, plus items made by Repeaters (which only
        appear in the visual tree)."""
        found = {id(o): o for o in window.findChildren(QObject)}
        todo = [window.contentItem()]
        while todo:
            item = todo.pop()
            found.setdefault(id(item), item)
            todo.extend(item.childItems())
        return list(found.values())

    def visible(name):
        found = []
        for o in items():
            if o.objectName() != name or not o.property("visible"):
                continue
            parent, shown = o, True
            while parent is not None:
                if parent.property("visible") is False:
                    shown = False
                    break
                parent = parent.parentItem() if hasattr(parent, "parentItem") else None
            if shown:
                found.append(o)
        return found

    def real_click(name):
        found = visible(name)
        if not found:
            report["errors"].append("not visible: " + name)
            return
        button = found[0]
        # Scroll the panel so the button is on screen, like a person would.
        centre = button.mapToItem(window.contentItem(), button.width() / 2, button.height() / 2)
        if not (0 <= centre.y() < window.height()):
            flick = visible("testerScroll")[0].property("contentItem")
            local = button.mapToItem(flick.property("contentItem"), 0, 0)
            flick.setProperty("contentY", max(0, local.y() - 100))
            QTest.qWait(200)
            centre = button.mapToItem(window.contentItem(), button.width() / 2, button.height() / 2)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))
        QTest.qWait(150)

    def text_of(name):
        found = visible(name)
        return found[0].property("text") if found else None

    def run():
        try:
            steps_run()
        except Exception as error:  # always report and quit: never hang the test
            import traceback
            report["errors"].append(traceback.format_exc()[-1500:])
            print("TESTER " + json.dumps(report, default=str), flush=True)
            app.quit()

    def steps_run():
        steps = report["steps"]
        panel = visible("testerPanel")
        stack = next(o for o in items() if o.objectName() == "pageStack")
        steps["panel shown"] = bool(panel)
        steps["pages beside the panel"] = (stack.property("width") + panel[0].property("width")
                                           <= window.width() + 1) if panel else False
        steps["first step"] = text_of("testerStepNumber")
        steps["folder buttons"] = [text_of("testerFolder_0"), text_of("testerFolder_1")]
        def window_y(name):
            item = visible(name)[0]
            return round(item.mapToItem(window.contentItem(), 0, 0).y(), 1)

        pass_at = [window_y("testerPass")]                     # before anything appears
        QTest.qWait(600)
        real_click("testerFolder_0")
        real_click("testerPass")
        real_click("testerPass")          # a quick second click: meant for the step before
        steps["after a double click"] = text_of("testerStepNumber")
        QTest.qWait(600)                  # a person reads the new step first
        note = visible("testerNote")[0]
        note.setProperty("text", "Blank, see " + str(Path.home()) + "/x")
        QTest.qWait(100)
        for _ in range(60):                       # the folder check runs in the background
            if visible("testerNewer"):
                break
            QTest.qWait(50)
        steps["newer shown"] = bool(visible("testerNewer"))
        steps["note preview shown"] = bool(visible("testerNotePreview"))
        pass_at.append(window_y("testerPass"))                 # save message, newer box, preview
        tester._report_error("test", ValueError("pretend"))
        QTest.qWait(100)
        pass_at.append(window_y("testerPass"))                 # an error message
        tester.clearError()
        steps["pass button positions"] = pass_at

        # Scrolled down, the newer box going away by itself mustn't move the step.
        flick = visible("testerScroll")[0].property("contentItem")
        flick.setProperty("contentY", 40)
        QTest.qWait(100)
        before = window_y("testerDo")
        for deb in (Path(tester.folder) / tester_kit.NEW_VERSION).glob("*.deb"):
            deb.unlink()
        tester.checkFolder()
        for _ in range(60):
            if not visible("testerNewer"):
                break
            QTest.qWait(50)
        QTest.qWait(100)
        steps["step text moved"] = [before, window_y("testerDo"), bool(visible("testerNewer"))]
        flick.setProperty("contentY", 0)
        QTest.qWait(100)
        real_click("testerFail")
        steps["after two"] = text_of("testerStepNumber")
        steps["note cleared for new step"] = visible("testerNote")[0].property("text")
        question = visible("testerQuestion")[0]
        question.setProperty("text", "Is this expected?")
        QTest.qWait(100)
        real_click("testerSaveQuestion")
        steps["question saved"] = text_of("testerQuestionSaved")
        steps["email button"] = bool(visible("testerEmail"))
        real_click("testerScreenshot")
        QTest.qWait(300)
        steps["screenshot shown to check"] = bool(visible("testerShotCheck"))
        real_click("testerKeepShot")
        tester.goTo("18.1")
        QTest.qWait(200)
        steps["risky note"] = bool(visible("testerRisky"))
        real_click("testerSkipGroup")
        steps["after skipping shield"] = text_of("testerStepNumber")
        bar = visible("testerFinishBar")
        steps["finish bar"] = bool(bar) and bar[0].property("text")
        steps["finish bar on screen"] = bool(bar) and 0 <= bar[0].mapToItem(window.contentItem(), 0, 0).y() \
            and bar[0].mapToItem(window.contentItem(), 0, 0).y() + bar[0].height() <= window.height()
        # Like a person: scroll to the very end of the guide, then click Finish.
        flick = visible("testerScroll")[0].property("contentItem")
        flick.setProperty("contentY", max(0, flick.property("contentHeight") - flick.property("height")))
        QTest.qWait(200)
        real_click("testerFinish")
        QTest.qWait(300)

        def on_screen(name):
            """Inside the window without any scrolling (what the tester sees)."""
            found = visible(name)
            if not found:
                return False
            item = found[0]
            top = item.mapToItem(window.contentItem(), 0, 0).y()
            return 0 <= top and top + item.height() <= window.height()

        steps["review on screen"] = [on_screen("testerFinishPreview"), on_screen("testerSaveResults")]
        steps["finish error"] = text_of("testerFinishError")
        steps["finish preview"] = (text_of("testerFinishPreview") or "")[:200]
        real_click("testerSaveResults")
        QTest.qWait(1500)
        tester.flush()
        QTest.qWait(300)
        steps["finish message"] = text_of("testerFinishMessage")
        steps["counts"] = text_of("testerCounts")
        steps["finish after saving"] = [text_of("testerFinish"), text_of("testerFinishBar")]
        shots = os.environ.get("HORIZON_TESTER_SHOTS", "")
        if shots:
            window.grabWindow().save(os.path.join(shots, "after_save.png"))
        # 0.6.32: still on the review page, the bar's Finish is on screen with its label,
        # the page is solid, and the checkbox label wraps rather than being cut off.
        steps["bar during review"] = [on_screen("testerFinishBar"), text_of("testerFinishBar")]
        review = visible("testerFinishReview")[0]
        steps["review alpha"] = review.property("color").alphaF()
        label = visible("testerIncludeNotUnderstoodLabel")[0]
        steps["include label"] = [label.property("truncated"),
                                  label.property("contentWidth") <= label.width() + 1,
                                  label.property("lineCount")]
        # Save again after more steps: the bar's Finish opens the review once more.
        real_click("testerFinishBar")
        QTest.qWait(300)
        real_click("testerSaveResults")
        # Wait for the save itself (a busy computer can take longer than a second).
        for _ in range(150):
            QTest.qWait(100)
            message = text_of("testerFinishMessage") or ""
            if message.startswith("Done") or message.startswith("Everstead couldn"):
                break
        tester.flush()
        QTest.qWait(300)
        steps["second save"] = text_of("testerFinishMessage")
        real_click("testerFinishBack")
        QTest.qWait(300)
        steps["finish after going back"] = text_of("testerFinishBar")
        steps["finish bar on screen after saving"] = on_screen("testerFinishBar")
        if shots:
            window.grabWindow().save(os.path.join(shots, "after_back.png"))
        steps["changes run"] = list(started)
        steps["modal windows"] = modal[:]
        guard.stop()
        print("TESTER " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, run)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py", "--tester"]
runpy.run_path("main.py", run_name="__main__")
