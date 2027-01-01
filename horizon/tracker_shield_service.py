# SPDX-License-Identifier: GPL-3.0-or-later
"""Tracker Shield for the page: status and the automatic fallback when lookups
stop working.

Changes go through the action runner (approval cards). One thing happens
without a card, through a password-free helper request: the fallback
(turning the shield off, which puts DNS back the way it was) when websites
stop loading.
"""

from __future__ import annotations

import datetime
import sys
import threading
import time
from typing import Callable

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from horizon.actions.history import ActionHistory
from horizon.actions.setup import HELPER_READY, asks_no_password, helper_state
from horizon.system import tracker_shield as shield

CHECK_INTERVAL_MS = 20_000

# After a network change (a VPN going down, a new Wi-Fi) lookups can take a
# while to come back (found Dec 12: a VPN turned off). Only after every one of
# these tries fails is the shield turned off.
RETRY_SECONDS = (15, 15, 15)


def _run_admin(action_id: str) -> tuple:
    from horizon.actions.runner import run_admin_via_helper

    return run_admin_via_helper(action_id, lambda _text: None)


class TrackerShieldService(QObject):
    changed = Signal()
    # Once per run, when the blocklist is a month old (Home shows it too).
    reminderDue = Signal(str, arguments=["message"])
    # Emitted when Everstead turned the shield off by itself (plain-language text).
    fellBack = Signal(str, arguments=["message"])

    _statusRead = Signal(object)
    _fallbackDone = Signal(str)

    def __init__(
        self,
        paths: shield.ShieldPaths | None = None,
        run: shield.Runner = shield.run_command,
        admin: Callable[[str], tuple] = _run_admin,
        helper_ready: Callable[[], bool] = lambda: helper_state() == HELPER_READY,
        # Background requests only when this action surely needs no password.
        asks_no_password: Callable[[str], bool] = asks_no_password,
        is_busy: Callable[[], bool] = lambda: False,
        history: ActionHistory | None = None,
        sleep: Callable[[float], None] = time.sleep,
        interval_ms: int = CHECK_INTERVAL_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._paths = paths or shield.ShieldPaths()
        self._run = run
        self._admin = admin
        self._helper_ready = helper_ready
        self._quiet = asks_no_password
        self._is_busy = is_busy
        self._history = history
        self._sleep = sleep
        self._status: dict = {}
        self._reminded = False
        self._last_active: str | None = None
        self._checking = False
        self._closing = False
        self._lock = threading.Lock()

        self._statusRead.connect(self._on_status)
        self._fallbackDone.connect(self._on_fallback)

        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        self._timer.start()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def _get_status(self) -> dict:
        return dict(self._status)

    status = Property("QVariant", _get_status, notify=changed)

    def _get_uninstall_note(self) -> str:
        return shield.uninstall_note(self._status)

    # Settings → Before you uninstall Everstead (0.6.49).
    uninstallNote = Property(str, _get_uninstall_note, notify=changed)

    def _get_providers(self) -> list:
        return [{"id": p.id, "name": p.name, "detail": p.detail} for p in shield.PROVIDERS]

    providers = Property("QVariant", _get_providers, constant=True)

    def _get_vpn_note(self) -> str:
        return shield.VPN_NOTE

    vpnNote = Property(str, _get_vpn_note, constant=True)

    def _get_reminder_text(self) -> str:
        return shield.REMINDER_TEXT

    reminderText = Property(str, _get_reminder_text, constant=True)

    def _get_foreign_text(self) -> str:
        return shield.FOREIGN_TEXT

    foreignText = Property(str, _get_foreign_text, constant=True)

    def _get_blocklist_name(self) -> str:
        return shield.BLOCKLIST_NAME

    blocklistName = Property(str, _get_blocklist_name, constant=True)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def refresh(self) -> None:
        """Read the status again in the background."""
        def job() -> None:
            status = shield.read_status(self._paths, self._run)
            self._emit(self._statusRead, status)

        self._background(job)

    @Slot(str)
    def chooseProvider(self, provider_id: str) -> None:
        """Remember the provider for the next time the shield is set up."""
        if provider_id not in shield.PROVIDER_IDS:
            return
        state = shield.load_state(self._paths)
        state.provider = provider_id
        shield.save_state(self._paths, state)
        self.refresh()

    @Slot()
    def snoozeReminder(self) -> None:
        """"Not now" on the monthly reminder: ask again in a week."""
        state = shield.load_state(self._paths)
        state.remind_after = (datetime.date.today()
                              + datetime.timedelta(days=shield.SNOOZE_DAYS)).isoformat()
        shield.save_state(self._paths, state)
        self.refresh()

    @Slot()
    def dismissFallback(self) -> None:
        state = shield.load_state(self._paths)
        if state.fell_back:
            state.fell_back = ""
            shield.save_state(self._paths, state)
        self.refresh()

    @Slot()
    def check(self) -> None:
        """The fallback: if the shield is on and lookups fail, turn it off."""
        if self._closing or self._is_busy() or not self._can_ask("turn_off_tracker_shield"):
            return
        with self._lock:
            if self._checking:
                return
            self._checking = True

        def job() -> None:
            try:
                message = self._check_once()
            finally:
                with self._lock:
                    self._checking = False
            if message:
                self._emit(self._fallbackDone, message)

        self._background(job)

    @Slot()
    def shutdown(self) -> None:
        self._closing = True
        self._timer.stop()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _check_once(self) -> str:
        """Runs in the background. Returns the fallback message, or ""."""
        status = shield.read_status(self._paths, self._run)
        self._emit(self._statusRead, status)
        if not status["on"]:
            self._last_active = None
            return ""
        state, connectivity, active = shield.network_state(self._run)
        suspicious = (
            active != self._last_active
            or connectivity in ("portal", "limited")
            or not status["running"]
        )
        self._last_active = active
        if not suspicious or shield.lookups_work(self._run):
            return ""
        for seconds in RETRY_SECONDS:
            self._sleep(seconds)
            if self._closing or self._is_busy() or shield.lookups_work(self._run):
                return ""
        if not self._can_ask("turn_off_tracker_shield"):
            return ""
        state, _connectivity, _active = shield.network_state(self._run)
        if not shield.should_fall_back(True, state, False):
            return ""
        outcome, _ = self._admin("turn_off_tracker_shield")
        if outcome.status != "done":
            return ""
        saved = shield.load_state(self._paths)
        saved.fell_back = time.strftime("%Y-%m-%d %H:%M")
        shield.save_state(self._paths, saved)
        if self._history is not None:
            self._history.record("turn_off_tracker_shield", "Tracker Shield turned off by itself",
                                 "done", shield.FALLBACK_TEXT, False)
        self._last_active = None
        return shield.FALLBACK_TEXT

    def _can_ask(self, action_id: str) -> bool:
        return self._helper_ready() and self._quiet(action_id)

    def _background(self, job: Callable[[], None]) -> None:
        def wrapped() -> None:
            try:
                job()
            except Exception as error:  # A status read must never take Everstead down.
                print(f"Everstead: Tracker Shield background step failed: "
                      f"{type(error).__name__}: {error}", file=sys.stderr, flush=True)

        threading.Thread(target=wrapped, daemon=True).start()

    def _emit(self, signal, *values) -> None:
        if self._closing:
            return
        try:
            signal.emit(*values)
        except RuntimeError:
            pass  # Everstead is closing.

    @Slot(object)
    def _on_status(self, status: dict) -> None:
        if status != self._status:
            self._status = status
            self.changed.emit()
            if status.get("reminder") and not self._reminded:
                self._reminded = True
                self.reminderDue.emit(shield.REMINDER_TEXT)

    @Slot(str)
    def _on_fallback(self, message: str) -> None:
        self.refresh()
        self.fellBack.emit(message)
