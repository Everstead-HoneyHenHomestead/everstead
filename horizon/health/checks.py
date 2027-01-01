# SPDX-License-Identifier: GPL-3.0-or-later
"""The System Health checks.

Every check is read-only, needs no admin rights and never uses the
internet. Each one returns a CheckResult and never raises: if the
information isn't available, the result is UNKNOWN with a friendly
sentence.

All paths, tools and clocks come from a HealthContext, so tests can
point the checks at fake files and fake command output.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from horizon.health.models import CheckResult, Status, worse
from horizon.system import network as net
from horizon import brand

# ----------------------------------------------------------------------
# Thresholds (tune them here)
# ----------------------------------------------------------------------

GB = 1000 ** 3  # Storage sizes use the same units as the system's file manager.

DISK_ATTENTION_FREE_PERCENT = 15.0   # below this: ATTENTION
DISK_PROBLEM_FREE_PERCENT = 5.0      # below this: PROBLEM
DISK_PROBLEM_FREE_BYTES = 5 * GB     # below this on the main drive or home: PROBLEM

MEMORY_ATTENTION_AVAILABLE_PERCENT = 10.0   # below this ...
MEMORY_ATTENTION_SWAP_USED_PERCENT = 50.0   # ... and swap above this: ATTENTION
MEMORY_PROBLEM_AVAILABLE_PERCENT = 5.0      # below this: PROBLEM

TEMP_ATTENTION_MARGIN_C = 10.0   # within this of the critical value: ATTENTION
TEMP_DEFAULT_ATTENTION_C = 85.0  # when the sensor has no critical value
TEMP_DEFAULT_PROBLEM_C = 95.0

SECURITY_UPDATE_PROBLEM_DAYS = 7

BATTERY_ATTENTION_HEALTH_PERCENT = 70.0
BATTERY_PROBLEM_HEALTH_PERCENT = 50.0

CLEANUP_ATTENTION_BYTES = 1 * GB

COMMAND_TIMEOUT_SECONDS = 60.0
CPU_SAMPLE_SECONDS = 0.5

# ----------------------------------------------------------------------
# Running system tools safely
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class CommandOutput:
    """What a finished command printed."""

    returncode: int
    stdout: str
    stderr: str


# A runner takes an argument list and a timeout. It returns None when the
# tool is missing, couldn't start, timed out, or Everstead is shutting down.
CommandRunner = Callable[[Sequence[str], float], "CommandOutput | None"]

_active_lock = threading.Lock()
_active: set[subprocess.Popen] = set()
_stopping = threading.Event()


def run_command(argv: Sequence[str], timeout: float) -> CommandOutput | None:
    """Run a system tool with a fixed argument list (never through a shell)."""
    if not argv or _stopping.is_set():
        return None

    program = argv[0]
    if os.path.isabs(program):
        executable = program if os.access(program, os.X_OK) else None
    else:
        executable = shutil.which(program)
    if not executable:
        return None

    env = dict(os.environ)
    env["LC_ALL"] = "C.UTF-8"  # Output we parse must be in English.
    env["LANG"] = "C.UTF-8"

    try:
        process = subprocess.Popen(
            [executable, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            env=env,
        )
    except (OSError, ValueError):
        return None

    with _active_lock:
        _active.add(process)
        if _stopping.is_set():
            process.kill()

    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        return None
    finally:
        with _active_lock:
            _active.discard(process)

    if _stopping.is_set():
        return None
    return CommandOutput(process.returncode, stdout or "", stderr or "")


def stop_all_commands() -> None:
    """Stop any running check commands, so quitting is never delayed."""
    _stopping.set()
    with _active_lock:
        for process in list(_active):
            try:
                process.kill()
            except OSError:
                pass


def allow_commands() -> None:
    """Allow commands to run again after stop_all_commands (used by tests)."""
    _stopping.clear()


# ----------------------------------------------------------------------
# Where the checks look
# ----------------------------------------------------------------------


def _default_state_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return brand.pick(Path(base)) / "health-state.json"


@dataclass
class HealthContext:
    """Every file, folder and tool the checks use. Tests replace these."""

    proc_dir: Path = Path("/proc")
    sys_dir: Path = Path("/sys")
    home: Path = field(default_factory=Path.home)
    apt_archives: Path = Path("/var/cache/apt/archives")
    apt_check: Path = Path("/usr/lib/update-notifier/apt-check")
    reboot_required: Path = Path("/var/run/reboot-required")
    timeshift_config: Path = Path("/etc/timeshift/timeshift.json")
    state_path: Path = field(default_factory=_default_state_path)
    run: CommandRunner = run_command
    which: Callable[[str], "str | None"] = shutil.which
    disk_usage: Callable[[str], object] = shutil.disk_usage
    device_of: Callable[[str], int] = lambda path: os.stat(path).st_dev
    cpu_count: Callable[[], "int | None"] = os.cpu_count
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    cpu_sample_seconds: float = CPU_SAMPLE_SECONDS
    # Internet connection: NetworkManager (None = the real one, through busctl)
    # and the resolver files. The routing table is read from proc_dir/net.
    network_bus: object | None = None
    resolved_conf: Path = net.RESOLVED_FILE
    resolv_conf: Path = net.RESOLV_CONF
    # Drive health: UDisks2 (None = the real one) and the kernel's messages
    # since start-up (None = read them with journalctl).
    drive_bus: object | None = None
    kernel_log: Callable[[], "str | None"] | None = None
    # The background app watch (horizon/busy_watch.py), shared with the service
    # that measures once a minute. None: its card is hidden.
    busy_watch: object | None = None


# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------

TITLES = {
    "disk_space": "Storage space",
    "memory": "Memory",
    "cpu_load": "Processor",
    "temperatures": "Temperatures",
    "updates": "Updates",
    "failed_services": "Background services",
    "restore_points": "Restore points",
    "battery": "Battery",
    "cleanup": "Cleanup",
    "network": "Internet connection",
    "drive_health": "Drive health",
    "busy_apps": "What's making my PC work hard?",
}


def _result(
    check_id: str,
    status: Status,
    summary: str,
    details: str = "",
    action_ids: tuple[str, ...] = (),
    facts: dict | None = None,
) -> CheckResult:
    return CheckResult(check_id, TITLES[check_id], status, summary, details, tuple(action_ids),
                       facts=dict(facts or {}))


def _unknown(check_id: str, summary: str, details: str = "") -> CheckResult:
    return _result(check_id, Status.UNKNOWN, summary, details)


def _read(path: Path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def _read_int(path: Path) -> int | None:
    text = _read(path)
    if text is None:
        return None
    try:
        return int(text.strip())
    except ValueError:
        return None


def _plural(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def format_size(num_bytes: float, binary: bool = False) -> str:
    """A friendly size such as "2.4 GB" or "412 GB"."""
    step = 1024 if binary else 1000
    if num_bytes < step:
        return f"{int(num_bytes)} bytes"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= step
        if value < step or unit == "PB":
            break
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
    if text.endswith(".0"):
        text = text[:-2]
    return f"{text} {unit}"


def format_temperature(celsius: float) -> str:
    """Both units, e.g. "67°C (153°F)"."""
    return f"{round(celsius)}°C ({round(celsius * 9 / 5 + 32)}°F)"


def dir_size(path: Path) -> int | None:
    """Total size of a folder. 0 if it doesn't exist, None if it can't be read."""
    path = Path(path)
    if not path.exists():
        return 0
    total = 0
    stack = [path]
    first = True
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            if first:
                return None
        first = False
    return total


# ----------------------------------------------------------------------
# 1. Storage space
# ----------------------------------------------------------------------

DISK_FILESYSTEMS = {
    "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "zfs", "jfs", "bcachefs",
    "ntfs", "ntfs3", "fuseblk", "exfat", "vfat",
}
# Small system partitions and removable or virtual places we don't report.
DISK_SKIP_PREFIXES = (
    "/boot", "/efi", "/media/", "/run/", "/snap/", "/var/snap/", "/var/lib/",
    "/proc", "/sys", "/dev", "/tmp",
)


@dataclass(frozen=True)
class DriveSpace:
    name: str        # "main drive", "home folder drive", "drive “data”"
    mount: str
    total: int
    free: int
    system: bool     # the main drive or the home folder's drive

    @property
    def free_percent(self) -> float:
        return self.free / self.total * 100 if self.total else 0.0


def _unescape_mount(text: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)


def parse_mounts(text: str) -> list[tuple[str, str, str]]:
    """(source, mount point, filesystem type) for each line of /proc/self/mounts."""
    mounts = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            mounts.append((parts[0], _unescape_mount(parts[1]), parts[2]))
    return mounts


def _mount_source(path: str, mounts: list[tuple[str, str, str]]) -> str | None:
    best = None
    for source, mount, _fstype in mounts:
        if path == mount or path.startswith(mount.rstrip("/") + "/") or mount == "/":
            if best is None or len(mount) > len(best[1]):
                best = (source, mount)
    return best[0] if best else None


def gather_drives(ctx: HealthContext) -> list[DriveSpace]:
    """The main drive, the home folder's drive, and other internal drives."""
    mounts_text = _read(ctx.proc_dir / "self" / "mounts")
    mounts = parse_mounts(mounts_text) if mounts_text else []

    candidates: list[tuple[str, str, bool]] = [
        ("main drive", "/", True),
        ("home folder drive", str(ctx.home), True),
    ]
    for source, mount, fstype in mounts:
        if (
            fstype in DISK_FILESYSTEMS
            and source.startswith("/dev/")
            and not source.startswith("/dev/loop")
            and mount != "/"
            and not mount.startswith(DISK_SKIP_PREFIXES)
        ):
            label = os.path.basename(mount.rstrip("/")) or mount
            candidates.append((f"drive “{label}”", mount, False))

    drives: list[DriveSpace] = []
    seen: set = set()
    for name, path, system in candidates:
        source = _mount_source(path, mounts) if mounts else None
        try:
            key = ("source", source) if source else ("device", ctx.device_of(path))
        except OSError:
            key = ("path", path)
        if key in seen:
            continue
        try:
            usage = ctx.disk_usage(path)
            total, free = int(usage.total), int(usage.free)
        except (OSError, AttributeError, TypeError, ValueError):
            continue
        if total <= 0:
            continue
        seen.add(key)
        drives.append(DriveSpace(name, path, total, free, system))
    return drives


