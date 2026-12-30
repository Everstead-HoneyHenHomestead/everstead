# SPDX-License-Identifier: GPL-3.0-or-later
"""ActionRunner: the only way Everstead changes anything on the computer.

The flow is always the same:
1. The UI asks for an action by id (request). Unknown ids are refused.
2. If the action needs approval, the runner waits for approve(id) for
   that same id. Nothing runs before that.
3. The action runs in the background, one at a time, reporting progress
   in plain English.
4. The result is written to the history and reported back.

Admin actions go through the root helper with pkexec. Until the helper
is installed (and the same version as this Everstead), admin actions show
the one-time setup command instead of Approve. An action that makes a
restore point first only runs when Timeshift is set up (gap G5).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (
    Property,
    QObject,
    QRunnable,
    QThreadPool,
    Qt,
    Signal,
    Slot,
)

from horizon.actions.history import ActionHistory, recent_changes
from horizon.actions.local import LOCAL_FUNCTIONS, ActionContext, ActionOutcome
from horizon.actions.registry import RELATED_CHECKS, Action, card_info, get_action
from horizon.actions.setup import (
    HELPER_PATH,
    HELPER_READY,
    HELPER_TEXT,
    TIMESHIFT_READY,
    TIMESHIFT_TEXT,
    SetupState,
    install_command,
    read_setup_state,
)

HISTORY_LIMIT = 30
DETAILS_LIMIT = 20_000      # characters of command output kept for "Show details"
PROGRESS_PREFIX = "progress: "

# pkexec's own exit codes when no command ran at all.
def not_done_notice(title: str, message: str) -> str:
    """What Notifications says when an action was cancelled (0.6.42): it names
    the action and says plainly it didn't happen, e.g. "Tracker Shield wasn't
    turned on: you cancelled the password prompt, so nothing was changed."."""
    title = (title or "").strip().rstrip(".")
    message = (message or "").strip() or "Nothing was changed."
    first = message.split(" ", 1)[0]
    # "You cancelled…" reads on after a colon as "you cancelled…"; names stay.
    reason = message[0].lower() + message[1:] if first in ("You", "The", "Nothing") else message
    for verb, done in (("Turn on ", "turned on"), ("Turn off ", "turned off")):
        if title.startswith(verb) and len(title) > len(verb):
            return f"{title[len(verb):]} wasn't {done}: {reason}"
    if not title:
        return f"That didn't happen: {reason}"
    return f"Not done: {title}. {message}"


PKEXEC_DISMISSED = 126      # the password dialog was cancelled
PKEXEC_NOT_AUTHORIZED = 127 # the password was wrong / not allowed



def blockers(action: Action, setup: SetupState) -> dict:
    """What stops this action from running right now, for the approval card.

    Empty if nothing does. Otherwise it can hold:
    - needsSetup / setupText / setupCommand: the root helper isn't ready (G8).
    - restoreBlocked / restoreText / alternativeId / alternativeLabel: the
      action makes a restore point first, and restore points aren't set up (G5).
    """
    found: dict = {}
    if action.needs_admin and setup.helper != HELPER_READY:
        found.update(
            needsSetup=True,
            setupText=HELPER_TEXT.get(setup.helper, HELPER_TEXT["missing"]),
            setupCommand=install_command(),
        )
    if action.snapshot_first and setup.timeshift != TIMESHIFT_READY:
        found.update(
            restoreBlocked=True,
            restoreText=TIMESHIFT_TEXT.get(setup.timeshift, TIMESHIFT_TEXT["not_set_up"]),
            alternativeId="open_restore_point_setup",
            alternativeLabel="Set up restore points",
        )
    return found


