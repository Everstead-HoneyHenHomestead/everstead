# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Actions (Task B1): the registry, local actions, history and the runner."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.actions import local
from horizon.actions.history import ActionHistory
from horizon.actions.local import ActionContext, ActionOutcome, updater_command
from horizon.actions.registry import (
    ACTIONS,
    AUTOFILL_ACTIONS,
    RELATED_CHECKS,
    Risk,
    card_info,
    get_action,
)
from horizon.actions.runner import (
    ActionRunner,
    interpret_admin_result,
    run_admin_via_helper,
)
from horizon.actions.setup import SetupState
from horizon.health import checks
from horizon.health.checks import CleanupItem


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_until(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


# ----------------------------------------------------------------------
# Registry
# ----------------------------------------------------------------------

DESIGN_TABLE = {
    # id: (needs_admin, risk, snapshot_first)
    "empty_trash": (False, Risk.LOW, False),
    "clear_thumbnails": (False, Risk.LOW, False),
    "clean_package_cache": (True, Risk.LOW, False),
    "remove_unused_packages": (True, Risk.MEDIUM, True),
    "refresh_software_lists": (True, Risk.LOW, False),
    "create_restore_point": (True, Risk.LOW, False),
    "list_restore_points": (True, Risk.NONE, False),
    "vacuum_journal": (True, Risk.LOW, False),
    "open_software_updater": (False, Risk.NONE, False),
    "open_restore_point_setup": (False, Risk.NONE, False),
    "check_restore_point_drive": (False, Risk.NONE, False),
    "reconnect_network": (False, Risk.LOW, False),
    "start_print_service": (True, Risk.LOW, False),
    "install_recommended_drivers": (True, Risk.MEDIUM, True),
    # Ctrl+Alt+Del like Task Manager (0.6.38): the user's own desktop settings.
    "ctrl_alt_del_on": (False, Risk.LOW, False),
    "ctrl_alt_del_off": (False, Risk.LOW, False),
}


def test_registry_matches_the_design():
    assert set(ACTIONS) == set(DESIGN_TABLE)
    for action_id, (admin, risk, snapshot) in DESIGN_TABLE.items():
        action = ACTIONS[action_id]
        assert action.id == action_id
        assert (action.needs_admin, action.risk, action.snapshot_first) == (admin, risk, snapshot)


def test_every_action_is_fully_described():
    for action in ACTIONS.values():
        for text in (action.title, action.what_it_does, action.estimated_time,
                     action.progress_text, action.operation):
            assert text.strip(), action.id
        assert isinstance(action.undo_hint, str)


def test_local_and_admin_actions_are_separate():
    for action in ACTIONS.values():
        if action.needs_admin:
            assert action.local_function is None, action.id
        else:
            assert action.local_function in local.LOCAL_FUNCTIONS, action.id
    for action in AUTOFILL_ACTIONS.values():
        assert not action.needs_admin and action.local_function in local.LOCAL_FUNCTIONS
    assert set(local.LOCAL_FUNCTIONS) == {
        "empty_trash", "clear_thumbnails", "open_software_updater", "open_restore_point_setup",
        "check_restore_point_drive",
        "reconnect_network", "set_up_browser_autofill", "turn_off_browser_autofill",
        "open_autofill_extension_page",
        # Tracker Shield: local steps that also ask the helper (they need it ready).
        "turn_on_tracker_shield", "update_tracker_blocklist",
        "install_updates", "trash_password_file",
        # Settings → Before you uninstall: puts back what Everstead changed for the user.
        "undo_my_horizon_changes",
        "remove_old_horizon_files",
        # Settings → Keyboard: Ctrl+Alt+Del (0.6.38).
        "ctrl_alt_del_on", "ctrl_alt_del_off",
    }


def test_actions_that_use_the_internet_say_so():   # gap G1
    assert [a.id for a in ACTIONS.values() if a.uses_internet] == ["refresh_software_lists",
                                                                  "install_recommended_drivers"]
    assert "This uses the internet." in card_info(ACTIONS["refresh_software_lists"])["notes"]
    assert "This uses the internet." in card_info(ACTIONS["install_recommended_drivers"])["notes"]
    assert "This uses the internet." not in card_info(ACTIONS["empty_trash"])["notes"]


def test_password_actions_always_get_a_card():       # gap G6
    assert ACTIONS["list_restore_points"].risk is Risk.NONE
    assert ACTIONS["list_restore_points"].needs_card is True
    assert ACTIONS["open_software_updater"].needs_card is False
    assert ACTIONS["open_restore_point_setup"].needs_card is False
    for action in ACTIONS.values():
        if action.needs_admin:
            assert action.needs_card
            notes = card_info(action)["notes"]
            assert ("You'll be asked for your password." in notes
                    or "You may be asked for your password (not if you entered it in the last few minutes)." in notes)
        if action.risk is not Risk.NONE:
            assert action.needs_card


def test_card_info_mentions_the_restore_point():
    info = card_info(ACTIONS["remove_unused_packages"])
    assert "A restore point is made first." in info["notes"]
    assert info["riskText"] == "Medium risk"
    assert info["needsSetup"] is False
    assert card_info(ACTIONS["remove_unused_packages"], needs_setup=True)["needsSetup"] is True


def test_get_action_only_returns_registered_actions():
    assert get_action("empty_trash") is ACTIONS["empty_trash"]
    for bad in ("", "rm -rf /", "empty_trash; reboot", None, 42, ["empty_trash"]):
        assert get_action(bad) is None


def test_related_checks_are_real_checks():
    from horizon.actions.registry import UPDATE_ACTIONS
    assert set(RELATED_CHECKS) == set(ACTIONS) | {"install_updates"}
    for check_ids in RELATED_CHECKS.values():
        for check_id in check_ids:
            assert check_id in checks.TITLES


def test_health_checks_only_offer_registered_actions():
    # Cleanup with something to free in every item (includes gap G7: vacuum_journal).
    items = [
        CleanupItem("Trash", 10, action_id="empty_trash"),
        CleanupItem("Picture previews", 10, action_id="clear_thumbnails"),
        CleanupItem("Downloaded update files", 10, action_id="clean_package_cache"),
        CleanupItem("Software", 10, "1 package", "remove_unused_packages"),
        CleanupItem("Old system logs", 10, action_id="vacuum_journal"),
    ]
    offered = set(checks.assess_cleanup(items).action_ids)
    offered |= set(checks.assess_updates((3, 0), False, None).action_ids)
    offered |= set(checks.assess_restore_points(
        True, '{"schedule_daily": "true", "backup_device_uuid": "abc"}', False).action_ids)
    offered |= set(checks.assess_restore_points(False, None, False).action_ids)
    from horizon.system.network import ActiveConnection, NetworkState
    wired = ActiveConnection("/org/freedesktop/NetworkManager/ActiveConnection/1",
                             "/org/freedesktop/NetworkManager/Settings/1", "Wired", "802-3-ethernet",
                             "activated", ("/org/freedesktop/NetworkManager/Devices/2",))
    offered |= set(checks.assess_network(NetworkState(connections=(wired,), dns=("1.1.1.1",))).action_ids)
    # Updates offer "Make a restore point, then install updates" (its own group);
    # "Open the update tool" is still offered by the assistant and error explainer.
    # "Check again" is offered from Help, Explain an error and the Home bar (Dec 14).
    # "Start the print service" is offered by Fix my printer (0.6.17), not Health.
    # Ctrl+Alt+Del is offered by Home's frozen-app answer and Settings (0.6.38).
    assert offered == (set(ACTIONS) - {"check_restore_point_drive", "start_print_service",
                                     "install_recommended_drivers", "ctrl_alt_del_on",
                                     "ctrl_alt_del_off"}) | {"install_updates"}


# ----------------------------------------------------------------------
# Local actions
# ----------------------------------------------------------------------


def fill(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def no_stop() -> threading.Event:
    return threading.Event()


def test_empty_trash_success(tmp_path):
    trash = tmp_path / ".local" / "share" / "Trash"
    fill(trash / "files" / "old.txt", 2_000_000)
    calls = []

    def fake_run(argv, timeout, stop):
        calls.append(list(argv))
        for item in (trash / "files").iterdir():
            item.unlink()
        return 0, ""

    ctx = ActionContext(home=tmp_path, run=fake_run)
    outcome = local.empty_trash(ctx, lambda text: None, no_stop())
    assert calls == [["gio", "trash", "--empty"]]
    assert outcome.status == "done"
    assert outcome.message == "The Trash is now empty. 2 MB freed."


def test_empty_trash_failures(tmp_path):
    ctx = ActionContext(home=tmp_path, run=lambda a, t, s: (1, "gio: error"))
    outcome = local.empty_trash(ctx, lambda text: None, no_stop())
    assert outcome.status == "failed"
    assert outcome.details == "gio: error"

    ctx = ActionContext(home=tmp_path, run=lambda a, t, s: None, which=lambda name: None)
    outcome = local.empty_trash(ctx, lambda text: None, no_stop())
    assert outcome.status == "failed"
    assert "gio" in outcome.message and "Nothing was changed" in outcome.message


def test_clear_thumbnails_only_touches_its_folder(tmp_path):
    thumbs = tmp_path / ".cache" / "thumbnails"
    fill(thumbs / "large" / "a.png", 3000)
    fill(thumbs / "normal" / "b.png", 2000)
    fill(thumbs / "loose.png", 100)
    precious = tmp_path / "Pictures" / "holiday.jpg"
    fill(precious, 500)
    (thumbs / "link-to-photos").symlink_to(tmp_path / "Pictures")
    (thumbs / "link-to-photo").symlink_to(precious)

    outcome = local.clear_thumbnails(ActionContext(home=tmp_path), lambda t: None, no_stop())
    assert outcome.status == "done"
    assert "5.3 KB freed" in outcome.message   # 5,100 bytes of files plus the two links
    assert thumbs.is_dir() and list(thumbs.iterdir()) == []
    assert precious.read_bytes() == b"x" * 500            # untouched
    assert (tmp_path / "Pictures").is_dir()


def test_clear_thumbnails_refuses_a_linked_folder(tmp_path):
    elsewhere = tmp_path / "Documents"
    fill(elsewhere / "letter.odt", 100)
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "thumbnails").symlink_to(elsewhere)
    outcome = local.clear_thumbnails(ActionContext(home=tmp_path), lambda t: None, no_stop())
    assert outcome.status == "failed"
    assert (elsewhere / "letter.odt").exists()


def test_clear_thumbnails_missing_folder_and_stop(tmp_path):
    outcome = local.clear_thumbnails(ActionContext(home=tmp_path), lambda t: None, no_stop())
    assert outcome.status == "done"
    assert outcome.message == "There were no picture previews to clear."

    fill(tmp_path / ".cache" / "thumbnails" / "a.png", 10)
    stop = threading.Event()
    stop.set()
    outcome = local.clear_thumbnails(ActionContext(home=tmp_path), lambda t: None, stop)
    assert outcome.status == "cancelled"


def test_updater_choice_per_system():
    def tools(*names):
        return lambda name: f"/usr/bin/{name}" if name in names else None

    assert updater_command("linuxmint", tools("mintupdate", "update-manager")) == ["mintupdate"]
    assert updater_command("zorin", tools("update-manager", "gnome-software")) == ["update-manager"]
    assert updater_command("pop", tools("gnome-software")) == ["gnome-software", "--mode=updates"]
    assert updater_command("ubuntu", tools()) is None


def test_open_software_updater(tmp_path):
    launched = []
    ctx = ActionContext(
        home=tmp_path,
        distro_id=lambda: "zorin",
        which=lambda name: "/usr/bin/update-manager" if name == "update-manager" else None,
        launch=lambda argv: launched.append(list(argv)) or True,
    )
    assert local.open_software_updater(ctx, lambda t: None, no_stop()).status == "done"
    assert launched == [["update-manager"]]

    ctx.which = lambda name: None
    outcome = local.open_software_updater(ctx, lambda t: None, no_stop())
    assert outcome.status == "failed"
    assert outcome.message == "Couldn't find an update tool on this computer."


# ----------------------------------------------------------------------
# History
# ----------------------------------------------------------------------


def test_history_newest_first(tmp_path):
    clock = iter([100.0, 200.0, 300.0])
    history = ActionHistory(tmp_path / "h" / "history.jsonl", clock=lambda: next(clock))
    history.record("empty_trash", "Empty the Trash", "done", "The Trash is now empty.")
    history.record("clear_thumbnails", "Clear picture previews", "failed", "Oops.")
    history.record("remove_unused_packages", "Remove", "done", "Removed.", restore_point=True)
    entries = history.entries()
    assert [e.action_id for e in entries] == ["remove_unused_packages", "clear_thumbnails", "empty_trash"]
    assert entries[0].restore_point is True
    assert entries[0].to_dict()["restorePoint"] is True
    assert [e.action_id for e in history.entries(limit=1)] == ["remove_unused_packages"]


def test_history_sorted_by_time_not_line_order(tmp_path):
    times = iter([300.0, 100.0, 200.0])
    history = ActionHistory(tmp_path / "history.jsonl", clock=lambda: next(times))
    for action_id in ("c", "a", "b"):
        history.record(action_id, action_id.upper(), "done", "ok")
    assert [e.action_id for e in history.entries()] == ["c", "b", "a"]
    assert [e.action_id for e in history.entries(limit=2)] == ["c", "b"]


def test_history_file_is_readable_with_fixed_fields(tmp_path):
    path = tmp_path / "history.jsonl"
    history = ActionHistory(path, clock=lambda: 1_700_000_000.0)
    history.record("empty_trash", "Empty the Trash", "done", "The Trash is now empty.")
    line = json.loads(path.read_text().splitlines()[0])
    assert set(line) == {"time", "timestamp", "action", "title", "result", "message", "restore_point"}
    assert line["time"].startswith("2023-11-1")   # human-readable date


def test_history_skips_damaged_lines(tmp_path):
    path = tmp_path / "history.jsonl"
    history = ActionHistory(path)
    history.record("empty_trash", "Empty the Trash", "done", "ok")
    with path.open("a") as handle:
        handle.write("{broken\n")
        handle.write('{"action": "x"}\n')
        handle.write("\n")
    history.record("clear_thumbnails", "Clear", "weird-result", "x" * 1000)
    entries = history.entries()
    assert [e.action_id for e in entries] == ["clear_thumbnails", "empty_trash"]
    assert entries[0].result == "failed"
    assert len(entries[0].message) == 300


def test_history_missing_or_unwritable(tmp_path):
    assert ActionHistory(tmp_path / "none.jsonl").entries() == []
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    assert ActionHistory(blocker / "history.jsonl").record("a", "A", "done", "m") is None


# ----------------------------------------------------------------------
# Admin results (gap G2)
# ----------------------------------------------------------------------


def test_password_prompt_cancelled_or_refused():
    outcome, made = interpret_admin_result(126, "")
    assert outcome.status == "cancelled"
    assert outcome.message == "You cancelled the password prompt, so nothing was changed."
    outcome, made = interpret_admin_result(127, "")
    assert outcome.status == "cancelled"
    assert outcome.message == "The password wasn't accepted, so nothing was changed."


def test_helper_results():
    ok = 'Removing packages…\n{"ok": true, "message": "Removed 3 packages.", "code": 0, "restore_point": true}\n'
    outcome, made = interpret_admin_result(0, ok)
    assert (outcome.status, outcome.message, made) == ("done", "Removed 3 packages.", True)

    bad = '{"ok": false, "message": "Another update is running. Try again in a few minutes.", "code": 3}'
    outcome, _ = interpret_admin_result(3, bad)
    assert outcome.status == "failed"
    assert outcome.message.startswith("Another update is running")

    outcome, _ = interpret_admin_result(1, "Traceback: something broke")
    assert outcome.status == "failed"
    assert "Show details" in outcome.message
    assert outcome.details == "Traceback: something broke"

    # "ok" but a non-zero exit code is not trusted.
    outcome, _ = interpret_admin_result(1, '{"ok": true, "message": "fine"}')
    assert outcome.status == "failed"


def test_helper_is_never_run_for_unknown_or_local_actions():
    for action_id in ("empty_trash", "not-an-action", "clean_package_cache --purge"):
        outcome, made = run_admin_via_helper(action_id, lambda t: None)
        assert outcome.status == "failed"
        assert made is False


# ----------------------------------------------------------------------
# The runner
# ----------------------------------------------------------------------


class FakeAdmin:
    def __init__(self, outcome=None, gate=None, restore_point=False):
        self.calls = []
        self.outcome = outcome or ActionOutcome("done", "Done by helper.")
        self.gate = gate
        self.restore_point = restore_point

    def __call__(self, action_id, report):
        self.calls.append(action_id)
        report("Helper is working…")
        if self.gate is not None:
            self.gate.wait(5)
        return self.outcome, self.restore_point


READY = SetupState(helper="ready", timeshift="ready")


def make_runner(tmp_path, helper_ready=False, admin=None, context=None, setup=None):
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    history = ActionHistory(tmp_path / "history.jsonl")
    state = setup or SetupState(helper="ready" if helper_ready else "missing", timeshift="ready")
    runner = ActionRunner(
        history=history,
        context=context or ActionContext(home=tmp_path, run=lambda a, t, s: (0, "")),
        setup_reader=lambda: state,
        admin_runner=admin or FakeAdmin(),
        pool=pool,
    )
    # The real runner reads this in the background; set it straight away here.
    runner._on_setup(state)
    return runner, history, pool


def test_unknown_action_is_refused(app, tmp_path):
    runner, history, pool = make_runner(tmp_path)
    assert runner.request("format_my_disk") == "unknown"
    assert runner.approve("format_my_disk") is False
    assert runner.actionInfo("format_my_disk") == {}
    assert runner.busy is False
    assert history.entries() == []


def test_nothing_runs_before_approval(app, tmp_path):
    runner, history, pool = make_runner(tmp_path)
    finished = []
    runner.actionFinished.connect(finished.append)

    assert runner.approve("empty_trash") is False          # no card shown yet
    assert runner.request("empty_trash") == "card"
    assert runner.busy is False
    assert runner.approve("clear_thumbnails") is False     # not the card on screen
    assert runner.busy is False

    assert runner.approve("empty_trash") is True
    assert runner.busy is True
    assert runner.progress == "Emptying the Trash…"
    assert wait_until(app, lambda: finished)
    pool.waitForDone()

    result = finished[0]
    assert result["status"] == "done"
    assert result["relatedChecks"] == ["cleanup", "disk_space"]
    assert runner.busy is False
    assert runner.lastResult["message"] == "The Trash is now empty."
    assert [e["actionId"] for e in runner.history] == ["empty_trash"]
    assert history.entries()[0].result == "done"

    assert runner.approve("empty_trash") is False          # one approval, one run
    runner.clearResult()
    assert runner.lastResult == {}


def test_cancel_changes_nothing(app, tmp_path):
    runner, history, pool = make_runner(tmp_path)
    assert runner.request("empty_trash") == "card"
    runner.cancel("empty_trash")
    assert runner.approve("empty_trash") is False
    assert runner.busy is False
    assert history.entries() == []


def test_risk_free_action_runs_straight_away(app, tmp_path):
    launched = []
    context = ActionContext(
        home=tmp_path,
        distro_id=lambda: "ubuntu",
        which=lambda name: "/usr/bin/x" if name == "update-manager" else None,
        launch=lambda argv: launched.append(list(argv)) or True,
    )
    runner, history, pool = make_runner(tmp_path, context=context)
    assert runner.request("open_software_updater") == "started"
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert launched == [["update-manager"]]
    assert history.entries()[0].action_id == "open_software_updater"


def test_one_action_at_a_time(app, tmp_path):        # gap G3
    gate = threading.Event()
    context = ActionContext(home=tmp_path, run=lambda a, t, s: gate.wait(5) and (0, ""))
    runner, history, pool = make_runner(tmp_path, context=context)
    runner.request("empty_trash")
    runner.approve("empty_trash")
    assert runner.busy is True
    assert runner.currentActionId == "empty_trash"
    assert runner.request("clear_thumbnails") == "busy"
    assert runner.request("open_software_updater") == "busy"
    gate.set()
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert runner.request("clear_thumbnails") == "card"


def test_admin_action_needs_setup_before_the_helper_exists(app, tmp_path):
    admin = FakeAdmin()
    runner, history, pool = make_runner(tmp_path, helper_ready=False, admin=admin)
    info = runner.actionInfo("clean_package_cache")
    assert info["needsSetup"] is True
    assert info["canApprove"] is False
    assert info["setupCommand"].startswith("sudo ")
    assert info["setupCommand"].endswith("scripts/install-helper.sh")
    assert "one-time setup" in info["setupText"]
    assert runner.actionInfo("empty_trash")["needsSetup"] is False
    assert runner.actionInfo("empty_trash")["canApprove"] is True
    assert runner.request("clean_package_cache") == "card"
    assert runner.approve("clean_package_cache") is False
    assert runner.busy is False
    assert admin.calls == []
    assert history.entries() == []


def test_admin_action_runs_through_the_helper_when_ready(app, tmp_path):
    admin = FakeAdmin(ActionOutcome("done", "Restore point made."), restore_point=True)
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin)
    runner.request("remove_unused_packages")
    assert runner.approve("remove_unused_packages") is True
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert admin.calls == ["remove_unused_packages"]
    assert history.entries()[0].restore_point is True