def _drive_status(drive: DriveSpace) -> Status:
    if drive.free_percent < DISK_PROBLEM_FREE_PERCENT or (
        drive.system and drive.free < DISK_PROBLEM_FREE_BYTES
    ):
        return Status.PROBLEM
    if drive.free_percent < DISK_ATTENTION_FREE_PERCENT:
        return Status.ATTENTION
    return Status.OK


def assess_disk(drives: list[DriveSpace]) -> CheckResult:
    """Judge storage space from a list of drives."""
    if not drives:
        return _unknown("disk_space", "Couldn't read how much storage space is free.")

    worst = drives[0]
    worst_status = _drive_status(worst)
    for drive in drives[1:]:
        status = _drive_status(drive)
        if worse(status, worst_status) is status and status is not worst_status:
            worst, worst_status = drive, status

    used = round(100 - worst.free_percent)
    free = format_size(worst.free)
    if worst_status is Status.PROBLEM:
        summary = f"Your {worst.name} is almost full: only {free} left."
    elif worst_status is Status.ATTENTION:
        summary = f"Your {worst.name} is {used}% full ({free} free)."
    else:
        summary = f"You have plenty of space: {format_size(drives[0].free)} free on your {drives[0].name}."

    details = "\n".join(
        f"{d.name[0].upper() + d.name[1:]}: {format_size(d.free)} free of "
        f"{format_size(d.total)} ({round(100 - d.free_percent)}% used)"
        for d in drives
    )
    return _result("disk_space", worst_status, summary, details,
                   facts={"free_bytes": worst.free, "drive": worst.mount})


def check_disk_space(ctx: HealthContext) -> CheckResult:
    return assess_disk(gather_drives(ctx))


# ----------------------------------------------------------------------
# 2. Memory
# ----------------------------------------------------------------------


