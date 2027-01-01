# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the System Health checks, using fake files and fake command output."""

from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path

import pytest

from horizon.health import checks
from horizon.health.checks import (
    CHECKS,
    GB,
    CommandOutput,
    DriveSpace,
    HealthContext,
    assess_disk,
    assess_memory,
    format_size,
    format_temperature,
    run_check,
)
from horizon.health.models import (
    CheckResult,
    Status,
    headline,
    overall_status,
    short_summary,
)

Usage = namedtuple("Usage", "total used free")


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


class FakeRunner:
    """Answers commands from a table keyed by the program name (argv[0])."""

    def __init__(self, table: dict | None = None):
        self.table = table or {}
        self.calls: list[list[str]] = []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        assert timeout > 0
        key = " ".join(argv[:2]) if " ".join(argv[:2]) in self.table else argv[0]
        answer = self.table.get(key)
        if callable(answer):
            return answer(argv)
        return answer


def out(stdout="", stderr="", code=0):
    return CommandOutput(code, stdout, stderr)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def ctx(tmp_path):
    """A context pointing everything at empty fake folders, with no tools."""
    return HealthContext(
        proc_dir=tmp_path / "proc",
        sys_dir=tmp_path / "sys",
        home=tmp_path / "home",
        apt_archives=tmp_path / "apt-archives",
        apt_check=tmp_path / "apt-check",
        reboot_required=tmp_path / "reboot-required",
        timeshift_config=tmp_path / "timeshift.json",
        state_path=tmp_path / "state" / "health-state.json",
        run=FakeRunner(),
        which=lambda name: None,
        disk_usage=lambda path: (_ for _ in ()).throw(OSError("no disk")),
        device_of=lambda path: 1,
        cpu_count=lambda: 4,
        clock=lambda: 1_000_000.0,
        sleep=lambda seconds: None,
        cpu_sample_seconds=0,
    )


# ----------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------


def result(status: Status, check_id: str = "x") -> CheckResult:
    return CheckResult(check_id, "X", status, "summary")


def test_overall_and_headline_ok():
    results = [result(Status.OK), result(Status.UNKNOWN)]
    assert overall_status(results) is Status.OK
    assert headline(results) == "Your computer is in good shape."
    assert short_summary(results) == "All good"


def test_overall_and_headline_attention():
    results = [result(Status.OK), result(Status.ATTENTION), result(Status.ATTENTION)]
    assert overall_status(results) is Status.ATTENTION
    assert headline(results) == "Your computer is fine, but 2 things could use a look."
    assert short_summary(results) == "2 things to look at"
    assert headline([result(Status.ATTENTION)]) == "Your computer is fine, but 1 thing could use a look."


def test_overall_and_headline_problem():
    results = [result(Status.ATTENTION), result(Status.PROBLEM)]
    assert overall_status(results) is Status.PROBLEM
    assert headline(results) == "1 problem needs your attention."
    assert headline(results + [result(Status.PROBLEM)]) == "2 problems need your attention."
    assert short_summary(results) == "1 problem to fix"


def test_result_to_dict():
    data = CheckResult("memory", "Memory", Status.ATTENTION, "s", "d", ("a",)).to_dict()
    assert data == {
        "id": "memory", "title": "Memory", "status": "attention",
        "summary": "s", "details": "d", "actionIds": ["a"], "page": "", "facts": {},
    }


def test_format_helpers():
    assert format_size(500) == "500 bytes"
    assert format_size(2_400_000_000) == "2.4 GB"
    assert format_size(412_000_000_000) == "412 GB"
    assert format_size(5 * GB) == "5 GB"
    assert format_size(8 * 1024 ** 3, binary=True) == "8 GB"
    assert format_temperature(67) == "67°C (153°F)"


def test_every_check_has_a_unique_id_and_title():
    ids = [spec.id for spec in CHECKS]
    assert len(ids) == len(set(ids)) == 12
    assert set(ids) == set(checks.TITLES)


def test_run_check_never_raises():
    def broken(ctx):
        raise RuntimeError("boom")

    spec = checks.CheckSpec("memory", "Memory", broken)
    outcome = run_check(spec, HealthContext())
    assert outcome.status is Status.UNKNOWN
    assert outcome.summary


def test_every_check_survives_an_empty_system(ctx):
    """With no files and no tools, every check returns UNKNOWN or a sensible result."""
    for spec in CHECKS:
        outcome = run_check(spec, ctx)
        if spec.id in ("battery", "busy_apps"):     # no battery; no background watch
            assert outcome is None
            continue
        assert isinstance(outcome, CheckResult)
        assert outcome.id == spec.id
        assert outcome.summary


# ----------------------------------------------------------------------
# 1. Storage space
# ----------------------------------------------------------------------


def drive(free_fraction=None, free=None, total=1000 * GB, system=True, name="main drive"):
    if free is None:
        free = int(total * free_fraction)
    return DriveSpace(name, "/", total, free, system)


def test_disk_ok():
    outcome = assess_disk([drive(0.6)])
    assert outcome.status is Status.OK
    assert outcome.summary == "You have plenty of space: 600 GB free on your main drive."


def test_disk_attention_and_edge():
    assert assess_disk([drive(0.15)]).status is Status.OK          # exactly 15% free
    outcome = assess_disk([drive(0.14)])
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Your main drive is 86% full (140 GB free)."


def test_disk_problem_by_percent_and_edge():
    assert assess_disk([drive(0.05)]).status is Status.ATTENTION   # exactly 5% free
    outcome = assess_disk([drive(0.049)])
    assert outcome.status is Status.PROBLEM
    assert "almost full" in outcome.summary


def test_disk_problem_by_bytes_and_edge():
    # 60 GB drive: 5 GB free is 8% (ATTENTION by percent), not yet a PROBLEM.
    assert assess_disk([drive(free=5 * GB, total=60 * GB)]).status is Status.ATTENTION
    outcome = assess_disk([drive(free=5 * GB - 1, total=60 * GB)])
    assert outcome.status is Status.PROBLEM
    assert outcome.summary.startswith("Your main drive is almost full: only")