def test_cancelled_password_is_logged_as_cancelled(app, tmp_path):   # gap G2
    outcome, _ = interpret_admin_result(126, "")
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=FakeAdmin(outcome))
    runner.request("clean_package_cache")
    runner.approve("clean_package_cache")
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert history.entries()[0].result == "cancelled"
    assert runner.lastResult["message"] == "You cancelled the password prompt, so nothing was changed."


def test_closing_waits_for_admin_actions(app, tmp_path):   # gap G4
    gate = threading.Event()
    admin = FakeAdmin(gate=gate)
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin)
    assert runner.canQuitNow() is True
    runner.request("vacuum_journal")
    runner.approve("vacuum_journal")
    assert runner.busyAdmin is True
    assert runner.canQuitNow() is False
    runner.shutdown()                      # admin work is not stopped
    assert wait_until(app, lambda: runner.progress == "Helper is working…")
    gate.set()
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert history.entries()[0].result == "done"
    assert runner.canQuitNow() is True
    assert runner.request("empty_trash") == "busy"   # closing: nothing new starts


def test_closing_stops_non_admin_actions(app, tmp_path):   # gap G4
    started = threading.Event()

    def slow_run(argv, timeout, stop):
        started.set()
        stop.wait(5)
        return None

    runner, history, pool = make_runner(
        tmp_path, context=ActionContext(home=tmp_path, run=slow_run)
    )
    runner.request("empty_trash")
    runner.approve("empty_trash")
    assert started.wait(5)
    assert runner.canQuitNow() is True
    runner.shutdown()
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert history.entries()[0].result == "cancelled"


