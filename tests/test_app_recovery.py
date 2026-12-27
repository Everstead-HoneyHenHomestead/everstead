# SPDX-License-Identifier: GPL-3.0-or-later
"""Application recovery: finding an app's processes, closing them safely, and the card."""

from __future__ import annotations

import signal
import time

import pytest

from PySide6.QtCore import QCoreApplication

from horizon.actions.history import ActionHistory
from horizon.actions.registry import ACTIONS, APP_RECOVERY_ACTIONS, Risk
from horizon.app_recovery import (
    AppRecoveryService, clean_token, dbus_activate, dbus_path, launch_with_token, platform_data,
    read_launcher,
)
from horizon.system import wayland_activation
from horizon.assistant.matcher import Matcher
from horizon.system import app_processes as ap
from horizon.system.app_processes import ProcessInfo, _scope_ids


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


def proc(pid, name, ppid=1, program="", cgroup="", launched_by="", start=100):
    return ProcessInfo(pid=pid, ppid=ppid, name=name, program=program or name, argv0=program or name,
                       cgroup=cgroup, launched_by=launched_by, start_ticks=start)


# ----------------------------------------------------------------------
# Registry
# ----------------------------------------------------------------------


def test_recovery_actions_are_registered_but_not_generic():
    assert set(APP_RECOVERY_ACTIONS) == {"restore_app_window", "force_restart_app"}
    assert not set(APP_RECOVERY_ACTIONS) & set(ACTIONS)        # never started by id alone
    force = APP_RECOVERY_ACTIONS["force_restart_app"]
    assert force.risk is Risk.MEDIUM and "unsaved work" in force.what_it_does
    assert APP_RECOVERY_ACTIONS["restore_app_window"].title == "Restore existing window"
    assert not any(a.needs_admin for a in APP_RECOVERY_ACTIONS.values())


# ----------------------------------------------------------------------
# Reading launchers and systemd scopes
# ----------------------------------------------------------------------


def test_identity_from_exec_lines():
    plain = ap.identity_for("org.gnome.TextEditor.desktop", "gnome-text-editor %U")
    assert (plain.desktop_id, plain.program) == ("org.gnome.TextEditor", "gnome-text-editor")
    env = ap.identity_for("x", "env GDK_BACKEND=x11 /opt/foo/bin/foo --new %F")
    assert env.program == "foo"
    flat = ap.identity_for("org.onlyoffice.desktopeditors",
                           "/usr/bin/flatpak run --branch=stable --command=x org.onlyoffice.desktopeditors %U")
    assert flat.flatpak_id == "org.onlyoffice.desktopeditors" and flat.program == ""
    snap = ap.identity_for("firefox_firefox", "env BAMF_DESKTOP_FILE_HINT=x /snap/bin/firefox %u")
    assert snap.snap_name == "firefox"
    # Shared programs are never matched by name alone.
    assert ap.identity_for("tool", "python3 /usr/bin/tool").program == ""
    assert ap.identity_for("bad", 'foo "unclosed').program == "foo"


# What each desktop calls an app's scope (Zorin 18 checked by hand; the rest
# follow systemd's app-<launcher>-<id>-<pid>.scope naming).
DESKTOP_SCOPES = {
    "zorin18-gnome": "/user.slice/user-1000.slice/user@1000.service/app.slice/app-gnome-org.gnome.TextEditor-4242.scope",
    "ubuntu2404-gnome": "/user.slice/user-1000.slice/user@1000.service/app.slice/app-gnome-org.gnome.TextEditor-77.scope",
    "mint22-cinnamon": "/user.slice/user-1000.slice/user@1000.service/app.slice/app-cinnamon-org.gnome.TextEditor-77.scope",
    "popos-cosmic": "/user.slice/user-1000.slice/user@1000.service/app.slice/app-cosmic-org.gnome.TextEditor-77.scope",
    "dbus-activated": "/user.slice/user-1000.slice/user@1000.service/app.slice/app-dbus\\x2d:1.2\\x2dorg.gnome.TextEditor.slice/dbus-:1.2-org.gnome.TextEditor@0.service",
}


