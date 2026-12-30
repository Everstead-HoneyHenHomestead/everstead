# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Task B2: the root helper, its policy and scripts, and the setup checks.

The helper is tested as a normal user: commands are replaced by fakes, so
nothing here needs (or uses) admin rights.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.actions import runner as runner_module
from horizon.actions import setup
from horizon.actions.history import ActionHistory
from horizon.actions.local import ActionContext, ActionOutcome, restore_point_setup_command
from horizon.actions.registry import ACTIONS
from horizon.actions.runner import ActionRunner, interpret_admin_result, run_admin_via_helper
from horizon.actions.setup import SetupState

ROOT = Path(__file__).resolve().parents[1]
# The helper actions that ask for the password every time (auth_admin), 0.6.45.
ASK_EVERY_TIME = {"install_recommended_drivers", "remove_unused_packages", "remove_tracker_shield"}
HELPER_FILE = ROOT / "helper" / "everstead-helper"
POLICY_FILE = ROOT / "helper" / "com.honeyhenhomestead.everstead.policy"
INSTALL = ROOT / "scripts" / "install-helper.sh"
UNINSTALL = ROOT / "scripts" / "uninstall-helper.sh"


def load_helper():
    loader = importlib.machinery.SourceFileLoader("horizon_helper_under_test", str(HELPER_FILE))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    # Horizon's old system paths (before the rename) never point at this PC's real
    # files in tests: a folder that doesn't exist, unless a test moves them.
    nowhere = "/nonexistent-everstead-test"
    module.OLD_SHIELD = {key: nowhere + value for key, value in module.OLD_SHIELD.items()}
    module.OLD_SYSTEM_FOLDERS = tuple(nowhere + path for path in module.OLD_SYSTEM_FOLDERS)
    module.OLD_SHIELD_BROWSERS[:] = [(name, signs, nowhere + path, text)
                                     for name, signs, path, text in module.OLD_SHIELD_BROWSERS]
    module.UPDATE_POINTS["old_record"] = nowhere + module.UPDATE_POINTS["old_record"]
    return module


@pytest.fixture
def helper():
    return load_helper()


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


ADMIN_IDS = {a.id for a in ACTIONS.values() if a.needs_admin}


# ----------------------------------------------------------------------
# The registry, helper, policy and scripts agree
# ----------------------------------------------------------------------


def test_helper_knows_exactly_the_admin_actions(helper):
    assert set(helper.ACTIONS) == ADMIN_IDS
    assert set(helper.HANDLERS) == ADMIN_IDS | set(helper.SHIELD_HANDLERS) | {
        "create_update_restore_point"}
    assert set(helper.TIMEOUTS) == ADMIN_IDS
    assert helper.SNAPSHOT_FIRST == {a.id for a in ACTIONS.values() if a.snapshot_first}


def test_cards_show_what_the_helper_really_runs(helper):
    for action_id, argv in helper.ACTIONS.items():
        shown = shlex.split(ACTIONS[action_id].operation)
        assert shown == [os.path.basename(argv[0])] + argv[1:], action_id


def test_helper_commands_are_fixed_absolute_paths(helper):
    for argv in list(helper.ACTIONS.values()) + [helper.SNAPSHOT_COMMAND]:
        assert argv[0].startswith("/usr/bin/")
        assert all(isinstance(part, str) for part in argv)
    assert helper.CLEAN_ENV["PATH"] == "/usr/sbin:/usr/bin:/sbin:/bin"


def test_package_changes_are_never_stopped_part_way(helper):   # gap G4
    assert helper.TIMEOUTS["remove_unused_packages"] is None
    assert helper.TIMEOUTS["install_recommended_drivers"] is None
    for action_id, timeout in helper.TIMEOUTS.items():
        if action_id not in ("remove_unused_packages", "install_recommended_drivers"):
            assert timeout and timeout > 0


def test_versions_match(helper):   # gap G8
    assert helper.HELPER_VERSION == setup.HELPER_VERSION
    assert setup.installed_helper_version(HELPER_FILE) == setup.HELPER_VERSION


def test_paths_match_everywhere(helper):
    path = "/usr/libexec/everstead/everstead-helper"
    assert helper.HELPER_PATH == path
    assert str(setup.HELPER_PATH) == path
    assert runner_module.HELPER_PATH == setup.HELPER_PATH
    install = INSTALL.read_text()
    assert "HELPER_DIR=/usr/libexec/horizon\n" in install
    assert 'HELPER="$HELPER_DIR/everstead-helper"' in install
    assert f"POLICY={setup.POLICY_PATH}\n" in install
    assert f"POLICY={setup.POLICY_PATH}\n" in UNINSTALL.read_text()
    assert setup.INSTALL_SCRIPT == INSTALL


def test_helper_shebang_is_isolated_python():
    first = HELPER_FILE.read_text().splitlines()[0]
    assert first == "#!/usr/bin/python3 -I"
    assert os.access(HELPER_FILE, os.X_OK)


def test_helper_uses_only_the_standard_library():
    imports = re.findall(r"^(?:import|from) (\w+)", HELPER_FILE.read_text(), re.MULTILINE)
    assert "horizon" not in imports
    for name in imports:
        assert name in sys.stdlib_module_names, name


