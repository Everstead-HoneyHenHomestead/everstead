# SPDX-License-Identifier: GPL-3.0-or-later
"""HealthService: runs the health checks in the background for the UI.

Each check runs as its own background task, so one slow check (such as
counting updates) never holds the others back. Results are cached for
five minutes; opening the Health page shows the cache straight away.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import (
    Property,
    QObject,
    QRunnable,
    QThreadPool,
    Qt,
    Signal,
    Slot,
)

from horizon.health.dismissals import Dismissals, can_dismiss
from horizon.health.checks import (
    CHECKS,
    CheckSpec,
    HealthContext,
    applies,
    run_check,
    stop_all_commands,
)
from horizon.health.models import (
    STATUS_RANK,
    CheckResult,
    Status,
    headline,
    overall_status,
    short_summary,
)

CACHE_SECONDS = 5 * 60


class _CheckTask(QRunnable):
    """Runs one check on a worker thread and hands the result back."""

    def __init__(self, deliver: Callable[[], None]) -> None:
        super().__init__()
        self._deliver = deliver

    def run(self) -> None:  # noqa: D401 - Qt API name
        self._deliver()


class HealthService(QObject):
    """Runs the System Health checks off the GUI thread and reports results."""

    # Public signals (delivered on the GUI thread).
    checkFinished = Signal("QVariant", arguments=["result"])
    allFinished = Signal("QVariant", arguments=["summary"])
    resultsChanged = Signal()
    checkingChanged = Signal()

    # Internal: a worker thread finished one check.
    _resultReady = Signal(int, str, object)

    def __init__(
        self,
        context: HealthContext | None = None,
        checks: Iterable[CheckSpec] = CHECKS,
        clock: Callable[[], float] = time.time,
        cache_seconds: float = CACHE_SECONDS,
        pool: QThreadPool | None = None,
        parent: QObject | None = None,
        dismissals: Dismissals | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = context or HealthContext()
        # "Don't remind me about this" (0.6.49), saved next to Health's state.
        self._dismissals = dismissals or Dismissals(
            Path(self._context.state_path).with_name("health_dismissed.json"))
        self._checks = tuple(checks)
        self._clock = clock
        self._cache_seconds = cache_seconds
        self._pool = pool or QThreadPool.globalInstance()

        self._results: dict[str, CheckResult] = {}
        self._pending: set[str] = set()
        self._generation = 0
        self._last_checked = 0.0  # seconds since the epoch; 0 = never
        self._stopped = False
        self._full_run = True
        self._queued: set[str] = set()  # checks to re-run once the current run ends

        self._resultReady.connect(self._on_result, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------
    # Properties for QML
    # ------------------------------------------------------------------

    def _get_checking(self) -> bool:
        return bool(self._pending)

    checking = Property(bool, _get_checking, notify=checkingChanged)

    def _get_results(self) -> list:
        """One entry per check: problems first, then attention, unknown, OK.
        Dismissed items are left out (they're in ``dismissedResults``)."""
        return [e for e in self._entries() if not self._dismissals.still_dismissed(e)]

    results = Property("QVariant", _get_results, notify=resultsChanged)

    def _get_dismissed_results(self) -> list:
        return [e for e in self._entries() if self._dismissals.still_dismissed(e)]

    # Health → Dismissed: each can be brought back.
    dismissedResults = Property("QVariant", _get_dismissed_results, notify=resultsChanged)

    def _entries(self) -> list:
        """Every card, sorted, each with "canDismiss"."""
        order = {spec.id: index for index, spec in enumerate(self._checks)}
        entries = []
        for spec in self._checks:
            result = self._results.get(spec.id)
            if result is None and spec.id not in self._pending:
                continue
            if isinstance(result, tuple):          # one card per item (drives)
                for item in result:
                    entry = item.to_dict()
                    entry["checking"] = spec.id in self._pending
                    entries.append((STATUS_RANK[item.status], order[spec.id], entry))
                continue
            if result is None:
                entry = {
                    "id": spec.id,
                    "title": spec.title,
                    "status": "checking",
                    "summary": "Checking…",
                    "details": "",
                    "actionIds": [],
                }
                rank = len(STATUS_RANK)
            else:
                entry = result.to_dict()
                rank = STATUS_RANK[result.status]
                # A full drive links to the cleanup card's fixes.
                if spec.id == "disk_space" and result.status in (Status.ATTENTION, Status.PROBLEM):
                    cleanup = self._results.get("cleanup")
                    entry["actionIds"] = list(cleanup.action_ids) if cleanup else []
            entry["checking"] = spec.id in self._pending
            entries.append((rank, order[spec.id], entry))
        entries.sort(key=lambda item: (item[0], item[1]))
        for _rank, _index, entry in entries:
            entry["canDismiss"] = can_dismiss(entry)
        return [entry for _rank, _index, entry in entries]

    def _all_results(self) -> list:
        """Every result, with multi-card checks flattened, without dismissed ones
        (they leave the count: 0.6.49)."""
        found = []
        for result in self._results.values():
            found.extend(result if isinstance(result, tuple) else (result,))
        return [r for r in found if not self._dismissals.still_dismissed(r.to_dict())]

    def _get_overall(self) -> str:
        if not self._results:
            return "checking" if self._pending else "unknown"
        return overall_status(self._all_results()).value

    overall = Property(str, _get_overall, notify=resultsChanged)

    def _get_headline(self) -> str:
        if not self._results:
            return "Checking your computer…" if self._pending else "Not checked yet."
        return headline(self._all_results())

    headline = Property(str, _get_headline, notify=resultsChanged)

    def _get_short_summary(self) -> str:
        if not self._results:
            return "Checking…"
        return short_summary(self._all_results())

    shortSummary = Property(str, _get_short_summary, notify=resultsChanged)

    def _get_last_checked(self) -> float:
        """When the last full check finished, in milliseconds (0 = never)."""
        return self._last_checked * 1000.0

    lastChecked = Property(float, _get_last_checked, notify=resultsChanged)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(result=bool)
    def refresh(self) -> bool:
        """Run every check again in the background.

        Returns False if a check is already running (its results will
        still arrive).
        """
        if self._pending or self._stopped:
            return False

        specs = [spec for spec in self._checks if applies(spec, self._context)]
        applicable = {spec.id for spec in specs}
        # Forget checks that no longer apply (e.g. a battery that was removed).
        for check_id in list(self._results):
            if check_id not in applicable:
                del self._results[check_id]
        self._queued.clear()
        return self._run(specs, full=True)

    @Slot("QVariant", result=bool)
    def recheck(self, check_ids) -> bool:
        """Run just these checks again (e.g. after a fix). Queued if a check is running."""
        if self._stopped:
            return False
        wanted = {str(check_id) for check_id in (check_ids or [])}
        if not wanted:
            return False
        if self._pending:
            self._queued |= wanted
            return True
        specs = [
            spec for spec in self._checks
            if spec.id in wanted and applies(spec, self._context)
        ]
        return self._run(specs, full=False)

    def _run(self, specs: list, full: bool) -> bool:
        self._generation += 1
        generation = self._generation
        self._pending = {spec.id for spec in specs}
        self._full_run = full

        if not specs:
            self._finish()
            return True

        self.checkingChanged.emit()
        self.resultsChanged.emit()

        for spec in specs:
            self._pool.start(_CheckTask(self._make_job(generation, spec)))
        return True

    @Slot(result=bool)
    def refreshIfStale(self) -> bool:
        """Check again only if the results are older than five minutes."""
        if self._pending:
            return False
        if self._last_checked and self._clock() - self._last_checked < self._cache_seconds:
            return False
        return self.refresh()

    @Slot()
    def shutdown(self) -> None:
        """Stop running checks so quitting is never delayed."""
        self._stopped = True
        stop_all_commands()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _make_job(self, generation: int, spec: CheckSpec) -> Callable[[], None]:
        context = self._context

        def job() -> None:
            result = run_check(spec, context)
            try:
                self._resultReady.emit(generation, spec.id, result)
            except RuntimeError:
                pass  # The service was deleted while quitting.

        return job

    @Slot(str, result=bool)
    def dismiss(self, item_id: str) -> bool:
        """"Don't remind me about this". Never a failing drive."""
        entry = next((e for e in self._entries() if e.get("id") == item_id), None)
        if entry is None or not self._dismissals.dismiss(entry):
            return False
        self.resultsChanged.emit()
        return True

    @Slot(str, result=bool)
    def restore(self, item_id: str) -> bool:
        """"Show it again"."""
        if not self._dismissals.restore(item_id):
            return False
        self.resultsChanged.emit()
        return True

    @Slot(int, str, object)
    def _on_result(self, generation: int, check_id: str, result: object) -> None:
        if generation != self._generation or check_id not in self._pending:
            return
        self._pending.discard(check_id)
        if isinstance(result, CheckResult):
            self._results[check_id] = result
            self.checkFinished.emit(result.to_dict())
            self._dismissals.forget_changed([result.to_dict()])
        elif isinstance(result, tuple) and result:
            self._results[check_id] = result
            for item in result:
                self.checkFinished.emit(item.to_dict())
            self._dismissals.forget_changed([item.to_dict() for item in result])
        else:
            self._results.pop(check_id, None)  # Hidden (e.g. no battery).

        if not self._pending:
            self._finish()
        else:
            self.resultsChanged.emit()

    def _finish(self) -> None:
        # Only a full check counts as "Last checked"; re-checking one card doesn't.
        if self._full_run:
            self._last_checked = self._clock()
        self.checkingChanged.emit()
        self.resultsChanged.emit()
        self.allFinished.emit(
            {
                "overall": self._get_overall(),
                "headline": self._get_headline(),
                "shortSummary": self._get_short_summary(),
                "lastChecked": self._get_last_checked(),
            }
        )
        if self._queued and not self._stopped:
            queued, self._queued = set(self._queued), set()
            self.recheck(sorted(queued))
