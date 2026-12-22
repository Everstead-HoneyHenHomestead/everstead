# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and opens the right-click menu
for a few apps, for tests/test_app_menu_uninstall.py. PackageKit and the
apps are pretend (tests/test_apt_apps.py's Zorin machine), and installing
or removing is switched off. Prints one JSON line.

Besides the states (Checking…, ready, refused, busy) it opens and closes
the menu many times, alternating between apps, and measures where the
"Uninstall…" line and its reason line are drawn (they must never overlap,
and the item must be tall enough for both). The same on the details page.

Usage: python tests/app_menu_driver.py <settings folder>
"""

import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QPointF, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {"menu": [], "cycles": [], "details": [], "errors": []}


def entry(name, desktop_id, source="apt", categories=(), folder="/usr/share/applications"):
    return {"name": name, "categories": list(categories), "installations": [
        {"desktop_id": desktop_id, "source": source, "source_file": f"{folder}/{desktop_id}.desktop"}]}


APPS = [
    entry("Calculator", "org.gnome.Calculator"),
    entry("Files", "org.gnome.Nautilus"),
    entry("Settings", "org.gnome.Settings"),
    entry("Browsers", "browsers", "user", ["WebBrowser"], "/home/someone/.local/share/applications"),
    entry("Terminal", "org.gnome.Terminal"),
]
CYCLE_ORDER = ["Files", "Settings", "Browsers", "Calculator", "Terminal"]
CYCLES = 10


def drive(app):
    import gc

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PySide6.QtQuick import QQuickItem

    from tests.test_apt_apps import zorin

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    service = engine.rootContext().contextProperty("softwareService")
    machine = zorin()
    machine.installed.update({"nautilus": "File manager", "gnome-control-center": "Settings",
                              "gnome-terminal": "Terminal"})
    machine.owners.update({
        "/usr/share/applications/org.gnome.Nautilus.desktop": "nautilus",
        "/usr/share/applications/org.gnome.Settings.desktop": "gnome-control-center",
        "/usr/share/applications/org.gnome.Terminal.desktop": "gnome-terminal"})
    service._kit = machine.kit()
    service._package_facts = machine.facts
    service._protection = machine.protection()
    service.install = lambda token: False
    service.uninstall = lambda token, data: False
    service.set_applications(APPS)
    engine.rootContext().setContextProperty("applications", APPS)
    by_name = {a["name"]: a for a in APPS}

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        if isinstance(value, tuple):
            value = value[0]
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value

    def named(parent, name):
        return [o for o in parent.findChildren(QQuickItem) if o.objectName() == name]

    def drawn_height(thing):
        """How tall it really is on screen: a label's text can be drawn
        taller than its height says (the old menu item's title said 0)."""
        content = thing.property("contentHeight")
        return max(thing.height(), thing.implicitHeight(), float(content or 0))

    def geometry(item, first, second):
        """Where `second` is drawn relative to `first`, inside `item`."""
        top = first.mapToItem(item, QPointF(0, 0)).y()
        out = {"item_height": item.height(), "title_y": top, "title_height": drawn_height(first),
               "detail_visible": bool(second.isVisible()) if second else False}
        if second is not None and second.isVisible():
            y = second.mapToItem(item, QPointF(0, 0)).y()
            out.update(detail_y=y, detail_height=drawn_height(second), detail_text=second.property("text"))
        return out

    def uninstall_item():
        items = [o for o in window.findChildren(QObject) if o.objectName() == "uninstallItem"]
        return items[0] if items else None

    def menu_geometry(item):
        title = named(item, "menuItemTitle")
        detail = named(item, "menuItemDetail")
        if not title:
            return {"missing": True}
        return geometry(item, title[0], detail[0] if detail else None)

    def item_state(label):
        item = uninstall_item()
        state = {"label": label, "found": int(item is not None)}
        if item is not None:
            state.update(text=item.property("text"), visible=bool(item.property("visible")),
                         enabled=bool(item.property("enabled")), detail=item.property("detailText"),
                         height=float(item.property("height") or 0))
        report["menu"].append(state)

    def open_menu(name):
        ev(f"sharedAppMenu.openFor({json.dumps(by_name[name])}, stack.currentItem, 300, 300)")

    def close_menu():
        for menu in window.findChildren(QObject):
            if menu.metaObject().className().startswith("ThemedMenu_") and menu.property("opened"):
                menu.close()

    def cycle_sample(name, round_, moment):
        window.grabWindow()                 # draw a frame: layouts settle as on screen
        item = uninstall_item()
        sample = {"app": name, "round": round_, "moment": moment,
                  "text": item.property("text") if item else None,
                  "reason": item.property("detailText") if item else None}
        sample.update(menu_geometry(item) if item else {"missing": True})
        report["cycles"].append(sample)

    def details_sample(name, moment):
        window.grabWindow()                 # draw a frame: layouts settle as on screen
        pages = named(window, "appDetailsPage")
        page = pages[-1] if pages else None
        if page is None:
            report["details"].append({"app": name, "moment": moment, "missing": True})
            return
        button = named(page, "uninstallButton")
        reason = named(page, "uninstallReason")
        sample = {"app": name, "moment": moment, "state": page.property("uninstallState"),
                  "button_text": button[0].property("text") if button else None}
        block = named(page, "uninstallBlock")
        if button and block:
            sample.update(geometry(block[0], button[0], reason[0] if reason else None))
        report["details"].append(sample)

    def open_details(name):
        a = by_name[name]
        desktop_id = a["installations"][0]["desktop_id"]
        ev("stack.push(appDetailsComponent, {appId: 'pretend.app'})")
        ev("stack.currentItem.app = " + json.dumps(
            {"id": desktop_id, "name": name, "installed": "apt", "sources": [], "description": []}))
        ev("stack.currentItem.checkUninstall()")

    # Steps: (what to do, milliseconds to wait before the next step).
    plan = [(lambda: ev("stack.push(applicationsComponent)"), 800)]
    for a in APPS:
        name = a["name"]
        # Open, and look straight away (before the background check answers).
        plan += [(lambda n=name: (open_menu(n), item_state(n + " at once")), 600),
                 (lambda n=name: item_state(n), 50),
                 (close_menu, 300)]
    # While Everstead is busy with another change: still shown, with the reason.
    plan += [(lambda: (setattr(service, "_working", True), service.busyChanged.emit()), 50),
             (lambda: open_menu("Calculator"), 400),
             (lambda: item_state("Calculator while busy"), 50),
             (close_menu, 200),
             (lambda: (setattr(service, "_working", False), service.busyChanged.emit()), 100)]
    # Open and close, alternating, measuring straight after opening and once settled.
    for round_ in range(CYCLES):
        if round_ == CYCLES // 2:
            # Half way: the app list changes, so every answer is asked again.
            plan.append((lambda: service.set_applications(APPS), 100))
        for name in CYCLE_ORDER:
            plan += [(lambda n=name, r=round_: (open_menu(n), cycle_sample(n, r, "at once")), 30),
                     (lambda n=name, r=round_: cycle_sample(n, r, "soon"), 300),
                     (lambda n=name, r=round_: cycle_sample(n, r, "settled"), 30),
                     (close_menu, 80)]
    # The details page, for each app, twice (the second time the answer is known).
    plan.append((lambda: ev("stack.pop()"), 300))
    for round_ in range(2):
        for name in CYCLE_ORDER:
            plan += [(lambda n=name: open_details(n), 500),
                     (lambda n=name: details_sample(n, "settled"), 30),
                     (lambda: ev("stack.pop()"), 200)]

    def finish():
        print("APPMENU " + json.dumps(report), flush=True)
        app.quit()

    def run(index):
        if index == len(plan):
            finish()
            return
        step, wait = plan[index]
        try:
            step()
        except Exception as error:          # report it instead of hanging
            report["errors"].append(f"step {index}: {error!r}")
        QTimer.singleShot(wait, lambda: run(index + 1))

    QTimer.singleShot(2500, lambda: run(0))


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