def parse_meminfo_values(text: str) -> dict[str, int]:
    """Values from /proc/meminfo, in kB."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            try:
                values[name.strip()] = int(parts[0])
            except ValueError:
                continue
    return values


def assess_memory(text: str | None) -> CheckResult:
    """Judge memory from the text of /proc/meminfo."""
    if text is None:
        return _unknown("memory", "Couldn't read how much memory is in use.")
    values = parse_meminfo_values(text)
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if not total or total <= 0 or available is None or available < 0:
        return _unknown("memory", "Couldn't read how much memory is in use.")

    swap_total = values.get("SwapTotal", 0)
    swap_free = values.get("SwapFree", swap_total)
    swap_used = max(swap_total - swap_free, 0)

    available_pct = available / total * 100
    swap_used_pct = swap_used / swap_total * 100 if swap_total > 0 else 0.0

    if available_pct < MEMORY_PROBLEM_AVAILABLE_PERCENT:
        status = Status.PROBLEM
        summary = (
            "Your computer is almost out of memory. Closing some apps or "
            "browser tabs will help."
        )
    elif (
        available_pct < MEMORY_ATTENTION_AVAILABLE_PERCENT
        and swap_used_pct > MEMORY_ATTENTION_SWAP_USED_PERCENT
    ):
        status = Status.ATTENTION
        summary = "Your computer is running low on memory, so it may feel slow."
    else:
        status = Status.OK
        summary = (
            f"You're using {format_size((total - available) * 1024, binary=True)} "
            f"of {format_size(total * 1024, binary=True)} memory."
        )

    lines = [
        f"In use: {format_size((total - available) * 1024, binary=True)} "
        f"of {format_size(total * 1024, binary=True)}",
        f"Free for new apps: {format_size(available * 1024, binary=True)} "
        f"({round(available_pct)}%)",
    ]
    if swap_total > 0:
        lines.append(
            f"Backup memory on the drive (swap): {format_size(swap_used * 1024, binary=True)} "
            f"of {format_size(swap_total * 1024, binary=True)} used"
        )
    else:
        lines.append("No backup memory on the drive (swap) is set up.")
    return _result("memory", status, summary, "\n".join(lines))


def check_memory(ctx: HealthContext) -> CheckResult:
    return assess_memory(_read(ctx.proc_dir / "meminfo"))


# ----------------------------------------------------------------------
# 3. Processor load
# ----------------------------------------------------------------------


def parse_loadavg(text: str | None) -> float | None:
    """The 1-minute load from /proc/loadavg."""
    if not text:
        return None
    try:
        value = float(text.split()[0])
    except (IndexError, ValueError):
        return None
    return value if value >= 0 else None


def parse_proc_stat(text: str) -> tuple[str, int] | None:
    """(process name, CPU ticks used) from a /proc/<pid>/stat line."""
    start, end = text.find("("), text.rfind(")")
    if start < 0 or end < start:
        return None
    name = text[start + 1:end]
    fields = text[end + 1:].split()
    try:
        return name, int(fields[11]) + int(fields[12])  # utime + stime
    except (IndexError, ValueError):
        return None


def read_process_times(proc_dir: Path) -> dict[str, tuple[str, int]]:
    """CPU ticks used so far by every process, keyed by process id."""
    times: dict[str, tuple[str, int]] = {}
    try:
        entries = list(os.scandir(proc_dir))
    except OSError:
        return times
    for entry in entries:
        if not entry.name.isdigit():
            continue
        text = _read(Path(entry.path) / "stat")
        parsed = parse_proc_stat(text) if text else None
        if parsed:
            times[entry.name] = parsed
    return times


def busiest_processes(
    before: dict[str, tuple[str, int]],
    after: dict[str, tuple[str, int]],
    limit: int = 3,
) -> list[str]:
    """Names of the processes that used the most CPU between two samples."""
    usage: dict[str, int] = {}
    for pid, (name, ticks) in after.items():
        previous = before.get(pid)
        if previous is None or previous[0] != name:
            continue
        delta = ticks - previous[1]
        if delta > 0:
            usage[name] = usage.get(name, 0) + delta
    ranked = sorted(usage.items(), key=lambda item: (-item[1], item[0]))
    return [name for name, _ticks in ranked[:limit]]


def physical_cores(cpuinfo: str) -> int | None:
    """Real cores from /proc/cpuinfo (one per physical id + core id pair), or None
    where it doesn't say (some ARM systems). os.cpu_count() counts threads instead:
    a 12-core, 24-thread processor is 24 there (0.6.54)."""
    pairs = set()
    physical = "0"
    for line in cpuinfo.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key == "processor":
            physical = "0"
        elif key == "physical id":
            physical = value
        elif key == "core id":
            pairs.add((physical, value))
    return len(pairs) or None


def assess_cpu(load: float | None, threads: int | None, busiest: list[str],
               cores: int | None = None) -> CheckResult:
    """Judge processor load: busy if the 1-minute load is above the number of threads
    (what the processor can run at once). ``cores`` (real cores) only changes the words."""
    if load is None or not threads or threads < 1:
        return _unknown("cpu_load", "Couldn't read how busy your processor is.")

    if load > threads:
        status = Status.ATTENTION
        summary = "Your processor is very busy right now, so things may feel slow."
    else:
        status = Status.OK
        summary = "Your processor is keeping up fine."

    if cores and cores < threads:
        has = f"{_plural(cores, 'core')} ({threads} threads)"
    elif cores:
        has = _plural(cores, "core")
    else:
        has = f"room for {threads} tasks at once"
    lines = [f"Load over the last minute: {load:.1f}. This processor has {has}, so up to {threads} is normal."]
    if busiest:
        lines.append("Busiest right now: " + ", ".join(busiest))
    return _result("cpu_load", status, summary, "\n".join(lines))


def check_cpu_load(ctx: HealthContext) -> CheckResult:
    load = parse_loadavg(_read(ctx.proc_dir / "loadavg"))
    try:
        threads = ctx.cpu_count()
    except Exception:
        threads = None
    cores = physical_cores(_read(ctx.proc_dir / "cpuinfo") or "")
    busiest: list[str] = []
    if load is not None:
        before = read_process_times(ctx.proc_dir)
        ctx.sleep(ctx.cpu_sample_seconds)
        after = read_process_times(ctx.proc_dir)
        busiest = busiest_processes(before, after)
    return assess_cpu(load, threads, busiest, cores)


# ----------------------------------------------------------------------
# 4. Temperatures
# ----------------------------------------------------------------------

# Sensor chip name -> friendly part name. Other chips are ignored.
SENSOR_NAMES = {
    "k10temp": "Processor",
    "coretemp": "Processor",
    "zenpower": "Processor",
    "cpu_thermal": "Processor",
    "amdgpu": "Graphics card",
    "radeon": "Graphics card",
    "nouveau": "Graphics card",
    "nvidia": "Graphics card",
    "nvme": "Main drive",
    "spd5118": "Memory",
    "jc42": "Memory",
}
_SENSOR_ORDER = ["Processor", "Graphics card", "Memory", "Main drive"]


@dataclass(frozen=True)
class Sensor:
    chip: str
    celsius: float
    critical: float | None


@dataclass(frozen=True)
class TemperatureGroup:
    name: str            # "Processor", "Graphics card 2", "Drive 2"
    celsius: float       # the hottest reading
    status: Status


def _plausible(celsius: float | None) -> bool:
    return celsius is not None and -40 < celsius < 150


def read_hwmon(sys_dir: Path) -> list[list[Sensor]] | None:
    """Temperature sensors grouped by chip. None if there is no sensor folder."""
    hwmon_dir = Path(sys_dir) / "class" / "hwmon"
    try:
        chips = sorted(hwmon_dir.iterdir(), key=lambda p: (len(p.name), p.name))
    except OSError:
        return None

    groups = []
    for chip_dir in chips:
        chip = (_read(chip_dir / "name") or "").strip()
        sensors = []
        for input_file in sorted(chip_dir.glob("temp*_input")):
            prefix = input_file.name[: -len("_input")]
            raw = _read_int(input_file)
            if raw is None:
                continue
            celsius = raw / 1000
            if not _plausible(celsius):
                continue
            raw_crit = _read_int(chip_dir / f"{prefix}_crit")
            critical = raw_crit / 1000 if raw_crit is not None else None
            if not _plausible(critical) or critical <= 0:
                critical = None
            sensors.append(Sensor(chip, celsius, critical))
        if sensors:
            groups.append(sensors)
    return groups


def sensor_status(celsius: float, critical: float | None) -> Status:
    """PROBLEM at the critical value, ATTENTION within 10°C of it."""
    if critical is not None:
        problem_at, attention_at = critical, critical - TEMP_ATTENTION_MARGIN_C
    else:
        problem_at, attention_at = TEMP_DEFAULT_PROBLEM_C, TEMP_DEFAULT_ATTENTION_C
    if celsius >= problem_at:
        return Status.PROBLEM
    if celsius >= attention_at:
        return Status.ATTENTION
    return Status.OK


def group_temperatures(chips: list[list[Sensor]]) -> list[TemperatureGroup]:
    """Friendly groups ("Processor", "Graphics card") with their hottest reading."""
    groups: list[TemperatureGroup] = []
    counts: dict[str, int] = {}
    for sensors in chips:
        base = SENSOR_NAMES.get(sensors[0].chip)
        if base is None:
            continue
        counts[base] = counts.get(base, 0) + 1
        number = counts[base]
        if number == 1:
            name = base
        elif base == "Main drive":
            name = f"Drive {number}"
        else:
            name = f"{base} {number}"

        status = Status.OK
        for sensor in sensors:
            status = worse(sensor_status(sensor.celsius, sensor.critical), status)
        hottest = max(sensor.celsius for sensor in sensors)
        groups.append(TemperatureGroup(name, hottest, status))

    def order(group: TemperatureGroup) -> int:
        for index, prefix in enumerate(_SENSOR_ORDER):
            if group.name.startswith(prefix):
                return index
        return len(_SENSOR_ORDER)

    groups.sort(key=order)
    return groups


def assess_temperatures(chips: list[list[Sensor]] | None, cpu=None, hot_alert=None) -> CheckResult:
    """``cpu``: the processor's reading from the right sensor, with its limit
    (horizon/system/cpu_temperature.py). It replaces the hottest-of-all reading,
    and the processor only "needs attention" when the background watch saw it
    stay hot while the PC was idle (``hot_alert``); at its limit it's a problem."""
    from horizon.system import cpu_temperature

    groups = group_temperatures(chips or [])
    if cpu is not None:
        if cpu.too_hot:
            cpu_status = Status.PROBLEM
        elif hot_alert is not None:
            cpu_status = Status.ATTENTION
        else:
            cpu_status = Status.OK
        processor = TemperatureGroup("Processor", cpu.celsius, cpu_status)
        groups = [processor] + [g for g in groups if g.name != "Processor"]
    if not groups:
        return _unknown("temperatures", "Couldn't read temperatures on this computer.")

    worst = groups[0]
    for group in groups[1:]:
        if worse(group.status, worst.status) is group.status and group.status is not worst.status:
            worst = group

    part = worst.name[0].lower() + worst.name[1:]
    reading = format_temperature(worst.celsius)
    if cpu is not None and worst.name == "Processor" and worst.status is not Status.OK:
        if worst.status is Status.PROBLEM:
            summary = (f"Your processor is too hot: {cpu_temperature.describe(cpu)}. Close heavy apps "
                       "and make sure the air vents aren't blocked.")
        else:
            summary = hot_alert.message
    elif worst.status is Status.PROBLEM:
        summary = (
            f"Your {part} is too hot: {reading}. Close heavy apps and make sure "
            "the air vents aren't blocked."
        )
    elif worst.status is Status.ATTENTION:
        summary = f"Your {part} is running hot: {reading}."
    elif cpu is not None:
        summary = f"Processor: {cpu_temperature.describe(cpu)}."
    else:
        summary = "Everything is running at a normal temperature."

    lines = []
    for g in groups:
        if cpu is not None and g.name == "Processor":
            lines.append(f"Processor: {cpu_temperature.describe(cpu)} ({cpu.sensor} sensor)")
        else:
            lines.append(f"{g.name}: {format_temperature(g.celsius)}")
    page = ""
    if hot_alert is not None and getattr(hot_alert, "browser", False) and worst.name == "Processor":
        from horizon.busy_watch import HELP_TOPIC
        page = "help:" + HELP_TOPIC
    result = _result("temperatures", worst.status, summary, "\n".join(lines))
    if page:
        result = CheckResult(result.id, result.title, result.status, result.summary, result.details,
                             result.action_ids, page, facts=result.facts)
    return result