def test_policy(helper):
    """One rule per helper action, each matched on its id, and no catch-all
    (pkexec takes the first matching rule in no fixed order: Dec 12)."""
    root = ET.parse(POLICY_FILE).getroot()
    actions = root.findall("action")
    by_argv1 = {}
    for action in actions:
        annotations = {a.get("key"): a.text for a in action.findall("annotate")}
        assert set(annotations) == {"org.freedesktop.policykit.exec.path",
                                    "org.freedesktop.policykit.exec.argv1"}
        assert annotations["org.freedesktop.policykit.exec.path"] == str(setup.HELPER_PATH)
        by_argv1[annotations["org.freedesktop.policykit.exec.argv1"]] = action
        defaults = action.find("defaults")
        assert defaults.findtext("allow_inactive") == "auth_admin"
        assert defaults.findtext("allow_any") == "auth_admin"
        # Decision 3a; the riskiest changes ask every time (0.6.45).
        always = annotations["org.freedesktop.policykit.exec.argv1"] in ASK_EVERY_TIME
        assert defaults.findtext("allow_active") in (("auth_admin",) if always
                                                     else ("auth_admin_keep", "yes"))
        # Actions that only read say so (0.6.49): nothing will be changed.
        argv1 = annotations["org.freedesktop.policykit.exec.argv1"]
        if argv1 in READ_ONLY_MESSAGES:
            assert action.findtext("message") == READ_ONLY_MESSAGES[argv1]
        else:
            assert action.findtext("message") == "Everstead needs your password to make the change you approved."
    assert set(by_argv1) == set(helper.HANDLERS) and len(actions) == len(helper.HANDLERS)
    free = {argv1 for argv1, action in by_argv1.items()
            if action.find("defaults").findtext("allow_active") == "yes"}
    assert free == {"reload_tracker_shield", "turn_off_tracker_shield",
                    "shield_use_quad9", "shield_use_mullvad", "shield_use_adguard"}


READ_ONLY_MESSAGES = {
    "list_restore_points": "Everstead needs your password to look at your restore points. Nothing will be changed.",
}


def test_every_action_that_only_reads_has_a_nothing_changes_message():
    from horizon.actions import registry
    read_only = {a.id for name in dir(registry) if name.endswith("_ACTIONS") or name == "ACTIONS"
                 for a in getattr(registry, name).values()
                 if isinstance(getattr(registry, name), dict) and a.needs_admin and a.risk is registry.Risk.NONE}
    # Reloading the shield's lists changes what it blocks, so it keeps the usual message.
    assert read_only - {"reload_tracker_shield"} == set(READ_ONLY_MESSAGES)


def test_pkexec_rule_picks_like_pkexec_124():
    text = POLICY_FILE.read_text()
    assert setup.pkexec_rule(text, "reload_tracker_shield")["allow_active"] == "yes"
    assert setup.pkexec_rule(text, "clean_package_cache")["allow_active"] == "auth_admin_keep"
    assert setup.pkexec_rule(text, "not_an_action") is None
    # The Dec 12 policy: a catch-all rule may be picked first, so the
    # password-free rule can't be counted on.
    catch_all = text.replace("<policyconfig>", """<policyconfig>
  <action id="com.honeyhenhomestead.everstead.run"><defaults><allow_active>auth_admin_keep</allow_active></defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/libexec/everstead/everstead-helper</annotate>
  </action>""")
    assert setup.pkexec_rule(catch_all, "reload_tracker_shield")["id"] == "com.honeyhenhomestead.everstead.run"


def test_asks_no_password_reads_the_installed_policy(tmp_path):
    policy = tmp_path / "policy"
    policy.write_text(POLICY_FILE.read_text())
    assert setup.asks_no_password("turn_off_tracker_shield", policy, safe=lambda p: True)
    assert not setup.asks_no_password("turn_on_tracker_shield", policy, safe=lambda p: True)
    assert not setup.asks_no_password("turn_off_tracker_shield", policy, safe=lambda p: False)
    assert not setup.asks_no_password("turn_off_tracker_shield", tmp_path / "missing")


def test_scripts_are_valid_bash():
    for script in (INSTALL, UNINSTALL):
        assert os.access(script, os.X_OK)
        assert subprocess.run(["bash", "-n", str(script)], timeout=10).returncode == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="must run as a normal user")
def test_scripts_refuse_without_admin_rights():
    for script in (INSTALL, UNINSTALL):
        done = subprocess.run([str(script)], capture_output=True, text=True, timeout=10)
        assert done.returncode == 1
        assert "sudo" in done.stdout


def test_install_command(tmp_path):
    script = tmp_path / "My Everstead" / "scripts" / "install-helper.sh"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/bash\n")
    assert setup.install_command(script) == "sudo '" + str(script) + "'"
    # Installed from the .deb there is no script: reinstalling puts the helper back.
    assert setup.install_command(tmp_path / "missing.sh") == "sudo apt install --reinstall everstead"


# ----------------------------------------------------------------------
# The helper refuses anything unexpected
# ----------------------------------------------------------------------


def run_main(helper, argv, euid=0):
    out = io.StringIO()
    with redirect_stdout(out):
        code = helper.main(argv, euid=euid)
    return code, out.getvalue()


def last_json(output):
    return json.loads(output.strip().splitlines()[-1])


@pytest.mark.parametrize("argv", [
    ["horizon-helper"],
    ["everstead-helper", "empty_trash"],                      # not an admin action
    ["everstead-helper", "rm -rf /"],
    ["everstead-helper", "clean_package_cache", "--extra"],
    ["everstead-helper", "clean_package_cache; reboot"],
    ["everstead-helper", "CLEAN_PACKAGE_CACHE"],
])
def test_helper_refuses_bad_requests(helper, monkeypatch, argv):
    monkeypatch.setattr(helper, "run", lambda *a: pytest.fail("nothing may run"))
    code, output = run_main(helper, argv)
    assert code == helper.REFUSED
    assert last_json(output) == {
        "ok": False, "message": "Everstead's helper refused an unknown request. Nothing was changed.",
        "code": 2, "restore_point": False,
    }


def test_helper_refuses_without_root(helper, monkeypatch):
    monkeypatch.setattr(helper, "run", lambda *a: pytest.fail("nothing may run"))
    code, output = run_main(helper, ["h", "clean_package_cache"], euid=1000)
    assert code == helper.REFUSED
    assert "pkexec" in last_json(output)["message"]