def test_disk_byte_rule_only_for_system_drives():
    data = drive(free=4 * GB, total=20 * GB, system=False, name="drive “data”")
    assert assess_disk([drive(0.5), data]).status is Status.OK


def test_disk_worst_drive_is_reported():
    data = drive(0.10, system=False, name="drive “data”")
    outcome = assess_disk([drive(0.5), data])
    assert outcome.status is Status.ATTENTION
    assert "drive “data”" in outcome.summary
    assert outcome.details.count("\n") == 1


def test_disk_unknown_when_nothing_readable(ctx):
    outcome = checks.check_disk_space(ctx)
    assert outcome.status is Status.UNKNOWN


def test_gather_drives_deduplicates_and_skips(ctx, tmp_path):
    write(
        ctx.proc_dir / "self" / "mounts",
        "\n".join([
            "/dev/nvme0n1p2 / ext4 rw 0 0",
            "/dev/nvme0n1p1 /boot/efi vfat rw 0 0",
            "/dev/sdb1 /media/alex/USB vfat rw 0 0",
            "/dev/loop3 /snap/core/1 squashfs ro 0 0",
            "tmpfs /run/user/1000 tmpfs rw 0 0",
            "/dev/sda1 /mnt/data\\040drive ext4 rw 0 0",
            "garbage",
        ]),
    )
    sizes = {"/": Usage(100 * GB, 0, 50 * GB), "/mnt/data drive": Usage(200 * GB, 0, 20 * GB)}
    ctx.disk_usage = lambda path: sizes.get(path, Usage(100 * GB, 0, 50 * GB))
    drives = checks.gather_drives(ctx)
    # Home is on the same device as "/", so it is not listed twice.
    assert [d.mount for d in drives] == ["/", "/mnt/data drive"]
    assert drives[1].name == "drive “data drive”"
    assert drives[1].system is False
    outcome = checks.check_disk_space(ctx)
    assert outcome.status is Status.ATTENTION   # data drive is 90% full


def test_gather_drives_separate_home(ctx):
    write(ctx.proc_dir / "self" / "mounts", f"/dev/sda2 / ext4 rw 0 0\n/dev/sda3 {ctx.home} ext4 rw 0 0\n")
    ctx.disk_usage = lambda path: Usage(100 * GB, 0, 50 * GB)
    assert [d.name for d in checks.gather_drives(ctx)] == ["main drive", "home folder drive"]


def test_gather_drives_without_mounts_uses_device_ids(ctx):
    ctx.disk_usage = lambda path: Usage(100 * GB, 0, 50 * GB)
    ctx.device_of = lambda path: 7
    assert len(checks.gather_drives(ctx)) == 1


# ----------------------------------------------------------------------
# 2. Memory
# ----------------------------------------------------------------------


def meminfo(total=16_000_000, available=8_000_000, swap_total=2_000_000, swap_free=2_000_000):
    return (
        f"MemTotal:       {total} kB\nMemFree:  100 kB\n"
        f"MemAvailable:   {available} kB\nSwapTotal: {swap_total} kB\nSwapFree: {swap_free} kB\n"
    )


def test_memory_ok():
    outcome = assess_memory(meminfo())
    assert outcome.status is Status.OK
    assert outcome.summary.startswith("You're using")


def test_memory_attention_needs_low_memory_and_busy_swap():
    low = 1_500_000  # 9.4% of 16,000,000
    assert assess_memory(meminfo(available=low, swap_free=1_000_000)).status is Status.OK  # swap exactly 50%
    outcome = assess_memory(meminfo(available=low, swap_free=999_000))
    assert outcome.status is Status.ATTENTION
    assert "low on memory" in outcome.summary
    # Plenty of swap free: no warning.
    assert assess_memory(meminfo(available=low)).status is Status.OK


def test_memory_attention_edge_at_ten_percent():
    assert assess_memory(meminfo(available=1_600_000, swap_free=0)).status is Status.OK
    assert assess_memory(meminfo(available=1_599_999, swap_free=0)).status is Status.ATTENTION


def test_memory_problem_and_edge():
    assert assess_memory(meminfo(available=800_000)).status is Status.OK          # exactly 5%
    outcome = assess_memory(meminfo(available=799_999))
    assert outcome.status is Status.PROBLEM
    assert "almost out of memory" in outcome.summary


def test_memory_without_swap():
    outcome = assess_memory(meminfo(swap_total=0, swap_free=0))
    assert outcome.status is Status.OK
    assert "No backup memory" in outcome.details


def test_memory_missing_and_malformed(ctx):
    assert checks.check_memory(ctx).status is Status.UNKNOWN
    assert assess_memory("nonsense\nMemTotal: lots kB").status is Status.UNKNOWN
    assert assess_memory("MemTotal: 0 kB\nMemAvailable: 0 kB").status is Status.UNKNOWN


def test_memory_reads_proc(ctx):
    write(ctx.proc_dir / "meminfo", meminfo())
    assert checks.check_memory(ctx).status is Status.OK


# ----------------------------------------------------------------------
# 3. Processor load
# ----------------------------------------------------------------------


def stat_line(pid, name, utime, stime):
    fields = ["S"] + ["0"] * 10 + [str(utime), str(stime)] + ["0"] * 30
    return f"{pid} ({name}) " + " ".join(fields)


def test_parse_proc_stat_handles_odd_names():
    assert checks.parse_proc_stat(stat_line(1, "Web Content (x)", 10, 5)) == ("Web Content (x)", 15)
    assert checks.parse_proc_stat("garbage") is None
    assert checks.parse_proc_stat("1 (a) S 1 2") is None


def test_busiest_processes_ranks_by_cpu_used():
    before = {"1": ("firefox", 100), "2": ("gnome-shell", 50), "3": ("idle", 5), "4": ("firefox", 10)}
    after = {"1": ("firefox", 150), "2": ("gnome-shell", 90), "3": ("idle", 5), "4": ("firefox", 20),
             "5": ("new", 999), "6": ("bash", 51)}
    after["2"] = ("gnome-shell", 120)
    assert checks.busiest_processes(before, after) == ["gnome-shell", "firefox"]


