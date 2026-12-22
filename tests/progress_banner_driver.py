# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and starts software changes from
three places, for tests/test_progress_banner.py:

1. Applications → right-click Calculator → Uninstall… → Approve (apt, with
   a restore point and two password steps);
2. an app's details page → Install (apt);
3. Install apps → "Install it" for a missing tool.

PackageKit, the restore point, the history file and the Trash are pretend:
nothing is installed, removed or snapshotted. The pretend client and restore
point take a few seconds, like the real ones, while the driver samples the
progress banner every 120 ms. Prints one JSON line.

Usage: python tests/progress_banner_driver.py <settings folder>
"""

import json
import os
import runpy
import sys
import time

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {"runs": [], "errors": []}

CALCULATOR = {"name": "Calculator", "categories": [], "installations": [
    {"desktop_id": "org.gnome.Calculator", "source": "apt",
     "source_file": "/usr/share/applications/org.gnome.Calculator.desktop"}]}


class SlowClient:
    """The PackageKit client's output, a line at a time, like the real one."""

    def __init__(self, argv):
        progress = lambda percent, status, cancel: json.dumps(
            {"progress": {"percent": percent, "status": status, "allow_cancel": cancel}})
        self._lines = [json.dumps({"phase": "checking"}), json.dumps({"phase": "changing"}),
                       progress(-1, "waiting-for-auth", True), progress(-1, "waiting-for-auth", True),
                       progress(40, "remove" if argv[3] == "remove" else "install", False),
                       progress(80, "remove" if argv[3] == "remove" else "install", False),
                       json.dumps({"finished": "success"})]
        self.stdout = self
        self.returncode = None

    def readline(self):
        time.sleep(0.45)
        return self._lines.pop(0) + "\n" if self._lines else ""

    def wait(self):
        self.returncode = 0
        return 0

    def poll(self):
        return self.returncode

    def send_signal(self, number):
        pass


def slow_restore_point(report_progress):
    time.sleep(0.6)                                       # the password window
    report_progress("Making a restore point. This can take a few minutes…")
    time.sleep(1.8)                                       # Timeshift
    return True, False, ""


def drive(app):
    import gc
    import tempfile

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon import install_apps as ia
    from horizon.actions.history import ActionHistory
    from tests.test_apt_apps import Setup, zorin

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    service = engine.rootContext().contextProperty("softwareService")
    machine = zorin()
    machine.available.update({"photoflare": "Photo editor", "appstream": "AppStream tools"})
    service._kit = machine.kit()
    service._package_facts = machine.facts
    service._protection = machine.protection()
    service._setup_state = lambda: Setup()
    service._restore_point = slow_restore_point
    service._popen = lambda argv, **kwargs: SlowClient(argv)
    service._trash = lambda paths: ([], [])
    service._history = ActionHistory(os.path.join(tempfile.mkdtemp(), "history.jsonl"))
    service._after_change = lambda: None
    service._can_act = lambda action: "interactive"
    service.set_applications([CALCULATOR])
    engine.rootContext().setContextProperty("applications", [CALCULATOR])
    service._apps["io.photoflare.photoflare"] = ia.App(
        id="io.photoflare.photoflare", name="Photoflare", summary="Simple photo editor", installed="",
        sources=[ia.Source(ia.APT, package="photoflare")])

    def ev(code, target=None):
        target = target or window
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        if isinstance(value, tuple):
            value = value[0]
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    run = {}

    def sample():
        banner = named("softwareBanner")[0]
        progress = named("bannerProgress")[0]
        stack = ev("stack")
        run["samples"].append({
            "page": ev("stack.currentItem ? stack.currentItem.objectName : ''"),
            "visible": bool(banner.property("visible")), "mode": banner.property("mode"),
            "height": float(banner.property("height") or 0), "y": float(banner.property("y") or 0),
            "stack_y": float(stack.property("y")) if stack is not None else -1,
            "title": named("bannerTitle")[0].property("text"),
            "step": named("bannerStep")[0].property("text"),
            "bar": bool(progress.property("visible")),
            "indeterminate": bool(progress.property("indeterminate")),
            "cancel": bool(named("bannerCancel")[0].property("visible")),
            "close": bool(named("bannerClose")[0].property("visible")),
        })

    sampler = QTimer()
    sampler.setInterval(120)
    sampler.timeout.connect(sample)

    def start_run(label):
        run.clear()
        run.update(label=label, samples=[])
        report["runs"].append(run.copy())
        sampler.start()

    def end_run():
        sampler.stop()
        sample()
        report["runs"][-1] = dict(run)

    def approve(card_name, action_id):
        cards = named(card_name)
        if not cards:
            report["errors"].append("no card " + card_name)
            return
        # Press the card's own Approve button, as a person would (it closes the card first).
        buttons = [o for o in cards[0].findChildren(QObject) if o.objectName() == "approveButton"]
        if not buttons:
            report["errors"].append("no Approve button on " + card_name)
            return
        ev("clicked()", buttons[0])

    def wait_idle(then, limit=40):
        deadline = time.time() + limit

        def check():
            if service.property("working") and time.time() < deadline:
                QTimer.singleShot(150, check)
            else:
                QTimer.singleShot(400, lambda: (end_run(), then()))
        QTimer.singleShot(300, check)

    def after_card(card_name, action_id, then):
        """Wait for the approval card to open, then press Approve."""
        deadline = time.time() + 20

        def check():
            cards = named(card_name)
            if cards and cards[0].property("opened"):
                approve(card_name, action_id)
                wait_idle(then)
            elif time.time() < deadline:
                QTimer.singleShot(150, check)
            else:
                report["errors"].append("card never opened: " + card_name)
                end_run()
                then()
        QTimer.singleShot(150, check)

    # 1. Applications → right-click → Uninstall… (the case that was tested).
    def first():
        ev("stack.push(applicationsComponent)")
        start_run("applications uninstall")
        ev("sharedAppMenu.askUninstall(applications[0])")
        after_card("uninstallApproval", "app_uninstall", second)

    # 2. The details page → Install (apt).
    def second():
        ev("stack.pop()")
        ev("stack.push(appDetailsComponent, {appId: 'io.photoflare.photoflare'})")
        ev("stack.currentItem.chosen = 'apt'")
        start_run("details install")
        ev("stack.currentItem.install()")
        after_card("installApproval", "app_install", third)

    # 3. Install apps → "Install it" for a missing tool.
    def third():
        ev("stack.pop()")
        ev("stack.push(installAppsComponent)")
        service._message = "Searching for apps needs the free “appstream” tool."
        from horizon.system import software as sw
        service._message = sw.MISSING["appstreamcli"]
        service.resultsChanged.emit()
        start_run("install apps tool")

        def press():
            buttons = named("toolInstallButton")
            if not buttons:
                report["errors"].append("no Install it button")
                end_run()
                finish()
                return
            ev("clicked()", buttons[0])
            after_card("toolApproval", "tool_install", finish)
        QTimer.singleShot(300, press)

    def finish():
        print("BANNER " + json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, first)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
