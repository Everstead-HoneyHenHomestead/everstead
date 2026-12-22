# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead's bundled title font: Mulish ExtraBold, the static file (SIL Open
Font License 1.1; assets/fonts/, licence in Mulish-OFL.txt). Static, not the
variable font: Qt's Canvas can't pick a weight from a variable font. Used only
for the "Everstead" title on Home. If the file is missing or can't be loaded,
the system font is used instead.

``canvas_font_family()`` is the family Qt's Canvas text must use. The desktop
names the app font, and that name may not be installed: XFCE on Wayland asks
for Cantarell, which Zorin OS doesn't have. Normal text quietly falls back to
another font, but a Canvas rejects a family it can't find and keeps its last
font, which made Home's tagline huge and the greeting tiny (0.6.10). So the
Canvas gets the family the app font really resolves to, which is always installed.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QGuiApplication

APP_DIR = Path(__file__).resolve().parent.parent
TITLE_FONT = Path("assets/fonts/Mulish-ExtraBold.ttf")


# Tried in order when even the resolved family isn't listed (shouldn't happen).
FALLBACK_FAMILIES = ("Noto Sans", "Ubuntu", "DejaVu Sans", "Liberation Sans")


def canvas_font_family(font: QFont | None = None) -> str:
    """An installed family for Canvas text: the one the app font (or ``font``)
    actually resolves to, never a name the desktop asked for but lacks.
    Call after the QGuiApplication exists."""
    installed = set(QFontDatabase.families())
    wanted = font if font is not None else QGuiApplication.font()
    for family in (wanted.family(), QFontInfo(wanted).family(), *FALLBACK_FAMILIES):
        if family in installed:
            return family
    return QFontInfo(QFont()).family()


def load_title_font(app_dir: Path = APP_DIR) -> str:
    """Registers the title font and returns its family name, or the system
    font's family when it can't be loaded."""
    path = app_dir / TITLE_FONT
    if path.is_file():
        font_id = QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        if families:
            return families[0]
    return canvas_font_family()