def test_a_crashing_action_is_reported_not_stuck(app, tmp_path, monkeypatch):
    def broken(ctx, report, stop):
        raise RuntimeError("boom")

    monkeypatch.setitem(local.LOCAL_FUNCTIONS, "clear_thumbnails", broken)
    runner, history, pool = make_runner(tmp_path)
    runner.request("clear_thumbnails")
    runner.approve("clear_thumbnails")
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert runner.lastResult["status"] == "failed"
    assert "RuntimeError: boom" in runner.lastResult["details"]


def test_load_history(app, tmp_path):
    runner, history, pool = make_runner(tmp_path)
    history.record("empty_trash", "Empty the Trash", "done", "ok")
    runner.loadHistory()
    assert wait_until(app, lambda: len(runner.history) == 1)
    pool.waitForDone()
    assert runner.history[0]["title"] == "Empty the Trash"


# ----------------------------------------------------------------------
# "Busy" always clears (Dec 13: after a failed admin action Everstead
# stayed busy with no pkexec or helper running). One test per way out.
# ----------------------------------------------------------------------


def run_to_end(app, runner, action_id):
    finished = []
    runner.actionFinished.connect(finished.append)
    assert runner.request(action_id) == "card"
    assert runner.approve(action_id) is True
    assert runner.busy is True
    assert wait_until(app, lambda: finished), "never finished"
    assert runner.busy is False and runner.currentActionId == ""
    runner._pool.waitForDone(5000)      # its follow-up setup check, before the runner goes
    app.processEvents()
    return finished[0]