@pytest.mark.parametrize("desktop", sorted(DESKTOP_SCOPES))
def test_scope_names_on_each_desktop(desktop):
    editor = ap.identity_for("org.gnome.TextEditor", "gnome-text-editor")
    process = proc(10, "renamed", program="renamed", cgroup=DESKTOP_SCOPES[desktop])
    assert ap.belongs_to(process, editor), desktop


def test_scope_parsing():
    assert _scope_ids(r"/a/app-gnome-libreoffice\x2dwriter-55.scope") == {"libreoffice-writer"}
    assert _scope_ids("/a/app-org.gnome.Terminal.slice/vte-spawn-abc.scope") == {"org.gnome.Terminal"}
    assert _scope_ids("/a/app-flatpak-org.onlyoffice.desktopeditors-123.scope") == {"org.onlyoffice.desktopeditors"}
    assert _scope_ids("/a/snap.firefox.firefox-1a2b.scope") == {"snap:firefox"}
    assert _scope_ids("/a/session-2.scope") == set()


def test_matching_by_launcher_file_and_program():
    office = ap.identity_for("org.onlyoffice.desktopeditors", "/usr/bin/onlyoffice-desktopeditors %U")
    # Started from a file manager: GLib records the launcher in the environment.
    assert ap.belongs_to(proc(5, "DesktopEditors", launched_by="org.onlyoffice.desktopeditors"), office)
    assert ap.belongs_to(proc(6, "onlyoffice-desk", program="onlyoffice-desktopeditors"), office)
    assert not ap.belongs_to(proc(7, "soffice.bin"), office)
    snap = ap.identity_for("firefox_firefox", "/snap/bin/firefox %u")
    assert ap.belongs_to(proc(8, "firefox", program="x", cgroup="/a/snap.firefox.firefox-9.scope"), snap)


# ----------------------------------------------------------------------
# Never the desktop, Everstead or a Claude session
# ----------------------------------------------------------------------


def test_protected_processes_are_never_returned():
    terminal = ap.identity_for("org.gnome.Terminal", "gnome-terminal")
    slice_ = "/a/app-org.gnome.Terminal.slice/"
    processes = [
        proc(2000, "gnome-shell"),
        proc(3000, "gnome-terminal-", program="gnome-terminal-server", cgroup=slice_ + "server.service"),
        proc(3001, "bash", ppid=3000, cgroup=slice_ + "vte-spawn-1.scope"),
        proc(3002, "claude", ppid=3001, cgroup=slice_ + "vte-spawn-1.scope"),
        proc(3010, "bash", ppid=3000, cgroup=slice_ + "vte-spawn-2.scope"),
    ]
    mine = ap.app_processes(terminal, processes, own_pid=99999)
    assert [p.pid for p in mine] == [3010]
    # A Terminal with Claude inside it is protected, so force close refuses.
    assert {p.pid for p in ap.protected_matches(terminal, processes, own_pid=99999)} == {3000, 3001, 3002}
    shell = ap.identity_for("org.gnome.Shell", "gnome-shell")
    assert ap.app_processes(shell, processes, own_pid=99999) == []


def test_horizon_and_its_parents_are_protected():
    horizon = ap.identity_for("python-app", "/usr/bin/horizonapp")
    processes = [proc(50, "horizonapp", ppid=40), proc(40, "horizonapp", ppid=1), proc(60, "horizonapp")]
    assert [p.pid for p in ap.app_processes(horizon, processes, own_pid=50)] == [60]


# ----------------------------------------------------------------------
# /proc (a fake one) and closing
# ----------------------------------------------------------------------


def make_proc(root, pid, name, start=500, exe_target=None, cgroup="0::/x/app-gnome-demo-1.scope", env=""):
    base = root / str(pid)
    base.mkdir(parents=True)
    (base / "stat").write_text(f"{pid} ({name}) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 {start} 0 0\n")
    (base / "cmdline").write_text(f"/usr/bin/{name}\0--flag\0")
    (base / "comm").write_text(name + "\n")
    (base / "cgroup").write_text(cgroup + "\n")
    (base / "environ").write_text(env)
    if exe_target:
        (base / "exe").symlink_to(exe_target)


