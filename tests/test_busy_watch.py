# SPDX-License-Identifier: GPL-3.0-or-later
"""Health: "What's making my PC work hard?" (Dec 20). The background app
watch, the processor temperature with context, and the distro-specific parts
(idle monitors per desktop). Pretend /proc and /sys trees only; no display."""

import os
import re
from pathlib import Path

import pytest

from horizon.busy_watch import (
    HELP_TOPIC,
    IDLE_MS,
    REPEAT_GAP_SECONDS,
    BusyWatch,
    busiest_lines,
)
from horizon.health import checks
from horizon.health.models import Status
from horizon.system import cpu_activity
from horizon.system import idle_time
from horizon.system.cpu_temperature import CpuTemperature, describe, read_cpu_temperature

IDLE = 120_000
ACTIVE = 2_000


# ----------------------------------------------------------------------
# Grouping processes by app (browser-cpu-watch's table, plus program paths)
# ----------------------------------------------------------------------


@pytest.mark.parametrize("comm, program, app", [
    ("chrome", "/opt/google/chrome/chrome", "Chrome"),
    ("chrome", "", "Chrome"),
    ("chrome", "/snap/chromium/3000/usr/lib/chromium-browser/chrome", "Chromium"),
    ("chromium", "/usr/lib/chromium/chromium", "Chromium"),
    ("brave", "/opt/brave.com/brave/brave", "Brave"),
    ("msedge", "/opt/microsoft/msedge/msedge", "Edge"),
    ("vivaldi-bin", "/opt/vivaldi/vivaldi-bin", "Vivaldi"),
    ("opera", "/usr/lib/x86_64-linux-gnu/opera/opera", "Opera"),
    ("firefox", "/usr/lib/firefox/firefox", "Firefox"),
    ("Isolated Web Co", "/snap/firefox/5000/usr/lib/firefox/firefox", "Firefox"),
    ("Web Content", "/app/lib/firefox/firefox", "Firefox"),                     # Flatpak
    ("Isolated Web Co", "/app/lib/librewolf/librewolf", "LibreWolf"),           # Flatpak
    ("librewolf", "/usr/share/librewolf/librewolf", "LibreWolf"),
    ("Web Content", "", "Firefox or LibreWolf"),                                 # as in the prototype
    ("blender", "/usr/bin/blender", "blender"),
    ("gnome-shell", "/usr/bin/gnome-shell", ""),                                 # the desktop itself
    ("cinnamon", "/usr/bin/cinnamon", ""),
    ("python3", "/opt/everstead/main.py", ""),                                    # Everstead
])
def test_processes_are_grouped_by_app(comm, program, app):
    assert cpu_activity.app_name(comm, program) == app


@pytest.mark.parametrize("comm, exe, app", [
    ("stress-ng-cpu", "/usr/bin/stress-ng", "stress-ng"),     # the 0.6.1 test: the worker
    ("stress-ng", "/usr/bin/stress-ng", "stress-ng"),
    ("update-manager", "/usr/bin/python3.12", "update-manager"),  # not a prefix: keep the name
    ("gnome-shell-cal", "/usr/bin/gnome-shell", "gnome-shell-cal"),  # never the desktop's name
    ("blender", "", "blender"),                                # program file not readable
])
def test_worker_processes_are_shown_under_their_app(comm, exe, app):
    assert cpu_activity.app_name(comm, "", exe) == app