def test_busy_clears_after_a_failure(app, tmp_path):
    admin = FakeAdmin(ActionOutcome("failed", "The journal is in use. Nothing was changed."))
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin)
    result = run_to_end(app, runner, "vacuum_journal")
    assert result["status"] == "failed" and "in use" in result["message"]
    assert runner.request("vacuum_journal") == "card"            # can try again at once


def test_busy_clears_when_the_password_prompt_is_cancelled(app, tmp_path):
    from horizon.actions.runner import PKEXEC_DISMISSED, interpret_admin_result

    admin = FakeAdmin(interpret_admin_result(PKEXEC_DISMISSED, "")[0])
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin)
    assert run_to_end(app, runner, "vacuum_journal")["status"] == "cancelled"


def test_busy_clears_when_the_helper_side_raises(app, tmp_path):
    def broken(action_id, report):
        raise RuntimeError("pipe went away")

    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=broken)
    result = run_to_end(app, runner, "vacuum_journal")
    assert result["status"] == "failed" and "RuntimeError" in result["details"]


def test_busy_clears_when_a_local_step_raises(app, tmp_path, monkeypatch):
    from horizon.actions import local

    def broken(ctx, report, stop):
        raise OSError("disk full")

    monkeypatch.setitem(local.LOCAL_FUNCTIONS, "clear_thumbnails", broken)
    runner, history, pool = make_runner(tmp_path)
    assert run_to_end(app, runner, "clear_thumbnails")["status"] == "failed"