def check_temperatures(ctx: HealthContext) -> CheckResult:
    from horizon.system.cpu_temperature import read_cpu_temperature

    watch = ctx.busy_watch
    hot = watch.hot_alert if watch is not None else None
    return assess_temperatures(read_hwmon(ctx.sys_dir), read_cpu_temperature(ctx.sys_dir), hot)


# ----------------------------------------------------------------------
# What's making my PC work hard? (the background app watch, Dec 20)
# ----------------------------------------------------------------------

# The card's link to the watch's own settings (0.6.54).
SETTINGS_HEALTH_PAGE = "settings:health"


def assess_busy_apps(watch) -> CheckResult | None:
    """The background app watch's card. None (hidden) without a watch."""
    from horizon.busy_watch import HELP_TOPIC, LIMITS, LONG_CHECKS, NORMAL, busiest_lines
    from horizon.system import cpu_activity

    if watch is None:
        return None
    if not watch.enabled:
        return CheckResult("busy_apps", TITLES["busy_apps"], Status.OK,
                           "The background app watch is off. You can turn it on in Settings → Health.",
                           "", (), SETTINGS_HEALTH_PAGE)
    lines = busiest_lines(watch.last_usage)
    details = ("Busiest in the last check (100% = one processor core):\n" + "\n".join(lines)
               if lines else "No app was busy in the last check.")
    if not watch.idle_known:
        details += ("\nThis desktop doesn't tell Everstead when you're away from the keyboard, "
                    "so alerts don't wait for that.")
    alerts = watch.busy_alerts()
    if alerts:
        summary = " ".join(a.message for a in alerts)
        page = "help:" + HELP_TOPIC if any(a.browser for a in alerts) else SETTINGS_HEALTH_PAGE
        return CheckResult("busy_apps", TITLES["busy_apps"], Status.ATTENTION, summary, details, (), page,
                           facts={"items": sorted({a.app or a.kind for a in alerts})})
    # 0.6.54 (Dec 31): say when it alerts, point to its settings, and never say
    # "nothing is keeping your processor busy" while the details name a busy app.
    if watch.idle_known:
        when = ("Everstead alerts you when an app stays busy while you're away from the PC, "
                f"or for {LONG_CHECKS} minutes in a row while you're using it.")
    else:
        when = "Everstead alerts you when an app stays busy for several minutes."
    # Only a really busy app is named on the main line: at or above the level chosen in
    # Settings → Health (Normal's while the watch is off). Smaller ones stay in Show
    # details: "editors_helper, using less than half a core" would only worry people.
    limit = LIMITS[watch.sensitivity if watch.sensitivity in LIMITS else NORMAL].percent
    ranked = cpu_activity.ranked(watch.last_usage)
    if ranked and ranked[0][1] >= limit:
        app, percent = ranked[0]
        now = f"Busiest right now: {app}, using {cpu_activity.describe_cores(percent)}."
    else:
        now = "Nothing is working your PC hard right now."
    summary = f"{now} {when} To change when it alerts, go to Settings → Health."
    return CheckResult("busy_apps", TITLES["busy_apps"], Status.OK, summary, details, (), SETTINGS_HEALTH_PAGE)


def check_busy_apps(ctx: HealthContext) -> CheckResult | None:
    return assess_busy_apps(ctx.busy_watch)


# ----------------------------------------------------------------------
# 5. Updates
# ----------------------------------------------------------------------


def parse_apt_check(text: str) -> tuple[int, int] | None:
    """(updates, security updates) from apt-check's "N;M" output."""
    for line in reversed(text.strip().splitlines()):
        match = re.fullmatch(r"\s*(\d+);(\d+)\s*", line)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None


def parse_apt_list(text: str) -> tuple[int, int] | None:
    """(updates, security updates) from `apt list --upgradable`."""
    updates = security = 0
    recognised = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("Listing"):
            recognised = True
            continue
        if "[upgradable from:" in line and "/" in line.split()[0]:
            recognised = True
            updates += 1
            if "-security" in line.split()[0]:
                security += 1
    return (updates, security) if recognised else None


def count_updates(ctx: HealthContext) -> tuple[int, int] | None:
    """Count waiting updates from the system's cached lists (no internet)."""
    output = ctx.run([str(ctx.apt_check)], COMMAND_TIMEOUT_SECONDS)
    if output is not None and output.returncode == 0:
        counts = parse_apt_check(output.stderr) or parse_apt_check(output.stdout)
        if counts is not None:
            return counts
    output = ctx.run(["apt", "list", "--upgradable"], COMMAND_TIMEOUT_SECONDS)
    if output is not None and output.returncode == 0:
        return parse_apt_list(output.stdout)
    return None


def security_update_age_days(ctx: HealthContext, waiting: bool) -> float | None:
    """How long Everstead has seen security updates waiting, in days.

    Everstead remembers when it first noticed them in its own small state
    file. Returns None if the file can't be used.
    """
    path = Path(ctx.state_path)
    state: dict = {}
    text = _read(path)
    if text:
        try:
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                state = loaded
        except ValueError:
            state = {}

    now = ctx.clock()
    first_seen = state.get("security_updates_first_seen")
    if not isinstance(first_seen, (int, float)) or first_seen > now:
        first_seen = None

    if waiting and first_seen is None:
        state["security_updates_first_seen"] = now
    elif not waiting and "security_updates_first_seen" in state:
        del state["security_updates_first_seen"]
    else:
        return (now - first_seen) / 86400 if first_seen is not None else None

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        return None
    return 0.0 if waiting else None


def assess_updates(
    counts: tuple[int, int] | None,
    restart_needed: bool,
    security_age_days: float | None,
) -> CheckResult:
    note = (
        "Based on the update lists from the last time your computer checked. "
        "Everstead doesn't go online to check."
    )
    if counts is None:
        if restart_needed:
            return _result(
                "updates",
                Status.ATTENTION,
                "Restart your computer to finish installing updates.",
                "Everstead couldn't count waiting updates.",
                ("refresh_software_lists",),
            )
        return _unknown("updates", "Couldn't check for waiting updates.")

    updates, security = counts
    details = [note]

    if security and security_age_days is not None and security_age_days >= SECURITY_UPDATE_PROBLEM_DAYS:
        status = Status.PROBLEM
        days = int(security_age_days)
        verb = "has" if security == 1 else "have"
        summary = (
            f"{_plural(security, 'security update')} {verb} been waiting for {days} days. "
            "Installing them keeps you safe."
        )
    elif updates or restart_needed:
        status = Status.ATTENTION
        summary = ""
    else:
        status = Status.OK
        summary = "Your software is up to date."

    if status is Status.ATTENTION:
        parts = []
        if updates:
            verb = "is" if updates == 1 else "are"
            text = f"{_plural(updates, 'update')} {verb} waiting"
            if security:
                text += f", including {_plural(security, 'security update')}"
            parts.append(text + ".")
        if restart_needed:
            parts.append(
                "Your computer also needs a restart to finish earlier updates."
                if updates
                else "Restart your computer to finish installing updates."
            )
        summary = " ".join(parts)

    details.insert(0, f"Updates waiting: {updates} ({security} for security)")
    if restart_needed:
        details.append("A restart is needed to finish installing earlier updates.")
    if security and security_age_days is not None:
        days = int(security_age_days)
        details.append(
            "Everstead first noticed the security updates "
            + ("today." if days == 0 else f"{_plural(days, 'day')} ago.")
        )
    # "Open the update tool" is always there, so people can check by
    # hand even when Everstead counts none (Dec 14).
    actions = ["open_software_updater", "refresh_software_lists"]
    if updates:
        actions.insert(0, "install_updates")
    return _result("updates", status, summary, "\n".join(details), tuple(actions),
                   facts={"security": security})


