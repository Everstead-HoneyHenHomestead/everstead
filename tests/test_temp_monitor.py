# SPDX-License-Identifier: GPL-3.0-or-later
"""The header thermometer and tray colour (Dec 20): levels relative to the
processor's own limit, the laptop fallback, polling off the GUI thread. No display."""

from pathlib import Path

import pytest

from horizon.system import cpu_temperature
from horizon.system.cpu_temperature import CpuTemperature, read_cpu_temperature
from horizon.temp_monitor import LEVEL_COLOURS, TempMonitor


@pytest.fixture
def qt_app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


class Pool:
    def start(self, task):
        task.run()


@pytest.mark.parametrize("celsius, safe, level", [
    (52, 95, "ok"), (82, 95, "ok"),             # a Ryzen near idle: normal, not red
    (85, 95, "warm"), (94, 95, "warm"), (95, 95, "hot"),
    (78, 100, "ok"), (91, 100, "warm"), (100, 100, "hot"),   # Intel, its own limit
])
def test_levels_follow_the_processors_own_limit(celsius, safe, level):
    assert CpuTemperature(celsius, safe, "x").level == level


def test_level_constants_are_in_one_place():
    assert cpu_temperature.WARM_MARGIN_C == 10.0
    assert cpu_temperature.LEVEL_WORDS == {"ok": "Normal", "warm": "Warm", "hot": "Hot"}
    assert set(LEVEL_COLOURS) == {"ok", "warm", "hot"}


def zone(sys_dir: Path, number: int, kind: str, millidegrees: int, critical: int | None = None):
    folder = sys_dir / "class" / "thermal" / f"thermal_zone{number}"
    folder.mkdir(parents=True)
    (folder / "type").write_text(kind + "\n")
    (folder / "temp").write_text(f"{millidegrees}\n")
    if critical is not None:
        (folder / "trip_point_0_type").write_text("passive\n")
        (folder / "trip_point_0_temp").write_text("80000\n")
        (folder / "trip_point_1_type").write_text("critical\n")
        (folder / "trip_point_1_temp").write_text(f"{critical}\n")


def test_laptop_without_a_sensor_chip_uses_the_processor_zone(tmp_path):
    zone(tmp_path, 0, "acpitz", 99000, 110000)                # the motherboard: never used
    zone(tmp_path, 1, "x86_pkg_temp", 57000, 100000)
    reading = read_cpu_temperature(tmp_path)
    assert (reading.celsius, reading.safe_up_to, reading.sensor) == (57.0, 100.0, "x86_pkg_temp")


def test_only_a_motherboard_zone_means_no_reading(tmp_path):
    zone(tmp_path, 0, "acpitz", 45000)
    assert read_cpu_temperature(tmp_path) is None


def test_the_sensor_chip_wins_over_the_zone(tmp_path):
    chip = tmp_path / "class" / "hwmon" / "hwmon0"
    chip.mkdir(parents=True)
    (chip / "name").write_text("k10temp\n")
    (chip / "temp1_input").write_text("61000\n")
    (chip / "temp1_label").write_text("Tctl\n")
    zone(tmp_path, 0, "x86_pkg_temp", 99000)
    assert read_cpu_temperature(tmp_path).celsius == 61.0


def test_monitor_properties_and_one_pulse_on_becoming_hot(qt_app):
    readings = iter([CpuTemperature(52.4, 95, "Tctl"), CpuTemperature(96, 95, "Tctl"),
                     CpuTemperature(97, 95, "Tctl"), CpuTemperature(70, 95, "Tctl"),
                     CpuTemperature(96, 95, "Tctl"), None])
    monitor = TempMonitor(read=lambda: next(readings), pool=Pool())
    pulses = []
    monitor.enteredHot.connect(lambda: pulses.append(1))

    def poll():
        monitor.poll()
        qt_app.processEvents()

    assert not monitor.available and monitor.tooltip == ""
    poll()
    assert monitor.available and monitor.level == "ok" and monitor.temp == pytest.approx(52.4)
    assert monitor.tooltip == "CPU 52 °C – Normal (safe up to 95 °C)"
    assert monitor.colour == LEVEL_COLOURS["ok"]
    poll()
    assert monitor.level == "hot" and pulses == [1] and monitor.tooltip.startswith("CPU 96 °C – Hot")
    poll()
    assert pulses == [1]                                       # still hot: no second pulse
    poll()
    poll()
    assert pulses == [1, 1]                                    # hot again after cooling down
    poll()
    assert not monitor.available                               # sensor gone: icon hidden


def test_a_failing_sensor_hides_the_icon(qt_app):
    def broken():
        raise OSError("gone")

    monitor = TempMonitor(read=broken, pool=Pool())
    monitor.poll()
    qt_app.processEvents()
    assert not monitor.available
    monitor.stop()
    monitor.poll()                                             # stopped: nothing runs


def test_tray_icon_colour_and_tooltip_follow_the_temperature(qt_app, tmp_path):
    from PySide6.QtCore import QSettings

    from horizon.tray_service import TrayService

    readings = iter([CpuTemperature(52, 95, "Tctl"), CpuTemperature(88, 95, "Tctl"),
                     CpuTemperature(96, 95, "Tctl")])
    monitor = TempMonitor(read=lambda: next(readings), pool=Pool())
    tray = TrayService(available=False, temperature=monitor,
                       settings=QSettings(str(tmp_path / "t.conf"), QSettings.Format.IniFormat))
    panel, tip = tray.icon_colour_and_tip()
    assert tip == "Everstead"                                   # no reading yet
    monitor.poll()
    qt_app.processEvents()
    colour, tip = tray.icon_colour_and_tip()
    assert colour == panel and colour != LEVEL_COLOURS["ok"]     # normal: the panel's own colour
    assert tip == "Everstead\nCPU 52 °C – Normal (safe up to 95 °C)"
    monitor.poll()
    qt_app.processEvents()
    colour, tip = tray.icon_colour_and_tip()
    assert colour == LEVEL_COLOURS["warm"]
    assert tip == "Everstead\nCPU 88 °C – Warm (safe up to 95 °C)"
    monitor.poll()
    qt_app.processEvents()
    assert tray.icon_colour_and_tip()[0] == LEVEL_COLOURS["hot"]
