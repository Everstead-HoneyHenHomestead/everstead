# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen with a pretend settings folder, for
tests/test_welcome.py: a fresh one shows the welcome (summary, detail level,
5-step tour, finish); one used before gets a one-time note instead. Nothing
is changed on the system. Prints one JSON line.
Usage: python tests/welcome_driver.py <settings folder>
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
    print("WELCOME " + json.dumps({"errors": ["XDG_STATE_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SETTINGS = sys.argv[1]
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, SETTINGS)
original_exec = QGuiApplication.exec
keep: list = []          # objects the window uses must stay alive
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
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
        return [o for o in items() if o.objectName() == name and o.property("visible")]

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    def on_top(name):
        """Is this button really on screen and the topmost thing at its centre (not just
        "visible")? Finds what a real click there would hit."""
        found = visible(name)
        if not found:
            return False
        button = found[0]
        centre = button.mapToItem(window.contentItem(), button.width() / 2, button.height() / 2)
        if not (0 <= centre.x() < window.width() and 0 <= centre.y() < window.height()):
            return False
        # Every item in drawing order (later siblings and higher z on top); a click goes
        # to the topmost visible one at that point that takes mouse clicks.
        def drawing_order(item):
            yield item
            for child in sorted(item.childItems(), key=lambda c: c.z()):
                yield from drawing_order(child)

        top = None
        for item in drawing_order(window.contentItem()):
            if not item.isVisible() or item.opacity() == 0 or not item.isEnabled():
                continue
            if item.acceptedMouseButtons() == Qt.NoButton:
                continue
            local = item.mapFromItem(window.contentItem(), centre)
            if 0 <= local.x() < item.width() and 0 <= local.y() < item.height():
                top = item
        while top is not None:
            if top == button:
                return True
            top = top.parentItem()
        return False

    def real_click(name):
        """A real mouse click at the button's centre, as a person would."""
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest

        button = visible(name)[0]
        centre = button.mapToItem(window.contentItem(), button.width() / 2, button.height() / 2)
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))

    def click(name):
        found = visible(name)
        if found:
            ev("clicked()", found[0])
        else:
            report["errors"].append("not visible: " + name)

    steps = []

    def run_steps():
        if steps:
            steps.pop(0)()

    def step(fn):
        steps.append(fn)
        return fn

    def after(delay=500):
        QTimer.singleShot(delay, run_steps)

    @step
    def first_look():
        report["steps"]["welcome shown"] = bool(visible("welcomePage"))
        notes = ctx.contextProperty("notificationManager").property("history") or []
        report["steps"]["notifications"] = [str(n.get("message", "")) for n in notes]
        if not report["steps"]["welcome shown"]:
            finish_run()
            return
        report["steps"]["cards"] = sorted({o.objectName() for o in items()
                                           if o.objectName().startswith("welcomeCard_")
                                           and o.property("visible")})
        report["steps"]["skip on top"] = [on_top("welcomeSkip")]
        click("welcomeNext")
        after()

    @step
    def choose_mode():
        report["steps"]["skip on top"].append(on_top("welcomeSkip"))
        click("welcomeMode_preview")
        report["steps"]["mode after choosing"] = ctx.contextProperty("assistant").property("mode")
        tray = ctx.contextProperty("horizonTray")
        if not tray.property("available"):
            # No tray in the off-screen test window: a stand-in that has one, still
            # writing the real login entry (in this test's own config folder).
            from PySide6.QtCore import Property as QProperty, Signal as QSignal, Slot as QSlot

            from horizon.system import autostart, tray as tray_system

            # Its own config folder: never the real ~/.config/autostart.
            private = {"XDG_CONFIG_HOME": os.path.join(os.environ["XDG_STATE_HOME"], "config")}

            class TrayStandIn(QObject):
                changed = QSignal()

                @QProperty(bool, constant=True)
                def available(self):
                    return True

                @QProperty(bool, notify=changed)
                def startAtLogin(self):
                    return autostart.is_enabled(private)

                @QSlot(bool, result=str)
                def setStartAtLogin(self, on):
                    problem = (autostart.enable(tray_system.APP_ICON, environ=private) if on
                               else autostart.disable(private))
                    self.changed.emit()
                    return problem

            report["tray stand-in"] = True
            tray = TrayStandIn()
            keep.append(tray)
            ctx.setContextProperty("horizonTray", tray)
            QTest.qWait(200)
        login = visible("welcomeStartAtLogin")
        entry = os.path.join(os.environ["XDG_STATE_HOME"], "config", "autostart", "everstead.desktop")
        report["steps"]["login choice"] = {
            "tray available": tray.property("available"), "shown": bool(login),
            "ticked at first": login[0].property("checked") if login else None,
            "entry at first": os.path.exists(entry)}
        if login:
            real_click("welcomeStartAtLogin")          # a real mouse click, like a person
            QTest.qWait(200)
            report["steps"]["login choice"]["after tick"] = [tray.property("startAtLogin"),
                                                             os.path.exists(entry)]
            real_click("welcomeStartAtLogin")
            QTest.qWait(200)
            report["steps"]["login choice"]["after untick"] = [tray.property("startAtLogin"),
                                                               os.path.exists(entry)]
        ctx.contextProperty("assistant").setMode("simple")
        titles = []
        for _ in range(5):
            click("welcomeNext")
            QTest.qWait(150)          # let the window lay out and draw the new step
            found = visible("welcomeTourTitle")
            titles.append(found[0].property("text") if found else None)
            report["steps"]["skip on top"].append(on_top("welcomeSkip"))
        report["steps"]["tour titles"] = titles
        report["steps"]["skip text"] = visible("welcomeSkip")[0].property("text")
        real_click("welcomeSkip")         # Skip, with a real mouse click
        after(800)

    @step
    def finished():
        report["steps"]["home after finish"] = bool(visible("homePage")) and not visible("welcomePage")
        report["steps"]["changes run"] = list(started)
        # Help -> "Take the quick tour": "Close the tour" on every step, really clickable.
        home = [o for o in items() if o.objectName() == "homePage"][0]
        ev("stack.push(helpComponent)", home)
        after(800)

    @step
    def tour_from_help():
        real_click("helpTakeTour")
        after(800)

    @step
    def tour_only():
        report["steps"]["tour only shown"] = bool(visible("welcomePage"))
        report["steps"]["close text"] = (visible("welcomeSkip") or [None])[0].property("text") \
            if visible("welcomeSkip") else None
        tops = [on_top("welcomeSkip")]
        for _ in range(4):
            click("welcomeNext")
            QTest.qWait(150)          # let the window lay out and draw the new step
            tops.append(on_top("welcomeSkip"))
        report["steps"]["close on top"] = tops
        real_click("welcomeSkip")
        after(800)

    @step
    def closed():
        report["steps"]["closed to home"] = bool(visible("homePage")) and not visible("welcomePage")
        finish_run()

    def finish_run():
        report["steps"]["modal windows"] = modal[:]
        guard.stop()
        print("WELCOME " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, run_steps)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