def check_updates(ctx: HealthContext) -> CheckResult:
    counts = count_updates(ctx)
    restart = Path(ctx.reboot_required).exists()
    age = None
    if counts is not None:
        age = security_update_age_days(ctx, counts[1] > 0)
    return assess_updates(counts, restart, age)


# ----------------------------------------------------------------------
# 6. Background services
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class FailedUnit:
    unit: str          # "snap-snapd-27738.mount"
    description: str   # "Mount unit for snapd, revision 27738"


def parse_failed_units(text: str) -> list[FailedUnit] | None:
    """Failed units from `systemctl --failed --plain --no-legend`.

    Returns None if the output doesn't look like systemctl's.
    """
    units = []
    for line in text.splitlines():
        line = line.strip().lstrip("●*").strip()
        if not line:
            continue
        parts = line.split(None, 4)
        if len(parts) < 4 or "." not in parts[0]:
            return None
        description = parts[4].strip() if len(parts) == 5 else ""
        units.append(FailedUnit(parts[0], description or parts[0]))
    return units


def snap_mount_revision(unit: str) -> tuple[str, str] | None:
    """(snap name, revision) for a snap mount unit such as "snap-snapd-27738.mount".

    systemd writes "-" inside names as "\\x2d", e.g. "snap-gnome\\x2d42\\x2d2204-247.mount".
    """
    if not (unit.startswith("snap-") and unit.endswith(".mount")):
        return None
    name, _, revision = unit[len("snap-"):-len(".mount")].rpartition("-")
    if not name or not re.fullmatch(r"x?\d+", revision):
        return None
    name = re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), name)
    return name, revision


def parse_snap_list(text: str) -> dict[str, dict[str, set[str]]] | None:
    """Installed snap revisions and their notes from `snap list --all`.

    Returns {name: {revision: {"disabled", "broken", ...}}}, or None if the
    output doesn't look like snap's.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or lines[0].split()[:3] != ["Name", "Version", "Rev"]:
        return None
    snaps: dict[str, dict[str, set[str]]] = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 3:
            return None
        notes = set(parts[5].split(",")) if len(parts) >= 6 and parts[5] != "-" else set()
        snaps.setdefault(parts[0], {})[parts[2]] = notes
    return snaps


def _unit_line(unit: FailedUnit, states: dict[str, str] | None) -> str:
    state = (states or {}).get(unit.unit, "")
    return f"• {unit.description} ({state})" if state else f"• {unit.description}"


def _installer_part(name: str) -> bool:
    return name == "snapd" or name == "core" or re.fullmatch(r"core\d+", name) is not None


def assess_services(
    system_failed: list[FailedUnit] | None,
    user_failed: list[FailedUnit] | None,
    snaps: dict[str, dict[str, set[str]]] | None = None,
    turned_off: list[FailedUnit] | None = None,
    states: dict[str, str] | None = None,
) -> CheckResult:
    """Judge background services.

    `turned_off`: failed units the person (or the system) has disabled or masked.
    They aren't counted (0.6.49 beta feedback: a NetworkManager-wait-online that
    was turned off on purpose was flagged, because systemd keeps listing a unit
    as failed until the next restart even after it's disabled). Static units and
    units whose state couldn't be read still count.
    `states`: each unit's plain state ("active", "inactive" or "failed"), shown
    in Details where known.

    `snaps` comes from `snap list --all`. Without it (snap missing or the
    command failed) no failure is treated as a harmless leftover.
    """
    if system_failed is None and user_failed is None:
        return _unknown("failed_services", "Couldn't check your background services.")

    failed: list[FailedUnit] = []
    for unit in (system_failed or []) + (user_failed or []):
        if unit not in failed:
            failed.append(unit)

    real: list[FailedUnit] = []
    leftovers: list[FailedUnit] = []
    for unit in failed:
        snap = snap_mount_revision(unit.unit)
        if snap is not None and snaps is not None:
            name, revision = snap
            installed = snaps.get(name, {})
            if revision not in installed:
                leftovers.append(unit)   # That version was already removed.
                continue
            if "broken" in installed[revision]:
                continue                 # Reported below as damaged.
        real.append(unit)

    damaged = sorted(
        (name, revision)
        for name, revisions in (snaps or {}).items()
        for revision, notes in revisions.items()
        if "broken" in notes
    )

    notes = []
    if system_failed is None:
        notes.append("Everstead couldn't check the system's own services.")
    if user_failed is None:
        notes.append("Everstead couldn't check the services for your account.")

    sentences = []
    details: list[str] = []
    if damaged:
        for name in dict.fromkeys(name for name, _rev in damaged):
            if _installer_part(name):
                sentences.append(f"An app-installer component ({name}) is damaged.")
            else:
                sentences.append(f"The app “{name}” is damaged.")
        details.append("Damaged (the Snap app installer marks these as broken):")
        details += [f"• {name}, revision {revision}" for name, revision in damaged]
        details.append("Repairing this needs your password, so Everstead doesn't do it automatically.")
    if real:
        count = len(real)
        verb = "has" if count == 1 else "have"
        sentences.append(f"{_plural(count, 'background service')} {verb} stopped working.")
        if details:
            details.append("")
        details.append("Stopped working:")
        details += [_unit_line(unit, states) for unit in real]
    if leftovers:
        if details:
            details.append("")
        details.append("Harmless leftovers from old app updates:")
        details += [f"• {unit.description}" for unit in leftovers]
        details.append(
            "These belong to old versions of Snap apps that have already been "
            "replaced by newer ones. They don't affect anything."
        )
    if turned_off:
        if details:
            details.append("")
        details.append("Turned off, so not a problem:")
        details += [_unit_line(unit, states) for unit in turned_off]
        details.append("These are switched off (disabled), so they don't need fixing. They stop being "
                       "listed after the next restart.")
    if notes:
        if details:
            details.append("")
        details += notes

    # Exactly which services and snaps are behind "N have stopped working" (0.6.49).
    items = sorted({u.unit for u in real} | {f"snap:{name}" for name, _rev in damaged})
    if sentences:
        return _result("failed_services", Status.ATTENTION, " ".join(sentences), "\n".join(details),
                       facts={"items": items})
    if leftovers:
        count = len(leftovers)
        what = (
            "1 leftover from an old app update is harmless"
            if count == 1
            else f"{count} leftovers from old app updates are harmless"
        )
        summary = f"Nothing has stopped working. ({what}.)"
        return _result("failed_services", Status.OK, summary, "\n".join(details))
    return _result(
        "failed_services",
        Status.OK,
        "All background services are running normally.",
        "\n".join(details),
    )


def _failed_units(ctx: HealthContext, user: bool) -> list[FailedUnit] | None:
    argv = ["systemctl"] + (["--user"] if user else []) + ["--failed", "--no-legend", "--plain"]
    output = ctx.run(argv, 15.0)
    if output is None or output.returncode != 0:
        return None
    return parse_failed_units(output.stdout)


TURNED_OFF_STATES = {"disabled", "masked", "masked-runtime"}


# systemd's ActiveState in plain words: active, inactive or failed.
PLAIN_ACTIVE = {"active": "active", "reloading": "active", "activating": "active",
                "inactive": "inactive", "deactivating": "inactive", "failed": "failed"}


def parse_unit_states(text: str) -> dict[str, dict[str, str]]:
    """{unit: {"UnitFileState": ..., "ActiveState": ...}} from
    `systemctl show -p Id -p UnitFileState -p ActiveState <units>`."""
    states: dict[str, dict[str, str]] = {}
    unit = ""
    for line in text.splitlines() + [""]:
        key, _, value = line.strip().partition("=")
        if key == "Id":
            unit = value
            states.setdefault(unit, {})
        elif key in ("UnitFileState", "ActiveState") and unit:
            states[unit][key] = value
        elif not line.strip():
            unit = ""
    return states


def _unit_states(ctx: HealthContext, units: list[FailedUnit], user: bool) -> dict[str, dict[str, str]]:
    """Each failed unit's states. Unreadable: {} (the failure then still counts)."""
    if not units:
        return {}
    argv = (["systemctl", "show"] + (["--user"] if user else [])
            + ["-p", "Id", "-p", "UnitFileState", "-p", "ActiveState", "--"])
    output = ctx.run(argv + [u.unit for u in units], 15.0)
    if output is None or output.returncode != 0:
        return {}
    return parse_unit_states(output.stdout)


