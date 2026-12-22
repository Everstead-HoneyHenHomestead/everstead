# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen on Home, for tests/test_home_tiles.py:
measures the eight destination tiles at a few window sizes (the grid, each tile,
and the icon/name/description inside it) and can save a screenshot of each size.
Then "Show off my wallpaper": turned on with a short quiet spell, the tiles fade
(slowly, or at once for reduced motion) while the search bar, thermometer and
Notifications stay; a mouse move brings the tiles straight back.

Prints one JSON line. Usage: python tests/home_tiles_driver.py <settings> [screenshots]
"""

import gc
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
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
SIZES = [(900, 650), (1280, 800), (1920, 1080)]
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "sizes": {}}


def box(item) -> dict:
    """An item's rectangle in window coordinates."""
    top_left = item.mapToScene(QPointF(0, 0))
    return {"x": round(top_left.x(), 1), "y": round(top_left.y(), 1),
            "w": round(item.width(), 1), "h": round(item.height(), 1)}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    pending = list(SIZES)
    # A pretend name and time: never this account's real name in test results.
    greeting = engine.rootContext().contextProperty("greeting")
    greeting._name = "Sam"
    greeting._hour = lambda: 19
    greeting.refresh()

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def measure(size):
        grids = named("homeTileGrid")
        result = {"window": {"w": window.width(), "h": window.height()}}
        if grids:
            result["grid"] = box(grids[0])
            result["area"] = box(named("homeTileArea")[0])
        tiles = []
        # Repeater tiles have no QObject parent, only the grid as visual parent.
        for tile in (grids[0].childItems() if grids else []):
            if tile.objectName() != "homeTile":
                continue
            content = [c for c in tile.childItems() if c.objectName() == "homeTileContent"][0]
            labels = [c for c in content.childItems() if c.property("text") is not None]
            tiles.append({
                "tile": box(tile),
                "content": box(content),
                "fonts": [c.property("font").pixelSize() for c in labels],
                "label_widths": [round(c.property("implicitWidth"), 1) for c in labels],
            })
        result["tiles"] = tiles
        chips = []
        area = named("homeChips")
        if area:
            result["chip_area"] = box(area[0])
            for chip in area[0].childItems():
                if chip.objectName() == "homeChip":
                    chips.append({"box": box(chip), "text": chip.property("text"),
                                  "font": chip.property("contentItem").property("font").pixelSize()})
            search = [o for o in window.findChildren(QObject)
                      if "Ask Everstead or search" in str(o.property("placeholderText") or "")]
            result["search_bar"] = box(search[0].parentItem()) if search else None
        result["chips"] = chips
        hello = named("homeGreeting")
        if hello:
            result["greeting"] = box(hello[0])
            result["greeting_text"] = [named(n)[0].property("text") for n in ("homeGreetingText", "homeGreetingSubtitle")]
        result["footer_pill"] = any("Welcome to Everstead. Your computer" in str(o.property("text") or "")
                                    for o in window.findChildren(QObject))
        for key, name in (("thermometer", "temperatureButton"), ("notifications", "notificationCenterButton"),
                          ("health_card", "homeHealthCard")):
            found = named(name)
            result[key] = box(found[0]) if found else None
        title = named("homeTitleBlock")
        if title:
            result["title"] = box(title[0])
            text = named("homeTitleText")[0]
            result["title_text"] = {"w": text.width(), "h": text.height(),
                                    "boxed": any(o.objectName() == "homeTitlePanel"
                                                 for o in window.findChildren(QObject))}
        report["sizes"][f"{size[0]}x{size[1]}"] = result

    def shown(item) -> float:
        """How visible an item really is: its opacity times its parents'."""
        value = 1.0
        while item is not None:
            if not item.property("visible"):
                return 0.0
            value *= item.property("opacity")
            item = item.parentItem()
        return round(value, 3)

    def header():
        items = window.findChildren(QObject)
        search = [o for o in items if "Ask Everstead or search" in str(o.property("placeholderText") or "")]
        notes = named("notificationCenterButton")
        temp = named("temperatureButton")
        return {"search": shown(search[0]) if search else None,
                "notifications": shown(notes[0]) if notes else None,
                "thermometer": shown(temp[0]) if temp else None}

    mode = engine.rootContext().contextProperty("wallpaperMode")
    fade = report["fade"] = {}

    def tiles_opacity():
        tiles = round(named("homeTileArea")[0].property("opacity"), 3)
        chips = round(named("homeChips")[0].property("opacity"), 3)
        title = round(named("homeTitleBlock")[0].property("opacity"), 3)
        fade.setdefault("chips_follow", []).append(chips == tiles)
        fade.setdefault("title_follows", []).append(title == tiles)
        hello = round(named("homeGreeting")[0].property("opacity"), 3)
        fade.setdefault("greeting_follows", []).append(hello == tiles)
        return tiles

    theme = engine.rootContext().contextProperty("horizonTheme")

    def title_closeups():
        """Close-ups of the title in Light and Dark (with the picture behind)."""
        window.resize(1280, 800)
        shots = report["title_closeups"] = []

        def grab(name, then):
            def later():
                block = named("homeTitleBlock")[0]
                where = box(block)
                image = window.grabWindow()
                if SHOTS:
                    from PySide6.QtCore import QRect
                    image.copy(QRect(int(where["x"]) - 20, int(where["y"]) - 16,
                                     int(where["w"]) + 40, int(where["h"]) + 32)).save(
                        os.path.join(SHOTS, f"title-{name}.png"))
                shots.append(name)
                then()
            QTimer.singleShot(900, later)

        def back_to_light():
            theme.setTheme("Light")
            QTimer.singleShot(600, wallpaper_steps)

        grab("light", lambda: (theme.setTheme("Dark"), grab("dark", back_to_light)))

    def wallpaper_steps():
        window.resize(1280, 800)
        fade["off"] = tiles_opacity()
        mode._read_animations = lambda done: done(True)       # never this PC's real setting
        mode._timer.setInterval(300)
        mode.setEnabled(True)
        QTimer.singleShot(700, fading)

    def fading():
        fade["idle"] = mode.property("idle")
        fade["mid_fade"] = tiles_opacity()          # 400 ms into a 1.5 s fade
        QTimer.singleShot(1600, faded)

    def faded():
        fade["faded"] = tiles_opacity()
        fade["header_faded"] = header()
        image = window.grabWindow()
        if SHOTS:
            image.save(os.path.join(SHOTS, "home-1280x800-faded.png"))
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        QTest.mouseMove(window, QPoint(640, 500))
        QTimer.singleShot(0, back)

    def back():
        fade["after_move"] = tiles_opacity()
        fade["idle_after_move"] = mode.property("idle")
        mode._read_animations = lambda done: done(False)      # the desktop asks for reduced motion
        mode._set_reduce_motion(True)
        QTimer.singleShot(500, reduced)

    def reduced():
        fade["reduced_at_once"] = tiles_opacity()   # 200 ms after going quiet
        mode.setEnabled(False)
        fade["after_off"] = tiles_opacity()
        resting()

    # The cursor resting still over the window (the 0.6.4 retest): hover
    # events, repeated moves to the same spot and the fade itself redrawing
    # under the cursor must not count as someone being there.
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    spot = QPoint(230, 450)                         # on the Health tile

    def resting(reduce=False):
        mode._read_animations = lambda done: done(not reduce)
        mode._set_reduce_motion(reduce)
        mode.setEnabled(True)
        QTest.mouseMove(window, spot)               # arrives, then rests
        repeats = {"left": 20}

        def same_spot_again():                      # Wayland may repeat the position
            if repeats["left"]:
                repeats["left"] -= 1
                QTest.mouseMove(window, spot)
                QTimer.singleShot(100, same_spot_again)

        same_spot_again()
        QTimer.singleShot(2800 if not reduce else 2500, lambda: rested(reduce))

    def rested(reduce):
        key = "resting_reduced" if reduce else "resting"
        fade[key] = {"opacity": tiles_opacity(), "idle": mode.property("idle")}
        if SHOTS and not reduce:
            window.grabWindow().save(os.path.join(SHOTS, "home-1280x800-faded-cursor-over.png"))
        QTest.mouseMove(window, QPoint(spot.x() + 40, spot.y() + 10))   # a real move
        fade[key]["after_real_move"] = tiles_opacity()
        if not reduce:
            QTimer.singleShot(100, lambda: resting(True))
        else:
            mode.setEnabled(False)
            answer_open()

    def answer_open():
        """An answer open: the group fills the space again, answer then compact tiles."""
        window.resize(900, 650)
        engine.rootContext().contextProperty("assistant").ask("free up space")

        def opened():
            window.grabWindow()
            panel, compact, chips = (named(n)[0] for n in ("homeAnswerPanel", "compactTiles", "homeChips"))
            report["answer"] = {"panel": box(panel), "compact": box(compact), "chips": box(chips),
                                "visible": [panel.property("visible"), compact.property("visible")],
                                "window": {"w": window.width(), "h": window.height()}}
            if SHOTS:
                window.grabWindow().save(os.path.join(SHOTS, "home-900x650-answer.png"))
            print(json.dumps(report), flush=True)
            app.quit()

        QTimer.singleShot(1500, opened)

    def next_size():
        if not pending:
            title_closeups()
            return
        size = pending.pop(0)
        window.resize(*size)
        window.grabWindow()                   # draw a frame: layouts settle as on screen

        def settled():
            image = window.grabWindow()
            measure(size)
            if SHOTS:
                image.save(os.path.join(SHOTS, f"home-{size[0]}x{size[1]}.png"))
            QTimer.singleShot(50, next_size)

        QTimer.singleShot(600, settled)

    QTimer.singleShot(2500, next_size)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