def test_cpu_ok_and_edge():
    assert checks.assess_cpu(4.0, 4, []).status is Status.OK      # exactly the core count
    outcome = checks.assess_cpu(1.2, 4, ["firefox"])
    assert outcome.status is Status.OK
    assert "Busiest right now: firefox" in outcome.details


def test_cpu_counts_real_cores_not_threads():
    # 0.6.54 (Dec 31): "24 cores" on a 12-core, 24-thread processor.
    info = "".join(f"processor\t: {n}\nphysical id\t: 0\ncore id\t\t: {n % 12}\n\n" for n in range(24))
    assert checks.physical_cores(info) == 12
    outcome = checks.assess_cpu(3.0, 24, [], 12)
    assert "This processor has 12 cores (24 threads), so up to 24 is normal." in outcome.details
    assert "24 cores" not in outcome.details
    assert "has 4 cores, so up to 4" in checks.assess_cpu(1.0, 4, [], 4).details
    # Two processors: core ids repeat, physical ids tell them apart.
    two = "".join(f"processor\t: {n}\nphysical id\t: {n // 4}\ncore id\t\t: {n % 4}\n\n" for n in range(8))
    assert checks.physical_cores(two) == 8


def test_cpu_without_core_ids_never_says_cores():
    assert checks.physical_cores("processor\t: 0\nBogoMIPS\t: 50.00\n") is None
    details = checks.assess_cpu(1.0, 4, []).details
    assert "room for 4 tasks at once" in details and "core" not in details


def test_cpu_reads_cpuinfo(ctx):
    write(ctx.proc_dir / "loadavg", "1.00 1.00 1.00 2/500 1234\n")
    write(ctx.proc_dir / "cpuinfo", "".join(f"processor\t: {n}\nphysical id\t: 0\ncore id\t\t: {n // 2}\n\n" for n in range(8)))
    ctx.cpu_count = lambda: 8
    assert "4 cores (8 threads)" in checks.check_cpu_load(ctx).details


def test_cpu_attention():
    outcome = checks.assess_cpu(4.01, 4, [])
    assert outcome.status is Status.ATTENTION
    assert "very busy" in outcome.summary


def test_cpu_missing_and_malformed(ctx):
    assert checks.check_cpu_load(ctx).status is Status.UNKNOWN
    write(ctx.proc_dir / "loadavg", "abc def")
    assert checks.check_cpu_load(ctx).status is Status.UNKNOWN
    assert checks.assess_cpu(1.0, None, []).status is Status.UNKNOWN


def test_cpu_reads_proc(ctx):
    write(ctx.proc_dir / "loadavg", "5.50 3.00 2.00 2/500 1234\n")
    write(ctx.proc_dir / "42" / "stat", stat_line(42, "blender", 10, 0))
    write(ctx.proc_dir / "self" / "mounts", "")

    def tick(_seconds):
        write(ctx.proc_dir / "42" / "stat", stat_line(42, "blender", 500, 20))

    ctx.sleep = tick
    outcome = checks.check_cpu_load(ctx)
    assert outcome.status is Status.ATTENTION   # 5.5 > 4 cores
    assert "blender" in outcome.details


# ----------------------------------------------------------------------
# 4. Temperatures
# ----------------------------------------------------------------------


def hwmon(ctx, index, chip, sensors):
    base = ctx.sys_dir / "class" / "hwmon" / f"hwmon{index}"
    write(base / "name", chip + "\n")
    for number, (value, crit) in enumerate(sensors, start=1):
        write(base / f"temp{number}_input", str(value))
        if crit is not None:
            write(base / f"temp{number}_crit", str(crit))


def test_temperatures_ok(ctx):
    hwmon(ctx, 0, "k10temp", [(55000, None)])
    hwmon(ctx, 1, "amdgpu", [(50000, 100000), (52000, 110000)])
    hwmon(ctx, 2, "nvme", [(38000, 84850)])
    hwmon(ctx, 3, "r8169_0_800:00", [(99000, None)])   # unknown chip: ignored
    outcome = checks.check_temperatures(ctx)
    assert outcome.status is Status.OK
    assert outcome.summary == "Everything is running at a normal temperature."
    assert outcome.details.splitlines() == [
        "Processor: 55°C (131°F)",
        "Graphics card: 52°C (126°F)",
        "Main drive: 38°C (100°F)",
    ]


def test_temperature_thresholds_with_critical_value():
    assert checks.sensor_status(89.9, 100) is Status.OK
    assert checks.sensor_status(90.0, 100) is Status.ATTENTION
    assert checks.sensor_status(99.9, 100) is Status.ATTENTION
    assert checks.sensor_status(100.0, 100) is Status.PROBLEM


def test_temperature_thresholds_without_critical_value():
    assert checks.sensor_status(84.9, None) is Status.OK
    assert checks.sensor_status(85.0, None) is Status.ATTENTION
    assert checks.sensor_status(94.9, None) is Status.ATTENTION
    assert checks.sensor_status(95.0, None) is Status.PROBLEM


def test_temperatures_attention(ctx):
    hwmon(ctx, 0, "coretemp", [(60000, None)])
    hwmon(ctx, 1, "nvme", [(76000, 84850)])
    outcome = checks.check_temperatures(ctx)
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Your main drive is running hot: 76°C (169°F)."


def test_temperatures_problem(ctx):
    hwmon(ctx, 0, "k10temp", [(96000, None)])
    outcome = checks.check_temperatures(ctx)
    assert outcome.status is Status.PROBLEM
    assert outcome.summary.startswith("Your processor is too hot: 96°C (205°F).")


def test_temperatures_numbers_duplicate_parts(ctx):
    hwmon(ctx, 0, "amdgpu", [(50000, None)])
    hwmon(ctx, 1, "amdgpu", [(40000, None)])
    hwmon(ctx, 2, "nvme", [(30000, None)])
    hwmon(ctx, 3, "nvme", [(31000, None)])
    names = [line.split(":")[0] for line in checks.check_temperatures(ctx).details.splitlines()]
    assert names == ["Graphics card", "Graphics card 2", "Main drive", "Drive 2"]


