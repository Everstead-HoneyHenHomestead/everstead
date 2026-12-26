# SPDX-License-Identifier: GPL-3.0-or-later
"""How Everstead's window opens (Dec 26, 0.6.16).

The first time: maximised (never full screen, so the system's taskbar stays
visible). After that, as it was left: maximised, or windowed at its last size.
Settings -> Appearance -> "When Everstead opens" can make it always open
maximised instead. Only the window's own state and size are kept, in
Everstead's settings.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QSettings, Signal, Slot

from horizon import brand

OPEN_MODES = ("asLeft", "maximised")
DEFAULT_MODE = "asLeft"
DEFAULT_SIZE = (1200, 800)
MIN_SIZE = (900, 650)
MAX_SIZE = (10000, 10000)

MODE_KEY = "window/openMode"
MAXIMISED_KEY = "window/maximised"
WIDTH_KEY = "window/width"
HEIGHT_KEY = "window/height"


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class WindowState(QObject):
    openModeChanged = Signal()

    def __init__(self, settings=None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings if settings is not None else QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)

    # The choice in Settings ------------------------------------------------

    def _get_open_mode(self) -> str:
        mode = str(self._settings.value(MODE_KEY, DEFAULT_MODE))
        return mode if mode in OPEN_MODES else DEFAULT_MODE

    openMode = Property(str, _get_open_mode, notify=openModeChanged)

    @Slot(str, result=bool)
    def setOpenMode(self, mode: str) -> bool:
        if mode not in OPEN_MODES:
            return False
        if mode != self._get_open_mode():
            self._settings.setValue(MODE_KEY, mode)
            self.openModeChanged.emit()
        return True

    # How to open this time --------------------------------------------------

    def _get_start_maximised(self) -> bool:
        if self._get_open_mode() == "maximised":
            return True
        saved = self._settings.value(MAXIMISED_KEY, None)
        if saved is None:
            return True                       # the first time: maximised
        return str(saved).lower() in ("true", "1")

    startMaximised = Property(bool, _get_start_maximised, constant=True)

    def _size(self) -> tuple[int, int]:
        width = _int(self._settings.value(WIDTH_KEY, DEFAULT_SIZE[0]), DEFAULT_SIZE[0])
        height = _int(self._settings.value(HEIGHT_KEY, DEFAULT_SIZE[1]), DEFAULT_SIZE[1])
        if not (MIN_SIZE[0] <= width <= MAX_SIZE[0] and MIN_SIZE[1] <= height <= MAX_SIZE[1]):
            return DEFAULT_SIZE
        return width, height

    def _get_start_width(self) -> int:
        return self._size()[0]

    def _get_start_height(self) -> int:
        return self._size()[1]

    # The windowed size, used when it opens windowed and when it's restored
    # from maximised.
    startWidth = Property(int, _get_start_width, constant=True)
    startHeight = Property(int, _get_start_height, constant=True)

    # Remembering -------------------------------------------------------------

    @Slot(bool)
    def rememberMaximised(self, maximised: bool) -> None:
        self._settings.setValue(MAXIMISED_KEY, bool(maximised))

    @Slot(int, int)
    def rememberSize(self, width: int, height: int) -> None:
        """The windowed size (never the maximised one)."""
        if MIN_SIZE[0] <= width <= MAX_SIZE[0] and MIN_SIZE[1] <= height <= MAX_SIZE[1]:
            self._settings.setValue(WIDTH_KEY, int(width))
            self._settings.setValue(HEIGHT_KEY, int(height))