def _snap_revisions(ctx: HealthContext) -> dict[str, dict[str, set[str]]] | None:
    output = ctx.run(["snap", "list", "--all"], 15.0)
    if output is None or output.returncode != 0:
        return None
    return parse_snap_list(output.stdout)


def check_failed_services(ctx: HealthContext) -> CheckResult:
    system = _failed_units(ctx, user=False)
    user = _failed_units(ctx, user=True)
    # Turned off on purpose (disabled or masked): listed, never counted (0.6.49).
    # Static units and unreadable states still count as real failures.
    turned_off: list[FailedUnit] = []
    plain: dict[str, str] = {}
    lists = {"system": system, "user": user}
    for side, units in lists.items():
        if not units:
            continue
        states = _unit_states(ctx, units, user=side == "user")
        for unit, state in states.items():
            if state.get("ActiveState") in PLAIN_ACTIVE:
                plain[unit] = PLAIN_ACTIVE[state["ActiveState"]]
        off = {unit for unit, state in states.items() if state.get("UnitFileState") in TURNED_OFF_STATES}
        turned_off += [u for u in units if u.unit in off]
        lists[side] = [u for u in units if u.unit not in off]
    system, user = lists["system"], lists["user"]
    # Only ask snap when a snap mount has failed, so healthy PCs skip it.
    snaps = None
    if any(snap_mount_revision(u.unit) for u in (system or []) + (user or [])):
        snaps = _snap_revisions(ctx)
    return assess_services(system, user, snaps, turned_off, plain)


# ----------------------------------------------------------------------
# 7. Restore points
# ----------------------------------------------------------------------

TIMESHIFT_SCHEDULES = (
    ("schedule_monthly", "monthly"),
    ("schedule_weekly", "weekly"),
    ("schedule_daily", "daily"),
    ("schedule_hourly", "hourly"),
    ("schedule_boot", "at start-up"),
)
NOT_INSTALLED = "Restore points aren't set up. They let you undo a bad update."
LAST_DATE_NOTE = (
    "Seeing when the last restore point was made needs your password, "
    "so Everstead doesn't check that automatically."
)


def _is_true(value: object) -> bool:
    return value is True or str(value).strip().lower() == "true"


RESTORE_POINT_ACTIONS = ("create_restore_point", "list_restore_points")
RESTORE_POINT_SETUP = ("open_restore_point_setup",)


def assess_restore_points(installed: bool, config_text: str | None, config_missing: bool) -> CheckResult:
    """Judge restore points from whether Timeshift is installed and its settings."""
    if not installed:
        return _result(
            "restore_points",
            Status.ATTENTION,
            NOT_INSTALLED,
            "Everstead uses Timeshift for restore points. It isn't installed on this computer yet.",
            RESTORE_POINT_SETUP,
        )
    if config_missing:
        return _result(
            "restore_points",
            Status.ATTENTION,
            "Restore points are installed but haven't been set up yet.",
            "Timeshift is installed, but it hasn't been set up.",
            RESTORE_POINT_SETUP,
        )
    if config_text is None:
        return _unknown("restore_points", "Couldn't read your restore point settings.")
    try:
        config = json.loads(config_text)
    except ValueError:
        config = None
    if not isinstance(config, dict):
        return _unknown("restore_points", "Couldn't read your restore point settings.")

    # Set up = a place to save restore points was chosen (the same test the
    # root helper makes before it relies on Timeshift).
    if _is_true(config.get("do_first_run", "false")) or not str(
        config.get("backup_device_uuid", "")
    ).strip():
        return _result(
            "restore_points",
            Status.ATTENTION,
            "Restore points are installed but haven't been set up yet.",
            "Timeshift is installed, but it hasn't been set up.",
            RESTORE_POINT_SETUP,
        )

    schedules = [label for key, label in TIMESHIFT_SCHEDULES if _is_true(config.get(key, "false"))]
    if schedules:
        return _result(
            "restore_points",
            Status.OK,
            "Restore points are made automatically.",
            "Schedule: " + ", ".join(schedules) + "\n" + LAST_DATE_NOTE,
            RESTORE_POINT_ACTIONS,
        )
    return _result(
        "restore_points",
        Status.ATTENTION,
        "Restore points are set up, but none are made automatically.",
        "Timeshift is installed, but its schedule is switched off.\n" + LAST_DATE_NOTE,
        RESTORE_POINT_ACTIONS,
    )


def check_restore_points(ctx: HealthContext) -> CheckResult:
    installed = ctx.which("timeshift") is not None
    path = Path(ctx.timeshift_config)
    missing = installed and not path.exists()
    text = _read(path) if installed and not missing else None
    return assess_restore_points(installed, text, missing)


# ----------------------------------------------------------------------
# 8. Battery (hidden on computers without one)
# ----------------------------------------------------------------------

BATTERY_STATES = {
    "charging": "charging",
    "discharging": "running on battery",
    "full": "fully charged",
    "not charging": "plugged in but not charging",
}


@dataclass(frozen=True)
class BatteryInfo:
    name: str
    charge: int | None          # percent
    state: str | None           # "Charging", "Discharging", ...
    health: float | None        # percent of original capacity


def _battery_dirs(sys_dir: Path) -> list[Path]:
    supply = Path(sys_dir) / "class" / "power_supply"
    try:
        dirs = sorted(supply.glob("BAT*"))
    except OSError:
        return []
    result = []
    for path in dirs:
        kind = _read(path / "type")
        if kind is None or kind.strip() == "Battery":
            result.append(path)
    return result


def has_battery(ctx: HealthContext) -> bool:
    """True if this computer has a battery (laptops)."""
    return bool(_battery_dirs(ctx.sys_dir))


def read_battery(path: Path) -> BatteryInfo:
    charge = _read_int(path / "capacity")
    if charge is not None and not 0 <= charge <= 100:
        charge = None
    state_text = _read(path / "status")
    state = state_text.strip() if state_text and state_text.strip() else None

    health = None
    for full_name, design_name in (
        ("energy_full", "energy_full_design"),
        ("charge_full", "charge_full_design"),
    ):
        full = _read_int(path / full_name)
        design = _read_int(path / design_name)
        if full is not None and design and design > 0 and full >= 0:
            health = full / design * 100
            break
    return BatteryInfo(path.name, charge, state, health)


def _battery_status(battery: BatteryInfo) -> Status:
    if battery.health is None:
        return Status.OK if battery.charge is not None else Status.UNKNOWN
    if battery.health < BATTERY_PROBLEM_HEALTH_PERCENT:
        return Status.PROBLEM
    if battery.health < BATTERY_ATTENTION_HEALTH_PERCENT:
        return Status.ATTENTION
    return Status.OK


def _charge_sentence(battery: BatteryInfo) -> str:
    if battery.charge is None:
        return ""
    state = BATTERY_STATES.get((battery.state or "").lower())
    return f"Battery at {battery.charge}%, {state}." if state else f"Battery at {battery.charge}%."