def interpret_admin_result(code: int, output: str) -> tuple[ActionOutcome, bool]:
    """Turn the helper's exit code and output into a plain-English outcome.

    Returns (outcome, restore_point_made).
    """
    if code == PKEXEC_DISMISSED:
        return ActionOutcome("cancelled", "You cancelled the password prompt, so nothing was changed."), False
    if code == PKEXEC_NOT_AUTHORIZED:
        return ActionOutcome("cancelled", "The password wasn't accepted, so nothing was changed."), False

    # The helper ends with one JSON line: {"ok": ..., "message": ..., "code": ...}
    summary = None
    for line in reversed(output.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict) and "ok" in data:
                summary = data
                break

    details = output.strip()
    if len(details) > DETAILS_LIMIT:
        details = "…\n" + details[-DETAILS_LIMIT:]
    if summary is None:
        return ActionOutcome(
            "failed",
            "Something went wrong and Everstead couldn't tell whether the change finished. "
            "Show details has the full output.",
            details,
        ), False

    message = str(summary.get("message") or "").strip()
    restore_point = bool(summary.get("restore_point", False))
    if summary.get("ok") is True and code == 0:
        return ActionOutcome("done", message or "Done.", details), restore_point
    return ActionOutcome(
        "failed",
        message or "The change didn't finish. Show details has the full output.",
        details,
    ), restore_point


# The one action that gets input (0.6.49): the driver card's
# package=version list, sent on standard input. The helper only compares it with
# its own list and stops if they differ; it never installs from it.
INPUT_ACTIONS = {"install_recommended_drivers"}
_PLAN_LINE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,99}=[A-Za-z0-9][A-Za-z0-9.+~:-]{0,99}$")


def valid_admin_input(action_id: str, text: str) -> bool:
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    return (action_id in INPUT_ACTIONS and 0 < len(lines) <= 20 and len(text) <= 4096
            and all(_PLAN_LINE.match(line) for line in lines))


