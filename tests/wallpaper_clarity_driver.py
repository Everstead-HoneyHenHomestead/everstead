# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and photographs Home on a pretend
desktop wallpaper, for tests/test_wallpaper_clarity.py and before/after shots
(Settings -> Appearance -> "Wallpaper clarity": Clear / Balanced / Soft).

For each picture named on the command line, in Light and Dark: Home at each
clarity (just one shot if the setting doesn't exist yet), then Home with the
tiles faded by "Show off my wallpaper". Never this PC's real wallpaper setting:
gsettings is pretend; only the picture files named are read. Prints one JSON line.
Usage: python tests/wallpaper_clarity_driver.py <settings> <shots or ""> <picture>...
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
from horizon import brand  # noqa: E402
_settings = QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
_settings.setValue("appearance/backgroundSource", "wallpaper")
_settings.setValue("appearance/theme", "Light")
_settings.sync()
SHOTS = sys.argv[2]
PICTURES = sys.argv[3:]
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "shots": []}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    from horizon.desktop_wallpaper_service import DesktopWallpaper

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    context = engine.rootContext()
    theme = context.contextProperty("horizonTheme")
    mode = context.contextProperty("wallpaperMode")
    pretend = {"picture": PICTURES[0]}
    has_clarity = theme.property("wallpaperClarity") is not None
    report["has_clarity"] = has_clarity

    def run(command, done):
        done(f"'file://{pretend['picture']}'\n")

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def ev(code, target=window):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def state(label):
        veil = named("homeVeil")
        return {
            "shot": label,
            "dark": bool(theme.property("isDark")),
            "clarity": theme.property("wallpaperClarity") if has_clarity else "",
            "homeTint": round(theme.property("homeTint"), 3),
            "veilOpacity": round(veil[0].property("opacity"), 3) if veil else None,
            "blurOn": bool(ev("pictures.layer.enabled")),
            "blur": round(named("wallpaperBlur")[0].property("blur"), 3) if named("wallpaperBlur") else None,
            "source": named("lightPicture")[0].property("source").toString(),
        }

    def shot(label):
        report["shots"].append(state(label))
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, label + ".png"))

    # The plan: one list of steps, each run after the window settles.
    steps = []
    for index, picture in enumerate(PICTURES):
        name = os.path.splitext(os.path.basename(picture))[0][:24]
        steps.append(("picture", picture))
        for theme_name in ("Light", "Dark"):
            steps.append(("theme", theme_name))
            for clarity in (("clear", "balanced", "soft") if has_clarity else ("today",)):
                steps.append(("clarity", clarity))
                steps.append(("shot", f"{index + 1}-{name}-{theme_name.lower()}-{clarity}"))
            if has_clarity:
                steps.append(("clarity", "clear"))
            steps.append(("fade", True))
            steps.append(("shot", f"{index + 1}-{name}-{theme_name.lower()}-faded"))
            steps.append(("fade", False))

    def next_step():
        if not steps:
            print(json.dumps(report), flush=True)
            app.quit()
            return
        kind, value = steps.pop(0)
        if kind == "picture":
            pretend["picture"] = value
            if "service" not in pretend:
                service = DesktopWallpaper(desktop="GNOME", run=run, which=lambda _: "/usr/bin/gsettings",
                                           start_monitor=lambda command, changed: pretend.update(changed=changed))
                theme._wallpaper = service
                service.changed.connect(theme._wallpaper_changed)
                service.start()
                pretend["service"] = service
            else:
                pretend["changed"]()
            wait(lambda: value in named("lightPicture")[0].property("source").toString()
                 and bool(ev("lightPicture.status === Image.Ready && "
                             "(!horizonTheme.isDark || darkPicture.status === Image.Ready)")), next_step, delay=900)
        elif kind == "theme":
            theme.setTheme(value)
            QTimer.singleShot(900, next_step)
        elif kind == "clarity":
            if has_clarity:
                theme.setWallpaperClarity(value)
            QTimer.singleShot(700, next_step)
        elif kind == "fade":
            if value:
                mode.setEnabled(True)
            mode._set_idle(value)
            if not value:
                mode.setEnabled(False)
            QTimer.singleShot(2200 if value else 500, next_step)
        else:
            shot(value)
            QTimer.singleShot(100, next_step)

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
                    report["errors"].append(f"waited too long ({then.__name__})")
                QTimer.singleShot(delay, then)
            else:
                QTimer.singleShot(100, poll)

        poll()

    window.resize(1280, 800)
    QTimer.singleShot(2500, next_step)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