def test_temperatures_missing_and_malformed(ctx):
    assert checks.check_temperatures(ctx).status is Status.UNKNOWN       # no hwmon folder
    hwmon(ctx, 0, "k10temp", [])
    write(ctx.sys_dir / "class" / "hwmon" / "hwmon0" / "temp1_input", "hot")
    write(ctx.sys_dir / "class" / "hwmon" / "hwmon0" / "temp2_input", "999999999")
    outcome = checks.check_temperatures(ctx)
    assert outcome.status is Status.UNKNOWN
    assert outcome.summary == "Couldn't read temperatures on this computer."


def test_temperatures_ignores_bad_critical_value(ctx):
    hwmon(ctx, 0, "k10temp", [(70000, 0)])
    assert checks.check_temperatures(ctx).status is Status.OK


# ----------------------------------------------------------------------
# 5. Updates
# ----------------------------------------------------------------------


def updates_ctx(ctx, apt_check=None, apt_list=None):
    ctx.run = FakeRunner({str(ctx.apt_check): apt_check, "apt list": apt_list})
    return ctx


def test_updates_ok(ctx):
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=out(stderr="0;0")))
    assert outcome.status is Status.OK
    assert outcome.summary == "Your software is up to date."
    assert "doesn't go online" in outcome.details


def test_updates_attention(ctx):
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=out(stderr="61;0")))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "61 updates are waiting."
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=out(stderr="1;1")))
    assert outcome.summary == "1 update is waiting, including 1 security update."
    assert outcome.status is Status.ATTENTION


def test_updates_restart_needed(ctx):
    write(ctx.reboot_required, "*** System restart required ***")
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=out(stderr="0;0")))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Restart your computer to finish installing updates."


def test_updates_security_problem_after_seven_days(ctx):
    updates_ctx(ctx, apt_check=out(stderr="5;2"))
    start = 1_000_000.0
    ctx.clock = lambda: start
    assert checks.check_updates(ctx).status is Status.ATTENTION   # first seen now
    saved = json.loads(ctx.state_path.read_text())
    assert saved["security_updates_first_seen"] == start

    ctx.clock = lambda: start + 7 * 86400 - 1
    assert checks.check_updates(ctx).status is Status.ATTENTION   # just under 7 days

    ctx.clock = lambda: start + 7 * 86400
    outcome = checks.check_updates(ctx)
    assert outcome.status is Status.PROBLEM
    assert outcome.summary.startswith("2 security updates have been waiting for 7 days.")


def test_updates_security_clock_resets_when_installed(ctx):
    updates_ctx(ctx, apt_check=out(stderr="5;2"))
    checks.check_updates(ctx)
    updates_ctx(ctx, apt_check=out(stderr="0;0"))
    checks.check_updates(ctx)
    assert "security_updates_first_seen" not in json.loads(ctx.state_path.read_text())


def test_updates_corrupt_state_file_is_ignored(ctx):
    write(ctx.state_path, "{not json")
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=out(stderr="3;1")))
    assert outcome.status is Status.ATTENTION


def test_updates_fallback_to_apt_list(ctx):
    listing = (
        "Listing...\n"
        "firefox/noble-updates,noble-security 130.0 amd64 [upgradable from: 129.0]\n"
        "vim/noble-updates 2:9.1 amd64 [upgradable from: 2:9.0]\n"
    )
    outcome = checks.check_updates(updates_ctx(ctx, apt_check=None, apt_list=out(listing)))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "2 updates are waiting, including 1 security update."


def test_updates_missing_tools(ctx):
    outcome = checks.check_updates(updates_ctx(ctx))
    assert outcome.status is Status.UNKNOWN
    assert outcome.summary == "Couldn't check for waiting updates."


def test_updates_malformed_output(ctx):
    outcome = checks.check_updates(
        updates_ctx(ctx, apt_check=out(stderr="E: oops"), apt_list=out("total nonsense"))
    )
    assert outcome.status is Status.UNKNOWN
    assert checks.parse_apt_check("12;x") is None
    assert checks.parse_apt_list("Listing...\n") == (0, 0)


def test_updates_apt_check_failure_falls_back(ctx):
    outcome = checks.check_updates(
        updates_ctx(ctx, apt_check=out(stderr="E: broken", code=1), apt_list=out("Listing...\n"))
    )
    assert outcome.status is Status.OK


# ----------------------------------------------------------------------
# 6. Background services
# ----------------------------------------------------------------------

FAILED = (
    "snap-snapd-27738.mount loaded failed failed Mount unit for snapd, revision 27738\n"
    "cups.service loaded failed failed CUPS Scheduler\n"
)


def services_ctx(ctx, system=None, user=None):
    ctx.run = FakeRunner({"systemctl --failed": system, "systemctl --user": user})
    return ctx


def test_services_ok(ctx):
    outcome = checks.check_failed_services(services_ctx(ctx, out(""), out("")))
    assert outcome.status is Status.OK
    assert outcome.summary == "All background services are running normally."


def test_services_attention_lists_descriptions(ctx):
    user = out("● pipewire.service loaded failed failed PipeWire Multimedia Service\n")
    outcome = checks.check_failed_services(services_ctx(ctx, out(FAILED), user))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "3 background services have stopped working."
    assert "• CUPS Scheduler" in outcome.details
    assert "• PipeWire Multimedia Service" in outcome.details
    assert "cups.service" not in outcome.details


def test_services_single(ctx):
    outcome = checks.check_failed_services(
        services_ctx(ctx, out("x.service loaded failed failed\n"), out(""))
    )
    assert outcome.summary == "1 background service has stopped working."
    assert "• x.service" in outcome.details   # no description: falls back to the name


def test_services_missing_tool(ctx):
    outcome = checks.check_failed_services(services_ctx(ctx))
    assert outcome.status is Status.UNKNOWN


def test_services_malformed_output(ctx):
    outcome = checks.check_failed_services(services_ctx(ctx, out("Failed to connect to bus"), None))
    assert outcome.status is Status.UNKNOWN


