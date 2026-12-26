# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings -> Appearance -> Background: "My desktop wallpaper" (Dec 21, 0.6.4).

The desktop's wallpaper setting is read-only (gsettings get/monitor only), the
picture must be a still image, changes are followed live, and Everstead's own
scenery is used whenever the wallpaper can't be shown.
"""

import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtGui import QColor, QImage

from horizon import desktop_wallpaper_service as dws
from horizon import scenery
from horizon.system import desktop_wallpaper as dw


def found(_name):
    return "/usr/bin/gsettings"


# Where each desktop keeps it -------------------------------------------------

@pytest.mark.parametrize("desktop", ["zorin:GNOME", "ubuntu:GNOME", "pop:GNOME", "GNOME", "Budgie:GNOME"])
def test_gnome_family_reads_light_and_dark_keys(desktop):
    assert dw.read_commands(desktop, which=found) == {
        "light": ["/usr/bin/gsettings", "get", "org.gnome.desktop.background", "picture-uri"],
        "dark": ["/usr/bin/gsettings", "get", "org.gnome.desktop.background", "picture-uri-dark"],
    }
    assert dw.monitor_command(desktop, which=found) == [
        "/usr/bin/gsettings", "monitor", "org.gnome.desktop.background"]


def test_mint_cinnamon_has_one_picture_for_both():
    commands = dw.read_commands("X-Cinnamon", which=found)
    assert commands["light"] == commands["dark"] == [
        "/usr/bin/gsettings", "get", "org.cinnamon.desktop.background", "picture-uri"]


@pytest.mark.parametrize("desktop", ["XFCE", "zorin:XFCE", "KDE", "COSMIC", "MATE", "LXQt", ""])
def test_unknown_desktop_never_borrows_gnomes_picture(desktop):
    """XFCE (Zorin Lite, Xubuntu, Mint XFCE) and others may still have GNOME's
    keys installed, holding an old picture: nothing is read at all."""
    assert dw.keys_for(desktop) is None
    assert dw.read_commands(desktop, which=found) == {}
    assert dw.monitor_command(desktop, which=found) == []


def test_no_gsettings_means_nothing_to_read():
    assert dw.read_commands("GNOME", which=lambda _: None) == {}
    assert dw.monitor_command("GNOME", which=lambda _: None) == []


def test_only_ever_reads_never_changes():
    for desktop in ("GNOME", "X-Cinnamon"):
        commands = list(dw.read_commands(desktop, which=found).values()) + [dw.monitor_command(desktop, which=found)]
        assert {command[1] for command in commands} <= {"get", "monitor"}


@pytest.mark.parametrize("output, path", [
    ("'file:///home/alex/.config/background'\n", "/home/alex/.config/background"),   # Zorin's copy
    ("'file:///usr/share/backgrounds/My%20Lake.jpg'\n", "/usr/share/backgrounds/My Lake.jpg"),
    ("'/usr/share/backgrounds/plain.png'", "/usr/share/backgrounds/plain.png"),
    ("'file://localhost/tmp/a.png'", "/tmp/a.png"),
    ("''\n", None),
    ("", None),
    (None, None),
    ("'https://example.com/a.jpg'", None),
    ("'file://otherhost/a.jpg'", None),
])
def test_reading_the_setting(output, path):
    assert dw.parse_uri(output) == (Path(path) if path else None)


# Is it a still picture? --------------------------------------------------------

# Two 1x1 frames: an animated GIF, built by hand (Qt can't write GIFs).
TWO_FRAME_GIF = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"
                 + (b"\x21\xf9\x04\x00\x0a\x00\x00\x00"
                    b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00") * 2
                 + b"\x3b")


@pytest.fixture
def qt_app():
    from PySide6.QtGui import QGuiApplication
    return QCoreApplication.instance() or QGuiApplication([])


def picture(path: Path, color="#336699", fmt="PNG") -> Path:
    image = QImage(40, 30, QImage.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path), fmt)
    return path


def test_still_pictures_pass(qt_app, tmp_path):
    assert dws.still_image(picture(tmp_path / "a.png")) == ""
    # Zorin's ~/.config/background has no extension: read by content.
    no_extension = tmp_path / "background"
    picture(tmp_path / "b.jpg", fmt="JPG").rename(no_extension)
    assert dws.still_image(no_extension) == ""


def test_what_cant_be_shown(qt_app, tmp_path):
    assert dws.still_image(None) == "no setting"
    assert dws.still_image(tmp_path / "gone.jpg") == "missing"
    slideshow = tmp_path / "zorin-timed.xml"
    slideshow.write_text("<background><static><file>/a.jpg</file></static></background>")
    assert dws.still_image(slideshow) == "not a picture"
    moving = tmp_path / "moving.gif"
    moving.write_bytes(TWO_FRAME_GIF)
    assert dws.still_image(moving) == "moving"


# The service (pretend gsettings) ------------------------------------------------

class Desktop:
    """Pretend gsettings: values per key, and a record of every command."""

    def __init__(self, light, dark=None):
        self.values = {"picture-uri": light, "picture-uri-dark": dark}
        self.commands = []
        self.monitor = None

    def run(self, command, done):
        self.commands.append(command)
        value = self.values.get(command[-1])
        done(None if value is None else f"'file://{value}'\n")

    def start_monitor(self, command, changed):
        self.commands.append(command)
        self.monitor = changed


def wait_for(condition, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def service(desktop, check=None):
    wallpaper = dws.DesktopWallpaper(desktop="GNOME", run=desktop.run, start_monitor=desktop.start_monitor,
                                     which=found, check=check)
    wallpaper.start()
    return wallpaper


def test_light_and_dark_pictures(qt_app, tmp_path):
    light, dark = picture(tmp_path / "day.png"), picture(tmp_path / "night.png", "#112233")
    wallpaper = service(Desktop(str(light), str(dark)))
    assert wait_for(lambda: wallpaper.checked)
    assert wallpaper.available and wallpaper.reason == ""
    assert wallpaper.lightUrl.startswith(f"file://{light}?v=")
    assert wallpaper.darkUrl.startswith(f"file://{dark}?v=")


def test_odd_file_names_stay_one_path(qt_app, tmp_path):
    odd = picture(tmp_path / "Lake #2? (copy).png")
    wallpaper = service(Desktop(str(odd).replace("#", "%23").replace("?", "%3F")))
    assert wait_for(lambda: wallpaper.checked)
    assert wallpaper.available
    assert dws.QUrl(wallpaper.lightUrl).toLocalFile() == str(odd)
    assert dws.QUrl(wallpaper.lightUrl).query() == "v=1"
    # The window reports a failed load in its own decoded spelling: still recognised.
    wallpaper.markUnreadable(dws.QUrl(wallpaper.lightUrl).toString())
    assert not wallpaper.available


def test_no_dark_picture_uses_the_light_one(qt_app, tmp_path):
    light = picture(tmp_path / "day.png")
    wallpaper = service(Desktop(str(light)))
    assert wait_for(lambda: wallpaper.checked)
    assert wallpaper.darkUrl == wallpaper.lightUrl != ""


def test_never_runs_anything_but_get_and_monitor(qt_app, tmp_path):
    desktop = Desktop(str(picture(tmp_path / "day.png")))
    wallpaper = service(desktop)
    assert wait_for(lambda: wallpaper.checked)
    assert {command[1] for command in desktop.commands} == {"get", "monitor"}


@pytest.mark.parametrize("make, reason", [
    (lambda tmp: str(tmp / "gone.jpg"), "can't be found"),
    (lambda tmp: str((tmp / "show.xml").write_text("<background/>") and tmp / "show.xml"), "slideshow"),
    (lambda tmp: str((tmp / "m.gif").write_bytes(TWO_FRAME_GIF) and tmp / "m.gif"), "moving picture"),
])
def test_falls_back_with_a_plain_reason(qt_app, tmp_path, make, reason):
    wallpaper = service(Desktop(make(tmp_path)))
    assert wait_for(lambda: wallpaper.checked)
    assert not wallpaper.available
    assert reason in wallpaper.reason and "Everstead" in wallpaper.reason


def test_follows_a_new_setting_live(qt_app, tmp_path):
    first, second = picture(tmp_path / "a.png"), picture(tmp_path / "b.png", "#aa3300")
    desktop = Desktop(str(first))
    wallpaper = service(desktop)
    assert wait_for(lambda: wallpaper.checked)
    desktop.values["picture-uri"] = str(second)
    desktop.monitor()                                   # gsettings monitor printed a line
    assert wait_for(lambda: str(second) in wallpaper.lightUrl)


def test_follows_a_replaced_file_at_the_same_path(qt_app, tmp_path):
    """Zorin keeps ~/.config/background and replaces the file."""
    path = picture(tmp_path / "background")
    wallpaper = service(Desktop(str(path)))
    assert wait_for(lambda: wallpaper.checked)
    before = wallpaper.lightUrl
    time.sleep(0.05)
    replacement = picture(tmp_path / "new.png", "#ffcc00")
    replacement.replace(path)
    assert wait_for(lambda: wallpaper.lightUrl != before)
    assert wallpaper.lightUrl.split("?")[0] == before.split("?")[0]   # same file, loaded again


def test_unchanged_picture_is_not_reloaded(qt_app, tmp_path):
    desktop = Desktop(str(picture(tmp_path / "a.png")))
    wallpaper = service(desktop)
    assert wait_for(lambda: wallpaper.checked)
    before = wallpaper.lightUrl
    wallpaper.refresh()
    QCoreApplication.processEvents()
    time.sleep(0.2)
    QCoreApplication.processEvents()
    assert wallpaper.lightUrl == before


def test_a_picture_the_window_cant_open_falls_back(qt_app, tmp_path):
    wallpaper = service(Desktop(str(picture(tmp_path / "a.png"))))
    assert wait_for(lambda: wallpaper.checked)
    wallpaper.markUnreadable(wallpaper.lightUrl)
    assert not wallpaper.available and "couldn't open" in wallpaper.reason


def test_no_gsettings_falls_back(qt_app):
    wallpaper = dws.DesktopWallpaper(desktop="KDE", run=lambda c, d: d(None), which=lambda _: None,
                                     start_monitor=lambda c, f: None)
    wallpaper.start()
    assert wait_for(lambda: wallpaper.checked)
    assert not wallpaper.available and "doesn't share" in wallpaper.reason


# The theme ---------------------------------------------------------------------

class FakeApp:
    def setPalette(self, palette):
        pass


class FakeWallpaper(dws.QObject):
    changed = dws.Signal()

    def __init__(self, url="", checked=True, reason=""):
        super().__init__()
        self._url, self.checked, self.reason = url, checked, reason

    @property
    def available(self):
        return bool(self._url)

    def url(self, dark):
        return self._url

    def markUnreadable(self, url):
        self._url, self.reason = "", "Everstead couldn't open your wallpaper picture."
        self.changed.emit()


@pytest.fixture
def private_settings(tmp_path):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path / "settings"))
    yield
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))


def theme_with(wallpaper):
    from horizon.theme_manager import ThemeManager
    return ThemeManager(FakeApp(), wallpaper=wallpaper)


def test_desktop_wallpaper_is_the_default(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert theme.backgroundSource == "wallpaper"
    assert theme.usingWallpaper is True
    assert theme.lightBackgroundUrl == theme.darkBackgroundUrl == "file:///w.png?v=1"
    assert theme.wallpaperNote == ""


def test_wallpaper_starts_clear(qt_app, private_settings):
    # Dec 26: close to the real wallpaper by default; the text keeps its halo.
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert theme.wallpaperClarity == "clear"
    assert theme.wallpaperBlur == 0
    assert theme.textHaloPasses == 2
    for name in ("Light", "Dark"):
        theme.setTheme(name)
        assert theme.homeTint == scenery.WALLPAPER_HOME_VEILS["clear"][name] < scenery.veil(name).home


def test_wallpaper_clarity_steps_up_to_today_s_soft_look(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    tints, blurs = [], []
    for clarity in ("clear", "balanced", "soft"):
        theme.setWallpaperClarity(clarity)
        tints.append(theme.homeTint)
        blurs.append(theme.wallpaperBlur)
    assert tints == sorted(tints) and len(set(tints)) == 3
    assert blurs == sorted(blurs) and len(set(blurs)) == 3
    # Soft is the 0.6.12 look: veil 0.40 / 0.56 and blur 0.35, single halo.
    assert theme.homeTint == 0.40 and theme.wallpaperBlur == 0.35 and theme.textHaloPasses == 1
    theme.setTheme("Dark")
    assert theme.homeTint == 0.56


def test_wallpaper_clarity_is_remembered_and_checked(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    theme.setWallpaperClarity("balanced")
    theme.setWallpaperClarity("blurry")              # not a choice: ignored
    assert theme_with(FakeWallpaper("file:///w.png?v=1")).wallpaperClarity == "balanced"


def test_clarity_leaves_everstead_s_scenery_alone(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    theme.setBackgroundSource("scenery")
    for clarity in ("clear", "soft"):
        theme.setWallpaperClarity(clarity)
        assert theme.homeTint == scenery.veil("Light").home
        assert theme.textHaloPasses == 1


def test_choosing_scenery_is_remembered(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    theme.setBackgroundSource("scenery")
    assert theme.usingWallpaper is False
    assert theme.lightBackgroundUrl.endswith("sunrise-countryside.jpg")
    assert theme_with(FakeWallpaper("file:///w.png?v=1")).backgroundSource == "scenery"


def test_unusable_wallpaper_shows_scenery_with_a_note(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("", reason="Your wallpaper is a moving picture, so …"))
    assert theme.usingWallpaper is False
    assert theme.lightBackgroundUrl.endswith("sunrise-countryside.jpg")
    assert theme.darkBackgroundUrl.endswith("twilight-lake.jpg")
    assert theme.wallpaperNote.startswith("Your wallpaper is a moving picture")
    assert theme.homeTint == scenery.veil("Light").home


def test_window_load_failure_switches_to_scenery(qt_app, private_settings):
    wallpaper = FakeWallpaper("file:///w.png?v=1")
    theme = theme_with(wallpaper)
    theme.pictureFailed("file:///w.png?v=1")
    assert theme.usingWallpaper is False
    assert theme.lightBackgroundUrl.endswith("sunrise-countryside.jpg")
    assert "couldn't open" in theme.wallpaperNote


def test_scenery_failing_never_touches_the_wallpaper(qt_app, private_settings):
    wallpaper = FakeWallpaper("file:///w.png?v=1")
    theme = theme_with(wallpaper)
    theme.setBackgroundSource("scenery")
    theme.pictureFailed(theme.lightBackgroundUrl)
    assert wallpaper.available


def test_without_a_wallpaper_reader_scenery_shows(qt_app, private_settings):
    theme = theme_with(None)
    assert theme.usingWallpaper is False
    assert theme.lightBackgroundUrl.endswith("sunrise-countryside.jpg")
    assert "can't be read" in theme.wallpaperNote


# New install or upgrade (Dec 21) -------------------------------------------

def stored(name):
    from horizon import brand
    return QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP).value(name)


def test_new_install_starts_with_the_wallpaper_and_no_tip(qt_app, private_settings):
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert theme.backgroundSource == "wallpaper" and theme.backgroundTip == ""
    assert stored("appearance/backgroundSource") == "wallpaper"     # kept on later starts
    assert theme_with(FakeWallpaper("file:///w.png?v=1")).backgroundSource == "wallpaper"


def test_upgrade_keeps_the_scenery_and_tips_once(qt_app, private_settings):
    from horizon import brand
    QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP).setValue("appearance/theme", "Dark")
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert theme.backgroundSource == "scenery" and theme.usingWallpaper is False
    assert "Settings → Appearance → Background" in theme.backgroundTip
    theme.backgroundTipShown()
    again = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert again.backgroundSource == "scenery" and again.backgroundTip == ""


def test_welcome_decides_new_or_upgrade(qt_app, private_settings):
    from horizon import brand
    from horizon.theme_manager import ThemeManager
    # The migration or another part may have written already: the welcome's
    # start-up decision ("show" = new) wins.
    QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP).setValue("migration/done", True)
    assert ThemeManager(FakeApp(), wallpaper=None, fresh_install=True).backgroundSource == "wallpaper"


def test_a_choice_already_made_is_kept(qt_app, private_settings):
    from horizon import brand
    QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP).setValue("appearance/backgroundSource", "wallpaper")
    QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP).setValue("appearance/theme", "Dark")
    theme = theme_with(FakeWallpaper("file:///w.png?v=1"))
    assert theme.backgroundSource == "wallpaper" and theme.backgroundTip == ""


def test_xfce_shows_everstead_scenery_not_gnomes_old_picture(qt_app, tmp_path):
    """gsettings is installed and GNOME's key holds a real picture, but the
    desktop is XFCE: Everstead never asks, and explains why it shows its own."""
    old = str(picture(tmp_path / "gnome-default.png"))
    asked: list = []

    def run(command, done):
        asked.append(command)
        done(f"'file://{old}'\n")

    wallpaper = dws.DesktopWallpaper(desktop="XFCE", run=run, which=lambda _: "/usr/bin/gsettings",
                                     start_monitor=lambda c, f: asked.append(c))
    wallpaper.start()
    assert wait_for(lambda: wallpaper.checked)
    assert asked == []
    assert not wallpaper.available and "doesn't share" in wallpaper.reason