def test_reading_fake_proc(tmp_path):
    make_proc(tmp_path, 101, "demo", env="A=1\0GIO_LAUNCHED_DESKTOP_FILE=/usr/share/applications/demo.desktop\0")
    (tmp_path / "self").mkdir()
    (tmp_path / "202").mkdir()                      # vanished: no stat
    found = ap.user_processes(tmp_path)
    assert [p.pid for p in found] == [101]
    info = found[0]
    assert (info.ppid, info.name, info.argv0, info.launched_by, info.start_ticks) == (1, "demo", "demo", "demo", 500)
    assert info.cgroup == "/x/app-gnome-demo-1.scope"
    assert ap.user_processes(tmp_path, uid=123456789) == []     # someone else's: never read
    assert ap.user_processes(tmp_path / "missing") == []


def test_stop_politely_then_force_only_what_is_left(tmp_path):
    make_proc(tmp_path, 11, "polite")
    make_proc(tmp_path, 12, "stubborn")
    targets = [ap.read_process(11, tmp_path), ap.read_process(12, tmp_path)]
    sent = []

    def kill(pid, sig):
        sent.append((pid, sig))
        if pid == 11 or sig == signal.SIGKILL:
            for item in (tmp_path / str(pid)).iterdir():
                item.unlink()
            (tmp_path / str(pid)).rmdir()

    now = [0.0]
    result = ap.stop_processes(targets, proc=tmp_path, kill=kill,
                               sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
    assert result == (1, 1, 0)
    assert sent == [(11, signal.SIGTERM), (12, signal.SIGTERM), (12, signal.SIGKILL)]


def test_a_reused_pid_is_left_alone(tmp_path):
    make_proc(tmp_path, 13, "app", start=500)
    old = ap.read_process(13, tmp_path)
    (tmp_path / "13" / "stat").write_text("13 (other) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 999 0 0\n")
    sent = []
    ap.stop_processes([old], proc=tmp_path, kill=lambda p, s: sent.append(p), sleep=lambda s: None)
    assert sent == []


def test_durations():
    assert ap.describe_duration(5) == "less than a minute"
    assert ap.describe_duration(6000) == "1 h 40 min"
    assert ap.describe_duration(7200) == "2 h"
    assert ap.describe_duration(5 * 86400) == "5 days"


def test_read_launcher_and_dbus_path(tmp_path):
    desktop = tmp_path / "a.desktop"
    desktop.write_text("[Desktop Entry]\nName=A\nExec=a %U\nDBusActivatable=true\n"
                       "[Desktop Action new]\nExec=a --new\n")
    assert read_launcher(str(desktop)) == {"exec": "a %U", "dbus": True}
    assert read_launcher(str(tmp_path / "none")) == {"exec": "", "dbus": False}
    assert dbus_path("org.gnome.Text-Editor") == "/org/gnome/Text_Editor"


# ----------------------------------------------------------------------
# Command bar
# ----------------------------------------------------------------------


@pytest.mark.parametrize("question", [
    "app won't open", "nothing happens when I click", "OnlyOffice won't open",
])   # "my program is frozen", "… is not responding": Close an app since 0.6.29 (tests/test_app_closer.py)
def test_command_bar_phrases(question):
    match = Matcher().match(question)
    assert match.confident and match.intent.id == "app_not_opening"


# ----------------------------------------------------------------------
# The service (the card's logic)
# ----------------------------------------------------------------------

APPS = [
    {"name": "ONLYOFFICE", "icon_url": "image://appicon/oo",
     "installations": [{"desktop_id": "org.onlyoffice.desktopeditors", "source_file": "/x/oo.desktop"}]},
    {"name": "Text Editor",
     "installations": [{"desktop_id": "org.gnome.TextEditor", "source_file": "/x/te.desktop"}]},
    {"name": "A Game", "steam": {"kind": "deb", "gameId": 1},
     "installations": [{"desktop_id": "steam_app_1", "source_file": ""}]},
]
ENTRIES = {"/x/oo.desktop": {"exec": "/usr/bin/onlyoffice-desktopeditors %U", "dbus": False},
           "/x/te.desktop": {"exec": "gnome-text-editor", "dbus": True}}
OO = proc(700, "DesktopEditors", cgroup="/a/app-flatpak-org.onlyoffice.desktopeditors-3.scope", start=10)


def make_service(tmp_path, processes=(OO,), launch_result="Launch request sent: x", activate=False,
                 stop_result=(1, 0, 0), token="", launch_token=True):
    calls = {"launch": [], "stop": [], "activate": [], "launch_token": [], "tokens": 0}

    def launch(desktop_id):
        calls["launch"].append(desktop_id)
        return launch_result

    def stop(targets):
        calls["stop"].append([p.pid for p in targets])
        return stop_result

    def act(app_id, given_token, activatable):
        calls["activate"].append((app_id, given_token, activatable))
        return activate

    def start(source_file, given_token):
        calls["launch_token"].append((source_file, given_token))
        return launch_token

    def get_token():
        calls["tokens"] += 1
        return token

    service = AppRecoveryService(
        APPS, launch=launch, history=ActionHistory(tmp_path / "history.jsonl"),
        scan=lambda: list(processes), stop=stop, activate=act, launch_token=start,
        token_source=get_token,
        read_entry=lambda path: ENTRIES.get(path, {"exec": "", "dbus": False}),
        running_for=lambda p: 6000, restore_wait_ms=50,
    )
    return service, calls


def state(service):
    return service.card.get("state", "")


def test_running_apps_list(app, tmp_path):
    service, _calls = make_service(tmp_path)
    service.refreshRunning()
    assert wait_until(app, lambda: service.runningApps)
    assert service.runningApps == [{"desktopId": "org.onlyoffice.desktopeditors", "name": "ONLYOFFICE",
                                    "iconUrl": "image://appicon/oo"}]
    assert service.findInQuestion("OnlyOffice won't open") == "org.onlyoffice.desktopeditors"
    assert service.findInQuestion("my app won't open") == ""
    assert service.open("steam_app_1") is False and service.open("../../bin/sh") is False


def test_restore_first_then_user_says_it_is_back(app, tmp_path):
    service, calls = make_service(tmp_path)
    assert service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    card = service.card
    assert card["running"] and "appears to be running" in card["message"]
    assert card["details"] == ["Process 700 (DesktopEditors), running for 1 h 40 min"]
    service.forceClose()                      # no second click yet: nothing happens
    assert state(service) == "choose" and calls["stop"] == []
    service.restore()
    assert wait_until(app, lambda: state(service) == "check")      # asked after the wait
    # Running, but not on D-Bus and no token (X11 or no click): the usual launcher.
    assert calls["activate"] == [("org.onlyoffice.desktopeditors", "", False)]
    assert calls["launch"] == ["org.onlyoffice.desktopeditors"] and calls["launch_token"] == []
    service.answerWindowBack(True)
    assert state(service) == "done" and service.card["ok"]
    assert calls["stop"] == []
    entries = ActionHistory(tmp_path / "history.jsonl").entries()
    assert len(entries) == 1
    assert (entries[0].action_id, entries[0].result) == ("restore_app_window", "done")
    assert entries[0].message == "Asked ONLYOFFICE to show its window. You said it came back."


def test_dbus_activate_is_tried_first_with_the_token(app, tmp_path):
    editor = proc(800, "gnome-text-edit", program="gnome-text-editor")
    service, calls = make_service(tmp_path, processes=[editor], activate=True, token="abc_TIME12")
    service.open("org.gnome.TextEditor")
    assert wait_until(app, lambda: state(service) == "choose")
    assert calls["tokens"] == 0                  # only asked for at the click
    service.restore()
    assert calls["tokens"] == 1
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    assert calls["activate"] == [("org.gnome.TextEditor", "abc_TIME12", True)]
    assert calls["launch"] == [] and calls["launch_token"] == []


def test_token_goes_to_the_launcher_when_dbus_does_not_answer(app, tmp_path):
    service, calls = make_service(tmp_path, token="abc_TIME12")
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    assert calls["launch_token"] == [("/x/oo.desktop", "abc_TIME12")] and calls["launch"] == []


def test_a_bad_token_is_never_passed_on(app, tmp_path):
    service, calls = make_service(tmp_path, token="x' ; rm -rf ~ '")
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    assert calls["activate"][0][1] == "" and calls["launch_token"] == []
    assert calls["launch"] == ["org.onlyoffice.desktopeditors"]


def test_every_restore_is_recorded_at_once_then_updated(app, tmp_path):
    history = ActionHistory(tmp_path / "history.jsonl")
    service, _calls = make_service(tmp_path)
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    entries = history.entries()                  # before any answer
    assert [(e.action_id, e.result) for e in entries] == [("restore_app_window", "done")]
    assert entries[0].message.endswith("No answer about whether it came back.")
    service.answerWindowBack(False)
    entries = history.entries()
    assert len(entries) == 1 and entries[0].result == "failed"
    assert entries[0].message == "Asked ONLYOFFICE to show its window. You said nothing appeared."
    # No answer at all: the entry stays as "no answer".
    service.close()
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    service.close()
    newest = history.entries()[0]
    assert newest.action_id == "restore_app_window" and "No answer" in newest.message
    assert len([e for e in history.entries() if e.action_id == "restore_app_window"]) == 2


def test_force_close_needs_two_clicks_and_restarts(app, tmp_path):
    service, calls = make_service(tmp_path)
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) == "check")
    service.answerWindowBack(False)
    assert state(service) == "confirmForce"
    assert "haven't saved" in service.card["message"] and calls["stop"] == []
    service.forceClose()
    assert calls["tokens"] == 2                  # a fresh token at the second click
    assert wait_until(app, lambda: state(service) in ("waiting", "check") and service.card.get("restarted"))
    assert calls["stop"] == [[700]]
    assert calls["launch"] == ["org.onlyoffice.desktopeditors"] * 2
    assert len(calls["activate"]) == 1           # never D-Bus after closing (it would start it)
    service.answerWindowBack(True)
    force = [e for e in ActionHistory(tmp_path / "history.jsonl").entries()
             if e.action_id == "force_restart_app"][0]
    assert force.message.endswith("You said it came back.")
    results = [(e.action_id, e.result) for e in ActionHistory(tmp_path / "history.jsonl").entries()]
    assert ("force_restart_app", "done") in results and ("restore_app_window", "failed") in results


