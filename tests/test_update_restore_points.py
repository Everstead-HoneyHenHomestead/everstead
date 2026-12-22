# SPDX-License-Identifier: GPL-3.0-or-later
"""Restore points before updates (Dec 13).

A pretend `timeshift` keeps its restore points in a JSON file: no real
restore point is made or removed. Timeshift's settings are never touched.
"""

import json
import sys
import threading
import types
from pathlib import Path

import pytest

from horizon.actions import local
from horizon.actions.local import ActionContext, ActionOutcome
from horizon.actions.registry import get_action
from horizon.actions.setup import SetupState
from horizon.system import restore_points as points
from tests.test_actions import app, make_runner, wait_until  # noqa: F401  (fixture)
from tests.test_helper import last_json, load_helper, run_main

TAG = "Everstead: before updates"

FAKE_TIMESHIFT = '''#!{python}
import json, sys
STATE = {state!r}
state = json.load(open(STATE))
args = sys.argv[1:]
state["calls"].append(args)
def save():
    json.dump(state, open(STATE, "w"))
if args[:1] == ["--list"]:
    if state.get("missing"):
        print("E: Backup device not available"); save(); sys.exit(1)
    print("Device : /dev/sda1\\nMode   : RSYNC\\nStatus : OK\\n")
    print("Num     Name                 Tags  Description")
    print("-" * 60)
    for i, p in enumerate(state["points"]):
        print("%-4d >  %s  %-4s  %s" % (i, p["name"], p["tags"], p["text"]))
    save(); sys.exit(0)
if args[:1] == ["--create"]:
    if state.get("create_code"):
        print("E: Failed to create snapshot"); save(); sys.exit(state["create_code"])
    sys.stdout.write("Synching files with rsync...\\n 12.50% complete (3m 10s remaining)\\r"
                     " 60.00% complete (1m remaining)\\r100.00% complete\\n")
    state["day"] += 1
    state["points"].append({{"name": "2026-12-%02d_10-00-00" % state["day"], "tags": "O",
                            "text": args[args.index("--comments") + 1]}})
    save(); sys.exit(0)
if args[:2] == ["--delete", "--snapshot"]:
    state["points"] = [p for p in state["points"] if p["name"] != args[2]]
    save(); sys.exit(0)
save(); sys.exit(2)
'''


class Timeshift:
    """The pretend timeshift and the helper set up to use it."""

    def __init__(self, tmp_path, monkeypatch, helper, existing=(), recorded=(), **flags):
        self.state = tmp_path / "timeshift-state.json"
        self.state.write_text(json.dumps({"points": list(existing), "calls": [], "day": 10, **flags}))
        program = tmp_path / "timeshift"
        program.write_text(FAKE_TIMESHIFT.format(python=sys.executable, state=str(self.state)))
        program.chmod(0o755)
        self.record = tmp_path / "var-lib-horizon" / "update-restore-points.json"
        if recorded:
            self.record.parent.mkdir(parents=True)
            self.record.write_text(json.dumps({"points": list(recorded)}))
        monkeypatch.setattr(helper, "TIMESHIFT", str(program))
        monkeypatch.setitem(helper.ACTIONS, "list_restore_points", [str(program), "--list", "--scripted"])
        monkeypatch.setitem(helper.UPDATE_POINTS, "record", str(self.record))
        monkeypatch.setattr(helper, "timeshift_ready", lambda *a, **k: True)
        monkeypatch.setattr(helper, "timeshift_busy", lambda: False)
        self.helper = helper

    def read(self):
        return json.loads(self.state.read_text())

    def names(self):
        return [p["name"] for p in self.read()["points"]]

    def recorded(self):
        return json.loads(self.record.read_text())["points"]

    def run(self):
        code, output = run_main(self.helper, ["h", "create_update_restore_point"])
        return code, last_json(output), output


def point(day, tags="O", text=TAG):
    return {"name": f"2026-11-{day:02d}_09-00-00", "tags": tags, "text": text}


@pytest.fixture
def helper():
    return load_helper()


