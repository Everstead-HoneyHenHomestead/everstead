# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen for tests/test_wallpaper_window.py:
Settings -> Appearance -> Background ("My desktop wallpaper" / "Everstead scenery").

1. Home on Everstead's scenery (no wallpaper reader yet): not blurred.
2. A pretend desktop whose wallpaper is the picture given on the command line:
   Home shows it, blurred, with the stronger veil.
3. Settings: the Background row, with no note while the wallpaper shows.
4. The picture goes missing: Everstead's scenery again, and Settings explains why.

Never this PC's real wallpaper setting: gsettings is pretend; only the picture
file named on the command line is read. Prints one JSON line.
Usage: python tests/wallpaper_driver.py <settings> <picture> [screenshots]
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
# An upgrade from before the Background choice existed: scenery kept, tip shown once.
from horizon import brand  # noqa: E402
_upgrade = QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
_upgrade.remove("appearance/backgroundSource")
_upgrade.setValue("appearance/theme", "Light")
_upgrade.sync()
PICTURE = sys.argv[2]
SHOTS = sys.argv[3] if len(sys.argv) > 3 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.desktop_wallpaper_service import DesktopWallpaper

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    theme = engine.rootContext().contextProperty("horizonTheme")
    pretend = {"picture": PICTURE}

    def run(command, done):
        report.setdefault("commands", []).append(command[1:])
        done(f"'file://{pretend['picture']}'\n")

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def state():
        light = named("lightPicture")[0]
        return {
            "source": light.property("source").toString(),
            "ready": bool(ev("lightPicture.status === Image.Ready", window)),
            "blurred": bool(ev("pictures.layer.enabled", window)),
            "homeTint": round(theme.property("homeTint"), 3),
            "usingWallpaper": theme.property("usingWallpaper"),
            "note": theme.property("wallpaperNote"),
        }

    def shot(name):
        image = window.grabWindow()
        if SHOTS:
            image.save(os.path.join(SHOTS, name + ".png"))

    def scenery_home():
        report["steps"]["scenery"] = state()
        notes = engine.rootContext().contextProperty("notificationManager")
        report["steps"]["upgrade"] = {
            "source": theme.property("backgroundSource"),
            "tip_in_notifications": any("Settings → Appearance → Background" in str(n.get("message", ""))
                                        for n in notes.property("history")),
            "tip_left": theme.property("backgroundTip"),
        }
        theme.setBackgroundSource("wallpaper")      # the user picks their wallpaper
        shot("1-home-scenery")
        wallpaper = DesktopWallpaper(desktop="GNOME", run=run, which=lambda _: "/usr/bin/gsettings",
                                     start_monitor=lambda command, changed: pretend.update(changed=changed))
        theme._wallpaper = wallpaper
        wallpaper.changed.connect(theme._wallpaper_changed)
        wallpaper.start()
        pretend["service"] = wallpaper
        wait(lambda: state()["ready"] and PICTURE in state()["source"], wallpaper_home)

    def wallpaper_home():
        report["steps"]["wallpaper"] = state()
        shot("2-home-wallpaper")
        ev("stack.pop(null); stack.push(settingsComponent)", window)
        wait(lambda: bool(named("backgroundSourceRow")), settings_page, delay=600)

    def clarity_buttons():
        # Made by a Repeater: found among the row's items, not its QObject children.
        rows = named("wallpaperClarityRow")
        return [item for item in (rows[0].childItems() if rows else [])
                if item.objectName().startswith("wallpaperClarity_")]

    def settings_page():
        row = named("backgroundSourceRow")[0]
        report["steps"]["settings"] = {
            "row_visible": bool(row.property("visible")),
            "buttons": [b.property("text") for b in named("backgroundWallpaperButton") + named("backgroundSceneryButton")],
            "note_visible": any(n.property("visible") for n in named("wallpaperNote")),
            "clarity_row_visible": any(r.property("visible") for r in named("wallpaperClarityRow")),
            "clarity_buttons": [b.property("text") for b in clarity_buttons()],
        }
        soft = [b for b in clarity_buttons() if b.objectName() == "wallpaperClarity_soft"]
        if soft:
            QMetaObject.invokeMethod(soft[0], "clicked")
        report["steps"]["settings"]["after_soft"] = {"clarity": theme.property("wallpaperClarity"),
                                                     "homeTint": round(theme.property("homeTint"), 3)}
        theme.setWallpaperClarity("clear")
        flick = [o for o in window.findChildren(QObject) if o.metaObject().className() == "QQuickFlickable"
                 and o.property("contentHeight") and o.property("visible")]
        if flick:
            row_y = row.mapToItem(flick[0].property("contentItem"), 0, 0).y()
            flick[0].setProperty("contentY", max(0, row_y - 180))
        QTimer.singleShot(300, lambda: (shot("3-settings-background"), go_missing()))

    def go_missing():
        pretend["picture"] = PICTURE + ".gone"
        pretend["changed"]()                          # "gsettings monitor" saw a change
        wait(lambda: not theme.property("usingWallpaper"), fallen_back)

    def fallen_back():
        report["steps"]["missing"] = state()
        report["steps"]["missing"]["note_visible"] = any(n.property("visible") for n in named("wallpaperNote"))
        shot("4-settings-missing-wallpaper")
        print(json.dumps(report), flush=True)
        app.quit()

    def wait(condition, then, seconds=10.0, delay=300):
        import time
        start = time.monotonic()

        def poll():
            try:
                ok = condition()
            except Exception:
                ok = False
            if ok or time.monotonic() - start > seconds:
                if not ok:
                    report["errors"].append(f"waited too long before {then.__name__}")
                QTimer.singleShot(delay, then)
            else:
                QTimer.singleShot(100, poll)

        poll()

    window.resize(1280, 800)
    QTimer.singleShot(2500, lambda: wait(lambda: state()["ready"], scenery_home))


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