def test_cancelling_force_close_closes_nothing(app, tmp_path):
    service, calls = make_service(tmp_path)
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.askForceClose()
    assert state(service) == "confirmForce"
    service.close()
    assert service.card == {} and calls["stop"] == []
    entry = ActionHistory(tmp_path / "history.jsonl").entries()[0]
    assert (entry.action_id, entry.result) == ("force_restart_app", "cancelled")


def test_force_close_refuses_protected_apps(app, tmp_path):
    slice_ = "/a/app-org.gnome.TextEditor.slice/"
    processes = [proc(900, "gnome-text-edit", program="gnome-text-editor", cgroup=slice_ + "a.scope"),
                 proc(901, "claude", ppid=900, cgroup=slice_ + "a.scope")]
    service, calls = make_service(tmp_path, processes=processes)
    service.open("org.gnome.TextEditor")
    assert wait_until(app, lambda: state(service) == "choose")
    service.askForceClose()
    service.forceClose()
    assert wait_until(app, lambda: state(service) == "done")
    assert "won't close" in service.card["message"] and calls["stop"] == []


def test_app_that_will_not_close_is_reported(app, tmp_path):
    service, calls = make_service(tmp_path, stop_result=(0, 0, 1))
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.askForceClose()
    service.forceClose()
    assert wait_until(app, lambda: state(service) == "done")
    assert "couldn't close" in service.card["message"] and calls["launch"] == []