def test_busy_clears_when_history_cant_be_written(app, tmp_path, monkeypatch):
    runner, history, pool = make_runner(tmp_path, helper_ready=True,
                                        admin=FakeAdmin(ActionOutcome("failed", "No.")))

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(history, "record", full)
    result = run_to_end(app, runner, "vacuum_journal")
    assert result["status"] == "failed" and result["message"] == "No."


def test_busy_clears_when_the_setup_changed_before_running(app, tmp_path):
    runner, history, pool = make_runner(tmp_path, helper_ready=True)
    runner._setup_reader = lambda: SetupState(helper="missing", timeshift="ready")
    result = run_to_end(app, runner, "vacuum_journal")
    assert result["status"] == "failed" and "setup changed" in result["message"]


def test_cancel_never_leaves_anything_waiting_or_busy(app, tmp_path):
    admin = FakeAdmin()
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin)
    assert runner.request("vacuum_journal") == "card"
    runner.cancel("vacuum_journal")
    assert runner.busy is False
    assert runner.approve("vacuum_journal") is False              # the card is gone
    assert runner.busy is False and admin.calls == []
    assert runner.request("vacuum_journal") == "card"


def test_an_approved_change_never_waits_behind_other_work(app, tmp_path):
    """The runner has its own threads: a full shared pool can't hold it up."""
    from horizon.actions.runner import ActionRunner

    shared = QThreadPool.globalInstance()
    gate = threading.Event()
    jobs = shared.maxThreadCount()
    for _ in range(jobs + 2):
        shared.start(gate.wait)
    try:
        history = ActionHistory(tmp_path / "history.jsonl")
        runner = ActionRunner(history=history, setup_reader=lambda: READY,
                              admin_runner=FakeAdmin(ActionOutcome("failed", "No.")))
        runner._on_setup(READY)
        assert run_to_end(app, runner, "vacuum_journal")["status"] == "failed"
    finally:
        gate.set()
        shared.waitForDone(5000)


