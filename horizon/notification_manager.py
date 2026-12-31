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
    # Successes don't need clearing (0.6.41): the badge counts only problems,
    # successes (and plain info) leave history 10 minutes after they appear (the
    # lasting record is Health -> What Everstead changed), and a full history
    # drops its oldest success first. Problems stay until the user deletes them.
    PROBLEM_TYPES = {"warning", "error"}
    KEEP_SUCCESS_SECONDS = 10 * 60
    TIME_FORMAT = "yyyy-MM-dd HH:mm:ss"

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
        if self._tidy():
            self._save_history()
        # Successes also leave while Everstead stays open (checked each minute).
        self._tidy_timer = QTimer(self)
        self._tidy_timer.setInterval(60 * 1000)
        self._tidy_timer.timeout.connect(self._tidy_now)
        self._tidy_timer.start()

    def _now(self) -> QDateTime:
        return QDateTime.currentDateTime()

    def _is_problem(self, item) -> bool:
        return item["type"] in self.PROBLEM_TYPES

    def _tidy(self) -> bool:
        """Drop successes more than 10 minutes old, then keep history at MAX_HISTORY by
        dropping the oldest successes. Undeleted failures and warnings are never
        dropped (so history only goes past the cap if over 100 are waiting).
        Returns True when anything was removed."""

        before = len(self._history)
        oldest_kept = self._now().addSecs(-self.KEEP_SUCCESS_SECONDS)

        def too_old(item):
            when = QDateTime.fromString(item["timestamp"], self.TIME_FORMAT)
            return when.isValid() and when < oldest_kept

        self._history = [item for item in self._history
                         if self._is_problem(item) or not too_old(item)]
        extra = len(self._history) - self.MAX_HISTORY
        if extra > 0:
            drop = set()
            for item in self._history:              # oldest first
                if len(drop) == extra:
                    break
                if not self._is_problem(item):
                    drop.add(item["id"])
            self._history = [item for item in self._history if item["id"] not in drop]
        return len(self._history) != before

    def _tidy_now(self):
        if self._tidy():
            self._save_history()
            self.notificationsChanged.emit()
            self.unreadCountChanged.emit()

    def _load_history(self):
        """Restore and validate saved notification history."""

        saved = self._settings.value(self.SETTINGS_KEY, "[]")

        try:
            entries = json.loads(saved) if isinstance(saved, str) else []
        except (TypeError, ValueError):
            entries = []

        if not isinstance(entries, list):
            entries = []

        for entry in entries:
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

    @Property("QVariantList", notify=notificationsChanged)
    def historyForView(self):
        """Notification History's order (0.6.44): failures and warnings first, so
        they're never pushed out of sight by newer successes; newest first in
        each group. Tester report, Dec 27: a kept warning sat below four newer
        entries, out of view, and looked gone."""
        newest_first = [dict(item) for item in reversed(self._history)]
        problems = [item for item in newest_first if self._is_problem(item)]
        others = [item for item in newest_first if not self._is_problem(item)]
        return problems + others

    @Property(int, notify=notificationsChanged)
    def problemCount(self):
        """Failures and warnings kept in history (read or not): they stay until deleted."""
        return sum(1 for item in self._history if self._is_problem(item))

    @Property(int, notify=unreadCountChanged)
    def unreadCount(self):
        # Only failures and warnings need the user's attention (0.6.40).
        return sum(
            1 for item in self._history
            if not item["read"] and self._is_problem(item)
        )

    @Slot(str, str, result=int)
    def show(self, message, notification_type="info"):
        """Add a notification to history and request its display."""
        return self._post(message, notification_type, popup=True)

    @Slot(str, str, result=int)
    def record(self, message, notification_type="info"):
        """Add a notification to history only, without a popup: for results the
        page already shows itself, such as a cancelled action on Health (0.6.42)."""
        return self._post(message, notification_type, popup=False)

    def _post(self, message, notification_type, popup):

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
            "timestamp": self._now().toString(self.TIME_FORMAT),
            "read": False,
        }

        self._history.append(notification)
        self._tidy()

        self._save_history()
        self.notificationsChanged.emit()
        self.unreadCountChanged.emit()
        if not popup:
            return notification_id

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

    def updateEntry(self, notification_id, message, notification_type=None, touch=False):
        """Change an entry's words in place, without a popup (Dec 31: one entry per
        alert episode, refreshed silently, then "… has calmed down"). With touch,
        its time becomes now; message None keeps its words. Returns False if it's
        gone (the person deleted it), so a deleted entry never comes back."""

        message = None if message is None else str(message).strip()
        for notification in self._history:
            if notification["id"] != notification_id:
                continue
            if message == "":
                return False
            if message is not None:
                notification["message"] = message
            if notification_type in self.VALID_TYPES:
                notification["type"] = notification_type
            if touch:
                notification["timestamp"] = self._now().toString(self.TIME_FORMAT)
            if message is not None and notification_id in self._popups:
                self._popups[notification_id] = message
            self._save_history()
            self.notificationsChanged.emit()
            self.unreadCountChanged.emit()
            return True
        return False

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

        insert_at = min(original_index, len(self._history))
        self._history.insert(insert_at, notification)
        self._last_deleted = None
        self._tidy()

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
