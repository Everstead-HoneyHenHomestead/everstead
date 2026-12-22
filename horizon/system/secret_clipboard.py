# SPDX-License-Identifier: GPL-3.0-or-later
"""Copying a password to the clipboard so it stops pasting after 30 seconds
(vault step V2).

How it works, and why (Zorin 18, GNOME 46 on Wayland; measured Dec 11 with a
test owner through XWayland, which mutter treats the same way):

- Everstead stays the clipboard's owner and hands the password out only when
  something pastes (``_PasswordData.retrieveData``). After 30 seconds (Dec
  11), or when the vault locks, it hands out empty text instead. This
  needs no focus, so it works while Everstead is in the background. (The first
  version blanked Qt's stored text, but Qt keeps a second stored copy for
  UTF-8, which is what Text Editor pastes: test step 6.)
- GNOME's compositor (mutter) keeps its own copy of the clipboard so a copy
  survives the app that made it closing. It asks for that copy within a few
  milliseconds of each copy (measured: about 40 ms), only then, and puts it
  back when the owner quits (test step 7). It ignores the password mark.
  So any request in the first half second after copying gets empty text:
  mutter keeps an empty copy, while a person, who can't switch windows and
  paste that fast, gets the password.
- The copy is also marked as a password (``x-kde-passwordManagerHint:
  secret``) for clipboard managers that respect it (KDE's does).

What can't be promised: a clipboard-history app that ignores the mark and
asks later than mutter does may keep its own copy. The page says so.
On X11 (e.g. Linux Mint Cinnamon) the same code works the same way.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import QMimeData, QObject, QTimer, Signal

PASSWORD_HINT = "x-kde-passwordManagerHint"
CLEAR_AFTER_MS = 30_000
# Requests this soon after copying come from the compositor keeping its own
# copy, not from a person pasting: they get empty text.
EARLY_SECONDS = 0.5
TEXT_FORMATS = ("text/plain;charset=utf-8", "text/plain")


def _gui_clipboard():
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    return QGuiApplication.clipboard() if isinstance(app, QGuiApplication) else None


class _PasswordData(QMimeData):
    """Clipboard data that holds no stored copy: the password is handed out
    on request, only after the first half second and until it expires."""

    def __init__(self, text: str, clock: Callable[[], float]) -> None:
        super().__init__()
        self._text: Optional[str] = text
        self._clock = clock
        self._copied = clock()

    def formats(self) -> list:
        return list(TEXT_FORMATS) + [PASSWORD_HINT]

    def hasFormat(self, mime_type: str) -> bool:
        return mime_type in self.formats()

    def retrieveData(self, mime_type: str, _kind):
        if mime_type == PASSWORD_HINT:
            return b"secret"
        if mime_type not in TEXT_FORMATS:
            return None
        if self._text is None or self._clock() - self._copied < EARLY_SECONDS:
            return ""
        return self._text

    def expire(self) -> None:
        self._text = None


class SecretClipboard(QObject):
    """Puts a password on the system clipboard; it stops pasting later."""

    # The password no longer pastes (it expired, or the vault locked).
    cleared = Signal()

    def __init__(self, clipboard=None, delay_ms: int = CLEAR_AFTER_MS,
                 clock: Callable[[], float] = time.monotonic,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._clipboard = clipboard
        self._clock = clock
        self._data: Optional[_PasswordData] = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self.clear)

    def _board(self):
        return self._clipboard if self._clipboard is not None else _gui_clipboard()

    @property
    def holds_password(self) -> bool:
        """True while a password Everstead copied may still be pasted."""
        return self._data is not None

    def copy_password(self, text: str) -> bool:
        """Copy ``text`` marked as a password; it stops pasting in 30 seconds."""
        board = self._board()
        if board is None or not text:
            return False
        self.clear(quietly=True)
        data = _PasswordData(text, self._clock)
        board.setMimeData(data)
        self._data = data
        self._timer.start()
        return True

    def copy_text(self, text: str) -> bool:
        """Copy ordinary text (a username): not cleared."""
        board = self._board()
        if board is None or not text:
            return False
        self.clear(quietly=True)
        board.setText(text)
        return True

    def clear(self, quietly: bool = False) -> None:
        """Stop the copied password pasting. Everstead stays the clipboard's
        owner, handing out empty text, so nothing needs Everstead's window."""
        self._timer.stop()
        data, self._data = self._data, None
        if data is None:
            return
        try:
            data.expire()
        except RuntimeError:
            pass        # Qt already dropped it: something else was copied since
        if not quietly:
            self.cleared.emit()
