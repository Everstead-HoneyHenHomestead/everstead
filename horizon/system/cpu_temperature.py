# SPDX-License-Identifier: GPL-3.0-or-later
"""The processor's temperature, from the right sensor, with what's normal for it
(Health, Dec 20).

Why this needs care: a processor chip offers several readings, and some of them
are limits, not temperatures. Showing a limit ("high", "crit") as the
temperature, or the hottest of a dozen readings, makes a healthy PC look like
it's overheating.

- AMD (k10temp, zenpower): "Tdie" is the real die temperature where it exists;
  otherwise "Tctl" (on most Ryzen processors the same thing; on a few older
  ones it reads up to 20 °C high on purpose, for fan control, so Tdie wins).
  AMD's chips offer no limit through the kernel; Ryzen processors are designed
  to run up to 95 °C under load, so that's the "safe up to" figure.
- Intel (coretemp): "Package id 0" (the whole processor). Its own "crit" is the
  processor's maximum (TjMax), used as "safe up to", never as the reading.
- Others (e.g. "cpu_thermal" on ARM boards): the first reading, and its own
  "crit" limit if it has one.
- No such chip (some laptops): the kernel's thermal zones, but only the ones
  that are the processor ("x86_pkg_temp", "cpu-thermal", …), never the
  motherboard's "acpitz", with the zone's own "critical" trip point as limit.

These come from the kernel (/sys/class/hwmon), the same on every distro.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# ----------------------------------------------------------------------
# Levels (easy to change). Relative to each processor's own limit, so an AMD
# Ryzen at 82 °C (normal for it) isn't shown as hot (Dec 20).
#   ok:   more than WARM_MARGIN_C below the limit   (green)
#   warm: within WARM_MARGIN_C of the limit         (yellow)
#   hot:  at or above the limit                     (red)
# ----------------------------------------------------------------------
AMD_SAFE_C = 95.0
DEFAULT_SAFE_C = 95.0
WARM_MARGIN_C = 10.0
OK, WARM, HOT = "ok", "warm", "hot"
LEVEL_WORDS = {OK: "Normal", WARM: "Warm", HOT: "Hot"}
THERMAL_ZONE_TYPES = ("x86_pkg_temp", "cpu-thermal", "cpu_thermal", "soc_thermal", "cpu0-thermal")

AMD_CHIPS = ("k10temp", "zenpower")
INTEL_CHIPS = ("coretemp",)
OTHER_CHIPS = ("cpu_thermal", "soc_thermal")


@dataclass(frozen=True)
class CpuTemperature:
    celsius: float
    safe_up_to: float
    sensor: str               # "Tctl", "Package id 0", … (for "Show details")

    @property
    def hot(self) -> bool:
        """Within 10 °C of the safe limit."""
        return self.celsius >= self.safe_up_to - WARM_MARGIN_C

    @property
    def too_hot(self) -> bool:
        return self.celsius >= self.safe_up_to

    @property
    def level(self) -> str:
        """"ok", "warm" or "hot" (see the constants above)."""
        if self.too_hot:
            return HOT
        return WARM if self.hot else OK


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None


def _millidegrees(path: Path) -> Optional[float]:
    text = _read(path)
    try:
        value = int(text) / 1000 if text is not None else None
    except ValueError:
        return None
    return value if value is not None and -40 < value < 150 else None


def _readings(chip_dir: Path) -> list[tuple[str, float, Optional[float]]]:
    """(label, °C, crit °C) for each temperature on one chip, in sensor order."""
    found = []
    inputs = sorted(chip_dir.glob("temp*_input"),
                    key=lambda p: int("".join(ch for ch in p.name if ch.isdigit()) or 0))
    for input_file in inputs:
        prefix = input_file.name[: -len("_input")]
        celsius = _millidegrees(input_file)
        if celsius is None:
            continue
        label = _read(chip_dir / f"{prefix}_label") or prefix
        crit = _millidegrees(chip_dir / f"{prefix}_crit")
        found.append((label, celsius, crit if crit and crit > 0 else None))
    return found


def _pick(chip: str, readings: list[tuple[str, float, Optional[float]]]) -> Optional[CpuTemperature]:
    by_label = {label: (celsius, crit) for label, celsius, crit in readings}
    if chip in AMD_CHIPS:
        for label in ("Tdie", "Tctl"):
            if label in by_label:
                return CpuTemperature(by_label[label][0], AMD_SAFE_C, label)
        return None                   # only per-chiplet readings (Tccd): not the processor
    if chip in INTEL_CHIPS:
        for label, (celsius, crit) in by_label.items():
            if label.startswith("Package id 0"):
                return CpuTemperature(celsius, crit or DEFAULT_SAFE_C, label)
        return None
    if chip in OTHER_CHIPS and readings:
        label, celsius, crit = readings[0]
        return CpuTemperature(celsius, crit or DEFAULT_SAFE_C, label)
    return None


def _thermal_zone(sys_dir: Path) -> Optional[CpuTemperature]:
    """The processor's kernel thermal zone, for PCs without a known sensor chip."""
    try:
        zones = sorted((Path(sys_dir) / "class" / "thermal").glob("thermal_zone*"),
                       key=lambda p: (len(p.name), p.name))
    except OSError:
        return None
    for wanted in THERMAL_ZONE_TYPES:
        for zone in zones:
            if (_read(zone / "type") or "") != wanted:
                continue
            celsius = _millidegrees(zone / "temp")
            if celsius is None:
                continue
            limit = None
            for trip in sorted(zone.glob("trip_point_*_type")):
                if _read(trip) == "critical":
                    limit = _millidegrees(trip.with_name(trip.name.replace("_type", "_temp")))
            return CpuTemperature(celsius, limit if limit and limit > 0 else DEFAULT_SAFE_C, wanted)
    return None


def read_cpu_temperature(sys_dir: Path = Path("/sys")) -> Optional[CpuTemperature]:
    """The processor's temperature, or None if this PC doesn't offer it."""
    hwmon = Path(sys_dir) / "class" / "hwmon"
    try:
        chips = sorted(hwmon.iterdir(), key=lambda p: (len(p.name), p.name))
    except OSError:
        chips = []
    for preferred in (AMD_CHIPS + INTEL_CHIPS, OTHER_CHIPS):
        for chip_dir in chips:
            chip = _read(chip_dir / "name") or ""
            if chip in preferred:
                picked = _pick(chip, _readings(chip_dir))
                if picked is not None:
                    return picked
    return _thermal_zone(sys_dir)


def format_celsius(value: float) -> str:
    return f"{value:.0f} °C"


def describe(reading: CpuTemperature) -> str:
    """'78 °C, normal for this processor (safe up to 95 °C)'."""
    now, limit = format_celsius(reading.celsius), format_celsius(reading.safe_up_to)
    if reading.too_hot:
        return f"{now}, at this processor's limit ({limit})"
    if reading.hot:
        return f"{now}, warm but within this processor's limits (safe up to {limit})"
    return f"{now}, normal for this processor (safe up to {limit})"