# ----------------------------------------------------------------------
# The helper
# ----------------------------------------------------------------------


def test_reads_timeshift_list_with_several_tags(helper):
    output = ("Num     Name                 Tags  Description\n"
              "0    >  2026-01-04_19-48-01  O     Made by Everstead\n"
              "1    >  2026-12-01_00-00-01  M D                              \n"
              "2    >  2026-12-02_08-00-00  O M   Everstead: before updates\n")
    assert helper.listed_points(output) == [
        ("2026-01-04_19-48-01", {"O"}, "Made by Everstead"),
        ("2026-12-01_00-00-01", {"M", "D"}, ""),
        ("2026-12-02_08-00-00", {"O", "M"}, TAG),
    ]


def test_makes_a_tagged_restore_point_with_progress(tmp_path, monkeypatch, helper):
    ts = Timeshift(tmp_path, monkeypatch, helper, existing=[point(1, "M", "")])
    code, summary, output = ts.run()
    assert code == 0 and summary["ok"] and summary["restore_point"] is True
    assert summary["made"] == ["2026-12-11_10-00-00"] and summary["removed"] == []
    assert ts.recorded() == ["2026-12-11_10-00-00"]
    assert "progress: Making a restore point: 12% (about 3m 10s left)" in output
    assert "progress: Making a restore point: 60% (about 1m left)" in output
    create = [c for c in ts.read()["calls"] if c[0] == "--create"]
    assert create == [["--create", "--comments", TAG, "--scripted"]]


def test_keeps_only_horizons_own_last_three(tmp_path, monkeypatch, helper):
    mine = [point(d) for d in (1, 2, 3)]
    others = [
        point(4, "M", ""),                       # Timeshift's monthly one
        point(5, "O", "Made by Everstead"),        # before removing software
        point(6, "O", TAG),                      # same words, but Everstead didn't make it
        point(7, "O", "my own"),                 # the user's own
    ]
    also_monthly = point(8, "O M", TAG)          # Everstead's, but now Timeshift's monthly too
    ts = Timeshift(tmp_path, monkeypatch, helper, existing=mine + others + [also_monthly],
                   recorded=[p["name"] for p in mine] + [also_monthly["name"]])
    code, summary, _ = ts.run()
    assert code == 0 and summary["removed"] == [mine[0]["name"]]
    assert "1 older “before updates” restore point was removed" in summary["message"]
    names = ts.names()
    assert mine[0]["name"] not in names
    for kept in mine[1:] + others + [also_monthly]:
        assert kept["name"] in names
    deletes = [c for c in ts.read()["calls"] if c[0] == "--delete"]
    assert deletes == [["--delete", "--snapshot", mine[0]["name"], "--scripted"]]
    assert ts.recorded() == [mine[1]["name"], mine[2]["name"], also_monthly["name"],
                             "2026-12-11_10-00-00"]


def test_drive_not_available_makes_nothing(tmp_path, monkeypatch, helper):
    ts = Timeshift(tmp_path, monkeypatch, helper, missing=True)
    code, summary, _ = ts.run()
    assert code == helper.NO_RESTORE_POINT and not summary["ok"]
    assert "connected and switched on" in summary["message"]
    assert [c[0] for c in ts.read()["calls"]] == ["--list"]


def test_a_failed_restore_point_removes_nothing(tmp_path, monkeypatch, helper):
    mine = [point(d) for d in (1, 2, 3, 4)]
    ts = Timeshift(tmp_path, monkeypatch, helper, existing=mine,
                   recorded=[p["name"] for p in mine], create_code=1)
    code, summary, _ = ts.run()
    assert code == helper.NO_RESTORE_POINT and "Couldn't make a restore point" in summary["message"]
    assert ts.names() == [p["name"] for p in mine]
    assert not any(c[0] == "--delete" for c in ts.read()["calls"])


def test_not_set_up_is_refused(monkeypatch, helper):
    monkeypatch.setattr(helper, "timeshift_ready", lambda *a, **k: False)
    code, output = run_main(helper, ["h", "create_update_restore_point"])
    assert code == helper.NO_RESTORE_POINT and "aren't set up" in last_json(output)["message"]