def test_helper_output_ends_when_the_helper_exits(tmp_path, monkeypatch):
    """A leftover program holding the output pipe must not keep Everstead waiting."""
    from horizon.actions import runner as runner_module

    fake_pkexec = tmp_path / "pkexec"
    fake_pkexec.write_text(
        "#!/bin/sh\n"
        "sleep 30 &\n"                                    # keeps the pipe open
        "echo 'progress: Tidying the journal: 5%'\n"
        "echo '{\"ok\": false, \"message\": \"The journal is in use.\", \"code\": 1}'\n"
        "exit 1\n")
    fake_pkexec.chmod(0o755)
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: str(fake_pkexec))
    seen = []
    started = time.time()
    outcome, _ = runner_module.run_admin_via_helper("vacuum_journal", seen.append)
    assert time.time() - started < 10
    assert outcome.status == "failed" and outcome.message == "The journal is in use."
    assert seen == ["Tidying the journal: 5%"]


def test_no_card_names_horizon_s_old_files():                     # Dec 23 (0.6.12)
    """Preview mode shows each card's exact operation: it names Everstead's real
    files and helper. Only the card that removes the older version's files may
    name Horizon's."""
    import re
    from horizon.actions import registry
    tables = [value for name, value in vars(registry).items()
              if name.endswith("ACTIONS") and isinstance(value, dict)]
    old = re.compile(r"horizon-helper|/horizon\b|horizon/|-horizon-|horizon-shield|before-horizon"
                     r"|horizon-backup")
    seen = 0
    for table in tables:
        for action in table.values():
            if action.id == "remove_old_horizon_files":
                continue
            seen += 1
            assert not old.search(action.operation or ""), (action.id, action.operation)
    assert seen > 20


