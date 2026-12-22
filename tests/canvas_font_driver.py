"""Runs the real Everstead window off-screen on Home with a chosen app font, for
tests/test_canvas_fonts.py. Under XFCE on Wayland the desktop names Cantarell,
which Zorin OS doesn't have; Home's Canvas-drawn tagline and greeting must still
come out at their own sizes (0.6.10).

Saves the title and greeting canvases as pictures and measures the dark "ink"
in them. Prints one JSON line.
Usage: python tests/canvas_font_driver.py <settings> <shots> [app font family]
"""

import gc
import json
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import Q_ARG, Q_RETURN_ARG, QMetaObject, QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication, QImage  # noqa: E402
import PySide6.QtWidgets as widgets  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
SHOTS = sys.argv[2]
FAMILY = sys.argv[3] if len(sys.argv) > 3 else ""
report: dict = {"errors": []}


class FontApp(widgets.QApplication):
    """The app font the desktop would hand over (e.g. XFCE's Cantarell)."""

    def __init__(self, *args):
        super().__init__(*args)
        if FAMILY:
            self.setFont(QFont(FAMILY, 11))


def ink(path: str, top: int = 0) -> dict | None:
    """Box around the solid dark pixels (the letters, not the soft halo)."""
    image = QImage(path)
    xs, ys = [], []
    for y in range(top, image.height()):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            if colour.alpha() > 200 and colour.lightness() < 120:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return {"left": min(xs), "right": image.width() - 1 - max(xs), "top": min(ys),
            "h": max(ys) - min(ys) + 1, "w": max(xs) - min(xs) + 1, "canvas_w": image.width(),
            "canvas_h": image.height()}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    context = engine.rootContext()
    greeting = context.contextProperty("greeting")
    greeting._name = "Sam"                    # never this account's real name
    greeting._hour = lambda: 19
    greeting.refresh()
    context.contextProperty("horizonTheme").setTheme("Light")
    report["app_font"] = app.font().family()
    report["canvas_family"] = context.contextProperty("canvasFontFamily")
    from PySide6.QtGui import QFontDatabase
    installed = set(QFontDatabase.families())
    report["asked_installed"] = bool(FAMILY) and FAMILY in installed
    report["canvas_family_installed"] = report["canvas_family"] in installed
    window.resize(1280, 800)

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def save(name):
        item = named(name)[0]
        path = os.path.join(SHOTS, name + ".png")
        ok = QMetaObject.invokeMethod(item, "save", Q_RETURN_ARG(bool), Q_ARG(str, path))
        report.setdefault("saved", {})[name] = ok
        return path, item

    def measure():
        try:
            path, title = save("homeTitleText")
            # The tagline sits below the 40 px title: measure only that band.
            top = int(title.property("pad") + title.property("titleSize") + 4)
            report["tagline"] = ink(path, top)
            report["tagline_size"] = title.property("taglineSize")
            report["title_canvas"] = {"w": title.width(), "h": title.height()}
            path, text = save("homeGreetingText")
            report["greeting"] = ink(path)
            report["greeting_size"] = text.property("pixelSize")
            window.grabWindow().save(os.path.join(SHOTS, "home.png"))
        except Exception as error:  # noqa: BLE001 - reported to the test
            report["errors"].append(repr(error))
        print("CANVAS " + json.dumps(report), flush=True)
        app.quit()

    QTimer.singleShot(2500, measure)


original_exec = QGuiApplication.exec


def fake_exec(app):
    drive(app)
    return original_exec()


FontApp.exec = fake_exec
widgets.QApplication = FontApp
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