def test_says_how_long_it_has_taken_when_timeshift_is_quiet(tmp_path, monkeypatch, helper):
    ts = Timeshift(tmp_path, monkeypatch, helper)
    program = Path(helper.TIMESHIFT)
    text = program.read_text().replace(
        'sys.stdout.write("Synching', 'import time; time.sleep(0.3); sys.stdout.write("Synching')
    program.write_text(text.replace("% complete", " done"))
    clock = iter(range(0, 10**6, 61))
    monkeypatch.setattr(helper, "time", types.SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(helper, "UPDATE_POINT_POLL", 0.05)
    code, summary, output = ts.run()
    assert code == 0, summary
    assert "min so far. This usually takes a few minutes" in output


def test_the_helper_never_changes_timeshift_settings(helper):
    source = Path(helper.__file__).read_text()
    section = source[source.index("def do_create_update_restore_point"):]
    section = section[:section.index("\n\n\n")]
    assert "TIMESHIFT_CONFIG" not in section and "--delete-all" not in section


# ----------------------------------------------------------------------
# Everstead's side: the drive check, the choice, the update tool
# ----------------------------------------------------------------------


def context(tmp_path, admin, drive=True, launched=None):
    config = tmp_path / "timeshift.json"
    config.write_text(json.dumps({"backup_device_uuid": "be60-uuid", "do_first_run": "false"}))
    disks = tmp_path / "by-uuid"
    disks.mkdir(exist_ok=True)
    if drive:
        (disks / "be60-uuid").touch()
    times = iter([100.0, 280.0])
    launched = launched if launched is not None else []
    proc = tmp_path / "proc"
    (proc / "1").mkdir(parents=True, exist_ok=True)
    (proc / "1" / "comm").write_text("systemd\n")
    return ActionContext(
        home=tmp_path, admin=admin, timeshift_config=config, disks_by_uuid=disks, proc=proc,
        clock=lambda: next(times), distro_id=lambda: "zorin",
        which=lambda name: "/usr/bin/" + name if name == "update-manager" else None,
        launch=lambda argv: launched.append(argv) or True)


def no_stop():
    return threading.Event()


def test_drive_missing_offers_a_choice_without_a_password(tmp_path):
    asked, launched = [], []
    ctx = context(tmp_path, lambda a, r: asked.append(a), drive=False, launched=launched)
    outcome = local.install_updates(ctx, print, no_stop())
    assert outcome.status == "failed" and "isn't connected or switched on" in outcome.message
    assert outcome.next_action == "open_software_updater"
    assert outcome.next_label == "Install updates anyway"
    assert asked == [] and launched == []


def test_a_failed_restore_point_installs_nothing_and_offers_a_choice(tmp_path):
    launched = []
    ctx = context(tmp_path, lambda a, r: (ActionOutcome("failed", "Couldn't make a restore point."), False),
                  launched=launched)
    outcome = local.install_updates(ctx, print, no_stop())
    assert outcome.status == "failed" and "Nothing was installed" in outcome.message
    assert outcome.next_action == "open_software_updater" and launched == []


def test_cancelling_the_password_installs_nothing(tmp_path):
    launched = []
    ctx = context(tmp_path, lambda a, r: (ActionOutcome("cancelled", "You cancelled."), False),
                  launched=launched)
    outcome = local.install_updates(ctx, print, no_stop())
    assert outcome.status == "cancelled" and outcome.next_action == "" and launched == []


def test_restore_point_then_the_update_tool(tmp_path):
    launched, asked = [], []

    def admin(action_id, report):
        asked.append(action_id)
        return ActionOutcome("done", "Restore point made."), True

    outcome = local.install_updates(context(tmp_path, admin, launched=launched), print, no_stop())
    assert asked == ["create_update_restore_point"] and launched == [["update-manager"]]
    assert outcome.status == "done" and outcome.restore_point is True
    assert "update tool is open" in outcome.message and points.HOW_TO_GO_BACK in outcome.message
    seconds = points.last_seconds(points.times_file(tmp_path))
    assert seconds == 180
    assert points.estimate_text(seconds).startswith("About 3 minutes last time")


def test_the_drive_check_only_reads(tmp_path):
    config = tmp_path / "t.json"
    config.write_text(json.dumps({"backup_device_uuid": "../../etc"}))
    assert points.backup_drive_present(config, tmp_path) is None
    assert points.backup_drive_present(tmp_path / "missing.json", tmp_path) is None


# ----------------------------------------------------------------------
# Through the runner: card, choice and History
# ----------------------------------------------------------------------


def test_card_and_result_through_the_runner(app, tmp_path):
    from tests.test_actions import FakeAdmin

    admin = FakeAdmin(ActionOutcome("failed", "Couldn't make a restore point."))
    ctx = context(tmp_path, admin)
    runner, history, pool = make_runner(tmp_path, helper_ready=True, admin=admin, context=ctx)
    info = runner.actionInfo("install_updates")
    assert info["title"] == "Make a restore point, then install updates"
    assert info["canApprove"] and "Timeshift" in info["undoHint"]
    assert info["estimatedTime"].startswith("Usually a few minutes")
    finished = []
    runner.actionFinished.connect(finished.append)
    assert runner.request("install_updates") == "card"
    assert runner.approve("install_updates")
    assert wait_until(app, lambda: finished)
    pool.waitForDone(5000)
    result = finished[0]
    assert result["status"] == "failed" and result["nextActionId"] == "open_software_updater"
    assert result["nextLabel"] == "Install updates anyway" and runner.busy is False
    assert admin.calls == ["create_update_restore_point"]


def test_without_timeshift_the_card_offers_to_open_it(app, tmp_path):
    setup = SetupState(helper="ready", timeshift="not_set_up")
    runner, history, pool = make_runner(tmp_path, setup=setup)
    info = runner.actionInfo("install_updates")
    assert info["canApprove"] is False
    assert info["alternativeId"] == "open_restore_point_setup"
    assert get_action("open_restore_point_setup") is not None


# ----------------------------------------------------------------------
# Timeshift's own window open (Dec 14): say so, offer "Try again"
# ----------------------------------------------------------------------


def test_timeshift_open_is_not_a_missing_drive(tmp_path):
    from horizon.system import restore_points as rp

    asked, launched = [], []
    ctx = context(tmp_path, lambda a, r: asked.append(a), launched=launched)
    (ctx.proc / "4242").mkdir()
    (ctx.proc / "4242" / "comm").write_text("timeshift-gtk\n")
    outcome = local.install_updates(ctx, print, no_stop())
    assert outcome.status == "failed" and outcome.message.startswith(
        "Timeshift is open or busy. Close it (or wait for its snapshot to finish), then try again.")
    assert "can't reach" not in outcome.message
    assert outcome.next_action == "install_updates" and outcome.next_label == "Try again"
    assert asked == [] and launched == []                    # no password, nothing installed
    assert rp.timeshift_running(ctx.proc) == "timeshift-gtk"


def test_timeshift_opened_after_the_password_also_says_try_again(tmp_path):
    from horizon.system import restore_points as rp

    ctx = context(tmp_path, lambda a, r: (ActionOutcome("failed", rp.TIMESHIFT_BUSY), False))
    outcome = local.install_updates(ctx, print, no_stop())
    assert outcome.next_label == "Try again" and "anyway" not in outcome.message


def test_helper_knows_when_timeshift_holds_the_drive(tmp_path, monkeypatch, helper):
    from horizon.system import restore_points as rp

    assert helper.TIMESHIFT_BUSY_MESSAGE == rp.TIMESHIFT_BUSY
    proc = tmp_path / "proc"
    (proc / "77").mkdir(parents=True)
    (proc / "77" / "comm").write_text("bash\n")
    mounts = tmp_path / "mounts"
    mounts.write_text("/dev/nvme0n1p2 / ext4 rw 0 0\n")
    monkeypatch.setitem(helper.UPDATE_POINT_SEEN, "proc", str(proc))
    monkeypatch.setitem(helper.UPDATE_POINT_SEEN, "mounts", str(mounts))
    assert helper.timeshift_busy() is False
    mounts.write_text("/dev/sda1 /run/timeshift/5123/backup ext4 rw 0 0\n")
    assert helper.timeshift_busy() is True
    mounts.write_text("")
    (proc / "78").mkdir()
    (proc / "78" / "comm").write_text("timeshift\n")
    assert helper.timeshift_busy() is True


def test_helper_says_timeshift_is_busy_not_drive_missing(tmp_path, monkeypatch, helper):
    ts = Timeshift(tmp_path, monkeypatch, helper)
    monkeypatch.setattr(helper, "timeshift_busy", lambda: True)
    code, summary, _ = ts.run()
    assert code == helper.NO_RESTORE_POINT and summary["message"] == helper.TIMESHIFT_BUSY_MESSAGE
    assert ts.read()["calls"] == []                          # Timeshift wasn't even asked


# ----------------------------------------------------------------------
# "Check again" from Help, Explain an error and the Home bar (Dec 14)
# ----------------------------------------------------------------------


def check(tmp_path, running="", drive=True, config=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ctx = context(tmp_path, lambda a, r: None, drive=drive)
    if running:
        (ctx.proc / "900").mkdir()
        (ctx.proc / "900" / "comm").write_text(running + "\n")
    if not config:
        ctx.timeshift_config.unlink()
    return local.check_restore_point_drive(ctx, print, no_stop())


def test_check_again_names_timeshift_when_it_is_running(tmp_path):
    outcome = check(tmp_path, running="timeshift-gtk")
    assert outcome.status == "failed"
    assert outcome.message.startswith("Timeshift is running right now (timeshift-gtk).")
    assert "can't close it for you" in outcome.message
    assert (outcome.next_action, outcome.next_label) == ("check_restore_point_drive", "Check again")


def test_check_again_other_answers(tmp_path):
    assert check(tmp_path / "a").status == "done"
    assert "Restore points should work now" in check(tmp_path / "b").message
    missing = check(tmp_path / "c", drive=False)
    assert "isn't connected or switched on" in missing.message and missing.next_label == "Check again"
    unset = check(tmp_path / "d", config=False)
    assert unset.next_action == "open_restore_point_setup"


def test_check_again_only_looks():
    from horizon.actions.registry import get_action
    from horizon.system import restore_points as rp

    action = get_action("check_restore_point_drive")
    assert action.risk.value == "none" and not action.needs_admin and not action.needs_card
    source = Path(rp.__file__).read_text() + Path(local.__file__).read_text()
    assert "os.kill" not in source and "pkill" not in source and "killall" not in source


def test_help_restore_points_explains_and_offers_check_again():
    from horizon.assistant.assistant import load_help_topics

    topic = next(t for t in load_help_topics() if t["title"] == "Restore points")
    assert "If Everstead says it can't reach the restore point drive" in topic["details"]
    assert "Timeshift's own window is open" in topic["details"]
    assert topic["action"] == "check_restore_point_drive"


@pytest.mark.parametrize("text", [
    "Couldn't reach the drive your restore points are saved on. Check that it's connected",
    "horizon says it can't reach restore point drive",
    "timeshift busy",
    "restore point failed",
])
def test_explain_an_error_leads_to_check_again(text):
    from horizon.system import error_patterns as ep

    result = ep.explain(text)
    assert result["id"] == "restore_point_drive_busy", result
    assert result["actionId"] == "check_restore_point_drive"


@pytest.mark.parametrize("text", ["can't reach restore point drive", "timeshift busy",
                                  "restore point failed"])
def test_home_bar_leads_to_check_again(text):
    from horizon.assistant.matcher import Matcher

    match = Matcher().match(text)
    assert match.intent is not None and match.intent.id == "restore_point_drive"
    assert list(match.intent.actions) == ["check_restore_point_drive"]
