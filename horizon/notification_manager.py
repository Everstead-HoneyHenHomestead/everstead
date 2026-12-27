# SPDX-License-Identifier: GPL-3.0-or-later
"""Central notification management for Everstead."""

import json

from PySide6.QtCore import QObject, Property, QDateTime, QSettings, QTimer, Signal, Slot
from horizon import brand


class NotificationManager(QObject):
    """Publish notifications and maintain persistent notification history."""

    notificationsChanged = Signal()
    unreadCountChanged = Signal()
    notificationRequested = Signal(int, str, str)
    notificationDismissed = Signal(int)

    MAX_HISTORY = 100
    VALID_TYPES = {"info", "success", "warning", "error"}
    SHORT_TYPES = {"info", "success"}      # these popups go by themselves
    POPUP_MS = 5000
    SETTINGS_KEY = "notifications/history"

    def __init__(self, parent=None):
        super().__init__(parent)

        self._settings = QSettings(
            brand.SETTINGS_ORG, brand.SETTINGS_APP
        )

        self._history = []
        self._next_id = 1
        self._last_deleted = None
        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.timeout.connect(self._expireUndo)

        # The error popup each action last showed, so a later success can
        # take it down (Dec 23).
        self._action_errors: dict[str, int] = {}
        # Popups on screen now: id -> message (0.6.37).
        self._popups: dict[int, str] = {}

        self._load_history()

    def _load_history(self):
        """Restore and validate saved notification history."""

        saved = self._settings.value(self.SETTINGS_KEY, "[]")

        try:
            entries = json.loads(saved) if isinstance(saved, str) else []
        except (TypeError, ValueError):
            entries = []

        if not isinstance(entries, list):
            entries = []

        for entry in entries[-self.MAX_HISTORY:]:
            if not isinstance(entry, dict):
                continue

            try:
                notification_id = int(entry["id"])
                message = str(entry["message"]).strip()
                notification_type = str(entry["type"]).lower()
                timestamp = str(entry["timestamp"])
                is_read = bool(entry.get("read", False))
            except (KeyError, TypeError, ValueError):
                continue

            if (
                notification_id < 1
                or not message
                or notification_type not in self.VALID_TYPES
            ):
                continue

            self._history.append({
                "id": notification_id,
                "message": message,
                "type": notification_type,
                "timestamp": timestamp,
                "read": is_read,
            })

        if self._history:
            self._next_id = max(
                item["id"] for item in self._history
            ) + 1

    def _save_history(self):
        """Persist notification history locally."""

        self._settings.setValue(
            self.SETTINGS_KEY,
            json.dumps(self._history),
        )

        self._settings.sync()

    @Property("QVariantList", notify=notificationsChanged)
    def history(self):
        return [dict(item) for item in self._history]

    @Property(int, notify=unreadCountChanged)
    def unreadCount(self):
        return sum(
            1 for item in self._history if not item["read"]
        )

    @Slot(str, str, result=int)
    def show(self, message, notification_type="info"):
        """Add a notification to history and request its display."""

        message = message.strip()
        notification_type = notification_type.lower().strip()

        if not message or notification_type not in self.VALID_TYPES:
            return -1

        notification_id = self._next_id
        self._next_id += 1

        notification = {
            "id": notification_id,
            "message": message,
            "type": notification_type,
            "timestamp": QDateTime.currentDateTime().toString(
                "yyyy-MM-dd HH:mm:ss"
            ),
            "read": False,
        }

        self._history.append(notification)

        if len(self._history) > self.MAX_HISTORY:
            self._history.pop(0)

        self._save_history()
        self.notificationsChanged.emit()
        self.unreadCountChanged.emit()

        self.notificationRequested.emit(
            notification_id, message, notification_type
        )
        self._popups[notification_id] = message
        # Info and success popups go after a few seconds of real time (0.6.37).
        # The window's own timer stalls while the window is hidden, so a popup
        # could wait there and appear minutes later ("safe to unplug" long after).
        if notification_type in self.SHORT_TYPES:
            QTimer.singleShot(self.POPUP_MS, self, lambda: self.dismiss(notification_id))

        return notification_id

    @Slot(str, str, str, result=int)
    def showActionResult(self, action_id, message, notification_type="info"):
        """Show an action's result. When the action succeeds, its earlier error
        popup (if still on screen) goes away: "Couldn't install the blocker"
        shouldn't stay up once the shield is on. History keeps both."""

        notification_type = notification_type.lower().strip()
        if notification_type == "success":
            earlier = self._action_errors.pop(action_id, None)
            if earlier is not None:
                self.dismiss(earlier)
        notification_id = self.show(message, notification_type) if message.strip() else -1
        if notification_type == "error" and notification_id > 0:
            earlier = self._action_errors.get(action_id)
            if earlier is not None:
                self.dismiss(earlier)
            self._action_errors[action_id] = notification_id
        return notification_id

    @Slot()
    def markAllRead(self):
        """Mark all saved notifications as read."""

        changed = False

        for notification in self._history:
            if not notification["read"]:
                notification["read"] = True
                changed = True

        if changed:
            self._save_history()
            self.notificationsChanged.emit()
            self.unreadCountChanged.emit()

    @Slot(int)
    def dismiss(self, notification_id):
        """Dismiss a popup without deleting its history entry."""

        self._popups.pop(notification_id, None)
        self.notificationDismissed.emit(notification_id)

    @Slot(str)
    def dismissContaining(self, text):
        """Take down any popup still on screen whose words include `text` (e.g.
        "safe to unplug" once a drive turns out to be in use). History keeps it."""

        text = str(text)
        if not text:
            return
        for notification_id, message in list(self._popups.items()):
            if text in message:
                self.dismiss(notification_id)

    def _expireUndo(self):
        self._last_deleted = None
        self.notificationsChanged.emit()

    @Property(bool, notify=notificationsChanged)
    def canUndoDelete(self):
        return self._last_deleted is not None

    @Slot(int, result=bool)
    def deleteHistoryEntry(self, notification_id):
        """Delete one history entry while keeping it available for undo."""

        for index, notification in enumerate(self._history):
            if notification["id"] == notification_id:
                self._last_deleted = (index, dict(notification))
                self._undo_timer.start(10000)
                self._history.pop(index)
                self._save_history()
                self.notificationsChanged.emit()
                self.unreadCountChanged.emit()
                return True

        return False

    @Slot(result=bool)
    def undoDelete(self):
        """Restore the most recently deleted history entry."""

        if self._last_deleted is None:
            return False

        self._undo_timer.stop()
        original_index, notification = self._last_deleted

        if len(self._history) >= self.MAX_HISTORY:
            self._history.pop(0)

        insert_at = min(original_index, len(self._history))
        self._history.insert(insert_at, notification)
        self._last_deleted = None

        self._save_history()
        self.notificationsChanged.emit()
        self.unreadCountChanged.emit()
        return True

    @Slot()
    def clearHistory(self):
        """Remove all saved notification history."""

        had_undo = self._last_deleted is not None
        self._undo_timer.stop()
        self._last_deleted = None

        if not self._history:
            if had_undo:
                self.notificationsChanged.emit()
            return

        self._history.clear()
        self._save_history()
        self.notificationsChanged.emit()
        self.unreadCountChanged.emit()