def run_admin_via_helper(
    action_id: str,
    report: Callable[[str], None],
    helper_path: Path = HELPER_PATH,
    input_text: str | None = None,
) -> tuple[ActionOutcome, bool]:
    """Run one admin action through pkexec and the root helper.

    Only a registered action id is passed: no other arguments, ever.
    Admin actions are never stopped part-way (stopping apt halfway can
    damage the system), so there is no timeout here; the helper has its own.
    """
    action = get_action(action_id)
    if action is None or not action.needs_admin:
        return ActionOutcome("failed", "Everstead refused to run an unknown change."), False
    if input_text is not None and not valid_admin_input(action.id, input_text):
        return ActionOutcome("failed", "Everstead refused to run a change with an unexpected list. "
                                       "Nothing was changed."), False
    pkexec = shutil.which("pkexec")
    if not pkexec:
        return ActionOutcome(
            "failed",
            "Everstead couldn't ask for your password because pkexec is missing. Nothing was changed.",
        ), False
    try:
        process = subprocess.Popen(
            [pkexec, str(helper_path), action.id],
            stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as error:
        return ActionOutcome("failed", "The change couldn't be started.", str(error)), False
    if input_text is not None:
        try:
            process.stdin.write(input_text.encode("utf-8"))
            process.stdin.close()
        except (OSError, ValueError):
            pass                 # the helper then says it got no list and installs nothing

    lines = []
    assert process.stdout is not None
    for line in _lines_until_exit(process):
        if line.startswith(PROGRESS_PREFIX):
            # The helper's own plain-English progress, shown under the card.
            text = line[len(PROGRESS_PREFIX):].strip()
            if text:
                report(text)
            continue
        lines.append(line)
    process.wait()
    return interpret_admin_result(process.returncode, "".join(lines))


# After pkexec has exited, read what's left for at most this long. A program
# the helper started (a service restarted by apt, say) can keep the output
# pipe open; Everstead must not wait for it and stay "busy" forever.
DRAIN_SECONDS = 2.0


def _lines_until_exit(process: subprocess.Popen):
    """The process's output lines, ending when it exits (not when the pipe closes)."""
    import selectors

    fd = process.stdout.fileno()
    selector = selectors.DefaultSelector()
    selector.register(fd, selectors.EVENT_READ)
    buffer = b""
    drain_until = None
    try:
        while True:
            if drain_until is None and process.poll() is not None:
                drain_until = time.monotonic() + DRAIN_SECONDS
            if drain_until is not None and time.monotonic() >= drain_until:
                break
            if not selector.select(timeout=0.2):
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                break                       # the pipe closed: everything was read
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                yield line.decode("utf-8", "replace") + "\n"
    finally:
        selector.close()
        process.stdout.close()
    if buffer:
        yield buffer.decode("utf-8", "replace")


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:
        self._job()


class ActionRunner(QObject):
    """Runs registered actions after approval, one at a time, in the background."""

    busyChanged = Signal()
    progressChanged = Signal()
    resultChanged = Signal()
    historyChanged = Signal()
    # Emitted when an action ends: {"actionId", "title", "status", "message",
    # "details", "relatedChecks"}.
    actionFinished = Signal("QVariant", arguments=["result"])

    _progressReady = Signal(str)
    _finished = Signal(str, object, object)
    _historyLoaded = Signal(object)
    _setupRead = Signal(object)
    setupChanged = Signal()

    def __init__(
        self,
        history: ActionHistory | None = None,
        context: ActionContext | None = None,
        setup_reader: Callable[[], SetupState] = read_setup_state,
        admin_runner: Callable[[str, Callable[[str], None]], tuple[ActionOutcome, bool]] = run_admin_via_helper,
        pool: QThreadPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = history or ActionHistory()
        self._context = context or ActionContext()
        self._setup_reader = setup_reader
        # Until the first background check, assume nothing admin is ready.
        self._setup = SetupState()
        self._admin_runner = admin_runner
        # Its own threads: an approved change never waits behind other work
        # (Dec 13: "busy" with nothing running).
        if pool is None:
            pool = QThreadPool(self)
            pool.setMaxThreadCount(4)
        self._pool = pool

        self._pending: str | None = None      # waiting for approval
        self._admin_input: dict[str, str] = {}  # INPUT_ACTIONS only: what the card showed
        self._current: Action | None = None   # running now
        self._progress = ""
        self._last_result: dict = {}
        self._entries: list[dict] = []
        self._recent: list[dict] = []
        self._stop = threading.Event()
        self._closing = False

        self._progressReady.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self._finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        self._historyLoaded.connect(self._on_history, Qt.ConnectionType.QueuedConnection)
        self._setupRead.connect(self._on_setup, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def _get_busy(self) -> bool:
        return self._current is not None

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_busy_admin(self) -> bool:
        return self._current is not None and self._current.needs_admin

    busyAdmin = Property(bool, _get_busy_admin, notify=busyChanged)

    def _get_current_id(self) -> str:
        return self._current.id if self._current else ""

    currentActionId = Property(str, _get_current_id, notify=busyChanged)

    def _get_progress(self) -> str:
        return self._progress

    progress = Property(str, _get_progress, notify=progressChanged)

    def _get_last_result(self) -> dict:
        return dict(self._last_result)

    lastResult = Property("QVariant", _get_last_result, notify=resultChanged)

    def _get_history(self) -> list:
        return list(self._entries)

    history = Property("QVariant", _get_history, notify=historyChanged)

    def _get_recent_changes(self) -> list:
        return self._recent

    # The Home answer "what did Everstead change": the latest few, with messages.
    recentChanges = Property("QVariant", _get_recent_changes, notify=historyChanged)

    # ------------------------------------------------------------------
    # Slots for QML
    # ------------------------------------------------------------------

    @Slot(str, result="QVariant")
    def actionInfo(self, action_id: str) -> dict:
        """What the Fix button and approval card show for this action ({} if unknown)."""
        action = get_action(action_id)
        if action is None:
            return {}
        info = card_info(action)
        info.update(blockers(action, self._setup))
        info["canApprove"] = not (info.get("needsSetup") or info.get("restoreBlocked"))
        if action.id == "install_updates":
            from horizon.system import restore_points
            info["estimatedTime"] = restore_points.estimate_text(
                restore_points.last_seconds(restore_points.times_file(self._context.home)))
        return info

    @Slot(str, result=str)
    def request(self, action_id: str) -> str:
        """Ask to run an action.

        Returns "unknown" (not a registered action), "busy" (another
        action is running), "card" (show the approval card, then call
        approve) or "started" (risk-free, no password: running now).
        """
        action = get_action(action_id)
        if action is None:
            return "unknown"
        if self._current is not None or self._closing:
            return "busy"
        if action.needs_card:
            self._pending = action.id
            return "card"
        self._pending = None
        self._start(action)
        return "started"

    @Slot(str, str, result=bool)
    def setCardList(self, action_id: str, text: str) -> bool:
        """The exact list the card shows, for the helper to check (drivers only)."""
        if not valid_admin_input(action_id, text):
            self._admin_input.pop(action_id, None)
            return False
        self._admin_input[action_id] = text
        return True

    @Slot(str, result=bool)
    def approve(self, action_id: str) -> bool:
        """Run the action the user just approved on its card.

        Only the action that was requested (and shown on the card) can be
        approved, admin actions only when the helper is ready, and actions
        that make a restore point first only when restore points are set up.
        """
        action = get_action(action_id)
        if action is None:
            return False
        # A refusal is never silent (Dec 12: an approved "Turn off Tracker
        # Shield" did nothing and said nothing): it shows under the card's
        # button and goes in History, with the reason.
        if self._pending != action.id:
            reason = (f"the card shown was for {self._pending!r}" if self._pending
                      else "no card was waiting for approval")
            return self._refuse(action, "That card was out of date, so nothing was changed. "
                                        "Please try again.", reason)
        self._pending = None
        if self._closing:
            return False
        if self._current is not None:
            return self._refuse(action, "Another change was still running, so nothing was "
                                        "changed. Try again when it has finished.",
                                f"busy with {self._current.id}")
        if blockers(action, self._setup):
            return self._refuse(action, "Everstead's setup isn't ready for this, so nothing was "
                                        "changed. Press the button again to see what's needed.",
                                "blocked: " + ", ".join(sorted(blockers(action, self._setup))))
        self._start(action)
        return True

    def _refuse(self, action: Action, message: str, reason: str) -> bool:
        # Shown under the button, and printed for whoever runs Everstead from a
        # Terminal. Not written to History: nothing was changed.
        self._last_result = {
            "actionId": action.id,
            "title": action.title,
            "status": "failed",
            "message": message,
            "details": "Not started: " + reason,
            "relatedChecks": [],
        }
        print(f"Everstead: {action.id} was approved but not started ({reason})", file=sys.stderr, flush=True)
        self.resultChanged.emit()
        return False

    @Slot(str)
    def cancel(self, action_id: str) -> None:
        """The user closed the card: nothing runs."""
        if self._pending == action_id:
            self._pending = None
        self._admin_input.pop(action_id, None)

    @Slot()
    def clearResult(self) -> None:
        self._last_result = {}
        self.resultChanged.emit()

    @Slot()
    def loadHistory(self) -> None:
        """Read the history in the background and publish it."""
        history = self._history

        def job() -> None:
            self._historyLoaded.emit(history.entries(HISTORY_LIMIT))

        self._pool.start(_Task(job))

    @Slot()
    def checkSetup(self) -> None:
        """Look again (in the background) at the helper and restore point setup."""
        reader = self._setup_reader

        def job() -> None:
            try:
                state = reader()
            except Exception:
                state = SetupState()
            try:
                self._setupRead.emit(state)
            except RuntimeError:
                pass

        self._pool.start(_Task(job))

    def _get_helper_state(self) -> str:
        return self._setup.helper

    helperState = Property(str, _get_helper_state, notify=setupChanged)

    @Slot(result=bool)
    def canQuitNow(self) -> bool:
        """False while an admin change is running: it must not be stopped halfway."""
        return not self._get_busy_admin()

    @Slot()
    def shutdown(self) -> None:
        """Everstead is closing: stop non-admin actions. Admin actions are left to finish."""
        self._closing = True
        self._pending = None
        if self._current is not None and not self._current.needs_admin:
            self._stop.set()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _start(self, action: Action) -> None:
        self._current = action
        self._stop = threading.Event()
        self._progress = action.progress_text
        self._last_result = {}
        self.busyChanged.emit()
        self.progressChanged.emit()
        self.resultChanged.emit()

        stop = self._stop
        context = self._context
        history = self._history
        admin_runner = self._admin_runner
        setup_reader = self._setup_reader
        report = self._progressReady.emit
        admin_input = self._admin_input.pop(action.id, None)

        def job() -> None:
            restore_point = False
            try:
                # Look again just before running: the setup may have changed
                # since the card was shown. If it isn't ready, nothing runs.
                blocked = {}
                if action.needs_admin or action.snapshot_first:
                    blocked = blockers(action, setup_reader())
                if blocked:
                    outcome = ActionOutcome(
                        "failed",
                        "Everstead's setup changed, so nothing was changed. "
                        "Press the button again to see what's needed.",
                    )
                elif action.id in INPUT_ACTIONS and admin_input is None:
                    outcome = ActionOutcome("failed", "Everstead couldn't tell which driver the card "
                                                      "showed, so nothing was installed. Look again, "
                                                      "then approve the card.")
                elif action.id in INPUT_ACTIONS:
                    outcome, restore_point = admin_runner(action.id, report, input_text=admin_input)
                elif action.needs_admin and not action.local_function:
                    outcome, restore_point = admin_runner(action.id, report)
                else:
                    # Some local steps also ask the helper (Tracker Shield):
                    # they use this runner's own way of running it.
                    function = LOCAL_FUNCTIONS[action.local_function]
                    outcome = function(replace(context, admin=admin_runner), report, stop)
            except BaseException as error:  # Never leave the UI stuck "running".
                outcome = ActionOutcome(
                    "failed",
                    "Something went wrong, so the change may not have finished.",
                    f"{type(error).__name__}: {error}",
                )
            entries = None   # None: History couldn't be read; keep what's shown
            try:
                history.record(action.id, action.title, outcome.status, outcome.message,
                               restore_point or outcome.restore_point)
                entries = history.entries(HISTORY_LIMIT)
            except Exception as error:
                print(f"Everstead: couldn't write History for {action.id}: "
                      f"{type(error).__name__}: {error}", file=sys.stderr, flush=True)
            finally:
                # Always, whatever happened above: this is what clears "busy".
                try:
                    self._finished.emit(action.id, outcome, entries)
                except RuntimeError:
                    pass  # Everstead is closing.

        self._pool.start(_Task(job))

    @Slot(str)
    def _on_progress(self, text: str) -> None:
        if self._current is not None and text:
            self._progress = text
            self.progressChanged.emit()

    @Slot(str, object, object)
    def _on_finished(self, action_id: str, outcome: ActionOutcome, entries: list) -> None:
        action = get_action(action_id)
        self._current = None
        self._progress = ""
        self._last_result = {
            "actionId": action_id,
            "title": action.title if action else action_id,
            "status": outcome.status,
            "message": outcome.message,
            "details": outcome.details,
            "relatedChecks": list(RELATED_CHECKS.get(action_id, ())),
            "nextActionId": outcome.next_action,
            "nextLabel": outcome.next_label,
            "notice": not_done_notice(action.title if action else "", outcome.message)
            if outcome.status == "cancelled" else "",
        }
        if entries is not None:
            self._entries = [entry.to_dict() for entry in entries]
            self._recent = recent_changes(entries)
        self.busyChanged.emit()
        self.progressChanged.emit()
        self.resultChanged.emit()
        self.historyChanged.emit()
        self.actionFinished.emit(dict(self._last_result))
        # A fix (such as opening Timeshift) can change what's set up.
        self.checkSetup()

    @Slot(object)
    def _on_setup(self, state: SetupState) -> None:
        if state != self._setup:
            self._setup = state
            self.setupChanged.emit()

    @Slot(object)
    def _on_history(self, entries: list) -> None:
        self._entries = [entry.to_dict() for entry in entries]
        self._recent = recent_changes(entries)
        self.historyChanged.emit()
