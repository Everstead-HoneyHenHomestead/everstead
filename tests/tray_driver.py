# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen with the system tray, for
tests/test_tray_app.py. Settings and ~/.config/autostart are temporary
folders (the test sets XDG_CONFIG_HOME; this refuses to run otherwise).

Mode "tray" (the tray is made to look available):
1. The window and tray icons are the ones in assets/icons/ (files unchanged).
2. Closing the window the first time shows "Everstead is still running" inside
   the window (even with the old "closeNoteShown" flag already set, as on
   a test PC); OK hides the window and Everstead keeps running. The next close
   hides it straight away, and no desktop balloon is used.
3. Tray menu: Open Everstead, Check my PC, Explain an error (Quit last).
4. Health "Needs attention" → the dot; left-click opens Health; cleared → no dot.
5. Settings: "Start Everstead when I log in" writes and removes the autostart file.
6. Quit Everstead from the tray menu quits.

Mode "notray": the note about no tray shows once, and closing the window quits.

Prints one JSON line. Usage: python tests/tray_driver.py <settings> <tray|notray> [screenshots]
"""

import gc
import hashlib
import json
import os
import runpy
import sys
import tempfile

sys.path.insert(0, os.getcwd())

CONFIG = os.environ.get("XDG_CONFIG_HOME", "")
if not CONFIG or not os.path.realpath(CONFIG).startswith(os.path.realpath(tempfile.gettempdir())):
    print("TRAY " + json.dumps({"errors": ["XDG_CONFIG_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SETTINGS = sys.argv[1]
MODE = sys.argv[2]
SHOTS = sys.argv[3] if len(sys.argv) > 3 else ""
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, SETTINGS)
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
ICONS = os.path.join(os.getcwd(), "assets", "icons")
BEFORE = {name: hashlib.sha256(open(os.path.join(ICONS, name), "rb").read()).hexdigest()
          for name in sorted(os.listdir(ICONS))}

from horizon.system import tray as tray_module  # noqa: E402

if MODE == "tray":
    tray_module.tray_available = lambda: True
    # A test PC had this set by an earlier run without the note being seen.
    QSettings("Everstead", "Everstead").setValue("tray/closeNoteShown", True)

original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def pixel_report(icon, size):
    image = icon.pixmap(size, size).toImage()
    corner = image.pixelColor(size - 3, size - 3)
    middle = [image.pixelColor(x, y) for x in range(size) for y in range(size)
              if image.pixelColor(x, y).alpha() > 200 and image.pixelColor(x, y).red() == image.pixelColor(x, y).green()]
    return {"corner": corner.name() if corner.alpha() > 200 else "clear",
            "grey": middle[0].name() if middle else ""}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.health.models import CheckResult, Status

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    tray = ctx.contextProperty("horizonTray")
    health = ctx.contextProperty("healthService")
    notes = ctx.contextProperty("notificationManager")
    shown_messages = []
    if tray._icon is not None:
        tray._icon.showMessage = lambda *args: shown_messages.append(args[1])
    quits = []
    app.aboutToQuit.connect(lambda: quits.append(True))

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def named(name):
        found = [o for o in window.findChildren(QObject) if o.objectName() == name]
        todo = [window.contentItem()]
        while todo:
            item = todo.pop()
            if item.objectName() == name and item not in found:
                found.append(item)
            todo.extend(item.childItems())
        return found

    def top():
        return ev("stack.currentItem.objectName", window)

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name + ".png"))

    def set_health(status):
        health._pending = set()
        health._results = {"disk": CheckResult("disk", "Disk space", status, "Your disk is almost full.")}
        health.resultsChanged.emit()

    steps = []

    def next_step():
        if steps:
            steps.pop(0)()

    def after(delay=500):
        QTimer.singleShot(delay, next_step)

    def step(fn):
        steps.append(fn)
        return fn

    def wait_for_health():
        def poll(left=150):
            if not health.property("checking") or left <= 0:
                next_step()
            else:
                QTimer.singleShot(100, lambda: poll(left - 1))
        poll()

    if MODE == "notray":
        done = {}

        def report_once(quit_after_close):
            if not done:
                done["yes"] = True
                report["steps"]["quit after close"] = quit_after_close
                print("TRAY " + json.dumps(report, default=str), flush=True)

        @step
        def no_tray():
            history = [n["message"] for n in notes.property("history")]
            report["steps"]["no tray note"] = [m for m in history if "tray icons" in m]
            report["steps"]["available"] = tray.property("available")
            report["steps"]["quit on close"] = app.quitOnLastWindowClosed()
            app.aboutToQuit.connect(lambda: report_once(True))
            window.close()
            QTimer.singleShot(2000, lambda: (report_once(False), app.quit()))

        QTimer.singleShot(2500, next_step)
        return

    @step
    def icons():
        report["steps"]["window icon sizes"] = sorted({s.width() for s in app.windowIcon().availableSizes()})
        report["steps"]["desktop file name"] = app.desktopFileName()
        report["steps"]["quit on close"] = app.quitOnLastWindowClosed()
        report["steps"]["menu"] = tray.menuTexts()
        plain = tray_module.tray_icon("#f2f2f2", dot=False)
        dotted = tray_module.tray_icon("#f2f2f2", dot=True)
        report["steps"]["plain icon"] = pixel_report(plain, 22)
        report["steps"]["dotted icon"] = pixel_report(dotted, 22)
        report["steps"]["designed grey kept"] = pixel_report(tray_module.tray_icon(), 22)["grey"]
        wait_for_health()

    @step
    def close_window():
        report["steps"]["window shown at start"] = window.isVisible()
        window.close()
        after(400)

    @step
    def note_shown():
        note = named("trayCloseNote")[0]
        report["steps"]["note open, window still shown"] = {
            "opened": note.property("opened"), "visible": window.isVisible()}
        report["steps"]["note text"] = tray.property("closeNote")
        shot("tray-close-note")
        ok = [o for o in named("trayCloseNoteOk") if o.property("visible")]
        ev("clicked()", ok[0]) if ok else report["errors"].append("no OK on the note")
        after(400)

    @step
    def closed_once():
        report["steps"]["hidden after OK"] = not window.isVisible()
        report["steps"]["still running"] = not quits
        window.show()
        window.close()
        after(400)

    @step
    def closed_twice():
        report["steps"]["second close"] = {"hidden": not window.isVisible(),
                                           "note": named("trayCloseNote")[0].property("opened")}
        report["steps"]["desktop balloons"] = shown_messages[:]
        report["steps"]["seen saved"] = QSettings("Everstead", "Everstead").value(
            "tray/closeNoteSeen", False, type=bool)
        tray.triggerMenu("Check my PC")
        after(800)

    @step
    def check_my_pc():
        report["steps"]["check my pc"] = {"visible": window.isVisible(), "page": top()}
        tray.triggerMenu("Explain an error")
        after(800)

    @step
    def explain():
        report["steps"]["explain an error"] = top()
        window.close()
        set_health(Status.PROBLEM)
        after(300)

    @step
    def dot_on():
        report["steps"]["dot on"] = {"attention": tray.property("attention"),
                                     "tooltip": tray._icon.toolTip(),
                                     "icon": pixel_report(tray._icon.icon(), 22)}
        ev("stack.pop(null)", window)
        tray.leftClicked()
        after(800)

    @step
    def left_click_health():
        report["steps"]["left click with dot"] = {"visible": window.isVisible(), "page": top()}
        # Dec 20 (0.6.1 retest): the window already open on another page.
        ev("stack.pop(null); stack.push(settingsComponent)", window)
        after(800)

    @step
    def open_on_settings():
        report["steps"]["open on settings"] = {"visible": window.isVisible(), "page": top()}
        tray.leftClicked()
        after(800)

    @step
    def left_click_from_settings():
        report["steps"]["left click with dot, open on settings"] = {"visible": window.isVisible(),
                                                                    "page": top()}
        ev("stack.pop(null); stack.push(settingsComponent)", window)
        after(800)

    @step
    def menu_open_from_settings():
        tray.triggerMenu("Open Everstead")       # on Zorin a single left-click opens the menu
        after(800)

    @step
    def menu_open_health():
        report["steps"]["menu open with dot, open on settings"] = top()
        set_health(Status.OK)
        after(300)

    @step
    def dot_off():
        report["steps"]["dot off"] = {"attention": tray.property("attention"),
                                      "tooltip": tray._icon.toolTip(),
                                      "icon": pixel_report(tray._icon.icon(), 22)}
        ev("stack.pop(null)", window)
        window.close()
        tray.leftClicked()
        after(800)

    @step
    def left_click_plain():
        report["steps"]["left click no dot"] = {"visible": window.isVisible(), "page": top()}
        ev("stack.push(settingsComponent)", window)
        after(800)

    @step
    def settings():
        switch = named("startAtLoginSwitch")[0]
        report["steps"]["switch starts off"] = not switch.property("checked")
        autostart_file = os.path.join(CONFIG, "autostart", "everstead.desktop")
        ev("toggle(); toggled()", switch)
        report["steps"]["switched on"] = {"checked": switch.property("checked"),
                                          "file": os.path.exists(autostart_file)}
        if os.path.exists(autostart_file):
            report["steps"]["autostart text"] = open(autostart_file).read()
        flick = named("traySettingsSection")[0]
        ev("settingsScroll.contentItem.contentY = Math.max(0, trayCard.y - 20)", flick)
        shot("tray-settings")
        ev("toggle(); toggled()", switch)
        report["steps"]["switched off"] = {"checked": switch.property("checked"),
                                           "file": os.path.exists(autostart_file)}
        report["steps"]["quit button"] = bool(named("quitHorizonButton"))
        report["steps"]["icons unchanged"] = BEFORE == {
            name: hashlib.sha256(open(os.path.join(ICONS, name), "rb").read()).hexdigest()
            for name in sorted(os.listdir(ICONS))}
        report["steps"]["errors so far"] = list(report["errors"])
        print("TRAY " + json.dumps(report, default=str), flush=True)
        tray.triggerMenu("Quit Everstead")
        QTimer.singleShot(3000, lambda: (print("TRAY-STILL-RUNNING", flush=True), app.quit()))

    QTimer.singleShot(2500, next_step)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
