# SPDX-License-Identifier: GPL-3.0-or-later
"""'Show off my wallpaper' (Dec 21, 0.6.3): the idle watch behind Home's
fading tiles, and the reduced-motion setting read through horizon/system/motion.py."""

import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings

from horizon import wallpaper_mode as wm
from horizon.system import motion


@pytest.fixture
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)


def wait_for(condition, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def make(settings, quiet_ms=50, animations=True):
    return wm.WallpaperMode(settings=settings, quiet_ms=quiet_ms, read_animations=lambda done: done(animations))


def test_off_by_default_and_never_goes_idle(qt_app, settings):
    mode = make(settings)
    assert mode.enabled is False
    assert not wait_for(lambda: mode.idle, 0.2)


def test_turning_it_on_is_remembered(qt_app, settings):
    mode = make(settings)
    mode.setEnabled(True)
    assert settings.value(wm.SETTING, type=bool) is True
    assert make(settings).enabled is True


def test_goes_idle_after_the_quiet_spell_and_input_brings_it_back(qt_app, settings):
    mode = make(settings)
    mode.setEnabled(True)
    assert wait_for(lambda: mode.idle)
    for event in (move(10, 10), QEvent(QEvent.Type.KeyPress)):
        mode.eventFilter(None, event)
        assert mode.idle is False                   # at once, not after a delay
        assert wait_for(lambda: mode.idle)          # and it counts again


def move(x, y):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    point = QPointF(x, y)
    return QMouseEvent(QEvent.Type.MouseMove, point, point, point, Qt.NoButton, Qt.NoButton, Qt.NoModifier)


def test_a_resting_cursor_is_not_input(qt_app, settings):
    """the 0.6.4 retest: the cursor resting over the window kept the tiles up."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QHoverEvent
    mode = make(settings)
    mode.setEnabled(True)
    mode.eventFilter(None, move(200, 300))            # arrives…
    assert wait_for(lambda: mode.idle)                # …and rests
    mode.eventFilter(None, move(200, 300))            # the same spot again
    here = QPointF(200, 300)
    mode.eventFilter(None, QHoverEvent(QEvent.Type.HoverMove, here, here, here))
    mode.eventFilter(None, QEvent(QEvent.Type.HoverEnter))
    mode.eventFilter(None, QEvent(QEvent.Type.ToolTip))
    assert mode.idle is True
    mode.eventFilter(None, move(201, 300))            # a real move, even a small one
    assert mode.idle is False


def test_other_events_are_not_input(qt_app, settings):
    mode = make(settings)
    mode.setEnabled(True)
    assert wait_for(lambda: mode.idle)
    mode.eventFilter(None, QEvent(QEvent.Type.Paint))
    assert mode.idle is True


def test_input_is_never_swallowed(qt_app, settings):
    mode = make(settings)
    mode.setEnabled(True)
    assert mode.eventFilter(None, QEvent(QEvent.Type.KeyPress)) is False


def test_turning_it_off_shows_the_tiles(qt_app, settings):
    mode = make(settings)
    mode.setEnabled(True)
    assert wait_for(lambda: mode.idle)
    mode.setEnabled(False)
    assert mode.idle is False
    assert not wait_for(lambda: mode.idle, 0.2)


def test_reduced_motion_comes_from_the_desktop(qt_app, settings):
    mode = make(settings, animations=False)
    mode.setEnabled(True)
    assert wait_for(lambda: mode.reduceMotion)
    calm = make(settings, animations=True)
    assert not wait_for(lambda: calm.reduceMotion, 0.2)


# The system setting --------------------------------------------------------

GNOME = ["/usr/bin/gsettings", "get", "org.gnome.desktop.interface", "enable-animations"]
CINNAMON = ["/usr/bin/gsettings", "get", "org.cinnamon.desktop.interface", "enable-animations"]


def found(_name):
    return "/usr/bin/gsettings"


@pytest.mark.parametrize("desktop", ["zorin:GNOME", "ubuntu:GNOME", "pop:GNOME", ""])
def test_gnome_family_asks_the_gnome_key_first(desktop):
    assert motion.queries(desktop, which=found) == [GNOME, CINNAMON]


def test_mint_cinnamon_asks_its_own_key_first():
    assert motion.queries("X-Cinnamon", which=found) == [CINNAMON, GNOME]


def test_no_gsettings_means_nothing_to_ask():
    assert motion.queries("GNOME", which=lambda _: None) == []


@pytest.mark.parametrize("output, answer", [
    ("true\n", True), ("false\n", False), ("@mb nothing\n", None), ("", None), (None, None)])
def test_reading_the_answer(output, answer):
    assert motion.parse(output) is answer


def test_real_reader_falls_back_to_animations_on(qt_app, settings, monkeypatch):
    """With nothing that answers (a missing program), the fade still animates."""
    monkeypatch.setattr(motion, "queries", lambda desktop: [["/nonexistent/gsettings", "get", "x", "y"]])
    mode = wm.WallpaperMode(settings=settings, quiet_ms=50)
    answers = []
    mode._read_with_gsettings(answers.append)
    assert wait_for(lambda: answers == [True])
    assert mode.reduceMotion is False


def test_real_reader_takes_the_first_answer(qt_app, settings, monkeypatch):
    monkeypatch.setattr(motion, "queries", lambda desktop: [
        ["/nonexistent/gsettings"], ["/bin/echo", "false"], ["/bin/echo", "true"]])
    mode = wm.WallpaperMode(settings=settings, quiet_ms=50)
    answers = []
    mode._read_with_gsettings(answers.append)
    assert wait_for(lambda: answers == [False])
