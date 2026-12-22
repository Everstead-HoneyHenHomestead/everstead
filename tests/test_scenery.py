# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for scenery backgrounds: finding the pictures, falling back to plain
colours, and keeping every text colour readable (WCAG AA) over any picture."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication, QSettings

from horizon import scenery
from horizon.scenery import (
    APP_DIR,
    BACKGROUNDS,
    background_path,
    background_url,
    with_opacity,
)
from horizon.theme_manager import TRANSLUCENT_COLORS, ThemeManager

THEMES = ThemeManager.THEMES


# ----------------------------------------------------------------------
# Finding the pictures
# ----------------------------------------------------------------------


def test_app_dir_is_the_project_folder():
    assert (APP_DIR / "main.py").is_file()
    assert (APP_DIR / "qml" / "Main.qml").is_file()


@pytest.mark.parametrize("theme", ["Light", "Dark"])
def test_real_pictures_are_found(theme):
    path = background_path(theme)
    assert path == APP_DIR / BACKGROUNDS[theme]
    assert background_url(theme).startswith("file:///")
    assert background_url(theme).endswith(BACKGROUNDS[theme].name)


def test_paths_do_not_depend_on_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert background_path("Light") == APP_DIR / BACKGROUNDS["Light"]
    assert background_path("Light").is_absolute()


def test_custom_app_folder(tmp_path):
    target = tmp_path / BACKGROUNDS["Dark"]
    target.parent.mkdir(parents=True)
    shutil.copy(APP_DIR / BACKGROUNDS["Dark"], target)
    assert background_path("Dark", tmp_path) == target
    assert background_path("Light", tmp_path) is None


def test_missing_picture_gives_no_url(tmp_path):
    assert background_path("Light", tmp_path) is None
    assert background_url("Light", tmp_path) == ""


def test_corrupt_picture_is_treated_as_missing(tmp_path):
    target = tmp_path / BACKGROUNDS["Light"]
    target.parent.mkdir(parents=True)
    target.write_bytes(b"this is not a picture")
    assert background_path("Light", tmp_path) is None
    assert background_url("Light", tmp_path) == ""


def test_folder_in_place_of_picture(tmp_path):
    (tmp_path / BACKGROUNDS["Light"]).mkdir(parents=True)
    assert background_path("Light", tmp_path) is None


def test_unknown_theme():
    assert background_path("Sepia") is None
    assert background_url("Sepia") == ""


def test_with_opacity():
    assert with_opacity("#ffffff", 1.0) == "#ffffffff"
    assert with_opacity("#ffffff", 0.0) == "#00ffffff"
    assert with_opacity("#222b26", 0.86) == "#db222b26"
    assert with_opacity("transparent", 0.5) == "transparent"


# ----------------------------------------------------------------------
# ThemeManager: the On/Off setting and the quiet fallback
# ----------------------------------------------------------------------


class FakeApp:
    """Stands in for QGuiApplication: ThemeManager only sets its palette."""

    def setPalette(self, palette):
        self.palette = palette


@pytest.fixture
def settings_dir(tmp_path):
    """Keep test settings away from your real Everstead settings."""
    QCoreApplication.instance() or QCoreApplication([])
    folder = tmp_path / "settings"
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(folder))
    yield folder
    QSettings.setPath(
        QSettings.NativeFormat,
        QSettings.UserScope,
        os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")),
    )


def test_picture_shows_only_once_loaded(settings_dir):
    theme = ThemeManager(FakeApp())
    assert theme.sceneryEnabled is True                      # On by default
    assert theme.sceneryShowing is False                     # not loaded yet
    assert theme.pageBackground == THEMES[theme.themeName]["background"]
    assert theme.surface == THEMES[theme.themeName]["surface"]

    theme.setPictureReady(theme.themeName, True)
    assert theme.sceneryShowing is True
    assert theme.pageBackground == "transparent"
    assert theme.surface == with_opacity(
        THEMES[theme.themeName]["surface"], scenery.veil(theme.themeName).card
    )
    # Pop-ups stay solid so nothing shows through them.
    assert theme.overlay == THEMES[theme.themeName]["surface"]


def test_missing_pictures_fall_back_to_plain_colours(settings_dir, tmp_path):
    theme = ThemeManager(FakeApp(), app_dir=tmp_path / "empty")
    assert theme.lightBackgroundUrl == ""
    assert theme.darkBackgroundUrl == ""
    # Even if QML wrongly reported a picture as loaded, nothing changes.
    theme.setPictureReady("Light", True)
    theme.setPictureReady("Dark", True)
    assert theme.sceneryShowing is False
    assert theme.pageBackground == THEMES[theme.themeName]["background"]
    for name in TRANSLUCENT_COLORS:
        assert getattr(theme, name) == THEMES[theme.themeName][name]


def test_failed_load_falls_back(settings_dir):
    theme = ThemeManager(FakeApp())
    theme.setPictureReady(theme.themeName, True)
    theme.setPictureReady(theme.themeName, False)            # e.g. Image.Error
    assert theme.sceneryShowing is False
    assert theme.pageBackground == THEMES[theme.themeName]["background"]


def test_off_setting_is_remembered(settings_dir):
    theme = ThemeManager(FakeApp())
    theme.setPictureReady(theme.themeName, True)
    theme.setSceneryEnabled(False)
    assert theme.sceneryShowing is False
    assert theme.pageBackground == THEMES[theme.themeName]["background"]

    again = ThemeManager(FakeApp())
    assert again.sceneryEnabled is False
    again.setSceneryEnabled(True)
    assert ThemeManager(FakeApp()).sceneryEnabled is True