def test_app_not_running_offers_open_only(app, tmp_path):
    service, calls = make_service(tmp_path, processes=[])
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    assert not service.card["running"] and "isn't running" in service.card["message"]
    service.askForceClose()                   # nothing to force close
    assert state(service) == "choose"
    service.restore()
    assert wait_until(app, lambda: state(service) == "check")
    service.answerWindowBack(False)
    assert state(service) == "done" and calls["stop"] == []


def test_closing_the_card_ignores_late_results(app, tmp_path):
    service, _calls = make_service(tmp_path)
    service.open("org.onlyoffice.desktopeditors")
    service.close()
    wait_until(app, lambda: False, timeout=0.2)
    assert service.card == {}


# ----------------------------------------------------------------------
# Tokens, D-Bus and the launcher
# ----------------------------------------------------------------------


def test_tokens_and_platform_data():
    assert clean_token("e9eaaf18-d4c2-4caf-a6c1-0dd362296f2b_TIME1234") != ""
    assert clean_token("a'b") == "" and clean_token("a b") == "" and clean_token(None) == ""
    assert platform_data("") == "{}"
    assert platform_data("tok_TIME5") == "{'activation-token': <'tok_TIME5'>, 'desktop-startup-id': <'tok_TIME5'>}"
    assert platform_data("bad'>, 'x': <'y") == "{}"


