# SPDX-License-Identifier: GPL-3.0-or-later
"""Shows the background app watch's alerts: one entry in Everstead's
notification panel and one desktop notification per episode (Dec 31).

- A new alert adds a panel entry (with its popup) and a desktop notification.
- A refresh changes both in place, silently: the panel entry's words, and the
  desktop notification only where the desktop doesn't pop it up again.
- When the episode ends, the desktop notification is taken down and the panel
  entry says "… has calmed down".
- Anything the person dismissed or deleted stays gone for that episode.
"""

from __future__ import annotations


class BusyAlertPresenter:
    """Connect BusyWatchService's signals to raised(), updated() and ended()."""

    def __init__(self, panel, tray) -> None:
        self._panel = panel            # NotificationManager
        self._tray = tray              # TrayService
        self._entries: dict[str, list[int]] = {}     # key -> its panel entries this episode

    def raised(self, title: str, message: str, topic: str = "", key: str = "") -> None:
        entry = self._panel.show(message, "warning")
        if key and entry is not None and entry > 0:
            self._entries.setdefault(key, []).append(entry)
        self._tray.desktopMessage(title, message, key)

    def updated(self, key: str, title: str, message: str) -> None:
        entries = self._entries.get(key, [])
        if entries:
            self._panel.updateEntry(entries[-1], message)
        self._tray.desktopUpdate(key, title, message)

    def ended(self, key: str, message: str) -> None:
        self._tray.desktopClose(key)
        entries = self._entries.pop(key, [])
        for entry in entries:
            self._panel.dismiss(entry)                      # its popup, if still on screen
            if message:
                # The latest says it has calmed down; an earlier one (before the
                # temperature's extra alert) just stops counting as a problem.
                words = message if entry == entries[-1] else None
                self._panel.updateEntry(entry, words, "info", touch=True)
