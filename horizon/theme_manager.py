# SPDX-License-Identifier: GPL-3.0-or-later
"""Central appearance and color management for Everstead."""

from pathlib import Path

from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot
from PySide6.QtGui import QGuiApplication, QPalette, QColor

from horizon import scenery
from horizon import brand

# Card and panel colours that become slightly see-through while a
# background picture is showing.
TRANSLUCENT_COLORS = ("surface", "surfaceHover", "subtle", "subtleAlt", "panel", "input")


class ThemeManager(QObject):
    themeChanged = Signal()
    # Separate from themeChanged so a picture finishing loading (which
    # changes colours) never re-triggers the picture's own source binding.
    sceneryEnabledChanged = Signal()
    # Which picture (Everstead's scenery or the desktop wallpaper), and its address.
    backgroundChanged = Signal()
    wallpaperClarityChanged = Signal()

    BACKGROUND_SOURCES = ("wallpaper", "scenery")
    BACKGROUND_TIP = ("New: Everstead can show your own desktop wallpaper behind it. "
                      "Choose it in Settings → Appearance → Background.")

    THEMES = {
        "Light": {
            "background": "#eaf0f6",
            "surface": "#ffffff",
            "surfaceHover": "#f6f7f8",
            "text": "#123354",
            "textStrong": "#123354",
            "muted": "#3d5873",
            "secondary": "#3d5873",
            "accent": "#085c86",
            "accentStrong": "#064564",
            "border": "#dbe0e5",
            "borderStrong": "#94a3b2",
            "focus": "#085c86",
            "selection": "#b9e4fa",
            "selectionText": "#123354",
            "subtle": "#dae2ea",
            "subtleAlt": "#e2e9f0",
            "panel": "#dae2ea",
            "panelBorder": "#dbe0e5",
            "rowHover": "#f6f7f8",
            "rowSelected": "#c4e9fb",
            "divider": "#edf0f2",
            "input": "#eceff1",
            "good": "#24603b",
            "warning": "#7a500c",
            "danger": "#a33636",
            # Tick boxes, radio buttons and switches (qml/HorizonStyle): at least 3:1
            # against every background they sit on (WCAG 1.4.11; tests/test_control_style.py).
            "controlBorder": "#3d5873",
            "controlFill": "#085c86",
            "controlTick": "#ffffff",
            "focusRing": "#064564",
            # Chosen choice buttons (Settings, Home's strong chips), apart from
            # selected rows and highlighted text, so tick boxes stay visible (0.6.54).
            "chosen": "#085c86",
            "chosenText": "#ffffff",
        },
        "Dark": {
            "background": "#1c2330",
            "surface": "#283245",
            "surfaceHover": "#313d53",
            "text": "#edf2f8",
            "textStrong": "#e2e9f3",
            "muted": "#afbbcb",
            "secondary": "#bcc7d6",
            "accent": "#8fb4e0",
            "accentStrong": "#a6c5ea",
            "border": "#43516a",
            "borderStrong": "#5d6e8a",
            "focus": "#7aa6dc",
            "selection": "#35527a",
            "selectionText": "#f2f6fb",
            "subtle": "#303c52",
            "subtleAlt": "#2c374b",
            "panel": "#242e3f",
            "panelBorder": "#43516a",
            "rowHover": "#313d53",
            "rowSelected": "#2f4566",
            "divider": "#3f4c63",
            "input": "#242e3f",
            "good": "#7fca99",
            "warning": "#e3b25e",
            "danger": "#f2a6a6",
            "controlBorder": "#a3b4cc",
            "controlFill": "#8fb4e0",
            "controlTick": "#14263d",
            "focusRing": "#cfe2f8",
            # Same as "selection": Dark looks exactly as before 0.6.54.
            "chosen": "#35527a",
            "chosenText": "#f2f6fb",
        },
    }

    def __init__(self, app, parent=None, app_dir: Path = scenery.APP_DIR, wallpaper=None,
                 fresh_install=None):
        super().__init__(parent)
        self._app = app
        self._settings = QSettings(
            brand.SETTINGS_ORG, brand.SETTINGS_APP
        )

        saved_theme = self._settings.value("appearance/theme", "Light")

        if saved_theme not in self.THEMES:
            saved_theme = "Light"

        self._theme_name = saved_theme

        # Background pictures: on unless the user turned them off.
        self._scenery_enabled = self._settings.value(
            "appearance/backgroundPicture", True, type=bool
        )
        self._picture_urls = {
            name: scenery.background_url(name, app_dir) for name in self.THEMES
        }
        # Background: the desktop's wallpaper or Everstead's scenery.
        # ``wallpaper`` is a DesktopWallpaper (read-only), or None (scenery only).
        # New installs start with the wallpaper; an upgrade keeps the scenery it
        # had and gets a one-time tip (Dec 21). ``fresh_install`` comes from
        # the welcome's start state; without it, no saved settings at all = new.
        source = self._settings.value("appearance/backgroundSource", None)
        if source not in self.BACKGROUND_SOURCES:
            if fresh_install is None:
                fresh_install = not self._settings.allKeys()
            source = "wallpaper" if fresh_install else "scenery"
            self._settings.setValue("appearance/backgroundSource", source)
            if not fresh_install:
                self._settings.setValue("appearance/backgroundTipPending", True)
        self._background_source = source
        clarity = self._settings.value("appearance/wallpaperClarity", scenery.DEFAULT_WALLPAPER_CLARITY)
        self._wallpaper_clarity = (clarity if clarity in scenery.WALLPAPER_CLARITIES
                                   else scenery.DEFAULT_WALLPAPER_CLARITY)
        self._wallpaper = wallpaper
        if wallpaper is not None:
            wallpaper.changed.connect(self._wallpaper_changed)
        # Set by the QML layer once each picture has actually loaded.
        self._picture_ready = {name: False for name in self.THEMES}

        self._apply_palette()

    def _scenery_showing(self):
        return (
            self._scenery_enabled
            and bool(self._picture_url(self._theme_name))
            and self._picture_ready.get(self._theme_name, False)
        )

    def _using_wallpaper(self):
        """The wallpaper is chosen and usable (or still being read at start-up)."""
        if self._background_source != "wallpaper" or self._wallpaper is None:
            return False
        return self._wallpaper.available or not self._wallpaper.checked

    def _picture_url(self, name):
        if self._using_wallpaper():
            return self._wallpaper.url(name == "Dark")
        return self._picture_urls.get(name, "")

    def _wallpaper_changed(self):
        self.backgroundChanged.emit()
        self.themeChanged.emit()

    def _color(self, name):
        color = self.THEMES[self._theme_name][name]
        if name in TRANSLUCENT_COLORS and self._scenery_showing():
            return scenery.with_opacity(color, scenery.veil(self._theme_name).card)
        return color

    def _apply_palette(self):
        colors = self.THEMES[self._theme_name]
        palette = QPalette()

        palette_roles = {
            QPalette.ColorRole.Window: colors["background"],
            QPalette.ColorRole.WindowText: colors["textStrong"],
            QPalette.ColorRole.Base: colors["surface"],
            QPalette.ColorRole.AlternateBase: colors["subtleAlt"],
            QPalette.ColorRole.Text: colors["text"],
            QPalette.ColorRole.PlaceholderText: colors["muted"],
            QPalette.ColorRole.Button: colors["subtle"],
            QPalette.ColorRole.ButtonText: colors["textStrong"],
            QPalette.ColorRole.Highlight: colors["selection"],
            QPalette.ColorRole.HighlightedText: colors["selectionText"],
            QPalette.ColorRole.ToolTipBase: colors["surface"],
            QPalette.ColorRole.ToolTipText: colors["text"],
        }

        for role, color in palette_roles.items():
            for group in (
                QPalette.ColorGroup.Active,
                QPalette.ColorGroup.Inactive,
                QPalette.ColorGroup.Disabled,
            ):
                palette.setColor(group, role, QColor(color))

        self._app.setPalette(palette)

    @Property(str, notify=themeChanged)
    def themeName(self):
        return self._theme_name

    @Property(bool, notify=themeChanged)
    def isDark(self):
        return self._theme_name == "Dark"

    @Property(str, notify=themeChanged)
    def background(self):
        return self._color("background")

    @Property(str, notify=themeChanged)
    def surface(self):
        return self._color("surface")

    @Property(str, notify=themeChanged)
    def surfaceHover(self):
        return self._color("surfaceHover")

    @Property(str, notify=themeChanged)
    def text(self):
        return self._color("text")

    @Property(str, notify=themeChanged)
    def textStrong(self):
        return self._color("textStrong")

    @Property(str, notify=themeChanged)
    def muted(self):
        return self._color("muted")

    @Property(str, notify=themeChanged)
    def secondary(self):
        return self._color("secondary")

    @Property(str, notify=themeChanged)
    def accent(self):
        return self._color("accent")

    @Property(str, notify=themeChanged)
    def accentStrong(self):
        return self._color("accentStrong")

    @Property(str, notify=themeChanged)
    def border(self):
        return self._color("border")

    @Property(str, notify=themeChanged)
    def borderStrong(self):
        return self._color("borderStrong")

    @Property(str, notify=themeChanged)
    def focus(self):
        return self._color("focus")

    @Property(str, notify=themeChanged)
    def controlBorder(self):
        return self._color("controlBorder")

    @Property(str, notify=themeChanged)
    def controlFill(self):
        return self._color("controlFill")

    @Property(str, notify=themeChanged)
    def controlTick(self):
        return self._color("controlTick")

    @Property(str, notify=themeChanged)
    def focusRing(self):
        return self._color("focusRing")

    @Property(str, notify=themeChanged)
    def chosen(self):
        return self._color("chosen")

    @Property(str, notify=themeChanged)
    def chosenText(self):
        return self._color("chosenText")

    @Property(str, notify=themeChanged)
    def selection(self):
        return self._color("selection")

    @Property(str, notify=themeChanged)
    def selectionText(self):
        return self._color("selectionText")

    @Property(str, notify=themeChanged)
    def subtle(self):
        return self._color("subtle")

    @Property(str, notify=themeChanged)
    def subtleAlt(self):
        return self._color("subtleAlt")

    @Property(str, notify=themeChanged)
    def panel(self):
        return self._color("panel")

    @Property(str, notify=themeChanged)
    def panelBorder(self):
        return self._color("panelBorder")

    @Property(str, notify=themeChanged)
    def rowHover(self):
        return self._color("rowHover")

    @Property(str, notify=themeChanged)
    def rowSelected(self):
        return self._color("rowSelected")

    @Property(str, notify=themeChanged)
    def divider(self):
        return self._color("divider")

    @Property(str, notify=themeChanged)
    def input(self):
        return self._color("input")

    @Property(str, notify=themeChanged)
    def good(self):
        return self._color("good")

    @Property(str, notify=themeChanged)
    def warning(self):
        return self._color("warning")

    @Property(str, notify=themeChanged)
    def danger(self):
        return self._color("danger")

    # Background pictures --------------------------------------------

    @Property(bool, notify=sceneryEnabledChanged)
    def sceneryEnabled(self):
        """The user's choice: show a background picture (On) or plain colors (Off)."""
        return self._scenery_enabled

    @Property(bool, notify=themeChanged)
    def sceneryShowing(self):
        """True while a picture is really on screen (turned on and loaded)."""
        return self._scenery_showing()

    @Property(str, notify=backgroundChanged)
    def lightBackgroundUrl(self):
        return self._picture_url("Light")

    @Property(str, notify=backgroundChanged)
    def darkBackgroundUrl(self):
        return self._picture_url("Dark")

    @Property(str, notify=backgroundChanged)
    def backgroundSource(self):
        """The user's choice: "wallpaper" (My desktop wallpaper) or "scenery"."""
        return self._background_source

    @Property(bool, notify=backgroundChanged)
    def usingWallpaper(self):
        """True while the desktop's wallpaper is the picture (blurred a little)."""
        return self._using_wallpaper()

    @Property(str, notify=backgroundChanged)
    def wallpaperNote(self):
        """Why the wallpaper was chosen but scenery shows ("" otherwise)."""
        if self._background_source != "wallpaper":
            return ""
        if self._wallpaper is None:
            return "Your desktop's wallpaper can't be read here, so Everstead is showing its own scenery."
        if self._using_wallpaper():
            return ""
        return self._wallpaper.reason

    @Slot(str)
    def setBackgroundSource(self, source):
        if source not in self.BACKGROUND_SOURCES or source == self._background_source:
            return
        self._background_source = source
        self._settings.setValue("appearance/backgroundSource", source)
        self.backgroundChanged.emit()
        self.themeChanged.emit()

    @Property(str, constant=True)
    def backgroundTip(self):
        """The one-time upgrade tip about the new Background choice ("" once shown)."""
        if self._settings.value("appearance/backgroundTipPending", False, type=bool):
            return self.BACKGROUND_TIP
        return ""

    @Slot()
    def backgroundTipShown(self):
        self._settings.setValue("appearance/backgroundTipPending", False)

    @Slot(str)
    def pictureFailed(self, url):
        """The window couldn't load a picture: if it was the wallpaper, use scenery."""
        if self._using_wallpaper() and url:
            self._wallpaper.markUnreadable(url)

    @Property(str, notify=themeChanged)
    def pageBackground(self):
        """The page fill: see-through while a picture shows, plain otherwise."""
        return "transparent" if self._scenery_showing() else self._color("background")

    @Property(str, notify=themeChanged)
    def overlay(self):
        """Always-solid fill for pop-ups, so text behind them never shows through."""
        return self.THEMES[self._theme_name]["surface"]

    @Property(float, notify=themeChanged)
    def homeTint(self):
        if self._using_wallpaper():
            return scenery.WALLPAPER_HOME_VEILS[self._wallpaper_clarity][self._theme_name]
        return scenery.veil(self._theme_name).home

    @Property(str, notify=wallpaperClarityChanged)
    def wallpaperClarity(self):
        """How softened the wallpaper is behind Home: "clear", "balanced" or "soft"."""
        return self._wallpaper_clarity

    @Property(float, notify=wallpaperClarityChanged)
    def wallpaperBlur(self):
        """The wallpaper's blur amount (0 = none) for the chosen clarity."""
        return scenery.WALLPAPER_BLUR[self._wallpaper_clarity]

    @Property(int, notify=themeChanged)
    def textHaloPasses(self):
        """How many times Home's title and greeting draw their halo: twice over a
        clearer wallpaper, where the veil does less of the work."""
        return 2 if self._using_wallpaper() and self._wallpaper_clarity != "soft" else 1

    @Property(float, notify=themeChanged)
    def textScrim(self):
        """How strong the soft glow behind Home's title and greeting is (0 = none):
        it stands in for the veil where the wallpaper is left clear."""
        if not self._using_wallpaper():
            return 0.0
        return scenery.WALLPAPER_TEXT_SCRIM[self._wallpaper_clarity]

    @Slot(str)
    def setWallpaperClarity(self, clarity):
        if clarity not in scenery.WALLPAPER_CLARITIES or clarity == self._wallpaper_clarity:
            return
        self._wallpaper_clarity = clarity
        self._settings.setValue("appearance/wallpaperClarity", clarity)
        self.wallpaperClarityChanged.emit()
        self.themeChanged.emit()

    @Property(float, notify=themeChanged)
    def pageTint(self):
        return scenery.veil(self._theme_name).page

    # Pages and answers stay at most this wide, centred, so buttons stay near
    # their text on wide screens (0.6.40). Home's search box is 720.
    CONTENT_MAX_WIDTH = 980

    @Property(int, constant=True)
    def contentMaxWidth(self):
        return self.CONTENT_MAX_WIDTH

    @Property(int, constant=True)
    def fadeDuration(self):
        return scenery.FADE_MS

    @Slot(bool)
    def setSceneryEnabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self._scenery_enabled:
            return
        self._scenery_enabled = enabled
        self._settings.setValue("appearance/backgroundPicture", enabled)
        self.sceneryEnabledChanged.emit()
        self.themeChanged.emit()

    @Slot(str, bool)
    def setPictureReady(self, name, ready):
        """Called by QML when a picture finishes loading (or fails)."""
        if name not in self._picture_ready or self._picture_ready[name] == bool(ready):
            return
        self._picture_ready[name] = bool(ready)
        self.themeChanged.emit()

    @Slot(str)
    def setTheme(self, name):
        if name not in self.THEMES or name == self._theme_name:
            return

        self._theme_name = name
        self._settings.setValue("appearance/theme", name)
        self._apply_palette()
        self.themeChanged.emit()