def test_services_one_side_unavailable(ctx):
    outcome = checks.check_failed_services(services_ctx(ctx, out(FAILED), None))
    assert outcome.status is Status.ATTENTION
    assert "couldn't check the services for your account" in outcome.details



# Turned off on purpose (0.6.49 beta feedback) ---------------------------

WAIT_ONLINE = "NetworkManager-wait-online.service loaded failed failed Network Manager Wait Online\n"


def show(*units):
    """`systemctl show` output: (unit, UnitFileState, ActiveState) for each."""
    return out("\n\n".join(f"Id={u}\nUnitFileState={f}\nActiveState={a}" for u, f, a in units) + "\n")


def wait_online_ctx(ctx, state, failed=WAIT_ONLINE):
    ctx.run = FakeRunner({"systemctl --failed": out(failed), "systemctl --user": out(""),
                          "systemctl show": state})
    return ctx


def test_enabled_and_failed_is_reported_with_its_state(ctx):
    outcome = checks.check_failed_services(wait_online_ctx(
        ctx, show(("NetworkManager-wait-online.service", "enabled", "failed"))))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "1 background service has stopped working."
    assert "Stopped working:\n• Network Manager Wait Online (failed)" in outcome.details


def test_disabled_and_failed_is_not_a_problem(ctx):
    outcome = checks.check_failed_services(wait_online_ctx(
        ctx, show(("NetworkManager-wait-online.service", "disabled", "failed"))))
    assert outcome.status is Status.OK
    assert outcome.summary == "All background services are running normally."
    assert "Turned off, so not a problem:\n• Network Manager Wait Online (failed)" in outcome.details
    call = next(c for c in ctx.run.calls if c[:2] == ["systemctl", "show"])
    assert call[-2:] == ["--", "NetworkManager-wait-online.service"] and "ActiveState" in call


def test_masked_is_not_a_problem(ctx):
    outcome = checks.check_failed_services(wait_online_ctx(
        ctx, show(("NetworkManager-wait-online.service", "masked", "inactive"))))
    assert outcome.status is Status.OK
    assert "Turned off, so not a problem:\n• Network Manager Wait Online (inactive)" in outcome.details


def test_static_and_failed_is_still_reported(ctx):
    failed = "fwupd-refresh.service loaded failed failed Refresh fwupd metadata\n"
    outcome = checks.check_failed_services(wait_online_ctx(
        ctx, show(("fwupd-refresh.service", "static", "failed")), failed))
    assert outcome.status is Status.ATTENTION
    assert "Stopped working:\n• Refresh fwupd metadata (failed)" in outcome.details


def test_no_unit_file_state_is_still_reported(ctx):
    failed = "run-x.mount loaded failed failed Some mount\n"
    outcome = checks.check_failed_services(wait_online_ctx(ctx, show(("run-x.mount", "", "failed")), failed))
    assert outcome.status is Status.ATTENTION


def test_unreadable_state_keeps_reporting_the_failure(ctx):
    for state in (None, out("", "Failed to connect to bus", 1)):
        outcome = checks.check_failed_services(wait_online_ctx(ctx, state))
        assert outcome.status is Status.ATTENTION
        assert "Stopped working:\n• Network Manager Wait Online\n" in outcome.details + "\n"


def test_user_services_are_checked_too(ctx):
    ctx.run = FakeRunner({
        "systemctl --failed": out(""),
        "systemctl --user": out("● pipewire.service loaded failed failed PipeWire Multimedia Service\n"),
        "systemctl show": show(("pipewire.service", "disabled", "failed")),
    })
    outcome = checks.check_failed_services(ctx)
    assert outcome.status is Status.OK
    call = next(c for c in ctx.run.calls if c[:2] == ["systemctl", "show"])
    assert call[2] == "--user"


def test_parse_unit_states():
    text = "Id=a.service\nUnitFileState=disabled\nActiveState=failed\n\nId=b.service\nUnitFileState=\n"
    assert checks.parse_unit_states(text) == {"a.service": {"UnitFileState": "disabled", "ActiveState": "failed"},
                                              "b.service": {"UnitFileState": ""}}


# Snap leftovers ------------------------------------------------------

SNAP_LEFTOVERS = (
    "snap-snapd-27738.mount loaded failed failed Mount unit for snapd, revision 27738\n"
    "snap-snapd-28332.mount loaded failed failed Mount unit for snapd, revision 28332\n"
)
SNAP_LIST = """Name               Version   Rev    Tracking       Publisher   Notes
core22             20260824  2955   latest/stable  canonical**  base
gnome-42-2204      0+git.4   263    latest/stable  canonical**  -
snapd              2.66      28254  latest/stable  canonical**  snapd
snapd              2.65      27100  latest/stable  canonical**  snapd,disabled
"""


def snap_ctx(ctx, system, snap_list=SNAP_LIST, user=None):
    ctx.run = FakeRunner({
        "systemctl --failed": out(system),
        "systemctl --user": user or out(""),
        "snap list": out(snap_list) if isinstance(snap_list, str) else snap_list,
    })
    return ctx


def test_snap_mount_revision_parsing():
    assert checks.snap_mount_revision("snap-snapd-27738.mount") == ("snapd", "27738")
    assert checks.snap_mount_revision(r"snap-gnome\x2d42\x2d2204-247.mount") == ("gnome-42-2204", "247")
    assert checks.snap_mount_revision("snap-hello-x1.mount") == ("hello", "x1")
    assert checks.snap_mount_revision("snap.mount") is None
    assert checks.snap_mount_revision("snap-snapd.mount") is None
    assert checks.snap_mount_revision("snapd.service") is None
    assert checks.snap_mount_revision("home-snap-1.mount") is None


def test_parse_snap_list():
    snaps = checks.parse_snap_list(SNAP_LIST)
    assert snaps["snapd"] == {"28254": {"snapd"}, "27100": {"snapd", "disabled"}}
    assert snaps["gnome-42-2204"] == {"263": set()}
    assert checks.parse_snap_list("error: cannot communicate with server") is None
    assert checks.parse_snap_list("") is None


