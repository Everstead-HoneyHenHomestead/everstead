# SPDX-License-Identifier: GPL-3.0-or-later
"""Opening Settings panels so the window really appears (Wayland fix)."""

from __future__ import annotations

import os
import signal
import tempfile
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.actions.registry import ACTIONS
from horizon.application_launcher import ApplicationLauncher
from horizon.system import settings_app
from horizon.system.settings_panels import GNOME
from horizon.system.settings_app import (
    SETTINGS_PANELS,
    OpenResult,
    SettingsSystem,
    is_own_settings_app,
    open_settings_panel,
    own_settings_app_pids,
    quit_command,
    stop_settings_app,
)

ME = 1000
SOMEONE_ELSE = 1001


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class FakeProc:
    """A pretend /proc folder. 'Ending' a process removes its folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(exist_ok=True)
        self.signals: list[tuple[int, int]] = []
        self.ignore_term: set[int] = set()
        self.ignore_kill: set[int] = set()

    def add(self, pid: int, name: str, uid: int, argv: list[str]) -> None:
        folder = self.root / str(pid)
        folder.mkdir()
        (folder / "status").write_text(
            f"Name:\t{name[:15]}\nState:\tS (sleeping)\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n"
        )
        (folder / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")

    def add_zombie(self, pid: int, uid: int) -> None:
        self.add(pid, "gnome-control-center", uid, [])
        (self.root / str(pid) / "cmdline").write_bytes(b"")

    def end(self, pid: int) -> None:
        folder = self.root / str(pid)
        for child in folder.iterdir():
            child.unlink()
        folder.rmdir()

    def send(self, pid: int, sig: int) -> None:
        self.signals.append((pid, sig))
        if not (self.root / str(pid)).exists():
            raise ProcessLookupError(pid)
        if sig == signal.SIGTERM and pid in self.ignore_term:
            return
        if sig == signal.SIGKILL and pid in self.ignore_kill:
            return
        self.end(pid)

    def alive(self, pid: int) -> bool:
        return (self.root / str(pid)).exists()


@pytest.fixture
def proc(tmp_path):
    fake = FakeProc(tmp_path / "proc")
    # Someone else's Settings app: never touched.
    fake.add(300, "gnome-control-center", SOMEONE_ELSE, ["/usr/bin/gnome-control-center"])
    # Same short name but a different program: never touched.
    fake.add(400, "gnome-control-c", ME, ["/usr/bin/gnome-control-centerd"])
    # Unrelated programs of mine.
    fake.add(500, "gnome-shell", ME, ["/usr/bin/gnome-shell"])
    fake.add(501, "bash", ME, ["bash", "-c", "gnome-control-center"])
    (fake.root / "self").mkdir()       # non-numeric entries are ignored
    return fake


def add_my_settings(proc):
    proc.add(200, "gnome-control-center", ME, ["/usr/bin/gnome-control-center", "printers"])
    proc.add(201, "gnome-control-center", ME, ["gnome-control-center", "--gapplication-service"])


# A pretend /usr/share with every GNOME panel installed.
GNOME_PANELS = Path(tempfile.mkdtemp(prefix="gnome-panels-"))
(GNOME_PANELS / "applications").mkdir()
for _panel in ("display", "network", "wifi", "sound", "bluetooth", "power",
               "printers", "background", "keyboard", "mouse"):
    (GNOME_PANELS / "applications" / f"gnome-{_panel}-panel.desktop").write_text("[Desktop Entry]\n")


class Recorder:
    """A SettingsSystem whose outside effects are only recorded."""

    def __init__(self, proc, quits=True, which=lambda name: f"/usr/bin/{name}", launch_ok=True):
        self.proc = proc
        self.quits = quits
        self.ran: list[list[str]] = []
        self.launched: list[list[str]] = []
        self.system = SettingsSystem(
            which=which,
            uid=lambda: ME,
            proc_root=proc.root,
            run=self.run,
            launch=lambda argv: self.launched.append(list(argv)) or launch_ok,
            send=proc.send,
            sleep=lambda seconds: None,
            desktop=lambda: GNOME,
            folders=[GNOME_PANELS],
        )

    def run(self, argv, timeout):
        self.ran.append(list(argv))
        assert timeout > 0
        if self.quits:      # Settings obeys its own Quit action
            for pid in own_settings_app_pids(ME, self.proc.root):
                self.proc.end(pid)
        return True


# ----------------------------------------------------------------------
# Finding the user's own Settings app
# ----------------------------------------------------------------------


def test_finds_only_my_own_live_settings_app(proc):
    add_my_settings(proc)
    proc.add_zombie(202, ME)
    assert own_settings_app_pids(ME, proc.root) == [200, 201]
    assert own_settings_app_pids(SOMEONE_ELSE, proc.root) == [300]


def test_lookalikes_are_not_the_settings_app(proc):
    assert not is_own_settings_app(400, ME, proc.root)   # gnome-control-centerd
    assert not is_own_settings_app(501, ME, proc.root)   # a shell mentioning it
    assert not is_own_settings_app(300, ME, proc.root)   # another user's
    assert not is_own_settings_app(999, ME, proc.root)   # gone
    assert own_settings_app_pids(ME, proc.root / "missing") == []


def test_horizon_never_matches_itself(proc):
    proc.add(os.getpid(), "gnome-control-center", ME, ["gnome-control-center"])
    assert os.getpid() not in own_settings_app_pids(ME, proc.root)


# ----------------------------------------------------------------------
# Opening a panel
# ----------------------------------------------------------------------


def test_not_running_just_opens_the_panel(proc):
    rec = Recorder(proc)
    result = open_settings_panel("printers", rec.system)
    assert result == OpenResult(True, "Opening Printers settings…")
    assert rec.ran == []                                  # nothing to close
    assert rec.launched == [["/usr/bin/gnome-control-center", "printers"]]
    assert proc.signals == []


def test_running_settings_is_asked_to_quit_then_opened_fresh(proc):
    """The Wayland fix: a running copy can't come to the front, a new one can."""
    add_my_settings(proc)
    rec = Recorder(proc)
    result = open_settings_panel("sound", rec.system)
    assert result.ok and result.restarted and not result.forced
    assert rec.ran == [quit_command(rec.system.which)]
    assert rec.launched == [["/usr/bin/gnome-control-center", "sound"]]
    assert proc.signals == []                             # it quit by itself
    for pid in (300, 400, 500, 501):
        assert proc.alive(pid)