def test_drivers_send_the_card_list_and_nothing_else(app, tmp_path):
    """0.6.49: the driver card's package=version list goes to the helper on standard
    input; without it nothing is installed."""
    seen = []

    def admin(action_id, report, input_text=None):
        seen.append((action_id, input_text))
        return ActionOutcome("done", "Installed."), True

    runner, history, pool = make_runner(tmp_path, setup=READY, admin=admin)
    finished = []
    runner.actionFinished.connect(finished.append)
    plan = "nvidia-driver-550=550.163.01-0ubuntu0.24.04.2\n"
    assert runner.request("install_recommended_drivers") == "card"
    assert runner.setCardList("install_recommended_drivers", "nvidia-driver-550; rm -rf /") is False
    assert runner.approve("install_recommended_drivers") is True
    assert wait_until(app, lambda: len(finished) == 1)
    pool.waitForDone()
    assert seen == [] and "nothing was installed" in runner.lastResult["message"]

    assert runner.request("install_recommended_drivers") == "card"
    assert runner.setCardList("install_recommended_drivers", plan) is True
    assert runner.approve("install_recommended_drivers") is True
    assert wait_until(app, lambda: len(finished) == 2)
    pool.waitForDone()
    assert seen == [("install_recommended_drivers", plan)]
    assert runner.setCardList("remove_unused_packages", plan) is False