def test_services_only_snap_leftovers_is_ok(ctx):
    outcome = checks.check_failed_services(snap_ctx(ctx, SNAP_LEFTOVERS))
    assert outcome.status is Status.OK
    assert outcome.summary == (
        "Nothing has stopped working. (2 leftovers from old app updates are harmless.)"
    )
    assert "• Mount unit for snapd, revision 27738" in outcome.details
    assert "• Mount unit for snapd, revision 28332" in outcome.details
    assert "already been replaced" in outcome.details


def test_services_single_leftover_wording(ctx):
    unit = "snap-snapd-27738.mount loaded failed failed Mount unit for snapd, revision 27738\n"
    outcome = checks.check_failed_services(snap_ctx(ctx, unit))
    assert outcome.summary == (
        "Nothing has stopped working. (1 leftover from an old app update is harmless.)"
    )


def test_services_hyphenated_snap_leftover(ctx):
    unit = "snap-gnome\\x2d42\\x2d2204-247.mount loaded failed failed Mount unit for gnome-42-2204, revision 247\n"
    assert checks.check_failed_services(snap_ctx(ctx, unit)).status is Status.OK


def test_services_mix_lists_real_failures_first(ctx):
    system = "cups.service loaded failed failed CUPS Scheduler\n" + SNAP_LEFTOVERS
    outcome = checks.check_failed_services(snap_ctx(ctx, system))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "1 background service has stopped working."
    lines = outcome.details.splitlines()
    assert lines[:2] == ["Stopped working:", "• CUPS Scheduler"]
    assert "Harmless leftovers from old app updates:" in lines
    assert lines.index("Harmless leftovers from old app updates:") > 1


def test_services_snap_mount_still_installed_is_a_real_failure(ctx):
    unit = "snap-snapd-28254.mount loaded failed failed Mount unit for snapd, revision 28254\n"
    outcome = checks.check_failed_services(snap_ctx(ctx, unit))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "1 background service has stopped working."
    assert "leftover" not in outcome.details


def test_services_broken_snap_revision(ctx):
    broken_list = SNAP_LIST + "snapd              2.67      28400  latest/stable  canonical**  snapd,broken\n"
    unit = "snap-snapd-28400.mount loaded failed failed Mount unit for snapd, revision 28400\n"
    outcome = checks.check_failed_services(snap_ctx(ctx, unit, broken_list))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "An app-installer component (snapd) is damaged."
    assert "• snapd, revision 28400" in outcome.details
    assert "Stopped working" not in outcome.details   # not counted twice


def test_services_broken_revision_alongside_leftovers(ctx):
    broken_list = SNAP_LIST.replace("snapd,disabled", "snapd,broken")
    outcome = checks.check_failed_services(snap_ctx(ctx, SNAP_LEFTOVERS, broken_list))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "An app-installer component (snapd) is damaged."
    assert "• snapd, revision 27100" in outcome.details
    assert "Harmless leftovers" in outcome.details


def test_services_snap_missing_keeps_failures_real(ctx):
    outcome = checks.check_failed_services(snap_ctx(ctx, SNAP_LEFTOVERS, snap_list=None))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "2 background services have stopped working."
    assert "leftover" not in outcome.details


def test_services_snap_command_fails_keeps_failures_real(ctx):
    failing = out("", "error: cannot communicate with server", code=1)
    assert checks.check_failed_services(snap_ctx(ctx, SNAP_LEFTOVERS, failing)).status is Status.ATTENTION
    garbled = out("something unexpected\n")
    assert checks.check_failed_services(snap_ctx(ctx, SNAP_LEFTOVERS, garbled)).status is Status.ATTENTION


def test_services_snap_not_asked_without_snap_failures(ctx):
    checks.check_failed_services(snap_ctx(ctx, "cups.service loaded failed failed CUPS\n"))
    assert ["snap", "list", "--all"] not in ctx.run.calls


# ----------------------------------------------------------------------
# 7. Restore points
# ----------------------------------------------------------------------


def timeshift(ctx, config: dict | str | None):
    ctx.which = lambda name: "/usr/bin/timeshift" if name == "timeshift" else None
    if config is not None:
        write(ctx.timeshift_config, config if isinstance(config, str) else json.dumps(config))
    return ctx


def test_restore_points_ok(ctx):
    outcome = checks.check_restore_points(
        timeshift(ctx, {"do_first_run": "false", "schedule_monthly": "true", "schedule_daily": "false",
                        "backup_device_uuid": "be60-84"})
    )
    assert outcome.status is Status.OK
    assert "Schedule: monthly" in outcome.details


def test_restore_points_no_schedule(ctx):
    outcome = checks.check_restore_points(
        timeshift(ctx, {"schedule_monthly": "false", "backup_device_uuid": "be60-84"}))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Restore points are set up, but none are made automatically."


def test_restore_points_not_installed(ctx):
    outcome = checks.check_restore_points(ctx)
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Restore points aren't set up. They let you undo a bad update."


def test_restore_points_installed_never_set_up(ctx):
    assert checks.check_restore_points(timeshift(ctx, None)).status is Status.ATTENTION
    first_run = timeshift(ctx, {"do_first_run": "true", "schedule_daily": "true"})
    assert checks.check_restore_points(first_run).status is Status.ATTENTION


def test_restore_points_malformed_config(ctx):
    assert checks.check_restore_points(timeshift(ctx, "{broken")).status is Status.UNKNOWN
    assert checks.check_restore_points(timeshift(ctx, "[1, 2]")).status is Status.UNKNOWN


def test_restore_points_unreadable_config(ctx):
    timeshift(ctx, {"schedule_daily": "true"})
    ctx.timeshift_config.chmod(0)
    try:
        if ctx.timeshift_config.exists() and not _readable(ctx.timeshift_config):
            assert checks.check_restore_points(ctx).status is Status.UNKNOWN
    finally:
        ctx.timeshift_config.chmod(0o644)


def _readable(path):
    try:
        path.read_text()
        return True
    except OSError:
        return False


# ----------------------------------------------------------------------
# 8. Battery
# ----------------------------------------------------------------------


