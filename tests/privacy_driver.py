# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen on the Privacy page, for
tests/test_privacy.py. The Flatpak folders and devices are pretend.

1. Home has 8 tiles, one is Privacy; "privacy" in the Home bar names the page.
2. The calm summary, camera/mic facts and "in use now" show. Apps' access is
   only shown: there is no button that changes it.
3. A possible password file's "Move to Trash" shows a card naming the file;
   cancelling it changes nothing.
4. No window-blocking dialog at any point.

Prints one JSON line. Usage: python tests/privacy_driver.py <settings> <fake PC folder>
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
    print("PRIVACY " + json.dumps({"errors": ["XDG_STATE_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SETTINGS = sys.argv[1]
SYSTEM = sys.argv[2]
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, SETTINGS)
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from pathlib import Path

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.system import privacy
    from tests.test_privacy import PW_DUMP, FakeFlatpaks, devices, zorin_apps

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    service = ctx.contextProperty("privacy")
    runner = ctx.contextProperty("actionRunner")

    base = Path(SYSTEM)
    fake = zorin_apps(FakeFlatpaks(base))
    (fake.home / "Documents").mkdir(parents=True, exist_ok=True)
    listed = fake.home / "Documents" / "svn_password.docx"
    listed.write_text("x")
    service._home = fake.home
    service._flatpaks = fake.paths
    service._devices = devices(base)
    service._changes = privacy.ChangePaths(home=fake.home)
    service._settings = privacy.settings_file(fake.home)
    service._run = lambda argv, timeout: (0, PW_DUMP) if argv[0] == "pw-dump" else (0, "")
    service._shield = None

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

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def items():
        todo, found = [window.contentItem()], []
        while todo:
            item = todo.pop()
            found.append(item)
            todo.extend(item.childItems())
        return found

    def visible(name):
        # The approval card is a popup: found among the window's objects, not its items.
        found = [o for o in window.findChildren(QObject) if o.objectName() == name]
        found += [o for o in items() if o.objectName() == name and o not in found]
        return [o for o in found if o.property("visible")]

    def text_of(name):
        found = visible(name)
        return found[0].property("text") if found else None

    def cancel(card):
        runner.cancel("trash_password_file")
        if card:
            ev("close()", card[0])

    steps = []

    def run_steps():
        if steps:
            steps.pop(0)()

    def step(fn):
        steps.append(fn)
        return fn

    def after(delay=600):
        QTimer.singleShot(delay, run_steps)

    @step
    def ask_home():
        home = [o for o in items() if o.objectName() == "homePage"][0]
        tiles = ev("homeTiles", home) or []
        report["steps"]["tiles"] = len(tiles)
        report["steps"]["tile names"] = [t.get("name") for t in tiles]
        ev('homeSearchField.text = "privacy"; askAssistant(homeSearchField.text)', home)
        after(1200)

    @step
    def open_tile():
        answer = ctx.contextProperty("assistant").property("answer")
        report["steps"]["intent page"] = answer.get("page")
        home = [o for o in items() if o.objectName() == "homePage"][0]
        ev('openTile({name: "Privacy"})', home)
        after(2000)

    @step
    def read_page():
        report["steps"]["summary"] = text_of("privacySummaryText")
        report["steps"]["devices"] = text_of("privacyDevicesText")
        report["steps"]["in use"] = text_of("privacyInUseText")
        report["steps"]["flags"] = sorted({o.objectName() for o in items()
                                           if o.objectName().startswith("privacyFlag_")})
        report["steps"]["files"] = sorted({o.objectName() for o in items()
                                           if o.objectName().startswith("privacyFile_")})
        report["steps"]["turn off buttons"] = sum(
            1 for o in items() if o.property("text") == "Turn off…" and o.property("visible"))
        page = visible("privacyPage")[0]
        report["steps"]["trash card"] = ev('privacy.prepareTrash("' + str(listed) + '")', page)
        ev('request("trash_password_file", privacy.prepareTrash("' + str(listed) + '"))', page)
        card = visible("privacyApproval")
        info = (ev("info", card[0]) if card else None) or {}
        report["steps"]["card"] = {"id": info.get("id"), "what": info.get("whatItDoes")}
        cancel(card)
        after(800)

    @step
    def done():
        report["steps"]["file after cancel"] = listed.exists()
        report["steps"]["modal windows"] = modal[:]
        guard.stop()
        print("PRIVACY " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, run_steps)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
