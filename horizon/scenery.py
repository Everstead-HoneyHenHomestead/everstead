# SPDX-License-Identifier: GPL-3.0-or-later
"""Scenery backgrounds: the pictures shown behind Everstead's pages.

Paths are worked out from Everstead's own folder, never from the folder
Everstead was started in. If a picture is missing or can't be read, the
caller gets an empty answer and Everstead quietly uses its plain colours.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QImageReader

# The folder that holds main.py, assets/ and qml/.
APP_DIR = Path(__file__).resolve().parent.parent

BACKGROUNDS = {
    "Light": Path("assets/backgrounds/light/sunrise-countryside.jpg"),
    "Dark": Path("assets/backgrounds/dark/twilight-lake.jpg"),
}

@dataclass(frozen=True)
class Veil:
    """How a theme lays its colour over the picture (0 = none, 1 = solid).

    The veil colour is the theme's own `background` colour.
    """

    home: float     # Home shows the picture clearly
    page: float     # busier pages keep it calm behind their text
    card: float     # how solid cards and panels are over the picture


# Each theme has its own numbers (see docs/design/THEME_PLAN.md).
VEILS = {
    "Light": Veil(home=0.28, page=0.86, card=0.97),
    "Dark": Veil(home=0.48, page=0.88, card=0.86),
}


# The desktop's own wallpaper behind Home: Settings -> Appearance -> "Wallpaper
# clarity" (Dec 26). Clear, the default, is close to the real picture: the
# title and greeting keep their own halo and the search bar, chips and tiles
# their glass, so text stays readable. Soft is the 0.6.x look, for busy pictures.
WALLPAPER_CLARITIES = ("clear", "balanced", "soft")
DEFAULT_WALLPAPER_CLARITY = "clear"
# Home's veil over the wallpaper, per clarity and theme.
WALLPAPER_HOME_VEILS = {
    "clear": {"Light": 0.06, "Dark": 0.14},
    "balanced": {"Light": 0.22, "Dark": 0.34},
    "soft": {"Light": 0.40, "Dark": 0.56},
}
# The blur (MultiEffect's 0-1 amount; 0 = none, so no blur layer at all).
WALLPAPER_BLUR = {"clear": 0.0, "balanced": 0.15, "soft": 0.35}
# The soft glow behind Home's title and greeting (qml/SoftScrim.qml), strongest
# where the veil is weakest. Soft's veil already does the job.
WALLPAPER_TEXT_SCRIM = {"clear": 0.6, "balanced": 0.4, "soft": 0.0}


def veil(theme: str) -> Veil:
    """The veil for a theme (Light's if the theme is unknown)."""
    return VEILS.get(theme, VEILS["Light"])


# Cross-fade time for theme changes, in milliseconds.
FADE_MS = 300


def background_path(theme: str, app_dir: Path = APP_DIR) -> Path | None:
    """The picture for a theme, or None if it is missing or isn't a readable image."""
    relative = BACKGROUNDS.get(theme)
    if relative is None:
        return None
    path = Path(app_dir) / relative
    try:
        if not path.is_file() or not os.access(path, os.R_OK):
            return None
    except OSError:
        return None
    if not QImageReader(str(path)).canRead():
        return None
    return path


def background_url(theme: str, app_dir: Path = APP_DIR) -> str:
    """The picture as a file:// URL for QML, or "" when there is no usable picture."""
    path = background_path(theme, app_dir)
    return QUrl.fromLocalFile(str(path)).toString() if path else ""


def with_opacity(color: str, opacity: float) -> str:
    """Turn "#rrggbb" into Qt's "#aarrggbb" with the given opacity."""
    value = color.lstrip("#")
    if len(value) != 6:
        return color
    alpha = max(0, min(255, round(opacity * 255)))
    return f"#{alpha:02x}{value}"