def battery(ctx, name="BAT0", **files):
    base = ctx.sys_dir / "class" / "power_supply" / name
    write(base / "type", "Battery\n")
    for key, value in files.items():
        write(base / key, f"{value}\n")


def test_battery_hidden_on_desktops(ctx):
    write(ctx.sys_dir / "class" / "power_supply" / "AC" / "type", "Mains\n")
    assert checks.has_battery(ctx) is False
    assert checks.check_battery(ctx) is None
    spec = next(s for s in CHECKS if s.id == "battery")
    assert checks.applies(spec, ctx) is False


def test_battery_ok(ctx):
    battery(ctx, capacity=82, status="Charging", energy_full=45000000, energy_full_design=50000000)
    assert checks.has_battery(ctx)
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.OK
    assert outcome.summary == "Battery at 82%, charging."
    assert "holds 90% of its original charge" in outcome.details


def test_battery_attention_and_edge(ctx):
    battery(ctx, capacity=50, status="Discharging", charge_full=7000, charge_full_design=10000)
    assert checks.check_battery(ctx).status is Status.OK          # exactly 70%
    battery(ctx, charge_full=6500)
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == (
        "Your battery holds about 65% of its original charge. Battery at 50%, running on battery."
    )


def test_battery_problem_and_edge(ctx):
    battery(ctx, capacity=100, status="Full", energy_full=5000, energy_full_design=10000)
    assert checks.check_battery(ctx).status is Status.ATTENTION   # exactly 50%
    battery(ctx, energy_full=4999)
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.PROBLEM
    assert "may need replacing" in outcome.summary
    assert outcome.summary.endswith("Battery at 100%, fully charged.")


def test_battery_without_health_information(ctx):
    battery(ctx, capacity=40, status="Not charging")
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.OK
    assert outcome.summary == "Battery at 40%, plugged in but not charging."


def test_battery_malformed(ctx):
    battery(ctx, capacity="lots", status="", energy_full="x", energy_full_design=0)
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.UNKNOWN
    assert outcome.summary == "Couldn't read your battery."


def test_battery_worst_of_two(ctx):
    battery(ctx, "BAT0", capacity=90, energy_full=90, energy_full_design=100)
    battery(ctx, "BAT1", capacity=80, energy_full=40, energy_full_design=100)
    outcome = checks.check_battery(ctx)
    assert outcome.status is Status.PROBLEM
    assert "Battery 2:" in outcome.details


# ----------------------------------------------------------------------
# 9. Cleanup
# ----------------------------------------------------------------------

AUTOREMOVE = """NOTE: This is only a simulation!
Reading package lists...
The following packages will be REMOVED:
  libold1 libold2:i386
0 upgraded, 0 newly installed, 2 to remove and 65 not upgraded.
Remv libold1 [1.0]
Remv libold2:i386 [2.0]
"""


def cleanup_ctx(ctx, autoremove=None, sizes=None):
    ctx.run = FakeRunner({"apt-get": autoremove, "dpkg-query": sizes})
    return ctx


def fill(path: Path, size: int):
    write(path, "x" * size)


def test_cleanup_ok_when_little_to_free(ctx):
    ctx.apt_archives.mkdir()
    outcome = checks.check_cleanup(cleanup_ctx(ctx, out("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")))
    assert outcome.status is Status.OK
    assert outcome.summary == "There's nothing much to clean up right now."
    assert "Software nobody uses any more: none" in outcome.details


def test_cleanup_counts_every_source(ctx):
    fill(ctx.apt_archives / "a.deb", 1000)
    fill(ctx.apt_archives / "notes.txt", 5000)                 # not a package: ignored
    fill(ctx.home / ".local/share/Trash/files/old.txt", 300)
    fill(ctx.home / ".cache/thumbnails/large/x.png", 200)
    outcome = checks.check_cleanup(cleanup_ctx(ctx, out(AUTOREMOVE), out("100\n50\n")))
    assert outcome.details.splitlines() == [
        "Trash: 300 bytes",
        "Picture previews: 200 bytes",
        "Downloaded update files: 1 KB",
        "Software nobody uses any more: 2 packages (154 KB)",
        "Old system logs: couldn't check",
    ]
    calls = ctx.run.calls
    assert calls[0] == ["apt-get", "-s", "autoremove"]
    assert calls[1][-2:] == ["libold1", "libold2:i386"]
    # Every item with something to free offers its fix (Task B).
    assert outcome.action_ids == (
        "empty_trash", "clear_thumbnails", "clean_package_cache", "remove_unused_packages",
    )


def test_cleanup_offers_no_fix_for_empty_items(ctx):
    ctx.apt_archives.mkdir()
    outcome = checks.check_cleanup(
        cleanup_ctx(ctx, out("0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."))
    )
    assert outcome.action_ids == ()


def test_cleanup_offers_package_fix_when_size_unknown(ctx):
    outcome = checks.check_cleanup(cleanup_ctx(ctx, out(AUTOREMOVE), None))
    assert "remove_unused_packages" in outcome.action_ids


# System logs (gap G7) -------------------------------------------------


def test_parse_journal_usage():
    text = "Archived and active journals take up 166.6M in the file system."
    assert checks.parse_journal_usage(text) == int(166.6 * 1024 ** 2)
    assert checks.parse_journal_usage("... take up 1.5G in the file system.") == int(1.5 * 1024 ** 3)
    assert checks.parse_journal_usage("... take up 512.0K in the file system.") == 512 * 1024
    assert checks.parse_journal_usage("... take up 8B in the file system.") == 8
    assert checks.parse_journal_usage("Failed to get usage") is None


def journal_ctx(ctx, usage_text):
    ctx.run = FakeRunner({"journalctl": out(usage_text) if usage_text else None})
    return ctx


def test_journal_small_offers_no_fix(ctx):
    item = checks.journal_item(journal_ctx(ctx, "Journals take up 166.6M in the file system."))
    assert item.size == 0
    assert item.text == "Old system logs: 175 MB in total, already small"
    assert checks.assess_cleanup([item]).action_ids == ()


