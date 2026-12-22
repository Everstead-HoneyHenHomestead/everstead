# SPDX-License-Identifier: GPL-3.0-or-later
"""The group buttons on the Applications page, and remembering the choice."""

from __future__ import annotations

from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot

from horizon.system.app_groups import ALL, available_groups
from horizon import brand


class ApplicationGroups(QObject):
    """Which groups have apps, and which one the user picked last time."""

    selectedGroupChanged = Signal()
    groupsChanged = Signal()

    SETTINGS_KEY = "applications/group"

    def __init__(self, applications, parent=None):
        super().__init__(parent)
        self._settings = QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
        self._groups = available_groups(applications)
        saved = self._settings.value(self.SETTINGS_KEY, ALL)
        # A remembered group that has no apps any more shows All instead.
        self._selected = saved if self._is_shown(saved) else ALL

    def _is_shown(self, group_id) -> bool:
        return any(group["id"] == group_id for group in self._groups)

    def set_applications(self, applications):
        """Use a new list of installed apps (after installing or uninstalling one)."""
        self._groups = available_groups(applications)
        self.groupsChanged.emit()
        if not self._is_shown(self._selected):
            self._selected = ALL
            self.selectedGroupChanged.emit()

    @Property("QVariantList", notify=groupsChanged)
    def groups(self):
        """[{"id", "label", "count"}, ...]: All, then every group with apps."""
        return [dict(group) for group in self._groups]

    @Property(str, notify=selectedGroupChanged)
    def selectedGroup(self):
        return self._selected

    @Slot(str)
    def select(self, group_id):
        if not self._is_shown(group_id) or group_id == self._selected:
            return
        self._selected = group_id
        self._settings.setValue(self.SETTINGS_KEY, group_id)
        self._settings.sync()
        self.selectedGroupChanged.emit()
