# SPDX-License-Identifier: GPL-3.0-or-later
"""Home's greeting (Dec 21): "Good morning, Alex" above the search bar.

Morning is 5:00–11:59, afternoon 12:00–17:59 and evening the rest of the day.
Without a full name on the account, it's just "Good evening". It updates by
itself when the time of day changes.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QDateTime, QObject, QTimer, Property, Signal

from horizon.system import user_account

SUBTITLE = "Your computer, made simpler."
CHECK_MS = 60_000


def part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


def greeting_text(hour: int, name: str = "") -> str:
    words = f"Good {part_of_day(hour)}"
    return f"{words}, {name}" if name else words


class Greeting(QObject):
    """``text`` ("Good evening, Alex") and ``subtitle`` for Home."""

    textChanged = Signal()

    def __init__(self, name: Optional[str] = None, hour: Optional[Callable[[], int]] = None,
                 parent=None):
        super().__init__(parent)
        self._name = user_account.first_name() if name is None else name
        self._hour = hour or (lambda: QDateTime.currentDateTime().time().hour())
        self._text = greeting_text(self._hour(), self._name)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    @Property(str, notify=textChanged)
    def text(self) -> str:
        return self._text

    @Property(str, constant=True)
    def subtitle(self) -> str:
        return SUBTITLE

    def refresh(self) -> None:
        text = greeting_text(self._hour(), self._name)
        if text != self._text:
            self._text = text
            self.textChanged.emit()