def assess_battery(batteries: list[BatteryInfo]) -> CheckResult | None:
    """Judge battery health. Returns None (the check is hidden) with no battery."""
    if not batteries:
        return None

    worst = batteries[0]
    worst_status = _battery_status(worst)
    for battery in batteries[1:]:
        status = _battery_status(battery)
        if worse(status, worst_status) is status and status is not worst_status:
            worst, worst_status = battery, status

    if worst_status is Status.UNKNOWN:
        return _unknown("battery", "Couldn't read your battery.")

    parts = []
    if worst_status is not Status.OK and worst.health is not None:
        held = round(min(worst.health, 100))
        parts.append(f"Your battery holds about {held}% of its original charge.")
        if worst_status is Status.PROBLEM:
            parts.append("It may need replacing soon.")
    charge = _charge_sentence(worst)
    if charge:
        parts.append(charge)
    summary = " ".join(parts) or "Your battery is working normally."

    lines = []
    for number, battery in enumerate(batteries, start=1):
        label = "Battery" if len(batteries) == 1 else f"Battery {number}"
        info = []
        if battery.charge is not None:
            info.append(f"{battery.charge}% charged")
        if battery.health is not None:
            info.append(f"holds {round(min(battery.health, 100))}% of its original charge")
        lines.append(f"{label}: " + (", ".join(info) if info else "couldn't be read"))
    return _result("battery", worst_status, summary, "\n".join(lines))


def check_battery(ctx: HealthContext) -> CheckResult | None:
    return assess_battery([read_battery(path) for path in _battery_dirs(ctx.sys_dir)])


# ----------------------------------------------------------------------
# 9. Cleanup
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class CleanupItem:
    label: str
    size: int | None          # space that can be freed; None means it couldn't be measured
    note: str = ""
    action_id: str = ""       # the action that frees it (offered only when size > 0)
    text: str = ""            # replaces the usual "label: size" wording when set


JOURNAL_LIMIT_BYTES = 200 * 1024 ** 2   # what vacuum_journal shrinks the logs to
_JOURNAL_UNITS = {"": 1, "B": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}


def parse_journal_usage(text: str) -> int | None:
    """Bytes from `journalctl --disk-usage` ("... take up 166.6M in the file system.")."""
    match = re.search(r"take up ([\d.]+)\s*([KMGT]?)i?B?\b", text)
    if not match:
        return None
    try:
        return int(float(match.group(1)) * _JOURNAL_UNITS[match.group(2)])
    except (ValueError, KeyError):
        return None


def journal_item(ctx: HealthContext) -> CleanupItem:
    """How much the system logs could shrink (to 200 MB)."""
    label = "Old system logs"
    output = ctx.run(["journalctl", "--disk-usage"], 15.0)
    usage = parse_journal_usage(output.stdout + output.stderr) if output is not None else None
    if usage is None:
        return CleanupItem(label, None)
    freeable = max(usage - JOURNAL_LIMIT_BYTES, 0)
    if freeable == 0:
        return CleanupItem(
            label, 0, action_id="vacuum_journal",
            text=f"{label}: {format_size(usage)} in total, already small",
        )
    return CleanupItem(
        label, freeable, action_id="vacuum_journal",
        text=f"{label}: {format_size(usage)} in total, about {format_size(freeable)} can be freed",
    )


def parse_autoremove(text: str) -> list[str] | None:
    """Package names `apt-get -s autoremove` would remove. None if unrecognized."""
    if not re.search(r"\d+ upgraded, \d+ newly installed, \d+ to remove", text):
        return None
    packages = []
    for line in text.splitlines():
        match = re.match(r"Remv (\S+)", line.strip())
        if match:
            packages.append(match.group(1))
    return packages


def parse_installed_sizes(text: str) -> int | None:
    """Total bytes from dpkg-query's Installed-Size lines (which are in KiB)."""
    total = 0
    found = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            total += int(line) * 1024
            found = True
        except ValueError:
            return None
    return total if found else None


def apt_cache_size(archives: Path) -> int | None:
    """Size of downloaded update files waiting in apt's cache."""
    archives = Path(archives)
    if not archives.is_dir():
        return None
    total = 0
    try:
        for entry in os.scandir(archives):
            if entry.name.endswith(".deb") and entry.is_file(follow_symlinks=False):
                try:
                    total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        return None
    return total


def unused_packages_item(ctx: HealthContext) -> CleanupItem:
    label = "Software nobody uses any more"
    output = ctx.run(["apt-get", "-s", "autoremove"], COMMAND_TIMEOUT_SECONDS)
    packages = parse_autoremove(output.stdout) if output is not None else None
    action = "remove_unused_packages"
    if packages is None:
        return CleanupItem(label, None)
    if not packages:
        return CleanupItem(label, 0, "none", action)
    sizes = ctx.run(
        ["dpkg-query", "-W", "--showformat=${Installed-Size}\\n", *packages],
        30.0,
    )
    size = parse_installed_sizes(sizes.stdout) if sizes is not None else None
    count = _plural(len(packages), "package")
    if size is None:
        # The packages are there even if their size is unknown: still offer the fix.
        return CleanupItem(label, None, count, action)
    return CleanupItem(label, size, count, action)


def assess_cleanup(items: list[CleanupItem]) -> CheckResult:
    measured = [item.size for item in items if item.size is not None]
    if not measured:
        return _unknown("cleanup", "Couldn't work out how much space can be freed.")
    total = sum(measured)

    if total > CLEANUP_ATTENTION_BYTES:
        status = Status.ATTENTION
        summary = f"About {format_size(total)} can be freed safely."
    elif total < 50 * 1000 ** 2:
        status = Status.OK
        summary = "There's nothing much to clean up right now."
    else:
        status = Status.OK
        summary = f"Only about {format_size(total)} could be freed, so there's no need to clean up yet."

    lines = []
    for item in items:
        if item.text:
            lines.append(item.text)
            continue
        if item.size is None:
            value = f"{item.note}, size unknown" if item.note else "couldn't check"
        elif item.note == "none":
            value = "none"
        elif item.note:
            value = f"{item.note} ({format_size(item.size)})"
        else:
            value = format_size(item.size)
        lines.append(f"{item.label}: {value}")
    actions = tuple(
        item.action_id
        for item in items
        if item.action_id and (item.size or (item.size is None and item.note))
    )
    return _result("cleanup", status, summary, "\n".join(lines), actions)


def check_cleanup(ctx: HealthContext) -> CheckResult:
    home = Path(ctx.home)
    items = [
        CleanupItem("Trash", dir_size(home / ".local" / "share" / "Trash"), action_id="empty_trash"),
        CleanupItem(
            "Picture previews", dir_size(home / ".cache" / "thumbnails"), action_id="clear_thumbnails"
        ),
        CleanupItem(
            "Downloaded update files", apt_cache_size(ctx.apt_archives), action_id="clean_package_cache"
        ),
        unused_packages_item(ctx),
        journal_item(ctx),
    ]
    return assess_cleanup(items)


# ----------------------------------------------------------------------
# 10. Internet connection
# ----------------------------------------------------------------------
#
# Only what the computer already knows: NetworkManager's state and its own
# internet check, the routing table and the DNS settings. Everstead sends
# nothing onto the network itself (no pings, no lookups).

RECONNECT_ACTIONS = ("reconnect_network",)

ROUTER_TIP = (
    "If reconnecting doesn't help, restart your router: unplug it, wait 30 seconds, "
    "and plug it back in. If other devices can't get online either, the problem is "
    "probably with your internet provider."
)

KIND_WORDS = {
    "wired": "a cable",
    "wifi": "Wi-Fi",
    "mobile": "mobile broadband",
    "bluetooth": "Bluetooth",
}