class FakeRun:
    def __init__(self, owner="(true,)\n", code=0):
        self.calls, self.owner, self.code = [], owner, code

    def __call__(self, argv, **kwargs):
        import subprocess
        self.calls.append(argv)
        assert kwargs.get("timeout") and "shell" not in kwargs
        out = self.owner if "NameHasOwner" in argv[-2:] or "org.freedesktop.DBus.NameHasOwner" in argv else ""
        return subprocess.CompletedProcess(argv, self.code, out, "")


def test_dbus_activate_checks_the_name_first():
    which = lambda name: "/usr/bin/" + name
    run = FakeRun(owner="(false,)\n")
    assert dbus_activate("org.gnome.TextEditor", "t_TIME1", False, which, run) is False
    assert len(run.calls) == 1 and "NameHasOwner" in run.calls[0][-2]
    run = FakeRun()
    assert dbus_activate("org.gnome.TextEditor", "t_TIME1", False, which, run) is True
    activate = run.calls[-1]
    assert activate[:3] == ["/usr/bin/gdbus", "call", "--session"]
    assert "org.freedesktop.Application.Activate" in activate and activate[-1] == platform_data("t_TIME1")
    run = FakeRun()
    assert dbus_activate("org.gnome.TextEditor", "", True, which, run) is True and len(run.calls) == 1
    assert dbus_activate("not a name", "", True, which, FakeRun()) is False
    assert dbus_activate("org.gnome.TextEditor", "", True, lambda n: None, FakeRun()) is False


def test_launch_with_token_sets_the_environment():
    seen = {}

    def popen(argv, **kwargs):
        seen["argv"], seen["env"] = argv, kwargs["env"]

    which = lambda name: "/usr/bin/" + name
    assert launch_with_token("/usr/share/applications/a.desktop", "t_TIME1", which, popen)
    assert seen["argv"] == ["/usr/bin/gio", "launch", "/usr/share/applications/a.desktop"]
    assert seen["env"]["XDG_ACTIVATION_TOKEN"] == "t_TIME1" == seen["env"]["DESKTOP_STARTUP_ID"]
    assert not launch_with_token("/a.desktop", "", which, popen)
    assert not launch_with_token("/a.desktop", "t", lambda n: None, popen)


def test_no_token_without_wayland_or_a_click(app):
    assert wayland_activation.request_token(0, 0, 0, 0) == ""
    assert wayland_activation.request_token(1, 1, 0, 1) == ""        # no click yet
    assert wayland_activation.token_for_window(None) == ""


def test_history_update(tmp_path):
    history = ActionHistory(tmp_path / "h.jsonl", clock=iter([1.0, 2.0, 3.0]).__next__)
    first = history.record("a", "A", "done", "one")
    history.record("b", "B", "done", "two")
    updated = history.update(first, "failed", "changed")
    assert updated.result == "failed"
    assert [(e.action_id, e.result, e.message) for e in history.entries()] == [
        ("b", "done", "two"), ("a", "failed", "changed")]
    missing = history.record("c", "C", "done", "x")
    (tmp_path / "h.jsonl").write_text("")
    assert history.update(missing, "done", "y") is None


