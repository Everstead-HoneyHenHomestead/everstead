# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and checks the 0.6.49 beta fixes
that show on screen, for tests/test_beta_fixes_window.py. Prints one JSON line.

Usage: python tests/beta_fixes_driver.py <settings folder>
"""

import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QPoint, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
original_exec = QGuiApplication.exec
report: dict = {}


def drive(app):
    import gc

    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PySide6.QtTest import QTest

    from horizon.health.models import CheckResult, Status

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    health = engine.rootContext().contextProperty("healthService")

    def ev(code):
        expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
        value = expression.evaluate()
        if isinstance(value, tuple):
            value = value[0]
        if expression.hasError():
            report.setdefault("errors", []).append(code[:60] + ": " + expression.error().toString())
        return value

    def items_under(item):
        """Every visual item under item (Repeater copies included)."""
        found = []
        for child in item.childItems():
            found.append(child)
            found += items_under(child)
        return found

    def on_page(name, use):
        """use(item) with the current page's visible item called name."""
        page = ev("stack.currentItem")
        for item in (items_under(page) if page else []):
            try:
                if item.objectName() == name and item.isVisible():
                    return use(item)
            except RuntimeError:
                continue
        return None

    def text_of(name):
        return on_page(name, lambda item: item.property("text"))

    def click(name):
        def use(item):
            centre = item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(centre.x(), centre.y()))
            return True
        return bool(on_page(name, use))

    def settings():
        report["uninstall"] = text_of("uninstallShieldText")

    def welcome():
        page = ev("stack.currentItem")
        report["welcomeOptional"] = sorted(
            card.objectName().removeprefix("welcomeCard_")
            for card in items_under(page)
            if card.objectName().startswith("welcomeCard_")
            and any(child.objectName() == "welcomeCardOptional" and child.isVisible()
                    for child in items_under(card)))

    def details():
        ev("stack.currentItem.app = {id: 'org.keepassxc.KeePassXC', name: 'KeePassXC', installed: '',"
           " recommended: 'flathub', description: [], sources: [{key: 'flathub', label: 'Flathub', warning: '',"
           " canInstall: true}, {key: 'apt', label: \"Your system's software (apt)\", warning: '', canInstall: true}]}")
        ev("stack.currentItem.pickSource()")
        report["details"] = {"chosen": ev("stack.currentItem.chosen"), "note": text_of("sourceNote")}

    def privacy_page():
        page = ev("stack.currentItem")
        items = items_under(page)
        report["privacy"] = {
            "card": any(i.objectName() == "privacySelfCard" and i.isVisible() for i in items),
            "intro": text_of("privacySelfIntro"),
            "internet": sum(1 for i in items if i.objectName() == "privacySelfInternet")}

    def shot(name):
        folder = os.environ.get("BETAFIXES_SHOTS")
        if folder:
            window.grabWindow().save(os.path.join(folder, name + ".png"))

    def guide_open(key):
        def use():
            page = ev("stack.currentItem")
            cards = [i for i in items_under(page) if i.objectName() == "helpTopicDetails" and i.isVisible()]
            report[key] = {"open": len(cards),
                           "markdown": bool(cards) and QQmlExpression(
                               QQmlEngine.contextForObject(cards[0]), cards[0],
                               "textFormat === Text.MarkdownText").evaluate()[0] is True,
                           "start": (cards[0].property("text") or "")[:40] if cards else "",
                           "search": ev("stack.currentItem.normalizedSearch")}
            shot(key)
        return use

    def welcome_end():
        ev("stack.currentItem.step = stack.currentItem.lastStep")

    def welcome_links():
        report["welcomeGuides"] = bool(on_page("welcomeGuides", lambda i: True))
        shot("welcomeEnd")
        click("welcomeFaq")

    def after_welcome():
        report["afterWelcome"] = {"depth": ev("stack.depth"), "topic": ev("stack.currentItem.initialTopic || ''")}

    def fake_health():
        health._results = {"updates": CheckResult("updates", "Updates", Status.ATTENTION, "4 updates are waiting."),
                           "drive_health": (CheckResult("drive_health:sda", "Drive health", Status.PROBLEM,
                                                        "This drive may fail soon."),)}
        health._pending = set()
        health.resultsChanged.emit()

    def health_before():
        report["healthBefore"] = {"summary": health.property("shortSummary"),
                                  "dismissUpdates": bool(on_page("dismiss_updates", lambda i: True)),
                                  "dismissDrive": bool(on_page("dismiss_drive_health:sda", lambda i: True))}
        click("dismiss_updates")

    def health_after():
        report["healthAfter"] = {"summary": health.property("shortSummary"),
                                 "heading": bool(on_page("dismissedHeading", lambda i: True)),
                                 "dismissedCard": bool(on_page("dismissedCard_updates", lambda i: True))}
        click("restore_updates")

    def health_restored():
        report["healthRestored"] = {"summary": health.property("shortSummary"),
                                    "dismissedCard": bool(on_page("dismissedCard_updates", lambda i: True))}

    plan = [
        (lambda: ev("stack.push(settingsComponent)"), 1500), (settings, 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(welcomeComponent)")), 1200), (welcome, 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(appDetailsComponent, {appId: 'none', preferSource: 'apt',"
                                            " sourceNote: 'Choose apt for Brave autofill.'})")), 900), (details, 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(privacyComponent)")), 1200), (privacy_page, 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(healthComponent)")), 1500), (fake_health, 600),
        (health_before, 600), (health_after, 600), (health_restored, 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(helpComponent)")), 1200),
        (lambda: click("helpGettingStarted"), 800), (guide_open("guide"), 50),
        (lambda: click("helpFaq"), 800), (guide_open("faq"), 50),
        (lambda: (ev("stack.pop(null)"), ev("stack.push(welcomeComponent, {tourOnly: true})")), 1000),
        (welcome_end, 500), (welcome_links, 1200), (after_welcome, 50),
    ]

    def finish():
        print("BETAFIXES " + json.dumps(report), flush=True)
        app.quit()

    def run(index):
        if index == len(plan):
            finish()
            return
        action, wait = plan[index]
        try:
            action()
        except Exception as error:      # noqa: BLE001
            report.setdefault("errors", []).append(repr(error))
        QTimer.singleShot(wait, lambda: run(index + 1))

    QTimer.singleShot(2500, lambda: run(0))


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