def test_quit_uses_settings_own_quit_action():
    command = quit_command(lambda name: f"/usr/bin/{name}")
    assert command == [
        "/usr/bin/gdbus", "call", "--session", "--dest", "org.gnome.Settings",
        "--object-path", "/org/gnome/Settings", "--method", "org.gtk.Actions.Activate",
        "quit", "[]", "{}",
    ]
    assert quit_command(lambda name: None) is None


def test_stuck_settings_is_stopped_then_opened(proc):
    add_my_settings(proc)
    rec = Recorder(proc, quits=False)                     # ignores Quit
    result = open_settings_panel("printers", rec.system)
    assert result.ok and result.restarted and result.forced
    assert sorted(proc.signals) == [(200, signal.SIGTERM), (201, signal.SIGTERM)]
    assert rec.launched == [["/usr/bin/gnome-control-center", "printers"]]
    for pid in (300, 400, 500, 501):
        assert proc.alive(pid)


def test_without_gdbus_a_running_copy_is_still_replaced(proc):
    add_my_settings(proc)
    rec = Recorder(proc, which=lambda name: None if name == "gdbus" else f"/usr/bin/{name}")
    result = open_settings_panel("sound", rec.system)
    assert result.ok and result.forced
    assert rec.ran == []
    assert rec.launched == [["/usr/bin/gnome-control-center", "sound"]]


def test_settings_that_cannot_be_closed_is_reported(proc):
    add_my_settings(proc)
    proc.ignore_term = proc.ignore_kill = {200}
    rec = Recorder(proc, quits=False)
    result = open_settings_panel("sound", rec.system)
    assert not result.ok
    assert "stuck" in result.message and "logging out" in result.message
    assert rec.launched == []


def test_unapproved_panels_are_refused_before_anything_happens(proc):
    add_my_settings(proc)
    rec = Recorder(proc)
    for bad in ("users", "--help", "; reboot", "printers extra", ""):
        result = open_settings_panel(bad, rec.system)
        assert not result.ok, bad
    assert rec.ran == [] and rec.launched == [] and proc.signals == []
    assert proc.alive(200)


