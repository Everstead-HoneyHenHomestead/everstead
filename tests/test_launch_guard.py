# SPDX-License-Identifier: GPL-3.0-or-later
"""Never a second copy of an app Everstead opened, and the busy-app watch names
one that keeps a core busy (horizon/system/launch_guard.py; Dec 26,
0.6.22: five stuck LocalSend copies ran at 100 % for over an hour)."""

from pathlib import Path

from horizon.busy_watch import LONG_CHECKS, BusyWatch
from horizon.send_file_service import SendFileService
from horizon.system import launch_guard as lg
from horizon.system.app_processes import ProcessInfo

FLATPAK_EXEC = ("/usr/bin/flatpak run --branch=stable --arch=x86_64 --command=localsend --file-forwarding "
                "org.localsend.localsend_app @@u %U @@")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def localsend(pid=4242):
    return ProcessInfo(pid=pid, ppid=1, name="localsend", program="localsend", argv0="localsend",
                       cgroup="/user.slice/app-flatpak-org.localsend.localsend_app-123.scope",
                       launched_by="", start_ticks=1)


def proc_with(tmp_path, ticks):
    folder = tmp_path / "4242"
    folder.mkdir(exist_ok=True)
    fields = ["S"] + ["0"] * 10 + [str(ticks), "0"] + ["0"] * 30
    (folder / "stat").write_text("4242 (localsend) " + " ".join(fields))
    return tmp_path


def test_a_second_open_starts_nothing_while_the_first_still_runs(tmp_path):
    clock, running = Clock(), []
    guard = lg.LaunchGuard(processes=lambda: running, clock=clock, proc=tmp_path, ticks_per_second=100)
    assert guard.check("org.localsend.localsend_app.desktop", FLATPAK_EXEC) == ""      # never opened
    guard.opened("org.localsend.localsend_app.desktop", "LocalSend", FLATPAK_EXEC)
    assert guard.check("org.localsend.localsend_app.desktop", FLATPAK_EXEC) == "open"  # still starting
    running.append(localsend())
    clock.now += 600
    assert guard.check("org.localsend.localsend_app.desktop", FLATPAK_EXEC) == "open"
    running.clear()                                                                    # closed
    assert guard.check("org.localsend.localsend_app.desktop", FLATPAK_EXEC) == ""


def test_apps_that_hand_over_to_the_running_copy_are_opened_as_usual(tmp_path):
    guard = lg.LaunchGuard(processes=lambda: [localsend()], clock=Clock(), proc=tmp_path)
    guard.opened("org.localsend.localsend_app", "LocalSend", FLATPAK_EXEC)
    assert guard.check("org.localsend.localsend_app", FLATPAK_EXEC, dbus_activatable=True) == ""


def test_a_copy_busy_for_minutes_is_called_stuck_and_reported_once(tmp_path):
    clock = Clock()
    guard = lg.LaunchGuard(processes=lambda: [localsend()], clock=clock, proc=tmp_path, ticks_per_second=100)
    guard.opened("org.localsend.localsend_app", "LocalSend", FLATPAK_EXEC)
    ticks, news = 0, []
    for _ in range(5):                      # a minute apart, one full core each minute
        proc_with(tmp_path, ticks)
        news += guard.sample()
        clock.now += 60
        ticks += 6000
    assert [(n.name, round(n.percent)) for n in news] == [("LocalSend", 100)]
    assert guard.stuck_names() == {"LocalSend"}
    assert guard.check("org.localsend.localsend_app", FLATPAK_EXEC) == "stuck"
    said = lg.message("stuck", "LocalSend", guard.minutes_busy("org.localsend.localsend_app"))
    assert said.startswith("LocalSend is already running, but it seems stuck") and "app won't open" in said


def test_a_quiet_app_is_never_called_stuck(tmp_path):
    clock = Clock()
    guard = lg.LaunchGuard(processes=lambda: [localsend()], clock=clock, proc=tmp_path, ticks_per_second=100)
    guard.opened("org.localsend.localsend_app", "LocalSend", FLATPAK_EXEC)
    for minute in range(6):
        proc_with(tmp_path, minute * 100)    # 1 % of a core
        assert guard.sample() == []
        clock.now += 60
    assert guard.check("org.localsend.localsend_app", FLATPAK_EXEC) == "open"


def test_send_a_big_file_opens_localsend_only_once(tmp_path):
    (tmp_path / "org.localsend.localsend_app.desktop").write_text(
        "[Desktop Entry]\nName=LocalSend\nExec=" + FLATPAK_EXEC + "\n")
    started, running = [], []
    guard = lg.LaunchGuard(processes=lambda: running, clock=Clock(), proc=tmp_path)
    service = SendFileService(lambda: [], firewall=lambda: False, dirs=lambda: [tmp_path], paired=lambda a: None,
                              vpn=lambda: False, popen=lambda argv, **kw: started.append(argv),
                              which=lambda name: "/usr/bin/" + name, guard=guard)
    service.status()
    assert service.open("localsend") == ""
    running.append(localsend())
    assert service.open("localsend") == "LocalSend is already open. Look for its window, or click it in the taskbar."
    assert len(started) == 1


def test_the_app_launcher_never_starts_a_second_copy(tmp_path):
    from horizon.application_launcher import ApplicationLauncher

    launcher_file = tmp_path / "org.localsend.localsend_app.desktop"
    launcher_file.write_text("[Desktop Entry]\nExec=" + FLATPAK_EXEC + "\n")
    started, running = [], []
    guard = lg.LaunchGuard(processes=lambda: running, clock=Clock(), proc=tmp_path)
    apps = [{"name": "LocalSend", "installations": [{"desktop_id": "org.localsend.localsend_app",
                                                    "source_file": str(launcher_file)}]}]
    launcher = ApplicationLauncher(apps, popen=lambda argv, **kw: started.append(argv), guard=guard)
    assert launcher.launch("org.localsend.localsend_app").startswith("Launch request sent")
    running.append(localsend())
    assert launcher.launch("org.localsend.localsend_app").startswith("LocalSend is already open")
    assert len(started) == 1


def test_the_watch_names_an_app_busy_for_long_even_while_the_pc_is_in_use():
    watch = BusyWatch()
    alerts = []
    for minute in range(LONG_CHECKS):
        alerts += watch.feed({"localsend": 500.0}, idle_ms=100, now=minute * 60.0)   # at the keyboard
    assert len(alerts) == 1 and alerts[0].app == "localsend"
    assert "about 5 processor cores for 15 minutes" in alerts[0].message
    assert "while you weren't using the PC" not in alerts[0].message


def test_the_watch_names_an_app_everstead_opened_that_keeps_a_core_busy():
    watch = BusyWatch()
    news = [lg.Stuck("LocalSend", "org.localsend.localsend_app", 4, 100.0)]
    alerts = watch.feed_stuck(news, {"LocalSend"}, now=0)
    assert alerts[0].title == "LocalSend may be stuck"
    assert "If you can't see its window" in alerts[0].message
    assert watch.busy_alerts() == alerts
    watch.feed_stuck([], set(), now=60)                   # closed: the alert goes away
    assert watch.busy_alerts() == []


def test_read_desktop_file(tmp_path):
    f = tmp_path / "a.desktop"
    f.write_text("[Desktop Entry]\nExec=foo %U\nDBusActivatable=true\n[Desktop Action new]\nExec=bar\n")
    assert lg.read_desktop_file(f) == {"Exec": "foo %U", "DBusActivatable": "true"}
    assert lg.read_desktop_file(Path("/nonexistent")) == {}
