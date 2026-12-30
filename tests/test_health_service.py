# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for HealthService: background runs, ordering, hiding and the 5-minute cache."""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.health.checks import CheckSpec, HealthContext
from horizon.health.dismissals import Dismissals
from horizon.health.models import CheckResult, Status
from horizon.health.service import HealthService


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def spec(check_id, status, hidden=False, gate=None, counter=None):
    def run(ctx):
        if counter is not None:
            counter[check_id] = counter.get(check_id, 0) + 1
        if gate is not None:
            gate.wait(5)
        if hidden:
            return None
        return CheckResult(check_id, check_id.title(), status, f"{check_id} summary")

    return CheckSpec(check_id, check_id.title(), run)


def wait_until(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def make_service(checks, clock=None, dismissals=None):
    import tempfile
    from pathlib import Path
    pool = QThreadPool()
    pool.setMaxThreadCount(4)
    # Never this PC's real dismissals file.
    dismissals = dismissals or Dismissals(Path(tempfile.mkdtemp()) / "health_dismissed.json")
    service = HealthService(
        context=HealthContext(), checks=checks, clock=clock or Clock(), pool=pool, dismissals=dismissals
    )
    return service, pool


def test_refresh_runs_every_check_and_orders_results(app):
    checks = [
        spec("alpha", Status.OK),
        spec("beta", Status.ATTENTION),
        spec("gamma", Status.PROBLEM),
        spec("delta", Status.UNKNOWN),
        spec("hidden", Status.OK, hidden=True),
    ]
    service, pool = make_service(checks)
    finished = []
    summaries = []
    service.checkFinished.connect(lambda r: finished.append(r["id"]))
    service.allFinished.connect(summaries.append)

    assert service.overall == "unknown"
    assert service.refresh() is True
    assert service.checking is True
    assert service.overall == "checking"
    assert all(entry["checking"] for entry in service.results)

    assert wait_until(app, lambda: summaries)
    pool.waitForDone()
    assert service.checking is False
    assert sorted(finished) == ["alpha", "beta", "delta", "gamma"]
    assert [r["id"] for r in service.results] == ["gamma", "beta", "delta", "alpha"]
    assert service.overall == "problem"
    assert service.headline == "1 problem needs your attention."
    assert service.shortSummary == "1 problem to fix"
    assert summaries[0]["overall"] == "problem"
    assert service.lastChecked == 1000.0 * 1000


def test_slow_check_does_not_hold_back_others(app):
    gate = threading.Event()
    checks = [spec("fast", Status.OK), spec("slow", Status.OK, gate=gate)]
    service, pool = make_service(checks)
    arrived = []
    service.checkFinished.connect(lambda r: arrived.append(r["id"]))
    service.refresh()

    assert wait_until(app, lambda: arrived == ["fast"])
    by_id = {r["id"]: r for r in service.results}
    assert by_id["fast"]["checking"] is False
    assert by_id["slow"]["status"] == "checking"
    assert service.checking is True
    assert service.refresh() is False    # already running

    gate.set()
    assert wait_until(app, lambda: not service.checking)
    pool.waitForDone()


def test_cache_lasts_five_minutes(app):
    counter = {}
    clock = Clock()
    service, pool = make_service([spec("alpha", Status.OK, counter=counter)], clock)

    assert service.refreshIfStale() is True       # never checked
    assert wait_until(app, lambda: not service.checking)
    assert counter["alpha"] == 1

    clock.now += 299
    assert service.refreshIfStale() is False      # still fresh
    clock.now += 1
    assert service.refreshIfStale() is True       # exactly five minutes
    assert wait_until(app, lambda: not service.checking)
    assert counter["alpha"] == 2

    assert service.refresh() is True               # "Check again" always runs
    assert wait_until(app, lambda: not service.checking)
    assert counter["alpha"] == 3
    pool.waitForDone()


def test_cached_results_stay_visible_while_rechecking(app):
    gate = threading.Event()
    gate.set()
    service, pool = make_service([spec("alpha", Status.ATTENTION, gate=gate)])
    service.refresh()
    assert wait_until(app, lambda: not service.checking)

    gate.clear()
    service.refresh()
    entry = service.results[0]
    assert entry["status"] == "attention"      # old result still shown
    assert entry["checking"] is True
    assert service.overall == "attention"
    gate.set()
    assert wait_until(app, lambda: not service.checking)
    pool.waitForDone()


def test_check_that_stops_applying_is_removed(app):
    present = {"value": True}
    checks = [
        spec("alpha", Status.OK),
        CheckSpec("battery", "Battery",
                  lambda ctx: CheckResult("battery", "Battery", Status.OK, "ok"),
                  applies=lambda ctx: present["value"]),
    ]
    service, pool = make_service(checks)
    service.refresh()
    assert wait_until(app, lambda: not service.checking)
    assert {r["id"] for r in service.results} == {"alpha", "battery"}

    present["value"] = False
    service.refresh()
    assert wait_until(app, lambda: not service.checking)
    assert {r["id"] for r in service.results} == {"alpha"}
    pool.waitForDone()


def test_all_ok_headline(app):
    service, pool = make_service([spec("alpha", Status.OK), spec("beta", Status.UNKNOWN)])
    service.refresh()
    assert wait_until(app, lambda: not service.checking)
    assert service.overall == "ok"
    assert service.headline == "Your computer is in good shape."
    assert service.shortSummary == "All good"
    pool.waitForDone()


# Task B: re-checking after a fix -----------------------------------------


def test_recheck_runs_only_the_named_checks(app):
    counter = {}
    clock = Clock()
    checks = [spec("alpha", Status.OK, counter=counter), spec("beta", Status.OK, counter=counter)]
    service, pool = make_service(checks, clock)
    service.refresh()
    assert wait_until(app, lambda: not service.checking)
    first_checked = service.lastChecked

    clock.now += 60
    assert service.recheck(["beta"]) is True
    assert {r["id"]: r["checking"] for r in service.results} == {"alpha": False, "beta": True}
    assert wait_until(app, lambda: not service.checking)
    pool.waitForDone()
    assert counter == {"alpha": 1, "beta": 2}
    # Re-checking one card doesn't count as a full "Last checked".
    assert service.lastChecked == first_checked
    assert service.recheck([]) is False


def test_recheck_waits_for_a_running_check(app):
    gate = threading.Event()
    counter = {}
    checks = [spec("alpha", Status.OK, gate=gate, counter=counter), spec("beta", Status.OK, counter=counter)]
    service, pool = make_service(checks)
    service.refresh()
    assert service.recheck(["beta"]) is True      # queued
    gate.set()
    assert wait_until(app, lambda: counter.get("beta") == 2 and not service.checking)
    pool.waitForDone()


def test_full_drive_offers_the_cleanup_fixes(app):
    def make(check_id, status, actions=()):
        return CheckSpec(
            check_id, check_id,
            lambda ctx: CheckResult(check_id, check_id, status, "s", "", tuple(actions)),
        )

    cleanup_actions = ("empty_trash", "clear_thumbnails")
    service, pool = make_service([
        make("disk_space", Status.ATTENTION),
        make("cleanup", Status.OK, cleanup_actions),
    ])
    service.refresh()
    assert wait_until(app, lambda: not service.checking)
    pool.waitForDone()
    by_id = {r["id"]: r for r in service.results}
    assert by_id["disk_space"]["actionIds"] == list(cleanup_actions)

    service2, pool2 = make_service([
        make("disk_space", Status.OK),
        make("cleanup", Status.OK, cleanup_actions),
    ])
    service2.refresh()
    assert wait_until(app, lambda: not service2.checking)
    pool2.waitForDone()
    assert {r["id"]: r for r in service2.results}["disk_space"]["actionIds"] == []


# "Don't remind me about this" (0.6.49) ------------------------------------

def changing_spec(check_id, answers):
    """Each run gives the next (status, summary) from answers."""
    def run(ctx):
        status, summary = answers[0] if len(answers) == 1 else answers.pop(0)
        return CheckResult(check_id, check_id.title(), status, summary)
    return CheckSpec(check_id, check_id.title(), run)


def run_all(app, service):
    service.refresh()
    assert wait_until(app, lambda: not service.checking)


def test_dismissed_items_leave_the_count_and_can_come_back(app, tmp_path):
    checks = [spec("updates", Status.ATTENTION), spec("memory", Status.ATTENTION), spec("battery", Status.OK)]
    service, _pool = make_service(checks, dismissals=Dismissals(tmp_path / "d.json"))
    run_all(app, service)
    assert service.shortSummary == "2 things to look at"
    assert [e["canDismiss"] for e in service.results] == [True, True, False]
    assert service.dismiss("updates")
    assert [e["id"] for e in service.results] == ["memory", "battery"]
    assert [e["id"] for e in service.dismissedResults] == ["updates"]
    assert service.shortSummary == "1 thing to look at"
    assert service.headline == "Your computer is fine, but 1 thing could use a look."
    # Kept after a restart of Everstead, and after checking again.
    again, _pool2 = make_service(checks, dismissals=Dismissals(tmp_path / "d.json"))
    run_all(app, again)
    assert [e["id"] for e in again.dismissedResults] == ["updates"]
    assert again.restore("updates")
    assert again.shortSummary == "2 things to look at" and again.dismissedResults == []


def test_a_failing_drive_can_never_be_dismissed(app, tmp_path):
    def run(ctx):
        return (CheckResult("drive_health:sda", "Drive health", Status.PROBLEM, "Failing"),)
    service, _pool = make_service([CheckSpec("drive_health", "Drive health", run)],
                                  dismissals=Dismissals(tmp_path / "d.json"))
    run_all(app, service)
    assert service.results[0]["canDismiss"] is False
    assert not service.dismiss("drive_health:sda")
    assert service.dismissedResults == [] and service.overall == "problem"


def test_it_comes_back_when_it_gets_worse_or_changes(app, tmp_path):
    answers = [(Status.ATTENTION, "12 GB free"), (Status.ATTENTION, "11 GB free"),
               (Status.PROBLEM, "2 GB free")]
    service, _pool = make_service([changing_spec("disk_space", answers)],
                                  dismissals=Dismissals(tmp_path / "d.json"))
    run_all(app, service)
    service.dismiss("disk_space")
    run_all(app, service)                       # only a number changed: still dismissed
    assert service.results == [] and len(service.dismissedResults) == 1
    run_all(app, service)                       # worse: back in the list and the count
    assert [e["id"] for e in service.results] == ["disk_space"] and service.dismissedResults == []
    assert service.overall == "problem"


def test_a_different_problem_or_one_that_went_away_comes_back(app, tmp_path):
    answers = [(Status.ATTENTION, "Bluetooth is off"), (Status.ATTENTION, "Bluetooth keeps disconnecting")]
    service, _pool = make_service([changing_spec("bluetooth", answers)],
                                  dismissals=Dismissals(tmp_path / "d.json"))
    run_all(app, service)
    service.dismiss("bluetooth")
    run_all(app, service)
    assert [e["id"] for e in service.results] == ["bluetooth"]
    answers2 = [(Status.ATTENTION, "Low"), (Status.OK, "Fine"), (Status.ATTENTION, "Low")]
    other, _pool2 = make_service([changing_spec("memory", answers2)], dismissals=Dismissals(tmp_path / "e.json"))
    run_all(app, other)
    other.dismiss("memory")
    run_all(app, other)                         # fine in between: the dismissal is forgotten
    run_all(app, other)
    assert [e["id"] for e in other.results] == ["memory"]