def test_missing_settings_app_changes_nothing(proc):
    add_my_settings(proc)
    rec = Recorder(proc, which=lambda name: None)
    result = open_settings_panel("sound", rec.system)
    assert not result.ok and "Could not find" in result.message
    assert rec.ran == [] and proc.signals == [] and proc.alive(200)


def test_launch_failure_is_reported(proc):
    rec = Recorder(proc, launch_ok=False)
    result = open_settings_panel("sound", rec.system)
    assert result == OpenResult(False, "Could not open Sound settings.")


# ----------------------------------------------------------------------
# Stopping a stuck copy
# ----------------------------------------------------------------------


def test_stop_forces_only_after_asking(proc):
    add_my_settings(proc)
    proc.ignore_term = {200}
    left = stop_settings_app([200, 201], ME, proc.root, proc.send, lambda s: None)
    assert left == []
    assert (200, signal.SIGKILL) in proc.signals
    assert (201, signal.SIGKILL) not in proc.signals


def test_a_reused_process_id_is_never_signalled(proc):
    """If Settings ends and its id goes to another program, that program is left alone."""
    add_my_settings(proc)
    proc.ignore_term = {200}

    def send(pid, sig):
        proc.send(pid, sig)
        if pid == 200 and sig == signal.SIGTERM:
            proc.end(200)
            proc.add(200, "firefox", ME, ["/usr/bin/firefox"])

    stop_settings_app([200, 201], ME, proc.root, send, lambda s: None)
    assert (200, signal.SIGKILL) not in proc.signals
    assert proc.alive(200)


def test_permission_errors_are_ignored(proc):
    add_my_settings(proc)

    def send(pid, sig):
        raise PermissionError

    assert stop_settings_app([200, 201], ME, proc.root, send, lambda s: None) == [200, 201]


# ----------------------------------------------------------------------
# The launcher (what QML calls)
# ----------------------------------------------------------------------


class FakeNotifier:
    def __init__(self):
        self.shown = []

    def show(self, message, kind="info"):
        self.shown.append((message, kind))


def wait_until(app, condition, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_launcher_answers_at_once_and_works_in_the_background(app):
    asked = []
    notifier = FakeNotifier()
    launcher = ApplicationLauncher(
        [], notifier=notifier,
        open_panel=lambda panel: asked.append(panel) or OpenResult(True, "Opening…"),
        pool=QThreadPool(),
    )
    assert launcher.openSettingsPanel("printers") == "Opening Printers settings..."
    assert wait_until(app, lambda: asked == ["printers"])
    app.processEvents()
    assert notifier.shown == []                     # success: QML already said "Opening…"


def test_launcher_reports_a_failure_later(app):
    notifier = FakeNotifier()
    launcher = ApplicationLauncher(
        [], notifier=notifier,
        open_panel=lambda panel: OpenResult(False, "The Settings app is stuck."),
        pool=QThreadPool(),
    )
    launcher.openSettingsPanel("sound")
    assert wait_until(app, lambda: notifier.shown == [("The Settings app is stuck.", "error")])


def test_launcher_survives_an_unexpected_error(app):
    notifier = FakeNotifier()

    def broken(panel):
        raise RuntimeError("boom")

    launcher = ApplicationLauncher([], notifier=notifier, open_panel=broken, pool=QThreadPool())
    launcher.openSettingsPanel("sound")
    assert wait_until(app, lambda: notifier.shown == [("Could not open the Settings app.", "error")])


def test_launcher_refuses_unapproved_panels(app):
    asked = []
    launcher = ApplicationLauncher(
        [], open_panel=lambda panel: asked.append(panel), pool=QThreadPool()
    )
    assert launcher.openSettingsPanel("users; reboot") == "This system settings panel is not approved."
    QThreadPool.globalInstance().waitForDone(200)
    assert asked == []


def test_panels_and_no_restart_action():
    assert set(ApplicationLauncher.SETTINGS_PANELS) == set(SETTINGS_PANELS)
    assert "printers" in SETTINGS_PANELS
    # The fix happens when opening, so there is no separate "restart" fix any more.
    assert "restart_settings_app" not in ACTIONS
    assert settings_app.QUIT_WAIT <= 5