def fake_proc(root: Path, processes: dict[int, tuple[str, str, int]], uid: int | None = None):
    """processes: pid -> (comm, program, CPU ticks)."""
    for pid, (comm, program, ticks) in processes.items():
        folder = root / str(pid)
        folder.mkdir(parents=True, exist_ok=True)
        fields = ["S"] + ["0"] * 10 + [str(ticks), "0"] + ["0"] * 30
        (folder / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
        (folder / "cmdline").write_bytes(program.encode() + b"\0--type=renderer\0")


def test_real_use_over_the_window_not_lifetime(tmp_path):
    proc = tmp_path / "proc"
    before = {1: ("chrome", "/opt/google/chrome/chrome", 50_000),          # busy all day yesterday
              2: ("chrome", "/opt/google/chrome/chrome", 100),
              3: ("Web Content", "/usr/lib/firefox/firefox", 10),
              4: ("gnome-shell", "/usr/bin/gnome-shell", 10)}
    fake_proc(proc, before)
    first = cpu_activity.read_times(proc)
    after = {1: ("chrome", "/opt/google/chrome/chrome", 50_000 + 1000),    # 10 s at one core
             2: ("chrome", "/opt/google/chrome/chrome", 100 + 1000),
             3: ("Web Content", "/usr/lib/firefox/firefox", 10 + 250),
             4: ("gnome-shell", "/usr/bin/gnome-shell", 10 + 900),
             5: ("chrome", "/opt/google/chrome/chrome", 9_999)}            # started in between
    fake_proc(proc, after)
    usage = cpu_activity.usage_by_app(first, cpu_activity.read_times(proc), 10.0, 100)
    assert usage == {"Chrome": pytest.approx(200.0), "Firefox": pytest.approx(25.0)}
    assert cpu_activity.describe_cores(usage["Chrome"]) == "about 2 processor cores"


def test_measure_waits_between_readings(tmp_path):
    proc = tmp_path / "proc"
    fake_proc(proc, {7: ("brave", "/opt/brave.com/brave/brave", 0)})
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        fake_proc(proc, {7: ("brave", "/opt/brave.com/brave/brave", 1500)})

    clock = iter([0.0, 10.0]).__next__
    usage = cpu_activity.measure(proc, 10.0, sleep, clock)
    assert slept == [10.0]
    assert usage["Brave"] == pytest.approx(1500 * 100 / (cpu_activity.ticks_per_second() * 10))


def test_only_the_users_own_processes(tmp_path):
    proc = tmp_path / "proc"
    fake_proc(proc, {1: ("chrome", "/opt/google/chrome/chrome", 5)})
    assert cpu_activity.read_times(proc, uid=os.getuid())
    assert cpu_activity.read_times(proc, uid=os.getuid() + 12345) == {}


@pytest.mark.parametrize("percent, words", [
    (10, "less than half a processor core"),
    (50, "about half a processor core"),
    (110, "about 1 processor core"),
    (150, "about 1½ processor cores"),
    (290, "about 3 processor cores"),
])
def test_cores_in_plain_words(percent, words):
    assert cpu_activity.describe_cores(percent) == words


def test_browsers_first_when_equally_busy():
    assert [a for a, _ in cpu_activity.ranked({"blender": 80, "Chrome": 80, "Firefox": 20})] == [
        "Chrome", "blender", "Firefox"]


# ----------------------------------------------------------------------
# The rules
# ----------------------------------------------------------------------


def run(watch, minutes, usage, idle=IDLE, start=0.0, temperature=None):
    alerts = []
    for minute in range(minutes):
        alerts += watch.feed(usage, idle, start + minute * 60, temperature)
    return alerts


def test_alerts_after_three_busy_minutes_while_idle():
    watch = BusyWatch()
    assert run(watch, 2, {"Chrome": 200}) == []
    alert = watch.feed({"Chrome": 200}, IDLE, 120)[0]
    assert alert.title == "Chrome is working hard in the background"
    assert alert.message.startswith(
        "Chrome has been using about 2 processor cores for 3 minutes while you weren't using the PC.")
    assert alert.browser and watch.alerting


def test_no_alert_while_the_person_is_using_the_pc():
    watch = BusyWatch()
    assert run(watch, 6, {"Chrome": 300}, idle=ACTIVE) == []
    # Two idle checks out of three are enough ("mostly idle").
    watch = BusyWatch()
    alerts = (watch.feed({"Chrome": 300}, IDLE, 0) + watch.feed({"Chrome": 300}, ACTIVE, 60)
              + watch.feed({"Chrome": 300}, IDLE, 120))
    assert len(alerts) == 1


def test_a_short_burst_or_a_light_app_says_nothing():
    watch = BusyWatch()
    assert run(watch, 2, {"Chrome": 300}) == [] and watch.feed({"Chrome": 20}, IDLE, 120) == []
    assert run(BusyWatch(), 10, {"Firefox": 140}) == []                # under 1½ cores (Normal)


def test_one_alert_per_episode_and_a_gap_before_the_next():
    # Dec 31: one alert while it stays busy, however long (was: again every 15 minutes).
    watch = BusyWatch()
    assert len(run(watch, 3, {"Chrome": 200})) == 1
    assert run(watch, 120, {"Chrome": 200}, start=180) == []               # still busy: nothing new
    run(watch, 5, {}, start=7400)                                           # calm for 5 checks: ended
    later = run(watch, 3, {"Chrome": 200}, start=REPEAT_GAP_SECONDS + 7800)
    assert len(later) == 1


def test_the_alert_clears_when_the_app_calms_down():
    watch = BusyWatch()
    run(watch, 3, {"Chrome": 200})
    assert watch.alerting
    watch.feed({"Chrome": 5}, IDLE, 200)
    assert not watch.alerting and watch.busy_alerts() == []


@pytest.mark.parametrize("sensitivity, usage, minutes, alerts", [
    ("low", 180, 10, 0), ("low", 220, 4, 0), ("low", 220, 5, 1),
    ("normal", 160, 3, 1),
    ("high", 110, 3, 1), ("high", 90, 10, 0),
    ("off", 400, 10, 0),
])
def test_sensitivity(sensitivity, usage, minutes, alerts):
    watch = BusyWatch(sensitivity)
    assert len(run(watch, minutes, {"Brave": usage})) == alerts


def test_unknown_idle_still_alerts_but_does_not_claim_it():
    watch = BusyWatch()
    alert = run(watch, 3, {"blender": 300}, idle=None)[0]
    assert alert.message == "blender has been using about 3 processor cores for 3 minutes."
    assert alert.title == "blender is keeping your processor busy" and not alert.browser


def hot(celsius=88.0, safe=95.0):
    return CpuTemperature(celsius, safe, "Tctl")


def test_temperature_warns_only_when_it_stays_hot_while_idle():
    watch = BusyWatch()
    assert run(watch, 5, {}, idle=ACTIVE, temperature=hot()) == []        # busy person: fine
    assert run(watch, 2, {}, temperature=hot(), start=600) == []
    alert = watch.feed({"Chrome": 290}, IDLE, 720, hot())[0]
    assert alert.kind == "hot" and alert.app == "Chrome" and alert.browser
    assert alert.message == ("Your processor has been at about 88 °C for 3 minutes while you weren't "
                             "using the PC (safe up to 95 °C). Chrome is keeping it busy, using about "
                             "3 processor cores.")


def test_hot_with_nothing_busy_points_at_the_cooling():
    alert = run(BusyWatch(), 3, {"blender": 10}, temperature=hot())[0]
    assert alert.app == "" and "air vents" in alert.message


def test_a_normal_temperature_never_warns():
    assert run(BusyWatch(), 10, {}, temperature=hot(82.0)) == []           # a Ryzen at 82 °C is normal


# ----------------------------------------------------------------------
# The processor's temperature, from the right sensor
# ----------------------------------------------------------------------


def chip(sys_dir: Path, number: int, name: str, sensors: list[tuple[str, int, int | None, int | None]]):
    """sensors: (label, millidegrees, crit, max)."""
    folder = sys_dir / "class" / "hwmon" / f"hwmon{number}"
    folder.mkdir(parents=True)
    (folder / "name").write_text(name + "\n")
    for index, (label, value, crit, high) in enumerate(sensors, 1):
        (folder / f"temp{index}_input").write_text(f"{value}\n")
        if label:
            (folder / f"temp{index}_label").write_text(label + "\n")
        if crit is not None:
            (folder / f"temp{index}_crit").write_text(f"{crit}\n")
        if high is not None:
            (folder / f"temp{index}_max").write_text(f"{high}\n")


def test_ryzen_uses_tctl_not_the_hottest_chiplet(tmp_path):                 # as on a real PC
    chip(tmp_path, 0, "nvme", [("Composite", 41000, 84800, 81800)])
    chip(tmp_path, 1, "amdgpu", [("edge", 45000, 100000, None)])
    chip(tmp_path, 2, "k10temp", [("Tctl", 82000, None, None), ("Tccd1", 86000, None, None),
                                  ("Tccd2", 79000, None, None)])
    reading = read_cpu_temperature(tmp_path)
    assert (reading.celsius, reading.safe_up_to, reading.sensor) == (82.0, 95.0, "Tctl")
    assert describe(reading) == "82 °C, normal for this processor (safe up to 95 °C)"


def test_older_ryzen_prefers_tdie(tmp_path):
    chip(tmp_path, 0, "k10temp", [("Tctl", 90000, None, None), ("Tdie", 70000, None, None)])
    assert read_cpu_temperature(tmp_path).celsius == 70.0


def test_intel_uses_package_and_its_own_limit_never_the_limit_as_reading(tmp_path):
    chip(tmp_path, 3, "coretemp", [("Package id 0", 78000, 100000, 80000), ("Core 0", 81000, 100000, 80000)])
    reading = read_cpu_temperature(tmp_path)
    assert (reading.celsius, reading.safe_up_to) == (78.0, 100.0)
    assert describe(reading) == "78 °C, normal for this processor (safe up to 100 °C)"


def test_arm_board_and_no_sensor(tmp_path):
    chip(tmp_path, 0, "cpu_thermal", [("", 61000, 85000, None)])
    assert read_cpu_temperature(tmp_path).safe_up_to == 85.0
    assert read_cpu_temperature(tmp_path / "nothing") is None


@pytest.mark.parametrize("celsius, words", [
    (78, "78 °C, normal for this processor (safe up to 95 °C)"),
    (88, "88 °C, warm but within this processor's limits (safe up to 95 °C)"),
    (96, "96 °C, at this processor's limit (95 °C)"),
])
def test_temperature_words(celsius, words):
    assert describe(CpuTemperature(celsius, 95.0, "Tctl")) == words


# ----------------------------------------------------------------------
# Health cards
# ----------------------------------------------------------------------


def test_temperature_card_shows_context_and_stays_calm(tmp_path):
    chip(tmp_path, 0, "k10temp", [("Tctl", 82000, None, None), ("Tccd1", 89000, None, None)])
    ctx = checks.HealthContext(sys_dir=tmp_path, busy_watch=BusyWatch())
    result = checks.check_temperatures(ctx)
    assert result.status is Status.OK                                       # was "running hot" (89 °C Tccd)
    assert result.summary == "Processor: 82 °C, normal for this processor (safe up to 95 °C)."
    assert "Processor: 82 °C, normal for this processor (safe up to 95 °C) (Tctl sensor)" in result.details


def test_temperature_card_with_the_watch_warning(tmp_path):
    chip(tmp_path, 0, "k10temp", [("Tctl", 88000, None, None)])
    watch = BusyWatch()
    run(watch, 3, {"Chrome": 250}, temperature=hot())
    result = checks.check_temperatures(checks.HealthContext(sys_dir=tmp_path, busy_watch=watch))
    assert result.status is Status.ATTENTION and "Chrome is keeping it busy" in result.summary
    assert result.page == "help:" + HELP_TOPIC


def test_at_the_limit_is_a_problem(tmp_path):
    chip(tmp_path, 0, "coretemp", [("Package id 0", 101000, 100000, 80000)])
    result = checks.check_temperatures(checks.HealthContext(sys_dir=tmp_path))
    assert result.status is Status.PROBLEM and result.summary.startswith("Your processor is too hot: 101 °C")


def test_busy_apps_card():
    assert checks.assess_busy_apps(None) is None                            # no watch: hidden
    watch = BusyWatch()
    watch.feed({"Chrome": 20, "blender": 5}, IDLE, 0)
    calm = checks.assess_busy_apps(watch)
    assert calm.status is Status.OK and calm.title == "What's making my PC work hard?"
    # 0.6.54 (Dec 31): never "nothing is keeping it busy" while the details name
    # a busy app; says when it alerts, and links to Settings → Health.
    assert calm.summary == ("Nothing is working your PC hard right now. "
                            "Everstead alerts you when an app stays busy while you're away from the PC, "
                            "or for 15 minutes in a row while you're using it. "
                            "To change when it alerts, go to Settings → Health.")
    assert "Nothing is keeping" not in calm.summary and calm.page == "settings:health"
    assert "Chrome: less than half a processor core" in calm.details and "blender" not in calm.details
    run(watch, 3, {"Chrome": 200}, start=60)
    busy = checks.assess_busy_apps(watch)
    assert busy.status is Status.ATTENTION and busy.summary.startswith("Chrome has been using about 2")
    assert busy.page == "help:Finding a busy browser tab"
    watch.set_sensitivity("off")
    off = checks.assess_busy_apps(watch)
    assert off.status is Status.OK and "Settings → Health" in off.summary and off.page == "settings:health"


def test_busy_apps_card_with_nothing_busy():
    watch = BusyWatch()
    watch.feed({"Chrome": 3}, IDLE, 0)
    calm = checks.assess_busy_apps(watch)
    assert calm.summary.startswith("Nothing is working your PC hard right now. Everstead alerts you")
    assert calm.details == "No app was busy in the last check."


@pytest.mark.parametrize("sensitivity, percent, named", [
    ("normal", 149, False), ("normal", 150, True),      # 1½ cores
    ("low", 199, False), ("low", 200, True),            # 2 cores
    ("high", 99, False), ("high", 100, True),           # 1 core
])
def test_busy_apps_card_names_only_a_really_busy_app(sensitivity, percent, named):
    # 0.6.54: a hand test showed "Busiest right now: editors_helper, using less than half
    # a processor core", which would worry a newcomer. Small users stay in Show details.
    watch = BusyWatch()
    watch.set_sensitivity(sensitivity)
    watch.feed({"editors_helper": percent}, IDLE, 0)
    card = checks.assess_busy_apps(watch)
    assert card.status is Status.OK
    assert card.summary.startswith("Busiest right now: editors_helper") is named
    assert card.summary.startswith("Nothing is working your PC hard right now.") is not named
    assert "editors_helper" in card.details                          # always in Show details


def test_busy_apps_card_while_off_names_no_app():
    watch = BusyWatch()
    watch.feed({"Chrome": 160}, IDLE, 0)
    watch.set_sensitivity("off")
    card = checks.assess_busy_apps(watch)
    assert "turn it on in Settings → Health" in card.summary and "Chrome" not in card.summary


def test_settings_health_says_what_the_card_says():
    # 0.6.54: Settings said "for several minutes while you're not using the PC".
    from horizon.busy_watch import LONG_CHECKS
    qml = (Path(__file__).resolve().parents[1] / "qml" / "SettingsPage.qml").read_text(encoding="utf-8")
    start = qml.index('text: "Background app watch:')
    text = "".join(re.findall(r'"([^"]*)"', qml[start:qml.index("\n\n", start)]))
    assert ("stays busy while you're away from the PC, or for "
            f"{LONG_CHECKS} minutes in a row while you're using it.") in text
    watch = BusyWatch()
    watch.feed({}, IDLE, 0)
    assert ("stays busy while you're away from the PC, or for "
            f"{LONG_CHECKS} minutes in a row while you're using it.") in checks.assess_busy_apps(watch).summary


def test_busy_apps_card_without_idle_time():
    watch = BusyWatch()
    watch.feed({"Chrome": 3}, None, 0)
    calm = checks.assess_busy_apps(watch)
    assert "away from the PC" not in calm.summary and "stays busy for several minutes" in calm.summary


def test_busy_apps_is_a_health_check():
    assert "busy_apps" in [spec.id for spec in checks.CHECKS]


def test_busiest_lines():
    assert busiest_lines({"Chrome": 210, "Firefox": 110, "x": 3}) == [
        "Chrome: about 2 processor cores", "Firefox: about 1 processor core"]


def test_help_topics_exist():
    from horizon.assistant.assistant import load_help_topics

    titles = {topic["title"] for topic in load_help_topics()}
    assert {HELP_TOPIC, "Your processor's temperature"} <= titles
    tab = next(t for t in load_help_topics() if t["title"] == HELP_TOPIC)
    assert "Shift and Esc" in tab["details"] and "about:processes" in tab["details"]


# ----------------------------------------------------------------------
# Idle monitors per desktop (CLAUDE.md principle 6)
# ----------------------------------------------------------------------

DESKTOPS = {
    "Zorin OS 18": "zorin:GNOME",
    "Ubuntu 24.04": "ubuntu:GNOME",
    "Linux Mint 22 (Cinnamon)": "X-Cinnamon",
    "Pop!_OS 22.04": "pop:GNOME",
    "Pop!_OS 24.04 (COSMIC)": "COSMIC",
}


@pytest.mark.parametrize("system, expected", [
    ("Zorin OS 18", ["GNOME"]),
    ("Ubuntu 24.04", ["GNOME"]),
    ("Linux Mint 22 (Cinnamon)", ["Cinnamon", "GNOME"]),
    ("Pop!_OS 22.04", ["GNOME"]),
    ("Pop!_OS 24.04 (COSMIC)", []),
])
def test_idle_monitor_per_desktop(system, expected):
    sources = idle_time.sources_for({"XDG_CURRENT_DESKTOP": DESKTOPS[system]})
    assert [s.desktop for s in sources] == expected


def test_idle_time_remembers_what_works_and_copes_without():
    calls = []

    def call(source, timeout):
        calls.append(source.desktop)
        if source is idle_time.MUFFIN:
            raise RuntimeError("no such service")
        return 45_000

    idle = idle_time.IdleTime({"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, call)
    assert idle.idle_ms() == 45_000 and calls == ["Cinnamon", "GNOME"]
    assert idle.idle_ms() == 45_000 and calls[2:] == ["GNOME"]               # the working one first
    nothing = idle_time.IdleTime({"XDG_CURRENT_DESKTOP": "COSMIC"}, call)
    assert not nothing.supported and nothing.idle_ms() is None


# ----------------------------------------------------------------------
# The service (Qt, no display)
# ----------------------------------------------------------------------


@pytest.fixture
def qt_app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


class Pool:
    """Runs the background job straight away."""

    def start(self, task):
        task.run()


def test_service_alerts_once_and_remembers_the_setting(qt_app, tmp_path):
    from PySide6.QtCore import QSettings

    from horizon.busy_watch_service import SETTINGS_KEY, BusyWatchService

    settings = QSettings(str(tmp_path / "s.conf"), QSettings.Format.IniFormat)
    times = iter(range(0, 6000, 60))
    service = BusyWatchService(settings=settings, pool=Pool(), clock=lambda: next(times),
                               measure=lambda: ({"Chrome": 220}, IDLE, None))
    raised, changed = [], []
    service.alertRaised.connect(lambda *a: raised.append(a))
    service.changed.connect(lambda: changed.append(1))
    for _ in range(4):
        service.check()
        qt_app.processEvents()
    assert len(raised) == 1 and raised[0][2] == HELP_TOPIC
    assert raised[0][1].startswith("Chrome has been using about 2 processor cores for 3 minutes")
    assert service.alerting and changed
    service.setSensitivity("off")
    assert settings.value(SETTINGS_KEY) == "off" and not service.alerting
    service.check()
    qt_app.processEvents()
    assert len(raised) == 1
    again = BusyWatchService(settings=settings, pool=Pool(), measure=lambda: ({}, None, None))
    assert again.sensitivity == "off"
    service.setSensitivity("nonsense")
    assert service.sensitivity == "off"


def test_a_failed_measurement_is_skipped(qt_app, tmp_path):
    from PySide6.QtCore import QSettings

    from horizon.busy_watch_service import BusyWatchService

    def broken():
        raise OSError("no /proc")

    service = BusyWatchService(settings=QSettings(str(tmp_path / "s.conf"), QSettings.Format.IniFormat),
                               pool=Pool(), measure=broken)
    service.check()
    qt_app.processEvents()
    assert not service.alerting
    service.check()                                    # not stuck "running"
    qt_app.processEvents()


def test_tray_dot_follows_the_watch(qt_app, tmp_path):
    from PySide6.QtCore import QObject, Property, QSettings, Signal

    from horizon.tray_service import TrayService

    class Busy(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.value = False

        def _get(self):
            return self.value

        alerting = Property(bool, _get, notify=changed)

    busy = Busy()
    service = TrayService(available=False, busy=busy,
                          settings=QSettings(str(tmp_path / "t.conf"), QSettings.Format.IniFormat))
    assert not service.attention
    busy.value = True
    busy.changed.emit()
    assert service.attention
    assert service.desktopMessage("t", "m") is False                  # no tray here: nothing shown


# ----------------------------------------------------------------------
# Clicking the alert opens Health (the 0.6.1 test, step 9 and 10)
# ----------------------------------------------------------------------

def _busy_object(value):
    from PySide6.QtCore import QObject, Property, Signal

    class Busy(QObject):
        changed = Signal()

        def __init__(self):
            super().__init__()
            self.value = value

        def _get(self):
            return self.value

        alerting = Property(bool, _get, notify=changed)

    return Busy()


def _fake_tray():
    from PySide6.QtCore import QObject, Signal

    class FakeTray(QObject):
        activated = Signal(object)
        messageClicked = Signal()

        def __init__(self):
            super().__init__()
            self.messages = []

        def setContextMenu(self, menu): self.menu = menu
        def setIcon(self, icon): self.icon = icon
        def setToolTip(self, tip): self.tip = tip
        def show(self): pass
        def hide(self): pass
        def showMessage(self, *args): self.messages.append(args)

    return FakeTray()


def _keep_menu(monkeypatch):
    from horizon.tray_service import TrayService

    # The real menu and icon pictures need a GUI application; these tests don't have one.
    monkeypatch.setattr(TrayService, "_build_menu", lambda self: None)
    monkeypatch.setattr(TrayService, "_update_icon", lambda self: None)


class FakeNotifier:
    def __init__(self, app_name, icon, on_click, available=True):
        self.app_name, self.icon, self.on_click = app_name, icon, on_click
        self.available = available
        self.sent = []

        self.updates, self.closed = [], []

    def notify(self, title, body, action_label, timeout_ms=15000, key=""):
        self.sent.append((title, body, action_label))
        return True

    def update(self, key, title, body, action_label):
        self.updates.append((key, title, body))
        return False

    def close(self, key):
        self.closed.append(key)


def _tray_service(tmp_path, busy, notifiers, available=False, tray_factory=None, notifier_available=True):
    from PySide6.QtCore import QSettings

    from horizon.tray_service import TrayService

    def factory(*args):
        notifiers.append(FakeNotifier(*args, available=notifier_available))
        return notifiers[-1]

    service = TrayService(available=available, busy=busy, tray_factory=tray_factory,
                          notifier_factory=factory,
                          settings=QSettings(str(tmp_path / "t.conf"), QSettings.Format.IniFormat))
    opened = []
    service.openRequested.connect(opened.append)
    return service, opened


def test_clicking_the_desktop_notification_opens_health(qt_app, tmp_path):
    import threading

    from horizon import brand

    notifiers = []
    service, opened = _tray_service(tmp_path, _busy_object(True), notifiers)
    notifier = notifiers[0]
    assert (notifier.app_name, notifier.icon) == (brand.NAME, brand.APP_ID)
    assert service.desktopMessage("Chrome is working hard", "msg") is True   # no Everstead window focused
    assert notifier.sent == [("Chrome is working hard", "msg", "Open Health")]
    # The click arrives on the notifier's own thread.
    worker = threading.Thread(target=notifier.on_click, args=(7,))
    worker.start()
    worker.join()
    qt_app.processEvents()
    assert opened == ["health"]


def test_notification_click_opens_health_even_after_the_dot_clears(qt_app, tmp_path):
    busy = _busy_object(True)
    notifiers = []
    service, opened = _tray_service(tmp_path, busy, notifiers)
    busy.value = False
    busy.changed.emit()
    assert not service.attention
    notifiers[0].on_click(1)
    qt_app.processEvents()
    assert opened == ["health"]


def test_without_the_notification_service_the_tray_message_is_used(qt_app, tmp_path, monkeypatch):
    _keep_menu(monkeypatch)
    trays = []

    def tray_factory():
        trays.append(_fake_tray())
        return trays[-1]

    notifiers = []
    service, opened = _tray_service(tmp_path, _busy_object(True), notifiers, available=True,
                                    tray_factory=tray_factory, notifier_available=False)
    assert service.desktopMessage("t", "m") is True
    assert len(trays[0].messages) == 1 and notifiers[0].sent == []
    trays[0].messageClicked.emit()
    assert opened == ["health"]


def test_tray_click_opens_health_while_the_red_dot_shows(qt_app, tmp_path, monkeypatch):
    _keep_menu(monkeypatch)
    from PySide6.QtWidgets import QSystemTrayIcon

    trays = []

    def tray_factory():
        trays.append(_fake_tray())
        return trays[-1]

    busy = _busy_object(True)
    notifiers = []
    service, opened = _tray_service(tmp_path, busy, notifiers, available=True, tray_factory=tray_factory)
    busy.changed.emit()
    assert service.attention                      # the red dot
    trays[0].activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    assert opened == ["health"]
    busy.value = False
    busy.changed.emit()
    trays[0].activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    assert opened == ["health", ""]               # no dot: Everstead as it was


# The D-Bus side, with a pretend session bus.

class FakeBus:
    def __init__(self, signals=(), fail_notify=False):
        from horizon.system import desktop_notify

        self.mod = desktop_notify
        self.sent = []
        self.signals = list(signals)
        self.fail_notify = fail_notify
        self.closed = False
        self.next_id = 41

    def send_and_get_reply(self, message, timeout=None):
        from jeepney import HeaderFields

        self.sent.append(message)
        if message.header.fields.get(HeaderFields.member) == "Notify":
            if self.fail_notify:
                raise ConnectionError("no service")
            self.next_id += 1
            return type("Reply", (), {"body": (self.next_id,)})()
        return type("Reply", (), {"body": ()})()

    def filter(self, rule):
        import contextlib

        return contextlib.nullcontext(object())

    def recv_until_filtered(self, _queue, timeout=None):
        import time

        notified = any(m.header.fields.get(3) == "Notify" for m in self.sent)
        if notified and self.signals:
            return self.signals.pop(0)
        time.sleep(0.01)
        raise TimeoutError

    def close(self):
        self.closed = True


def _signal(member, signature, body):
    from jeepney import DBusAddress, new_signal

    from horizon.system import desktop_notify as dn

    return new_signal(DBusAddress(dn.PATH, interface=dn.INTERFACE), member, signature, body)


def _wait_for(condition, seconds=3.0):
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_notifier_sends_a_default_action_and_reports_only_its_own_clicks():
    from jeepney import HeaderFields

    from horizon.system.desktop_notify import DesktopNotifier

    bus = FakeBus(signals=[
        _signal("ActionInvoked", "us", (99, "default")),        # another app's notification
        _signal("ActionInvoked", "us", (42, "default")),        # ours
        _signal("ActionInvoked", "us", (42, "default")),        # a repeat: already handled
    ])
    clicks = []
    notifier = DesktopNotifier("Everstead", "com.honeyhenhomestead.Everstead", clicks.append,
                               connect=lambda: bus)
    try:
        assert notifier.wait_ready() and notifier.available
        assert notifier.notify("Title", "Body", "Open Health")
        assert _wait_for(lambda: clicks == [42])
        assert not _wait_for(lambda: len(clicks) > 1, 0.3)
    finally:
        notifier.stop()
    notify = [m for m in bus.sent if m.header.fields.get(HeaderFields.member) == "Notify"][0]
    app, replaces, icon, title, body, actions, hints, timeout = notify.body
    assert (app, title, body) == ("Everstead", "Title", "Body")
    assert actions == ["default", "Open Health"]                 # what Qt left out
    assert hints["desktop-entry"] == ("s", "com.honeyhenhomestead.Everstead")
    assert bus.closed


def test_closed_notification_is_forgotten_and_missing_service_is_reported():
    from horizon.system.desktop_notify import DesktopNotifier

    bus = FakeBus(signals=[_signal("NotificationClosed", "uu", (42, 2)),
                           _signal("ActionInvoked", "us", (42, "default"))])
    clicks = []
    notifier = DesktopNotifier("E", "i", clicks.append, connect=lambda: bus)
    notifier.notify("t", "b", "Open Health")
    assert not _wait_for(lambda: clicks, 0.4)
    notifier.stop()

    def no_bus():
        raise OSError("no session bus")

    broken = DesktopNotifier("E", "i", clicks.append, connect=no_bus)
    assert broken.wait_ready()
    assert not broken.available
    assert broken.notify("t", "b", "Open Health") is False

    dead = FakeBus(fail_notify=True)
    notifier = DesktopNotifier("E", "i", clicks.append, connect=lambda: dead)
    notifier.notify("t", "b", "Open Health")
    assert _wait_for(lambda: not notifier.available)
    notifier.stop()


def test_desktop_notify_uses_only_the_local_bus():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "horizon/system/desktop_notify.py").read_text()
    for word in ("subprocess", "import socket", "urllib", "requests", "QNetwork", "os.system"):
        assert word not in source


def test_stress_ng_workers_are_counted_as_stress_ng(tmp_path):
    proc = tmp_path / "proc"
    fake_proc(proc, {10: ("stress-ng", "stress-ng", 0), 11: ("stress-ng-cpu", "stress-ng-cpu [run]", 0),
                     12: ("stress-ng-cpu", "stress-ng-cpu [run]", 0)})
    for pid in (10, 11, 12):
        (proc / str(pid) / "exe").symlink_to("/usr/bin/stress-ng")
    before = cpu_activity.read_times(proc)
    fake_proc(proc, {10: ("stress-ng", "stress-ng", 0), 11: ("stress-ng-cpu", "stress-ng-cpu [run]", 1000),
                     12: ("stress-ng-cpu", "stress-ng-cpu [run]", 1000)})
    usage = cpu_activity.usage_by_app(before, cpu_activity.read_times(proc), 10, 100)
    assert usage == {"stress-ng": 200}


def test_open_everstead_in_the_tray_menu_follows_the_dot(qt_app, tmp_path):
    busy = _busy_object(True)
    service, opened = _tray_service(tmp_path, busy, [])
    service.leftClicked()                         # the menu's "Open Everstead" calls this
    busy.value = False                            # the alert ended, but no signal yet
    service.leftClicked()
    assert opened == ["health", ""]
    import inspect

    from horizon.tray_service import TrayService

    assert '("Open Everstead", lambda: self.leftClicked(' in inspect.getsource(TrayService._build_menu)


def test_every_tray_click_opens_health_during_an_alert_and_says_so(qt_app, tmp_path, monkeypatch, capsys):
    """the 0.6.1 retest: a single left-click reached Everstead but stayed on
    Settings. Every activation except the right-click menu now opens Health,
    and each path writes one line to the journal."""
    from PySide6.QtWidgets import QSystemTrayIcon

    _keep_menu(monkeypatch)
    from horizon import tray_service

    monkeypatch.setattr(tray_service, "_log_times", [])   # a fresh hourly allowance
    trays = []

    def tray_factory():
        trays.append(_fake_tray())
        return trays[-1]

    reasons = QSystemTrayIcon.ActivationReason
    service, opened = _tray_service(tmp_path, _busy_object(True), [], available=True, tray_factory=tray_factory)
    for reason in (reasons.Trigger, reasons.DoubleClick, reasons.MiddleClick, reasons.Unknown):
        trays[0].activated.emit(reason)
    trays[0].activated.emit(reasons.Context)               # the desktop shows the menu instead
    assert opened == ["health"] * 4
    log = capsys.readouterr().err
    assert "Everstead tray: click (Trigger), alert on: health" in log
    assert "Everstead tray: right-click (Context): menu" in log
    service.leftClicked("started again")
    service.notificationClicked()
    log = capsys.readouterr().err
    assert "started again, alert on: health" in log
    assert "notification click: health" in log
    assert opened[-2:] == ["health", "health"]


def test_starting_everstead_again_counts_as_a_tray_click():
    from pathlib import Path

    main = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    assert 'raiseRequested.connect(lambda: horizon_tray.leftClicked("started again"))' in main


def test_tray_log_lines_are_short_and_capped(capsys, monkeypatch):
    from horizon import tray_service

    monkeypatch.setattr(tray_service, "_log_times", [])
    now = [1000.0]
    printed = [tray_service.log("click (Trigger), alert on: health", clock=lambda: now[0])
               for _ in range(tray_service.LOG_LIMIT_PER_HOUR + 5)]
    assert printed.count(True) == tray_service.LOG_LIMIT_PER_HOUR      # the rest are dropped
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == tray_service.LOG_LIMIT_PER_HOUR and all(len(l) < 80 for l in lines)
    now[0] += 3601                                                     # an hour later: logs again
    assert tray_service.log("menu, alert off: window", clock=lambda: now[0])
