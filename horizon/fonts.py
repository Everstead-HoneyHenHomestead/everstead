# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead's bundled title font: Mulish ExtraBold, the static file (SIL Open
Font License 1.1; assets/fonts/, licence in Mulish-OFL.txt). Static, not the
variable font: Qt's Canvas can't pick a weight from a variable font. Used only
for the "Everstead" title on Home. If the file is missing or can't be loaded,
the system font is used instead.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFontDatabase, QGuiApplication

APP_DIR = Path(__file__).resolve().parent.parent
TITLE_FONT = Path("assets/fonts/Mulish-ExtraBold.ttf")


def load_title_font(app_dir: Path = APP_DIR) -> str:
    """Registers the title font and returns its family name, or the system
    font's family when it can't be loaded."""
    path = app_dir / TITLE_FONT
    if path.is_file():
        font_id = QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        if families:
            return families[0]
    return QGuiApplication.font().family()