def test_helper_never_uses_pkexecs_exit_codes(helper):
    codes = {helper.DONE, helper.FAILED, helper.REFUSED, helper.APT_BUSY, helper.NO_RESTORE_POINT}
    assert not codes & {126, 127}


def test_a_crash_still_ends_with_the_json_line(helper, monkeypatch):
    def boom():
        raise RuntimeError("disk on fire")

    monkeypatch.setitem(helper.HANDLERS, "vacuum_journal", boom)
    code, output = run_main(helper, ["h", "vacuum_journal"])
    assert code == helper.FAILED
    assert "RuntimeError: disk on fire" in output
    assert last_json(output)["ok"] is False


# ----------------------------------------------------------------------
# Each action, with fake commands
# ----------------------------------------------------------------------


class FakeCommands:
    """Answers run(argv, timeout) by the command's first words."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        for prefix, answer in self.answers.items():
            if " ".join(argv).startswith(prefix):
                return answer
        raise AssertionError(f"unexpected command {argv}")

    def commands(self):
        return [" ".join(argv) for argv, _ in self.calls]


def use(helper, monkeypatch, answers, busy=False, timeshift_ready=True):
    fake = FakeCommands(answers)
    monkeypatch.setattr(helper, "run", fake)
    monkeypatch.setattr(helper, "apt_busy", lambda *a: busy)
    monkeypatch.setattr(helper, "timeshift_ready", lambda *a: timeshift_ready)
    return fake


SIM_TWO = "Reading package lists...\nRemv libold1 [1.0]\nRemv libold2 [2.0]\nPurg libold1 [1.0]\n"


def test_clean_package_cache(helper, monkeypatch):
    sizes = iter([350_000_000, 0])
    monkeypatch.setattr(helper, "archive_size", lambda *a: next(sizes))
    fake = use(helper, monkeypatch, {"/usr/bin/apt-get clean": (0, "")})
    code, output = run_main(helper, ["h", "clean_package_cache"])
    assert code == 0
    assert last_json(output)["message"] == "Downloaded update files removed. 350 MB freed."
    assert "progress: Removing downloaded update files…" in output
    assert fake.calls == [(["/usr/bin/apt-get", "clean"], 300)]


def test_apt_busy_changes_nothing(helper, monkeypatch):
    for action_id in ("clean_package_cache", "remove_unused_packages", "refresh_software_lists"):
        fake = use(helper, monkeypatch, {}, busy=True)
        code, output = run_main(helper, ["h", action_id])
        assert code == helper.APT_BUSY
        assert last_json(output)["message"].startswith("Another program is installing or updating")
        assert fake.calls == []


def test_apt_lock_message_from_apt_itself(helper, monkeypatch):
    use(helper, monkeypatch, {"/usr/bin/apt-get update": (
        100, "E: Could not get lock /var/lib/apt/lists/lock. It is held by process 42")})
    code, output = run_main(helper, ["h", "refresh_software_lists"])
    assert code == helper.APT_BUSY


def test_remove_unused_makes_a_restore_point_first(helper, monkeypatch):
    fake = use(helper, monkeypatch, {
        "/usr/bin/apt-get -s autoremove": (0, SIM_TWO),
        "/usr/bin/timeshift --create": (0, "Snapshot saved"),
        "/usr/bin/apt-get autoremove": (0, "Removing libold1..."),
    })
    code, output = run_main(helper, ["h", "remove_unused_packages"])
    assert code == 0
    assert fake.commands() == [
        "/usr/bin/apt-get -s autoremove --purge",
        "/usr/bin/timeshift --create --comments Made by Everstead before removing unused software --scripted",
        "/usr/bin/apt-get autoremove --purge -y",
    ]
    assert fake.calls[2][1] is None                      # never stopped part-way
    summary = last_json(output)
    assert summary == {
        "ok": True,
        "message": "Removed 2 unused packages. A restore point was made first.",
        "code": 0,
        "restore_point": True,
    }
    assert output.index("Making a restore point first") < output.index("Removing 2 unused packages")


def test_remove_unused_with_nothing_to_remove_makes_no_restore_point(helper, monkeypatch):
    fake = use(helper, monkeypatch, {"/usr/bin/apt-get -s autoremove": (0, "0 to remove")})
    code, output = run_main(helper, ["h", "remove_unused_packages"])
    assert code == 0
    assert last_json(output)["message"] == "There was no unused software to remove."
    assert len(fake.calls) == 1


def test_remove_unused_without_restore_points_changes_nothing(helper, monkeypatch):   # decision 2a
    fake = use(helper, monkeypatch, {"/usr/bin/apt-get -s autoremove": (0, SIM_TWO)},
               timeshift_ready=False)
    code, output = run_main(helper, ["h", "remove_unused_packages"])
    assert code == helper.NO_RESTORE_POINT
    assert last_json(output)["restore_point"] is False
    assert fake.commands() == ["/usr/bin/apt-get -s autoremove --purge"]


def test_remove_unused_stops_if_the_restore_point_fails(helper, monkeypatch):
    fake = use(helper, monkeypatch, {
        "/usr/bin/apt-get -s autoremove": (0, SIM_TWO),
        "/usr/bin/timeshift --create": (1, "E: Backup device not available"),
    })
    code, output = run_main(helper, ["h", "remove_unused_packages"])
    assert code == helper.NO_RESTORE_POINT
    assert last_json(output)["message"].startswith("Couldn't make a restore point, so nothing was changed.")
    assert not any(c.startswith("/usr/bin/apt-get autoremove") for c in fake.commands())


def test_remove_unused_failure_mentions_the_restore_point(helper, monkeypatch):
    use(helper, monkeypatch, {
        "/usr/bin/apt-get -s autoremove": (0, SIM_TWO),
        "/usr/bin/timeshift --create": (0, ""),
        "/usr/bin/apt-get autoremove": (100, "E: dpkg was interrupted"),
    })
    code, output = run_main(helper, ["h", "remove_unused_packages"])
    summary = last_json(output)
    assert code == helper.FAILED
    assert summary["restore_point"] is True
    assert "restore point was made first" in summary["message"]


def test_refresh_software_lists(helper, monkeypatch):
    use(helper, monkeypatch, {"/usr/bin/apt-get update": (0, "Hit:1 http://archive.ubuntu.com noble InRelease")})
    code, output = run_main(helper, ["h", "refresh_software_lists"])
    assert code == 0
    assert last_json(output)["message"] == "Your list of available updates is now up to date."

    use(helper, monkeypatch, {"/usr/bin/apt-get update": (
        0, "Ign:1 http://archive.ubuntu.com noble InRelease\n  Temporary failure resolving 'archive.ubuntu.com'")})
    code, output = run_main(helper, ["h", "refresh_software_lists"])
    assert code == helper.FAILED
    assert "Check your internet connection" in last_json(output)["message"]


def test_create_restore_point(helper, monkeypatch):
    fake = use(helper, monkeypatch, {"/usr/bin/timeshift --create": (0, "Snapshot saved")})
    code, output = run_main(helper, ["h", "create_restore_point"])
    assert code == 0
    assert last_json(output)["restore_point"] is True
    assert fake.calls[0] == (helper.ACTIONS["create_restore_point"], 3600)

    fake = use(helper, monkeypatch, {}, timeshift_ready=False)
    code, output = run_main(helper, ["h", "create_restore_point"])
    assert code == helper.NO_RESTORE_POINT
    assert fake.calls == []


TIMESHIFT_LIST = """\
Mounted '/dev/sdb1' at '/run/timeshift/12345/backup'
Device : /dev/sdb1
UUID   : be608084-cdec-48da-85c5-456b4a204119
Path   : /run/timeshift/12345/backup
Mode   : RSYNC
Status : OK
2 snapshots, 812.4 GB free