def test_only_a_click_on_an_answer_changes_the_entry(app, tmp_path):
    """Waiting out the 10 seconds, leaving the card or asking something new is
    not an answer: the Restore stays "No answer" (a retest, Dec 10)."""
    history = ActionHistory(tmp_path / "history.jsonl")
    service, _calls = make_service(tmp_path, token="tok_TIME9", activate=True)
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) == "check")        # the wait ran out
    first = history.entries()[0]
    assert first.message == "Asked ONLYOFFICE to show its window. No answer about whether it came back."
    assert service.card["hint"].startswith("If a notice says “ONLYOFFICE is ready”")
    assert "Asked over D-Bus (Activate), with a click token" in service.card["details"]
    service.close()                                # a new search closes the card
    service.answerWindowBack(False)                # a late click on a closed card: ignored
    service.open("org.gnome.TextEditor")           # and another app is chosen
    assert wait_until(app, lambda: state(service) == "choose")
    assert history.entries()[0].message == first.message and history.entries()[0].result == "done"


def test_the_press_serial_is_kept_not_the_release(app):
    """Mutter accepts only the serial of the press that started the click."""
    from PySide6.QtCore import QEvent

    class Native:
        serial = 0

        def lastInputSerial(self):
            return self.serial

        def lastInputSeat(self):
            return 77

    native = Native()
    tracker = wayland_activation.PressSerialTracker(native)
    native.serial = 41
    assert tracker.eventFilter(None, QEvent(QEvent.Type.MouseButtonPress)) is False
    native.serial = 42                                   # the release
    tracker.eventFilter(None, QEvent(QEvent.Type.MouseButtonRelease))
    tracker.eventFilter(None, QEvent(QEvent.Type.MouseMove))
    assert (tracker.serial, tracker.seat) == (41, 77)
    native.serial = 50
    tracker.eventFilter(None, QEvent(QEvent.Type.KeyPress))   # Enter or Space on the button
    assert tracker.serial == 50
    assert wayland_activation.start_tracking(app) is False     # not on Wayland in tests


def test_restores_show_in_what_did_horizon_change(app, tmp_path):
    """a retest, Dec 10: the Restore entries were written but the answer
    showed only "Done", never "No answer…" or "You said nothing appeared"."""
    from horizon.actions.runner import ActionRunner
    from horizon.assistant.assistant import build_answer, load_help_topics

    match = Matcher().match("what did Everstead change")
    assert build_answer("what did Everstead change", match, "Zorin OS", load_help_topics())["showHistory"]

    history = ActionHistory(tmp_path / "history.jsonl")
    runner = ActionRunner(history=history)
    service, _calls = make_service(tmp_path)
    service.historyChanged.connect(runner.loadHistory)

    # 1. Restore, then leave without answering.
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    service.close()
    assert wait_until(app, lambda: runner.recentChanges)
    row = runner.recentChanges[0]
    assert row["title"] == "Restore existing window: ONLYOFFICE"
    assert row["message"] == "Asked ONLYOFFICE to show its window. No answer about whether it came back."

    # 2. Restore, answer No, then leave the Force close warning it offers.
    service.open("org.onlyoffice.desktopeditors")
    assert wait_until(app, lambda: state(service) == "choose")
    service.restore()
    assert wait_until(app, lambda: state(service) in ("waiting", "check"))
    service.answerWindowBack(False)
    assert state(service) == "confirmForce"
    service.close()                     # never asked for Force close: not "Cancelled"
    assert wait_until(app, lambda: len(runner.recentChanges) == 2
                      and runner.recentChanges[0]["status"] == "Didn't work")
    rows = runner.recentChanges
    assert [r["actionId"] for r in rows] == ["restore_app_window", "restore_app_window"]
    assert rows[0]["message"] == "Asked ONLYOFFICE to show its window. You said nothing appeared."
    assert rows[1]["message"].endswith("No answer about whether it came back.")


def test_recent_changes_rows():
    from horizon.actions.history import HistoryEntry, recent_changes

    entries = [HistoryEntry(float(i), "a", f"T{i}", r, f"m{i}")
               for i, r in enumerate(["done", "failed", "cancelled", "odd", "done", "done"])]
    rows = recent_changes(entries)
    assert len(rows) == 5
    assert [r["status"] for r in rows[:4]] == ["Done", "Didn't work", "Cancelled", "Didn't work"]
    assert rows[0] == {"title": "T0", "status": "Done", "message": "m0", "time": 0.0, "actionId": "a"}
