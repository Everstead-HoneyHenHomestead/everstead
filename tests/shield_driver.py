# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen on the Tracker Shield page, for
tests/test_tracker_shield.py. The shield's system files are pretend ones in
a temporary folder, and nothing ever reaches the root helper.

1. "tracker shield" in the Home bar opens the page.
2. The page shows the shield as on, the VPN note and three providers, and
   no blocked count, browser protection or allow list. The switch asks for
   an approval card (no password needed).
3. Switch → Approve turns the shield off through the (pretend) helper; an
   approval with no card waiting says why it didn't start.
4. No window-blocking dialog at any point.

Prints one JSON line. Usage: python tests/shield_driver.py <settings> <fake system folder>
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
    print("SHIELD " + json.dumps({"errors": ["XDG_STATE_HOME must be a temporary folder"]}))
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

VPN_STATUS = """Global
         Protocols: -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported

Link 5 (myvpn_wg)
    Current Scopes: DNS
       DNS Servers: 10.0.0.1
        DNS Domain: ~.
"""


def drive(app):
    from pathlib import Path

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.actions.local import ActionOutcome
    from horizon.system import tracker_shield as shield

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    service = ctx.contextProperty("trackerShield")

    # A pretend PC where Everstead set the shield up and it's on.
    root = Path(SYSTEM)
    paths = shield.ShieldPaths(
        resolved_dropin=root / "90-everstead-shield.conf", old_resolved_dropin=root / "90-horizon-shield.conf",
        config=root / "dnscrypt-proxy.toml",
        marker=root / "installed-by-everstead", lists_dir=root / "lists", program=root / "dnscrypt-proxy",
        state=Path(STATE) / "everstead" / "tracker_shield.json")
    (root / "lists").mkdir(parents=True)
    for path in (paths.marker, paths.program, paths.resolved_dropin):
        path.write_text(shield.HEADER + "\n")
    paths.config.write_text(shield.HEADER + "\nserver_names = ['quad9']\n")
    (root / "lists" / "blocked-names.txt").write_text("ads.example.net\ntracker.example.org\n")
    old = __import__("time").time() - 40 * 86400   # a month-old blocklist
    os.utime(root / "lists" / "blocked-names.txt", (old, old))

    def fake_run(argv, timeout):
        if argv[:2] == ["systemctl", "is-active"]:
            return 0, "active\n"
        if argv[:2] == ["resolvectl", "status"]:
            return 0, VPN_STATUS
        return 1, ""

    admin_calls = []

    def fake_admin(action_id):
        admin_calls.append(action_id)
        return ActionOutcome("done", "Done."), False

    service._paths = paths
    service._run = fake_run
    service._admin = fake_admin
    service._helper_ready = lambda: True
    service._quiet = lambda action_id: True

    # The runner's helper is pretend too, and its setup is ready.
    from horizon.actions.setup import HELPER_READY, TIMESHIFT_READY, SetupState
    runner = ctx.contextProperty("actionRunner")
    ran = []

    def fake_helper(action_id, report):
        ran.append(action_id)
        if action_id == "turn_off_tracker_shield":
            paths.resolved_dropin.unlink()
        return ActionOutcome("done", "Tracker Shield is off."), False

    runner._admin_runner = fake_helper
    ready = SetupState(helper=HELPER_READY, timeshift=TIMESHIFT_READY)
    runner._setup_reader = lambda: ready
    runner._setup = ready
    service.shutdown()   # no fallback checks against the real network here
    service._closing = False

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

    def named(name):
        found = [o for o in window.findChildren(QObject) if o.objectName() == name]
        todo = [window.contentItem()]
        while todo:
            item = todo.pop()
            if item.objectName() == name and item not in found:
                found.append(item)
            todo.extend(item.childItems())
        return found

    def visible(name):
        return [o for o in named(name) if o.property("visible")]

    def text_of(name):
        found = visible(name)
        return found[0].property("text") if found else None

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
    def open_from_home():
        home = named("homePage")[0]
        ev('homeSearchField.text = "tracker shield"; askAssistant(homeSearchField.text)', home)
        after(1200)

    @step
    def open_page():
        answer = ctx.contextProperty("assistant").property("answer")
        report["steps"]["intent"] = {"intent": answer.get("intentId"), "page": answer.get("page")}
        ev('stack.push(trackerShieldComponent)', named("homePage")[0])
        service.refresh()
        after(1200)

    @step
    def page_shows_status():
        report["steps"]["state"] = text_of("shieldState")
        report["steps"]["count"] = text_of("shieldCount")
        report["steps"]["vpn note"] = text_of("shieldVpnNote")
        report["steps"]["admin calls"] = list(admin_calls)
        report["steps"]["switch on"] = visible("shieldSwitch")[0].property("checked")
        report["steps"]["providers"] = len(service.property("providers"))
        report["steps"]["browser notes"] = [name for name in (
            "shieldManagedNote", "shieldUnprotectedNote", "protectBrowsersButton",
            "shieldLibrewolfNote", "shieldRestartNote") if visible(name)]
        report["steps"]["allow card shown"] = bool(visible("allowCard"))
        report["steps"]["reminder"] = [o.property("visible") for o in named("shieldReminder")]
        if visible("reminderUpdateButton"):
            ev("clicked()", visible("reminderUpdateButton")[0])
            card = visible("shieldApproval")
            report["steps"]["reminder card"] = card[0].property("info").get("id") if card else None
            if card:
                ev("cancelled(info.id); visible = false", card[0])
        ev("toggled()", visible("shieldSwitch")[0])
        after(400)

    @step
    def switch_asks_first():
        card = visible("shieldApproval")
        info = card[0].property("info") if card else {}
        report["steps"]["switch card"] = {"id": info.get("id"), "notes": info.get("notes")}
        report["steps"]["switch still on"] = visible("shieldSwitch")[0].property("checked")
        if card:
            ev("cancelled(info.id); visible = false", card[0])
        after(400)

    @step
    def approve_off_next():
        # Approving Off really turns it off (Dec 12: it once did nothing).
        # Everstead's own start-up setup check has finished by now: pretend again.
        runner._setup_reader = lambda: ready
        runner._setup = ready
        ev("toggled()", visible("shieldSwitch")[0])
        QTimer.singleShot(400, approve_off)

    def approve_off():
        buttons = visible("approveButton")
        if buttons:
            ev("clicked()", buttons[0])
        after(1500)

    @step
    def off_done():
        report["steps"]["helper ran"] = list(ran)
        report["steps"]["after off"] = text_of("shieldState")
        report["steps"]["off result"] = text_of("shieldResult")
        # An approval with no card waiting is refused out loud, not silently.
        runner.approve("turn_off_tracker_shield")
        report["steps"]["refused"] = runner.property("lastResult").get("message")
        report["steps"]["modal windows"] = modal[:]
        guard.stop()
        print("SHIELD " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, run_steps)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