Num     Name                 Tags  Description
------------------------------------------------------------------------------
0    >  2026-11-01_02-00-01  M
1    >  2026-12-01_15-30-00  O     Made by Everstead
"""


def test_list_restore_points(helper, monkeypatch):
    use(helper, monkeypatch, {"/usr/bin/timeshift --list": (0, TIMESHIFT_LIST)})
    code, output = run_main(helper, ["h", "list_restore_points"])
    assert code == 0
    assert last_json(output)["message"] == (
        "You have 2 restore points. The newest is from Dec 1, 2026 at 3:30 PM, "
        "the oldest from Nov 1, 2026 at 2:00 AM."
    )
    use(helper, monkeypatch, {"/usr/bin/timeshift --list": (0, "Device : /dev/sdb1\nNo snapshots found\n")})
    code, output = run_main(helper, ["h", "list_restore_points"])
    assert last_json(output)["message"] == "There are no restore points yet."


def test_vacuum_journal(helper, monkeypatch):
    use(helper, monkeypatch, {"/usr/bin/journalctl --vacuum-size=200M": (0, (
        "Deleted archived journal /var/log/journal/x/system@1.journal (64.0M).\n"
        "Vacuuming done, freed 120.0M of archived journals from /var/log/journal.\n"
        "Vacuuming done, freed 0B of archived journals from /run/log/journal.\n"))})
    code, output = run_main(helper, ["h", "vacuum_journal"])
    assert code == 0
    assert last_json(output)["message"] == "Old system logs removed. 126 MB freed."

    use(helper, monkeypatch, {"/usr/bin/journalctl --vacuum-size=200M": (
        0, "Vacuuming done, freed 0B of archived journals from /run/log/journal.\n")})
    code, output = run_main(helper, ["h", "vacuum_journal"])
    assert last_json(output)["message"] == "The system logs were already small, so nothing needed removing."


# ----------------------------------------------------------------------
# Helper building blocks, for real (no admin needed)
# ----------------------------------------------------------------------


def test_run_uses_a_clean_environment(helper, monkeypatch, capsys):
    monkeypatch.setenv("SECRET_TOKEN", "do-not-pass-on")
    code, output = helper.run(["/usr/bin/env"], 10)
    assert code == 0
    found = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    assert found == helper.CLEAN_ENV
    assert "do-not-pass-on" not in capsys.readouterr().out


def test_run_missing_program_and_time_limit(helper, capsys):
    assert helper.run(["/usr/bin/no-such-program-horizon"], 5) == (None, "")
    started = time.time()
    code, _ = helper.run(["/usr/bin/sleep", "5"], 0.3)
    assert code is None
    assert time.time() - started < 3


def test_apt_busy_sees_a_held_lock(helper, tmp_path):
    lock = tmp_path / "lock-frontend"
    lock.write_text("")
    assert helper.apt_busy([str(lock), str(tmp_path / "missing")]) is False
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl, os, sys, time\n"
         "fd = os.open(sys.argv[1], os.O_RDWR)\n"
         "fcntl.lockf(fd, fcntl.LOCK_EX)\n"
         "print('held', flush=True)\n"
         "time.sleep(10)\n", str(lock)],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        assert helper.apt_busy([str(lock)]) is True
    finally:
        holder.kill()
        holder.wait()
    assert helper.apt_busy([str(lock)]) is False


def test_helper_parsers(helper):
    assert helper.removable_packages(SIM_TWO) == ["libold1", "libold2"]
    assert helper.journal_freed("freed 1.5G of archived journals") == int(1.5 * 1024 ** 3)
    assert helper.format_size(126_000_000) == "126 MB"
    assert helper.format_size(1_000_000_000) == "1 GB"
    assert helper.format_size(512) == "512 bytes"
    assert [d.day for d in helper.restore_points(TIMESHIFT_LIST)] == [1, 1]


@pytest.mark.parametrize("config, ready", [
    ({"backup_device_uuid": "be60", "do_first_run": "false"}, True),
    ({"backup_device_uuid": "", "do_first_run": "false"}, False),
    ({"backup_device_uuid": "be60", "do_first_run": "true"}, False),
    (None, False),
    ("not json", False),
])
def test_timeshift_ready_matches_horizon(helper, tmp_path, config, ready):
    path = tmp_path / "timeshift.json"
    if config is not None:
        path.write_text(config if isinstance(config, str) else json.dumps(config))
    timeshift = tmp_path / "timeshift"
    timeshift.write_text("")
    # The helper and Everstead must agree, or a card could say "ready" when it isn't.
    assert helper.timeshift_ready(str(path), str(timeshift)) is ready
    horizon_says = setup.timeshift_state(lambda name: str(timeshift), path)
    assert (horizon_says == setup.TIMESHIFT_READY) is ready
    assert setup.timeshift_state(lambda name: None, path) == setup.TIMESHIFT_NOT_INSTALLED


def test_helper_output_reaches_horizon_correctly(helper, monkeypatch):
    use(helper, monkeypatch, {"/usr/bin/apt-get update": (0, "")})
    code, output = run_main(helper, ["h", "refresh_software_lists"])
    outcome, made = interpret_admin_result(code, output)
    assert outcome.status == "done"
    assert outcome.message == "Your list of available updates is now up to date."

    use(helper, monkeypatch, {}, busy=True)
    code, output = run_main(helper, ["h", "clean_package_cache"])
    outcome, made = interpret_admin_result(code, output)
    assert outcome.status == "failed"
    assert outcome.message.startswith("Another program is installing")


# ----------------------------------------------------------------------
# Everstead's side: pkexec, progress lines, setup state
# ----------------------------------------------------------------------


def test_run_admin_via_helper_streams_progress(tmp_path, monkeypatch):
    fake_helper = tmp_path / "fake-helper"
    fake_helper.write_text(
        "#!/bin/sh\n"
        'echo "progress: Removing downloaded update files…"\n'
        'echo "  Reading package lists..."\n'
        'echo "{\\"ok\\": true, \\"message\\": \\"All done.\\", \\"code\\": 0}"\n'
    )
    fake_helper.chmod(0o755)
    # Stand-in for pkexec: just runs the helper with the action id.
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: "/usr/bin/env")
    seen = []
    outcome, made = run_admin_via_helper("clean_package_cache", seen.append, fake_helper)
    assert seen == ["Removing downloaded update files…"]
    assert outcome.status == "done"
    assert outcome.message == "All done."
    assert "Reading package lists" in outcome.details
    assert "progress:" not in outcome.details


def test_run_admin_without_pkexec(monkeypatch):
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: None)
    outcome, _ = run_admin_via_helper("clean_package_cache", lambda t: None)
    assert outcome.status == "failed"
    assert "pkexec is missing" in outcome.message


def test_long_output_is_trimmed():
    output = "x" * 50_000 + '\n{"ok": true, "message": "ok", "code": 0}'
    outcome, _ = interpret_admin_result(0, output)
    assert len(outcome.details) <= runner_module.DETAILS_LIMIT + 5


def make_root_file(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def test_helper_state(tmp_path):
    helper_path = tmp_path / "libexec" / "horizon-helper"
    policy = tmp_path / "com.honeyhenhomestead.everstead.policy"
    trusted = lambda path: True    # pretend root owns these files

    assert setup.helper_state(helper_path, policy, safe=trusted) == setup.HELPER_MISSING
    make_root_file(helper_path, 'HELPER_VERSION = "1"\n')
    assert setup.helper_state(helper_path, policy, safe=trusted) == setup.HELPER_MISSING  # no policy
    policy.write_text("<policyconfig/>")
    assert setup.helper_state(helper_path, policy, "1", safe=trusted) == setup.HELPER_READY
    assert setup.helper_state(helper_path, policy, "2", safe=trusted) == setup.HELPER_OUTDATED
    # Owned by a normal user (as tmp files are): never trusted to run as root.
    assert setup.helper_state(helper_path, policy, "1") == setup.HELPER_UNSAFE
    helper_path.chmod(0o644)
    assert setup.helper_state(helper_path, policy, "1", safe=trusted) == setup.HELPER_UNSAFE


def test_helper_state_rejects_a_link(tmp_path):
    real = make_root_file(tmp_path / "real-helper", 'HELPER_VERSION = "1"\n')
    link = tmp_path / "dir" / "horizon-helper"
    link.parent.mkdir()
    link.symlink_to(real)
    policy = tmp_path / "p.policy"
    policy.write_text("x")
    assert setup.helper_state(link, policy, "1") == setup.HELPER_UNSAFE


def test_safe_root_file_on_real_system_files():
    assert setup._safe_root_file(Path("/usr/bin")) is True
    assert setup._safe_root_file(Path("/tmp")) is False            # writable by everyone
    assert setup._safe_root_file(Path(__file__)) is (os.geteuid() == 0)


def test_read_setup_state_never_raises():
    def broken():
        raise PermissionError("no")

    state = setup.read_setup_state(broken, broken)
    assert state == SetupState("missing", "not_set_up")


def test_restore_point_setup_command():
    def tools(*names):
        return lambda name: f"/usr/bin/{name}" if name in names else None

    assert restore_point_setup_command(tools("timeshift", "timeshift-launcher", "gnome-software")) == (
        ["timeshift-launcher"], "timeshift")
    assert restore_point_setup_command(tools("gnome-software")) == (
        ["gnome-software", "--search=timeshift"], "software")
    assert restore_point_setup_command(tools("mintinstall")) == (["mintinstall"], "software")
    assert restore_point_setup_command(tools()) is None


class FakeAdmin:
    def __init__(self):
        self.calls = []

    def __call__(self, action_id, report):
        self.calls.append(action_id)
        return ActionOutcome("done", "ok"), False


def make_runner(tmp_path, state_box):
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    admin = FakeAdmin()
    runner = ActionRunner(
        history=ActionHistory(tmp_path / "history.jsonl"),
        context=ActionContext(home=tmp_path),
        setup_reader=lambda: state_box["state"],
        admin_runner=admin,
        pool=pool,
    )
    return runner, admin, pool


def test_no_restore_point_means_no_approve(app, tmp_path):   # gap G5, decision 2a
    box = {"state": SetupState("ready", "not_set_up")}
    runner, admin, pool = make_runner(tmp_path, box)
    runner.checkSetup()
    assert wait_until(app, lambda: runner.helperState == "ready")
    pool.waitForDone()

    info = runner.actionInfo("remove_unused_packages")
    assert info["restoreBlocked"] is True
    assert info["canApprove"] is False
    assert info["alternativeId"] == "open_restore_point_setup"
    assert info["alternativeLabel"] == "Set up restore points"
    assert "Timeshift needs to know where" in info["restoreText"]
    assert runner.request("remove_unused_packages") == "card"
    assert runner.approve("remove_unused_packages") is False
    assert admin.calls == []

    # Other admin fixes don't need a restore point.
    assert runner.actionInfo("clean_package_cache")["canApprove"] is True
    box["state"] = SetupState("ready", "not_installed")
    runner.checkSetup()
    assert wait_until(app, lambda: "isn't installed yet" in runner.actionInfo(
        "remove_unused_packages").get("restoreText", ""))
    pool.waitForDone()


def test_outdated_helper_shows_the_update_command(app, tmp_path):   # gap G8
    box = {"state": SetupState("outdated", "ready")}
    runner, admin, pool = make_runner(tmp_path, box)
    changed = []
    runner.setupChanged.connect(lambda: changed.append(True))
    runner.checkSetup()
    assert wait_until(app, lambda: changed)
    pool.waitForDone()
    info = runner.actionInfo("vacuum_journal")
    assert info["needsSetup"] is True
    assert info["setupText"].startswith("Everstead's helper needs updating")
    assert info["setupCommand"] == setup.install_command()
    runner.request("vacuum_journal")
    assert runner.approve("vacuum_journal") is False
    assert admin.calls == []


def test_setup_is_checked_again_just_before_running(app, tmp_path):
    box = {"state": SetupState("ready", "ready")}
    runner, admin, pool = make_runner(tmp_path, box)
    runner.checkSetup()
    assert wait_until(app, lambda: runner.helperState == "ready")
    pool.waitForDone()
    runner.request("clean_package_cache")
    box["state"] = SetupState("missing", "ready")    # uninstalled while the card was open
    assert runner.approve("clean_package_cache") is True
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert admin.calls == []
    assert runner.lastResult["status"] == "failed"
    assert "nothing was changed" in runner.lastResult["message"]


def test_ready_admin_action_runs(app, tmp_path):
    box = {"state": SetupState("ready", "ready")}
    runner, admin, pool = make_runner(tmp_path, box)
    runner.checkSetup()
    assert wait_until(app, lambda: runner.helperState == "ready")
    pool.waitForDone()
    runner.request("remove_unused_packages")
    assert runner.approve("remove_unused_packages") is True
    assert wait_until(app, lambda: not runner.busy)
    pool.waitForDone()
    assert admin.calls == ["remove_unused_packages"]


# ----------------------------------------------------------------------
# Registry, helper and polkit policy name exactly the same admin actions
# (Dec 14: create_update_restore_point was in the helper and the policy but
# not registered, so Everstead refused it as "an unknown change").
# ----------------------------------------------------------------------


def all_registered_admin_ids():
    from horizon.actions import registry

    groups = [value for name, value in vars(registry).items()
              if name.isupper() and name.endswith("ACTIONS") and isinstance(value, dict)]
    # Admin actions the runner sends straight to the helper, plus the ids
    # that local steps (install_updates, Tracker Shield, ...) ask it for.
    ids = {a.id for group in groups for a in group.values() if a.needs_admin and not a.local_function}
    ids |= helper_ids_asked_by_local_steps()
    assert ids >= {"create_update_restore_point", "turn_on_tracker_shield"}
    return ids


def policy_ids():
    root = ET.parse(POLICY_FILE).getroot()
    return {a.text for action in root.findall("action") for a in action.findall("annotate")
            if a.get("key") == "org.freedesktop.policykit.exec.argv1"}


def helper_ids_asked_by_local_steps():
    """Every literal ctx.admin("...") id in the local steps, plus the shield provider ids."""
    from horizon.actions import local
    from horizon.actions.registry import SHIELD_ACTIONS

    source = Path(local.__file__).read_text()
    ids = set(re.findall(r'ctx\.admin\(\s*"([a-z0-9_]*[a-z0-9])"\s*,', source))
    ids |= {i for i in SHIELD_ACTIONS if i.startswith("shield_use_")}
    return ids


def test_every_admin_action_is_in_the_registry_the_helper_and_the_policy(helper):
    registered = all_registered_admin_ids()
    assert registered == set(helper.HANDLERS), "registry and helper disagree"
    assert registered == policy_ids(), "registry and polkit policy disagree"


def test_every_helper_step_a_local_action_asks_for_is_registered(helper):
    from horizon.actions.registry import get_action

    for action_id in helper_ids_asked_by_local_steps():
        action = get_action(action_id)
        assert action is not None and action.needs_admin, action_id
        assert action_id in helper.HANDLERS and action_id in policy_ids(), action_id


def test_horizon_passes_every_helper_action_to_pkexec(tmp_path, monkeypatch):
    """The real path to pkexec (a pretend pkexec): nothing is refused on the way."""
    from horizon.actions import runner as runner_module

    fake = tmp_path / "pkexec"
    fake.write_text('#!/bin/sh\necho "$2" >> "' + str(tmp_path / "asked") + '"\n'
                    'echo \'{"ok": true, "message": "Done.", "code": 0}\'\n')
    fake.chmod(0o755)
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: str(fake))
    ids = sorted(all_registered_admin_ids())
    for action_id in ids:
        outcome, _ = runner_module.run_admin_via_helper(action_id, lambda text: None)
        assert outcome.status == "done", (action_id, outcome.message)
    assert (tmp_path / "asked").read_text().split() == ids


# ----------------------------------------------------------------------
# Recommended drivers (0.6.18)
# ----------------------------------------------------------------------

import io

DRIVER_LIST = "nvidia-driver-550, (kernel modules provided by linux-modules-nvidia-550-generic)\n"
POLICY = """nvidia-driver-550:
  Installed: (none)
  Candidate: 550.163.01-0ubuntu0.24.04.2
  Version table:
linux-modules-nvidia-550-generic:
  Installed: (none)
  Candidate: 6.8.0-163.163+1
"""
CARD = "linux-modules-nvidia-550-generic=6.8.0-163.163+1\nnvidia-driver-550=550.163.01-0ubuntu0.24.04.2\n"
DRIVER_INSTALL = ("/usr/bin/apt-get install -y linux-modules-nvidia-550-generic=6.8.0-163.163+1 "
           "nvidia-driver-550=550.163.01-0ubuntu0.24.04.2")


def card_says(monkeypatch, text):
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def driver_answers(**extra):
    answers = {
        "/usr/bin/ubuntu-drivers list": (0, DRIVER_LIST),
        "/usr/bin/apt-cache policy": (0, POLICY),
        "/usr/bin/timeshift --create": (0, "Snapshot saved"),
        "/usr/bin/apt-get install": (0, "Setting up nvidia-driver-550"),
    }
    answers.update(extra)
    return answers


def test_drivers_install_exactly_what_the_card_showed(helper, monkeypatch):
    monkeypatch.setattr(helper, "MOKUTIL", "/nonexistent/mokutil")
    card_says(monkeypatch, CARD)
    fake = use(helper, monkeypatch, driver_answers())
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == 0
    assert fake.commands() == [
        "/usr/bin/ubuntu-drivers list --recommended",
        "/usr/bin/apt-cache policy nvidia-driver-550 linux-modules-nvidia-550-generic",
        "/usr/bin/timeshift --create --comments Made by Everstead before installing drivers --scripted",
        DRIVER_INSTALL,
    ]
    assert fake.calls[3][1] is None                      # never stopped part-way
    summary = last_json(output)
    assert summary["ok"] and summary["restore_point"]
    assert summary["message"].startswith("Installed linux-modules-nvidia-550-generic version 6.8.0-163.163+1, "
                                         "nvidia-driver-550 version 550.163.01-0ubuntu0.24.04.2. Restart")


def test_a_driver_that_changed_since_the_card_installs_nothing(helper, monkeypatch):
    monkeypatch.setattr(helper, "MOKUTIL", "/nonexistent/mokutil")
    card_says(monkeypatch, CARD.replace("550.163.01", "550.144.03"))
    fake = use(helper, monkeypatch, driver_answers())
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == helper.REFUSED
    message = last_json(output)["message"]
    assert "isn't the one on the card you approved" in message and "Nothing was installed" in message
    assert not any("timeshift" in c or "apt-get install" in c for c in fake.commands())


def test_a_card_missing_a_package_or_adding_one_installs_nothing(helper, monkeypatch):
    monkeypatch.setattr(helper, "MOKUTIL", "/nonexistent/mokutil")
    for text in ("nvidia-driver-550=550.163.01-0ubuntu0.24.04.2\n",
                 CARD + "evil-package=1.0\n"):
        card_says(monkeypatch, text)
        fake = use(helper, monkeypatch, driver_answers())
        code, _ = run_main(helper, ["h", "install_recommended_drivers"])
        assert code == helper.REFUSED
        assert not any("apt-get install" in c for c in fake.commands())


def test_no_list_or_a_strange_list_installs_nothing(helper, monkeypatch):
    for text in ("", "nvidia-driver-550\n", "nvidia-driver-550=1; rm -rf /\n", "x" * 5000):
        card_says(monkeypatch, text)
        fake = use(helper, monkeypatch, driver_answers())
        code, output = run_main(helper, ["h", "install_recommended_drivers"])
        assert code == helper.REFUSED, text
        assert "didn't receive the list of drivers you approved" in last_json(output)["message"]
        assert fake.commands() == ["/usr/bin/ubuntu-drivers list --recommended"]


def test_an_unknown_version_installs_nothing_and_says_so(helper, monkeypatch):
    card_says(monkeypatch, CARD)
    fake = use(helper, monkeypatch, driver_answers(**{
        "/usr/bin/apt-cache policy": (0, POLICY.replace("Candidate: 6.8.0-163.163+1", "Candidate: (none)"))}))
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == helper.REFUSED
    assert last_json(output)["message"].startswith(
        "Couldn't find which version of linux-modules-nvidia-550-generic would be installed")
    assert not any("apt-get install" in c for c in fake.commands())


def test_drivers_with_nothing_recommended_change_nothing(helper, monkeypatch):
    fake = use(helper, monkeypatch, {"/usr/bin/ubuntu-drivers list": (0, "")})
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == 0 and last_json(output)["message"] == "Your computer doesn't need any extra drivers."
    assert len(fake.calls) == 1


def test_drivers_needing_a_secure_boot_password_are_refused(helper, monkeypatch, tmp_path):
    mokutil = tmp_path / "mokutil"
    mokutil.write_text("")
    monkeypatch.setattr(helper, "MOKUTIL", str(mokutil))
    card_says(monkeypatch, "bcmwl-kernel-source=6.30.223.271-23ubuntu1\n")
    fake = use(helper, monkeypatch, {
        "/usr/bin/ubuntu-drivers list": (0, "bcmwl-kernel-source\n"),
        "/usr/bin/apt-cache policy": (0, "bcmwl-kernel-source:\n  Candidate: 6.30.223.271-23ubuntu1\n"),
        str(mokutil): (0, "SecureBoot enabled\n"),
    })
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == helper.REFUSED
    assert "Secure Boot password" in last_json(output)["message"]
    assert not any("timeshift" in c or "apt-get install" in c for c in fake.commands())


def test_drivers_without_restore_points_change_nothing(helper, monkeypatch):
    monkeypatch.setattr(helper, "MOKUTIL", "/nonexistent/mokutil")
    card_says(monkeypatch, CARD)
    fake = use(helper, monkeypatch, driver_answers(), timeshift_ready=False)
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    assert code == helper.NO_RESTORE_POINT
    assert not any("timeshift" in c or "apt-get install" in c for c in fake.commands())


def test_drivers_download_failure_says_check_the_internet(helper, monkeypatch):
    monkeypatch.setattr(helper, "MOKUTIL", "/nonexistent/mokutil")
    card_says(monkeypatch, CARD)
    use(helper, monkeypatch, driver_answers(**{
        "/usr/bin/apt-get install": (100, "Temporary failure resolving 'archive.ubuntu.com'")}))
    code, output = run_main(helper, ["h", "install_recommended_drivers"])
    summary = last_json(output)
    assert code == helper.FAILED and summary["restore_point"]
    assert "check your internet connection" in summary["message"]


def test_the_app_and_the_helper_read_driver_lists_the_same_way(helper):
    from horizon.system import drivers as dr
    assert dr.recommended_packages(DRIVER_LIST) == helper.recommended_driver_packages(DRIVER_LIST)
    assert dr.candidate_versions(POLICY) == helper.candidate_versions(POLICY)
    plan = sorted(dr.candidate_versions(POLICY).items())
    assert dr.plan_text(plan) == CARD
    assert helper.read_approved_plan(io.StringIO(dr.plan_text(plan))) == plan
    assert dr.PLAN_LINE.pattern == helper.PLAN_LINE.pattern


def test_each_card_says_what_the_policy_does():
    """0.6.44 (tester report, Dec 27): the second turn-on in a few minutes asked
    no password (auth_admin_keep), though the card said "You'll be asked". Each
    card now matches the policy: "may" for remembered, "You'll" for every time."""
    import horizon.actions.registry as registry
    from horizon.actions.registry import PASSWORD_EVERY_TIME, PASSWORD_MAYBE, card_info
    text = (ROOT / "helper" / "com.honeyhenhomestead.everstead.policy").read_text()
    seen = set()
    for name in dir(registry):
        table = getattr(registry, name)
        if not (name.endswith("ACTIONS") and isinstance(table, dict)):
            continue
        for action in table.values():
            rule = setup.pkexec_rule(text, action.id) if action.needs_admin else None
            if rule is None:
                continue        # local steps that only call password-free helper actions
            notes = card_info(action)["notes"]
            seen.add(rule["allow_active"])
            if rule["allow_active"] == "auth_admin":
                assert action.password_every_time and PASSWORD_EVERY_TIME in notes, action.id
            elif rule["allow_active"] == "auth_admin_keep":
                assert not action.password_every_time and PASSWORD_MAYBE in notes, action.id
            else:
                assert rule["allow_active"] == "yes" and action.password_free, action.id
                assert not any("asked for your password" in n for n in notes), action.id
    assert seen == {"auth_admin", "auth_admin_keep", "yes"}


def test_the_riskiest_changes_ask_every_time():
    """0.6.45 (decided Dec 27): drivers, removing software, removing Tracker
    Shield completely, changing browser policies and erasing a USB stick ask for
    the password every time; the rest keep polkit's few-minute memory."""
    from horizon.actions.registry import PASSWORD_EVERY_TIME, card_info, get_action
    text = (ROOT / "helper" / "com.honeyhenhomestead.everstead.policy").read_text()
    for argv1 in ASK_EVERY_TIME:
        assert setup.pkexec_rule(text, argv1)["allow_active"] == "auth_admin", argv1
        action = get_action(argv1)
        assert action.password_every_time and PASSWORD_EVERY_TIME in card_info(action)["notes"], argv1
    for argv1 in ("refresh_software_lists", "create_restore_point", "vacuum_journal", "turn_on_tracker_shield"):
        assert setup.pkexec_rule(text, argv1)["allow_active"] == "auth_admin_keep", argv1


def test_the_driver_list_reaches_the_helper_on_standard_input(tmp_path, monkeypatch):
    """0.6.49: a pretend pkexec copies what it was given on standard input."""
    from horizon.actions import runner as runner_module

    fake = tmp_path / "pkexec"
    fake.write_text('#!/bin/sh\ncat > "' + str(tmp_path / "stdin") + '"\n'
                    'echo \'{"ok": true, "message": "Done.", "code": 0}\'\n')
    fake.chmod(0o755)
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: str(fake))
    outcome, _ = runner_module.run_admin_via_helper("install_recommended_drivers", lambda text: None,
                                                    input_text=CARD)
    assert outcome.status == "done"
    assert (tmp_path / "stdin").read_text() == CARD
    outcome, _ = runner_module.run_admin_via_helper("clean_package_cache", lambda text: None, input_text=CARD)
    assert outcome.status == "failed"                    # no other action takes input