CONNECTIVITY_WORDS = {
    "full": "the internet answers",
    "limited": "only the local network answers",
    "portal": "a sign-in page is waiting",
    "none": "nothing answers",
    "unknown": "not known",
}


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def network_details(state: "net.NetworkState") -> str:
    """The facts behind the result, for Show details."""
    lines = []
    main = state.main_connection()
    if main is not None:
        how = KIND_WORDS.get(main.kind, main.type or "a connection")
        devices = ", ".join(i for i in main.interfaces if i)
        lines.append(f"Connection: {main.name or 'unnamed'} ({how}{', ' + devices if devices else ''})")
    vpns = [c.name for c in state.connections if c.vpn]
    if vpns:
        lines.append("VPN: " + ", ".join(vpns))
    if state.manager:
        check = CONNECTIVITY_WORDS.get(state.connectivity, state.connectivity)
        if not state.check_enabled:
            check = "switched off on this computer"
        lines.append(f"Your computer's own internet check: {check}")
        if state.ip4_connectivity != "unknown" or state.ip6_connectivity != "unknown":
            ip6 = CONNECTIVITY_WORDS.get(state.ip6_connectivity, state.ip6_connectivity)
            if state.ip4_connectivity == "full" and state.ip6_connectivity != "full":
                ip6 += " (common, and fine while IPv4 works)"
            lines.append(
                f"  IPv4: {CONNECTIVITY_WORDS.get(state.ip4_connectivity, state.ip4_connectivity)}; "
                f"IPv6: {ip6}"
            )
    lines.append(
        f"Way out to the internet (default route): IPv4 {_yes_no(bool(state.default4))}"
        + (f" ({', '.join(state.default4)})" if state.default4 else "")
        + f", IPv6 {_yes_no(bool(state.default6))}"
        + (f" ({', '.join(state.default6)})" if state.default6 else "")
    )
    if state.dns:
        lines.append("Name lookup (DNS) servers: " + ", ".join(state.dns))
    elif state.local_dns:
        lines.append(f"Name lookups (DNS) go through a local helper at {state.local_dns}")
    else:
        lines.append("Name lookup (DNS) servers: none")
    lines.extend(state.problems)
    lines.append("Everstead only read these settings. It didn't send anything over the internet.")
    return "\n".join(lines)


def assess_network(state: "net.NetworkState") -> CheckResult:
    """Turn the network state into one plain-language result."""
    details = network_details(state)
    has_route = bool(state.default4 or state.default6)
    has_dns = bool(state.dns or state.local_dns)

    def result(status: Status, summary: str, actions: tuple[str, ...] = (), extra: str = "") -> CheckResult:
        text = (extra + "\n\n" + details) if extra else details
        return _result("network", status, summary, text, actions)

    if not state.manager:
        # NetworkManager isn't there (or didn't answer): only the basics can be checked.
        if not has_route:
            return result(Status.PROBLEM, "There's no way out to the internet right now.",
                          extra="Open Network settings and check you're connected. " + ROUTER_TIP)
        if not has_dns:
            return result(Status.PROBLEM, "Names can't be looked up (DNS), so websites won't open.",
                          extra=ROUTER_TIP)
        return result(Status.OK, "Connected. Everstead could only check the basics on this computer.")

    main = state.main_connection()
    if not state.networking_enabled:
        return result(Status.ATTENTION, "Not connected: networking is switched off.",
                      extra="Turn networking on in Network settings, or switch off airplane mode.")
    if main is None:
        if state.state == "connecting" or any(c.state == "activating" for c in state.connections):
            return result(Status.ATTENTION, "Connecting… Give it a moment, then check again.")
        if state.has_wifi and not state.wifi_enabled:
            return result(Status.ATTENTION, "Not connected: Wi-Fi is switched off.",
                          extra="Turn Wi-Fi on in Network settings, or switch off airplane mode "
                                "(some laptops have a key for it).")
        return result(Status.ATTENTION, "Not connected to a network.",
                      extra="Open Network settings to pick a Wi-Fi network, or check the network cable.")

    name = f"“{main.name}”" if main.name else "your connection"
    if main.state == "activating":
        return result(Status.ATTENTION, f"Connecting to {name}… Give it a moment, then check again.")
    if state.connectivity == "portal":
        return result(
            Status.ATTENTION,
            "A sign-in page is waiting (for example hotel or café Wi-Fi). "
            "Open your web browser to sign in.",
        )
    if not has_route:
        return result(
            Status.PROBLEM,
            f"Connected to the router through {name}, but there's no way out to the internet.",
            RECONNECT_ACTIONS,
            "Your computer has no route to the internet. Reconnecting usually fixes this. "
            + ROUTER_TIP,
        )
    if not has_dns:
        return result(
            Status.PROBLEM,
            "Names can't be looked up (DNS), so websites won't open.",
            RECONNECT_ACTIONS,
            "Your computer has no DNS servers, which turn names like example.com into "
            "addresses. Reconnecting usually gets them back. " + ROUTER_TIP,
        )
    ipv6_only = (state.default6 and not state.default4) or (
        state.ip6_connectivity == "full" and state.ip4_connectivity in ("none", "limited")
    )
    if ipv6_only:
        return result(
            Status.PROBLEM,
            "Your internet only partly works (IPv6 only), so many websites won't open.",
            RECONNECT_ACTIONS,
            "The older kind of internet address (IPv4), which most websites still need, "
            "isn't working. Reconnecting usually fixes this. " + ROUTER_TIP,
        )
    if state.connectivity in ("none", "limited"):
        return result(
            Status.PROBLEM,
            f"Connected to the router through {name}, but the internet isn't answering.",
            RECONNECT_ACTIONS,
            "Try reconnecting first. " + ROUTER_TIP,
        )
    if state.connectivity == "full":
        return result(Status.OK, f"Connected and working, through {name}.")
    return result(
        Status.OK,
        f"Connected through {name}. Your computer's own internet check is off, "
        "so Everstead checked the basics only.",
    )


def check_network(ctx: HealthContext) -> CheckResult:
    sources = net.NetworkSources(
        bus=ctx.network_bus or net.NetworkBus(which=ctx.which),
        route4=Path(ctx.proc_dir) / "net" / "route",
        route6=Path(ctx.proc_dir) / "net" / "ipv6_route",
        resolved=ctx.resolved_conf,
        resolv_conf=ctx.resolv_conf,
    )
    return assess_network(net.read_state(sources))


# ----------------------------------------------------------------------
# The list of checks
# ----------------------------------------------------------------------


def _check_drive_health(ctx: HealthContext):
    from horizon.health.drive_health import check_drive_health

    return check_drive_health(ctx)


@dataclass(frozen=True)
class CheckSpec:
    """One health check: its id, title, function, and whether it applies here."""

    id: str
    title: str
    # A check returns one result, several (one per drive), or None (hidden).
    run: Callable[[HealthContext], "CheckResult | list[CheckResult] | None"]
    applies: Callable[[HealthContext], bool] = lambda ctx: True


CHECKS: tuple[CheckSpec, ...] = (
    CheckSpec("disk_space", TITLES["disk_space"], check_disk_space),
    CheckSpec("memory", TITLES["memory"], check_memory),
    CheckSpec("cpu_load", TITLES["cpu_load"], check_cpu_load),
    CheckSpec("temperatures", TITLES["temperatures"], check_temperatures),
    CheckSpec("busy_apps", TITLES["busy_apps"], check_busy_apps),
    CheckSpec("updates", TITLES["updates"], check_updates),
    CheckSpec("failed_services", TITLES["failed_services"], check_failed_services),
    CheckSpec("restore_points", TITLES["restore_points"], check_restore_points),
    CheckSpec("battery", TITLES["battery"], check_battery, applies=has_battery),
    CheckSpec("cleanup", TITLES["cleanup"], check_cleanup),
    CheckSpec("network", TITLES["network"], check_network),
    # One card per drive (see horizon/health/drive_health.py).
    CheckSpec("drive_health", TITLES["drive_health"], _check_drive_health),
)


def run_check(spec: CheckSpec, ctx: HealthContext):
    """Run one check. Never raises; returns None only when the check is hidden.

    Several results (a tuple) come back for checks with one card per item."""
    try:
        result = spec.run(ctx)
        if isinstance(result, list):
            result = tuple(r for r in result if isinstance(r, CheckResult)) or None
        return result
    except Exception:
        return CheckResult(spec.id, spec.title, Status.UNKNOWN, "Couldn't check this right now.")


def applies(spec: CheckSpec, ctx: HealthContext) -> bool:
    """Whether a check applies to this computer. Never raises."""
    try:
        return bool(spec.applies(ctx))
    except Exception:
        return True