def test_each_theme_uses_its_own_picture(settings_dir):
    theme = ThemeManager(FakeApp())
    theme.setTheme("Light")
    theme.setPictureReady("Dark", True)
    assert theme.sceneryShowing is False                     # the light one isn't ready
    theme.setTheme("Dark")
    assert theme.sceneryShowing is True
    theme.setTheme("Light")                                  # leave the default alone


def test_veil_follows_the_theme(settings_dir):
    theme = ThemeManager(FakeApp())
    for name in ("Light", "Dark", "Light"):
        theme.setTheme(name)
        theme.setPictureReady(name, True)
        assert theme.homeTint == scenery.VEILS[name].home
        assert theme.pageTint == scenery.VEILS[name].page
        assert theme.surface == with_opacity(THEMES[name]["surface"], scenery.VEILS[name].card)


def test_veil_numbers_match_the_plan():
    assert scenery.VEILS["Light"] == scenery.Veil(home=0.28, page=0.86, card=0.97)
    assert scenery.VEILS["Dark"] == scenery.Veil(home=0.48, page=0.88, card=0.86)
    assert scenery.veil("Sepia") == scenery.VEILS["Light"]


def test_colours_match_the_theme_plan():
    """ThemeManager uses exactly the colours approved in THEME_PLAN.md."""
    import re
    plan = (APP_DIR / "docs" / "design" / "THEME_PLAN.md").read_text()
    for theme in ("Light", "Dark"):
        section = plan[plan.index(f"## {theme} colours"):]
        section = section[:section.index("\n## ", 5)]
        listed = dict(re.findall(r"\| `(\w+)` \| `(#[0-9a-f]{6})`", section))
        assert listed == THEMES[theme]


# ----------------------------------------------------------------------
# Readability: WCAG AA over the worst possible picture
# ----------------------------------------------------------------------
#
# The checks assume the very darkest (black) and very brightest (white)
# picture pixel behind every piece of text, so they hold for any picture.

# Text that can sit anywhere, including straight on the page (titles,
# subtitles, "Show details" links outside cards).
PAGE_TEXT_ROLES = ["text", "textStrong", "muted", "secondary", "accentStrong"]
# Status words (green / amber / red) only ever appear inside cards.
CARD_TEXT_ROLES = ["good", "warning", "danger"]
TEXT_ROLES = PAGE_TEXT_ROLES + CARD_TEXT_ROLES
# Every fill text can sit on. The see-through ones are made see-through
# over the picture; rowHover and rowSelected always stay solid.
CARD_FILLS = list(TRANSLUCENT_COLORS)
SOLID_FILLS = ["rowHover", "rowSelected"]
AA_TEXT = 4.5
AA_LARGE = 3.0      # icons and large symbols (the accent colour)


def _rgb(color: str) -> tuple[float, float, float]:
    value = color.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb) -> float:
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _over(top, opacity, below):
    return tuple(opacity * t + (1 - opacity) * b for t, b in zip(top, below))


def backgrounds(theme: str):
    """Every background text can sit on, as (description, colour) pairs.

    Picture off: the plain page and every plain fill.
    Picture on: text directly on the page (titles, subtitles, links outside
    cards) over the page veil, and every card over the Home and page veils.
    Text on Home always sits on a card or glass panel, never on the bare
    Home veil, which is kept light on purpose to show the picture.
    """
    colors = {name: _rgb(value) for name, value in THEMES[theme].items()}
    numbers = scenery.veil(theme)
    found = []
    for fill in ["background"] + CARD_FILLS + SOLID_FILLS:
        found.append((f"plain {fill}", colors[fill]))
    for pixel_name, pixel in (("black", (0, 0, 0)), ("white", (255, 255, 255))):
        page = _over(colors["background"], numbers.page, pixel)
        home = _over(colors["background"], numbers.home, pixel)
        found.append((f"page over {pixel_name}", page))
        for fill in CARD_FILLS:
            found.append((f"{fill} on page over {pixel_name}",
                          _over(colors[fill], numbers.card, page)))
            found.append((f"{fill} on Home over {pixel_name}",
                          _over(colors[fill], numbers.card, home)))
    return found


def _is_bare_page(where: str) -> bool:
    return where in ("plain background", "page over black", "page over white")


@pytest.mark.parametrize("theme", ["Light", "Dark"])
@pytest.mark.parametrize("role", TEXT_ROLES)
def test_text_passes_aa_everywhere(theme, role):
    color = _rgb(THEMES[theme][role])
    places = backgrounds(theme)
    if role in CARD_TEXT_ROLES:
        places = [(where, bg) for where, bg in places if not _is_bare_page(where)]
    failures = [
        f"{where}: {contrast(color, bg):.2f}"
        for where, bg in places
        if contrast(color, bg) < AA_TEXT
    ]
    assert not failures, f"{theme} {role} is hard to read on: " + ", ".join(failures)


@pytest.mark.parametrize("theme", ["Light", "Dark"])
def test_accent_symbols_pass_large_text_contrast(theme):
    color = _rgb(THEMES[theme]["accent"])
    worst = min(contrast(color, bg) for _where, bg in backgrounds(theme))
    assert worst >= AA_LARGE


@pytest.mark.parametrize("theme", ["Light", "Dark"])
def test_selected_buttons_are_readable(theme):
    colors = THEMES[theme]
    assert contrast(_rgb(colors["selectionText"]), _rgb(colors["selection"])) >= AA_TEXT


@pytest.mark.parametrize("theme", ["Light", "Dark"])
def test_home_is_lighter_than_other_pages(theme):
    numbers = scenery.veil(theme)
    assert 0 < numbers.home < numbers.page < 1
    assert 0 < numbers.card <= 1
