# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings → "Files from an older version" (Horizon was renamed Everstead, Dec 19).

Says whether old Horizon files copied to Everstead are still there, and only
counts folders that really hold a file. A few quick folder checks, nothing more."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Property, QObject, Signal, Slot

from horizon import migration


class RenameService(QObject):
    changed = Signal()

    def __init__(self, find: Optional[Callable[[], list[Path]]] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._find = find or migration.old_files_to_show
        self._found: list[Path] = []
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        try:
            found = list(self._find())
        except Exception:  # noqa: BLE001 - a folder check never stops Everstead
            found = []
        if found != self._found:
            self._found = found
            self.changed.emit()

    @Property(bool, notify=changed)
    def present(self) -> bool:
        return bool(self._found)

    @Property(str, notify=changed)
    def summary(self) -> str:
        if not self._found:
            return ""
        return ("Everstead used to be called Horizon. Its old copies of your settings are "
                "still on this PC, but Everstead already has its own and doesn't use them.")

    @Property(str, notify=changed)
    def paths(self) -> str:
        """Where they are, for "Show details" (~ for the home folder)."""
        return "\n".join(str(path).replace(str(Path.home()), "~", 1) for path in self._found)
