# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings → "Old Horizon files" (Horizon was renamed Everstead, Dec 19).

Says whether the old Horizon folders copied to Everstead are still there. A few
quick checks of whether folders exist, nothing more."""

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
        self._find = find or migration.old_files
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
        names = ", ".join(str(path).replace(str(Path.home()), "~", 1) for path in self._found)
        return ("Horizon is now called Everstead. Your things were copied to Everstead's own "
                "folders, and the old Horizon copies are still here in case you need them: "
                + names + ". When Everstead looks right to you, you can remove them.")