def test_journal_large_offers_vacuum(ctx):
    item = checks.journal_item(journal_ctx(ctx, "Journals take up 1.2G in the file system."))
    assert item.size == int(1.2 * 1024 ** 3) - 200 * 1024 ** 2
    assert "about 1.1 GB can be freed" in item.text
    outcome = checks.assess_cleanup([item])
    assert outcome.action_ids == ("vacuum_journal",)
    assert outcome.status is Status.ATTENTION     # over 1 GB can be freed


def test_journal_unreadable(ctx):
    item = checks.journal_item(journal_ctx(ctx, None))
    assert item.size is None
    assert checks.assess_cleanup([item]).status is Status.UNKNOWN


# Fix buttons on other checks -------------------------------------------


def test_update_fixes():
    assert checks.assess_updates((0, 0), False, None).action_ids == (
        "open_software_updater", "refresh_software_lists",
    )
    assert checks.assess_updates((4, 1), False, None).action_ids == (
        "install_updates", "open_software_updater", "refresh_software_lists",
    )
    assert checks.assess_updates(None, True, None).action_ids == ("refresh_software_lists",)
    assert checks.assess_updates(None, False, None).action_ids == ()


def test_restore_point_fixes_only_when_timeshift_is_set_up():
    on = checks.assess_restore_points(
        True, '{"schedule_monthly": "true", "backup_device_uuid": "x"}', False)
    assert on.action_ids == ("create_restore_point", "list_restore_points")
    off = checks.assess_restore_points(
        True, '{"schedule_monthly": "false", "backup_device_uuid": "x"}', False)
    assert off.action_ids == ("create_restore_point", "list_restore_points")
    # Not installed / not set up: offer to set them up instead (gap G5).
    setup = ("open_restore_point_setup",)
    assert checks.assess_restore_points(False, None, False).action_ids == setup
    assert checks.assess_restore_points(True, None, True).action_ids == setup
    assert checks.assess_restore_points(
        True, '{"do_first_run": "true", "backup_device_uuid": "x"}', False).action_ids == setup


def test_restore_points_without_a_backup_drive_are_not_set_up():
    # Timeshift opened but no place chosen to save restore points.
    outcome = checks.assess_restore_points(
        True, '{"do_first_run": "false", "schedule_monthly": "true", "backup_device_uuid": ""}', False)
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "Restore points are installed but haven't been set up yet."


def test_cleanup_attention_and_edge(ctx, monkeypatch):
    ctx.apt_archives.mkdir()
    sizes = {"Trash": 0}
    monkeypatch.setattr(checks, "dir_size", lambda path: sizes.get(path.name, 0))
    sizes["Trash"] = 1 * GB
    assert checks.check_cleanup(cleanup_ctx(ctx)).status is Status.OK      # exactly 1 GB
    sizes["Trash"] = 2_400_000_000
    outcome = checks.check_cleanup(cleanup_ctx(ctx))
    assert outcome.status is Status.ATTENTION
    assert outcome.summary == "About 2.4 GB can be freed safely."
    assert "Software nobody uses any more: couldn't check" in outcome.details


def test_cleanup_middle_amount_message(ctx, monkeypatch):
    ctx.apt_archives.mkdir()
    monkeypatch.setattr(checks, "dir_size", lambda path: 400_000_000 if path.name == "Trash" else 0)
    outcome = checks.check_cleanup(cleanup_ctx(ctx))
    assert outcome.summary == "Only about 400 MB could be freed, so there's no need to clean up yet."


def test_cleanup_missing_everything(ctx, monkeypatch):
    monkeypatch.setattr(checks, "dir_size", lambda path: None)
    outcome = checks.check_cleanup(cleanup_ctx(ctx))
    assert outcome.status is Status.UNKNOWN


def test_cleanup_malformed_output(ctx):
    outcome = checks.check_cleanup(cleanup_ctx(ctx, out("E: could not open lock file"), None))
    assert outcome.status is Status.OK    # the folders were still measured (empty)
    assert "Software nobody uses any more: couldn't check" in outcome.details
    assert checks.parse_autoremove("garbage") is None
    assert checks.parse_installed_sizes("12\nabc\n") is None


def test_cleanup_package_sizes_unavailable(ctx):
    outcome = checks.check_cleanup(cleanup_ctx(ctx, out(AUTOREMOVE), None))
    assert "2 packages, size unknown" in outcome.details


def test_dir_size(tmp_path):
    assert checks.dir_size(tmp_path / "missing") == 0
    fill(tmp_path / "d" / "a", 10)
    fill(tmp_path / "d" / "sub" / "b", 5)
    link = tmp_path / "d" / "link"
    link.symlink_to(tmp_path / "d" / "sub")
    # The link itself is counted, but it is not followed.
    assert checks.dir_size(tmp_path / "d") == 15 + link.lstat().st_size


# ----------------------------------------------------------------------
# The command runner
# ----------------------------------------------------------------------


def test_run_command_missing_tool():
    assert checks.run_command(["horizon-no-such-tool-xyz"], 5) is None
    assert checks.run_command(["/nonexistent/tool"], 5) is None
    assert checks.run_command([], 5) is None


def test_run_command_real_tool_and_timeout():
    result = checks.run_command(["echo", "hello"], 5)
    assert result is not None and result.stdout.strip() == "hello"
    assert checks.run_command(["sleep", "5"], 0.2) is None


def test_run_command_stops_on_shutdown():
    try:
        checks.stop_all_commands()
        assert checks.run_command(["echo", "hi"], 5) is None
    finally:
        checks.allow_commands()


def test_the_update_tool_link_is_there_even_when_up_to_date():
    """Dec 14: people can always check for updates by hand."""
    up_to_date = checks.assess_updates((0, 0), False, None)
    assert up_to_date.status is checks.Status.OK
    assert "open_software_updater" in up_to_date.action_ids
    assert "install_updates" not in up_to_date.action_ids
    assert "open_software_updater" in checks.assess_updates((0, 0), True, None).action_ids
    assert "open_software_updater" in checks.assess_updates((2, 0), False, None).action_ids
