# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead's icons and the system tray, adapted to the desktop.

- The full-colour app icon (``assets/icons/everstead.svg`` and its PNG sizes)
  is the window, taskbar and About icon.
- The tray uses the one-colour icon (``everstead-symbolic*``). Its grey is
  recoloured to the panel's text colour where Everstead knows the panel's
  colour (see ``PANELS``); elsewhere the designed grey, which reads on both
  dark and light bars, is kept.
- When Health has something marked "Needs attention", a small dot is drawn
  over the tray icon (the icon files themselves are never changed).

Desktops show tray icons through StatusNotifierItem, which Qt's
QSystemTrayIcon speaks. Some desktops have no tray at all; then
``tray_available()`` is False and Everstead behaves like a normal window.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

ICON_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "icons"
APP_ICON = ICON_DIR / "everstead.svg"
APP_SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
TRAY_ICON = ICON_DIR / "everstead-symbolic.svg"
TRAY_SIZES = (16, 22, 32)
# Sizes the tray may ask for; each is drawn from the SVG (with the dot if needed).
TRAY_DRAW_SIZES = (16, 22, 24, 32, 48, 64)
DESIGN_GREY = "#bebebe"
LIGHT_TEXT = "#f2f2f2"       # for dark panels
DARK_TEXT = "#2e3436"        # for light panels
DOT_COLOUR = "#e5533d"       # Everstead's "Needs attention" red-orange
# The app id: the menu entry, icon and AppStream file all use it (Dec 14),
# so the Software app and the window list recognise Everstead.
DESKTOP_FILE_NAME = "com.honeyhenhomestead.Everstead"


@dataclass(frozen=True)
class Panel:
    """How a desktop's panel (where tray icons sit) is coloured."""

    name: str
    colour: str          # "dark", "light", "scheme" (follows light/dark) or "unknown"


# Matched against XDG_CURRENT_DESKTOP's parts, first match wins.
PANELS: tuple[tuple[str, Panel], ...] = (
    ("zorin", Panel("Zorin taskbar", "scheme")),      # follows Zorin's light/dark mode
    ("cosmic", Panel("COSMIC panel", "scheme")),
    ("x-cinnamon", Panel("Cinnamon panel", "dark")),   # Mint-Y panels are dark by default
    ("cinnamon", Panel("Cinnamon panel", "dark")),
    ("ubuntu", Panel("GNOME top bar", "dark")),
    ("gnome", Panel("GNOME top bar", "dark")),         # the top bar is dark in both modes
    ("kde", Panel("Plasma panel", "scheme")),
    ("mate", Panel("MATE panel", "unknown")),
    ("xfce", Panel("Xfce panel", "unknown")),
)
UNKNOWN_PANEL = Panel("tray", "unknown")


def panel_for(environ: Mapping[str, str]) -> Panel:
    """The panel this desktop shows tray icons on."""
    parts = [part.strip().lower() for part in environ.get("XDG_CURRENT_DESKTOP", "").split(":")]
    for key, panel in PANELS:
        if key in parts:
            return panel
    return UNKNOWN_PANEL


def tray_colour(panel: Panel, scheme: str) -> str:
    """The tray icon's colour. ``scheme`` is "dark", "light" or "unknown"."""
    if panel.colour == "dark":
        return LIGHT_TEXT
    if panel.colour == "light":
        return DARK_TEXT
    if panel.colour == "scheme" and scheme == "dark":
        return LIGHT_TEXT
    if panel.colour == "scheme" and scheme == "light":
        return DARK_TEXT
    return DESIGN_GREY


def scheme_name(color_scheme) -> str:
    """Qt's colour scheme as "dark", "light" or "unknown"."""
    name = getattr(color_scheme, "name", str(color_scheme)).lower()
    return name if name in ("dark", "light") else "unknown"


def app_icon():
    """The full-colour icon: the SVG plus every PNG size."""
    from PySide6.QtGui import QIcon

    icon = QIcon()
    for size in APP_SIZES:
        png = ICON_DIR / f"everstead-{size}.png"
        if png.is_file():
            icon.addFile(str(png))
    if APP_ICON.is_file():
        icon.addFile(str(APP_ICON))
    return icon


def tray_icon(colour: str = DESIGN_GREY, dot: bool = False):
    """The one-colour tray icon in ``colour``, with the attention dot if asked."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

    source = QIcon(str(TRAY_ICON)) if TRAY_ICON.is_file() else QIcon()
    icon = QIcon()
    for size in TRAY_DRAW_SIZES:
        png = ICON_DIR / f"everstead-symbolic-{size}.png"
        image = QImage(str(png)) if png.is_file() else source.pixmap(size, size).toImage()
        if image.isNull():
            continue
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        if image.width() != size:
            image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if colour.lower() != DESIGN_GREY:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(image.rect(), QColor(colour))
        if dot:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            radius = max(3.0, size * 0.22)
            centre = (size - radius - 0.5, size - radius - 0.5)
            painter.setPen(Qt.PenStyle.NoPen)
            # A clear ring so the dot stands out from the icon under it.
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.drawEllipse(QRectF(centre[0] - radius - 1, centre[1] - radius - 1,
                                       2 * radius + 2, 2 * radius + 2))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setBrush(QColor(DOT_COLOUR))
            painter.drawEllipse(QRectF(centre[0] - radius, centre[1] - radius, 2 * radius, 2 * radius))
        painter.end()
        icon.addPixmap(QPixmap.fromImage(image))
    return icon


def tray_available() -> bool:
    """Is there a tray (StatusNotifierItem host or classic tray) to show an icon in?"""
    try:
        from PySide6.QtWidgets import QSystemTrayIcon
    except ImportError:
        return False
    return QSystemTrayIcon.isSystemTrayAvailable()
