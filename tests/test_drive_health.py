# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive health (SMART): reading UDisks2, judging drives, and the Health cards."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication

from horizon.health import drive_health as dh
from horizon.health.checks import CHECKS, CommandOutput, HealthContext, run_check
from horizon.health.models import CheckResult, Status
from horizon.system import udisks

U = "org.freedesktop.UDisks2."
HDD_PATH = "/org/freedesktop/UDisks2/drives/BACKUP_HDD_1_00BXBB0_WD_RD2U71SH"
NVME_PATH = "/org/freedesktop/UDisks2/drives/TEAM_TM8FPW002T_TPBF2401170030202317"
USB_PATH = "/org/freedesktop/UDisks2/drives/SanDisk_Ultra_1234"
NOW = 1_796_960_000.0


def ata_props(**changes):
    props = {"SmartSupported": True, "SmartEnabled": True, "SmartUpdated": int(NOW - 600),
             "SmartFailing": False, "SmartPowerOnSeconds": 29379600,
             "SmartTemperature": 308.15, "SmartNumAttributesFailing": 0,
             "SmartNumAttributesFailedInThePast": 0, "SmartNumBadSectors": 0,
             "SmartSelftestStatus": "success", "SmartSelftestPercentRemaining": 0}
    props.update(changes)
    return props


def nvme_props(**changes):
    props = {"SmartUpdated": int(NOW - 600), "SmartCriticalWarning": [], "SmartPowerOnHours": 13200,
             "SmartTemperature": 312, "SmartSelftestStatus": "success",
             "SmartSelftestPercentRemaining": -1}
    props.update(changes)
    return props


def objects(nvme_interface=True, hdd=None, nvme=None, usb=True):
    """This PC's drives as UDisks2 lists them (Zorin 18, Dec 10), plus a USB stick."""
    found = {
        HDD_PATH: {U + "Drive": {"Vendor": "", "Model": "Example HDD 8000", "Size": 8001563222016,
                                 "RotationRate": 5640, "Removable": False, "ConnectionBus": ""},
                   U + "Drive.Ata": hdd if hdd is not None else ata_props()},
        NVME_PATH: {U + "Drive": {"Vendor": "", "Model": "Example NVMe 2000", "Size": 2048408248320,
                                  "RotationRate": 0, "Removable": False, "ConnectionBus": ""}},
        "/org/freedesktop/UDisks2/block_devices/sda": {
            U + "Block": {"Drive": HDD_PATH, "PreferredDevice": "/dev/sda"}},
        "/org/freedesktop/UDisks2/block_devices/sda1": {
            U + "Block": {"Drive": HDD_PATH, "PreferredDevice": "/dev/sda1"},
            U + "Partition": {}, U + "Filesystem": {"MountPoints": []}},
        "/org/freedesktop/UDisks2/block_devices/nvme0n1": {
            U + "Block": {"Drive": NVME_PATH, "PreferredDevice": "/dev/nvme0n1"}},
        "/org/freedesktop/UDisks2/block_devices/nvme0n1p2": {
            U + "Block": {"Drive": NVME_PATH, "PreferredDevice": "/dev/nvme0n1p2"},
            U + "Partition": {}, U + "Filesystem": {"MountPoints": ["/"]}},
    }
    if nvme_interface:
        found[NVME_PATH][U + "NVMe.Controller"] = nvme if nvme is not None else nvme_props()
    if usb:
        found[USB_PATH] = {U + "Drive": {"Vendor": "SanDisk", "Model": "Ultra", "Size": 64 * 10**9,
                                         "RotationRate": -1, "Removable": True, "ConnectionBus": "usb"}}
        found["/org/freedesktop/UDisks2/block_devices/sdb"] = {
            U + "Block": {"Drive": USB_PATH, "PreferredDevice": "/dev/sdb"}}
    return found


def ata_attrs(reallocated=0, pending=0, uncorrectable=0, crc=0):
    """SmartGetAttributes rows: (id, name, flags, value, worst, threshold, pretty, unit, extra)."""
    return [
        [5, "reallocated-sector-count", 51, 200, 200, 140, reallocated, 3, {}],
        [9, "power-on-hours", 50, 89, 89, 0, 29379600000, 2, {}],
        [194, "temperature-celsius-2", 34, 117, 111, 0, 308150, 4, {}],
        [197, "current-pending-sector", 50, 200, 200, 0, pending, 3, {}],
        [198, "offline-uncorrectable", 48, 100, 253, 0, uncorrectable, 3, {}],
        [199, "udma-crc-error-count", 50, 200, 200, 0, crc, 1, {}],
    ]


def nvme_attrs(**changes):
    raw = {"avail_spare": 100, "spare_thresh": 5, "percent_used": 4, "media_errors": 0,
           "unsafe_shutdowns": 115, "wctemp": 356, "cctemp": 358}
    raw.update(changes)
    return {key: {"type": "x", "data": value} for key, value in raw.items()}   # busctl's shape


class FakeBus:
    def __init__(self, objs=None, hdd_attrs=None, nvme_raw=None, fail=False, smart_fail=False):
        self.objs = objs if objs is not None else objects()
        self.hdd_attrs = hdd_attrs if hdd_attrs is not None else ata_attrs()
        self.nvme_raw = nvme_raw if nvme_raw is not None else nvme_attrs()
        self.fail, self.smart_fail = fail, smart_fail
        self.reads = []

    def managed_objects(self):
        if self.fail:
            raise udisks.UDisksError("no bus")
        return self.objs

    def read_smart(self, path, interface):
        self.reads.append((path, interface))
        if self.smart_fail:
            raise udisks.UDisksError("no")
        return self.hdd_attrs if interface == udisks.ATA else self.nvme_raw


@pytest.fixture
def ctx(tmp_path):
    # /sys/block/sda -> …/ata3/…, as on a typical PC.
    target = tmp_path / "sys" / "devices" / "pci0000:00" / "ata3" / "host2" / "block" / "sda"
    target.mkdir(parents=True)
    (tmp_path / "sys" / "block").mkdir()
    (tmp_path / "sys" / "block" / "sda").symlink_to(target)
    return HealthContext(state_path=tmp_path / "state" / "health-state.json", sys_dir=tmp_path / "sys",
                         which=lambda name: None, clock=lambda: NOW, kernel_log=lambda: "")


def run(ctx, bus, kernel=""):
    ctx.drive_bus = bus
    ctx.kernel_log = (lambda: kernel) if kernel is not None else (lambda: None)
    return dh.check_drive_health(ctx)


def by_kind(results):
    return {("hdd" if "hard drive" in r.title else "nvme"): r for r in results}


# Kernel lines from a real PC (Dec 10): one hiccup on the 8 TB drive.
HICCUP = """ata1: SATA link down (SStatus 0 SControl 300)
ata3: SATA link up 6.0 Gbps (SStatus 133 SControl 300)
ata3.00: exception Emask 0x0 SAct 0x8 SErr 0x50000 action 0x6 frozen
ata3.00: failed command: READ FPDMA QUEUED
ata3: hard resetting link
ata3: SATA link up 6.0 Gbps (SStatus 133 SControl 300)
ata3.00: configured for UDMA/133
ata3: EH complete"""


# ----------------------------------------------------------------------
# The drives on a typical PC: both fine
# ----------------------------------------------------------------------


def test_this_pcs_drives(ctx):
    results = run(ctx, FakeBus())
    assert isinstance(results, list) and len(results) == 2          # the USB stick has no card
    cards = by_kind(results)
    hdd, nvme = cards["hdd"], cards["nvme"]
    assert hdd.title == "Drive health: 8 TB hard drive"
    assert nvme.title == "Drive health: 2 TB SSD, your main drive"
    assert hdd.status is Status.OK and nvme.status is Status.OK
    assert hdd.summary == "No signs of wear. 35°C (95°F). About 11 months of use."
    assert nvme.summary == "No signs of wear: 4% of its expected life used. 39°C (102°F). About 18 months of use."
    assert hdd.id == "drive_health:BACKUP_HDD_1_00BXBB0_WD_RD2U71SH"
    assert "Unsafe shutdowns (power lost or forced off): 115" in nvme.details
    assert "It never starts a test on the drive." in hdd.details
    assert hdd.page == nvme.page == ""


def test_one_hiccup_is_mentioned_but_not_yellow(ctx):
    hdd = by_kind(run(ctx, FakeBus(), kernel=HICCUP))["hdd"]
    assert hdd.status is Status.OK
    assert "one brief connection hiccup" in hdd.summary
    assert hdd.page == "recentProblems"
    assert "Connection failures or link resets since start-up: 1" in hdd.details


# ----------------------------------------------------------------------
# Connection problems versus a drive wearing out
# ----------------------------------------------------------------------


def test_repeated_link_resets_point_to_the_cable(ctx):
    hdd = by_kind(run(ctx, FakeBus(), kernel=HICCUP + "\n" + HICCUP))["hdd"]
    assert hdd.status is Status.ATTENTION and hdd.page == "recentProblems"
    assert "failed and was reset 2 times" in hdd.summary
    assert "cable" in hdd.summary and "not a worn-out drive" in hdd.summary
    assert "back up" not in hdd.summary.lower()


def test_new_crc_errors_point_to_the_cable(ctx):
    run(ctx, FakeBus(hdd_attrs=ata_attrs(crc=3)))               # first look: an old count
    first = by_kind(run(ctx, FakeBus(hdd_attrs=ata_attrs(crc=3))))["hdd"]
    assert first.status is Status.OK and "None are new" in first.details
    later = by_kind(run(ctx, FakeBus(hdd_attrs=ata_attrs(crc=7))))["hdd"]
    assert later.status is Status.ATTENTION
    assert "new connection errors" in later.summary and "cable" in later.summary
    ctx.clock = lambda: NOW + 8 * 86400                          # a week on, no more new ones
    assert by_kind(run(ctx, FakeBus(hdd_attrs=ata_attrs(crc=7))))["hdd"].status is Status.OK


@pytest.mark.parametrize("attrs, status, words", [
    (ata_attrs(reallocated=8), Status.ATTENTION, "replaced 8 worn-out areas"),
    (ata_attrs(reallocated=150), Status.PROBLEM, "replaced 150 worn-out areas"),
    (ata_attrs(pending=2), Status.PROBLEM, "2 areas it couldn't read"),
    (ata_attrs(uncorrectable=1), Status.PROBLEM, "1 area it couldn't read"),
])
def test_wearing_out(ctx, attrs, status, words):
    hdd = by_kind(run(ctx, FakeBus(hdd_attrs=attrs)))["hdd"]
    assert hdd.status is status and words in hdd.summary
    assert "back up" in hdd.summary.lower() and "cable" not in hdd.summary
    assert hdd.page == "recentProblems"


def test_drive_says_it_is_failing(ctx):
    bus = FakeBus(objs=objects(hdd=ata_props(SmartFailing=True)))
    hdd = by_kind(run(ctx, bus))["hdd"]
    assert hdd.status is Status.PROBLEM and "reports that it's failing" in hdd.summary


def test_hot_hard_drive(ctx):
    bus = FakeBus(objs=objects(hdd=ata_props(SmartTemperature=273.15 + 57)))
    hdd = by_kind(run(ctx, bus))["hdd"]
    assert hdd.status is Status.ATTENTION and "running hot (57°C" in hdd.summary


def test_attributes_unreadable_falls_back_to_udisks_counts(ctx):
    bus = FakeBus(objs=objects(hdd=ata_props(SmartNumBadSectors=4)), smart_fail=True)
    hdd = by_kind(run(ctx, bus))["hdd"]
    assert hdd.status is Status.PROBLEM and "4 areas it couldn't read" in hdd.summary
    assert "couldn't be read this time" in hdd.details


# ----------------------------------------------------------------------
# NVMe
# ----------------------------------------------------------------------


@pytest.mark.parametrize("props, raw, status, words", [
    (nvme_props(SmartCriticalWarning=["spare"]), nvme_attrs(), Status.PROBLEM, "spare space is running out"),
    (nvme_props(SmartCriticalWarning=["readonly"]), nvme_attrs(), Status.PROBLEM, "read-only"),
    (nvme_props(), nvme_attrs(percent_used=93), Status.ATTENTION, "93% of its expected life"),
    (nvme_props(), nvme_attrs(percent_used=104), Status.PROBLEM, "104% of its expected life"),
    (nvme_props(), nvme_attrs(media_errors=3), Status.ATTENTION, "3 errors reading or writing"),
    (nvme_props(), nvme_attrs(avail_spare=4), Status.PROBLEM, "spare space is used up"),
    (nvme_props(SmartTemperature=273 + 84), nvme_attrs(), Status.ATTENTION, "running hot"),
])
def test_nvme_problems(ctx, props, raw, status, words):
    nvme = by_kind(run(ctx, FakeBus(objs=objects(nvme=props), nvme_raw=raw)))["nvme"]
    assert nvme.status is status and words in nvme.summary


def test_nvme_resets(ctx):
    kernel = "nvme nvme0: I/O 12 QID 3 timeout, reset controller\nnvme nvme0: I/O 7 QID 1 timeout, reset controller"
    nvme = by_kind(run(ctx, FakeBus(), kernel=kernel))["nvme"]
    assert nvme.status is Status.ATTENTION and "had to be reset 2 times" in nvme.summary


# ----------------------------------------------------------------------
# Distros and odd cases
# ----------------------------------------------------------------------

# UDisks2 reads NVMe health from 2.10: Zorin 18, Ubuntu 24.04, Mint 22 and
# Pop!_OS 24.04 have it; Pop!_OS 22.04 (UDisks2 2.9.4) doesn't.
DISTROS = {
    "zorin18": (True, 'NAME="Zorin OS"\nVERSION_ID="18"\nID=zorin\nID_LIKE="ubuntu debian"'),
    "ubuntu2404": (True, 'NAME="Ubuntu"\nVERSION_ID="24.04"\nID=ubuntu'),
    "mint22": (True, 'NAME="Linux Mint"\nVERSION_ID="22"\nID=linuxmint\nID_LIKE="ubuntu debian"'),
    "popos2204": (False, 'NAME="Pop!_OS"\nVERSION_ID="22.04"\nID=pop\nID_LIKE="ubuntu debian"'),
}


@pytest.mark.parametrize("distro", sorted(DISTROS))
def test_each_distro(ctx, distro):
    has_nvme_health, _os_release = DISTROS[distro]
    cards = by_kind(run(ctx, FakeBus(objs=objects(nvme_interface=has_nvme_health))))
    assert cards["hdd"].status is Status.OK
    if has_nvme_health:
        assert cards["nvme"].status is Status.OK
    else:      # never silently missing: the card says why
        assert cards["nvme"].status is Status.UNKNOWN
        assert "can't report this drive's health" in cards["nvme"].summary
        assert "2.10" in cards["nvme"].details


def test_no_drive_service(ctx):
    result = run(ctx, FakeBus(fail=True))
    assert isinstance(result, CheckResult) and result.status is Status.UNKNOWN
    assert result.id == "drive_health"


def test_no_smart_drives_hides_the_check(ctx):
    only_usb = {k: v for k, v in objects().items() if "SanDisk" in k or k.endswith("sdb")}
    assert run(ctx, FakeBus(objs=only_usb)) is None


def test_sleeping_drive_is_not_woken(ctx):
    bus = FakeBus(objs=objects(hdd=ata_props(SmartUpdated=0)))
    hdd = by_kind(run(ctx, bus))["hdd"]
    assert hdd.status is Status.UNKNOWN and "asleep" in hdd.summary
    assert (HDD_PATH, udisks.ATA) not in bus.reads


def test_two_drives_of_the_same_size_get_their_model(ctx):
    objs = objects()
    objs[HDD_PATH + "2"] = {U + "Drive": {"Vendor": "", "Model": "ST8000DM004", "Size": 8001563222016,
                                          "RotationRate": 5400}, U + "Drive.Ata": ata_props()}
    titles = sorted(r.title for r in run(ctx, FakeBus(objs=objs)))
    assert "Drive health: 8 TB hard drive (ST8000DM004)" in titles
    assert "Drive health: 8 TB hard drive (Example HDD 8000)" in titles


def test_registered_check_never_raises(ctx):
    spec = next(s for s in CHECKS if s.id == "drive_health")
    ctx.drive_bus = FakeBus()
    outcome = run_check(spec, ctx)
    assert isinstance(outcome, tuple) and len(outcome) == 2


# ----------------------------------------------------------------------
# Reading the kernel's messages and /sys
# ----------------------------------------------------------------------


def test_link_problems_counts_incidents_on_this_port_only():
    assert dh.link_problems(HICCUP, "ata3") == 1
    assert dh.link_problems(HICCUP, "ata1") == 1          # "link down": an empty port at start-up
    assert dh.link_problems(HICCUP, "ata2") == 0
    assert dh.link_problems(HICCUP, "") == 0
    assert dh.link_problems("ata13: hard resetting link", "ata1") == 0


def test_port_of(tmp_path):
    target = tmp_path / "devices" / "pci0000:00" / "0000:00:17.0" / "ata3" / "host2" / "block" / "sda"
    target.mkdir(parents=True)
    (tmp_path / "block").mkdir()
    (tmp_path / "block" / "sda").symlink_to(target)
    assert dh.port_of("sda", tmp_path) == "ata3"
    assert dh.port_of("nvme0n1", tmp_path) == "nvme0"
    assert dh.port_of("sdz", tmp_path) == ""
    assert dh.port_of("../etc", tmp_path) == ""


class Runner:
    def __init__(self, *outputs):
        self.outputs, self.calls = list(outputs), []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        return self.outputs.pop(0) if self.outputs else None


def test_read_kernel_log(ctx, monkeypatch):
    from horizon.system import problem_logs

    monkeypatch.setattr(problem_logs, "can_read_system_journal", lambda: True)
    ctx.which = lambda name: "/usr/bin/" + name
    ctx.run = Runner(CommandOutput(0, HICCUP, ""))
    assert dh.read_kernel_log(ctx) == HICCUP
    assert ctx.run.calls[0][-1].startswith("--grep=") and "-k" in ctx.run.calls[0]
    # journalctl without pattern support: read it all, filter here.
    ctx.run = Runner(CommandOutput(1, "", "Compiled without pattern matching support"),
                     CommandOutput(0, "audit: noise\n" + HICCUP, ""))
    text = dh.read_kernel_log(ctx)
    assert "audit" not in text and "ata3: hard resetting link" in text
    ctx.run = Runner(CommandOutput(1, "", "-- No entries --"))
    assert dh.read_kernel_log(ctx) == ""
    monkeypatch.setattr(problem_logs, "can_read_system_journal", lambda: False)
    assert dh.read_kernel_log(ctx) is None


def test_link_resets_not_checked_without_permission(ctx):
    hdd = by_kind(run(ctx, FakeBus(), kernel=None))["hdd"]
    assert hdd.status is Status.OK and "not checked" in hdd.details


# ----------------------------------------------------------------------
# UDisks2: read-only, never a password prompt
# ----------------------------------------------------------------------


def test_read_smart_is_read_only_and_never_prompts():
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps({"type": "a{sv}", "data": [{"a": 1}]}), "")

    bus = udisks.UDisksBus()
    bus.which = lambda name: "/usr/bin/busctl"
    bus.run = fake_run
    assert bus.read_smart(NVME_PATH, udisks.NVME_CONTROLLER) == {"a": 1}
    argv = calls[0]
    assert "--allow-interactive-authorization=no" in argv
    assert argv[argv.index("--") + 3:] == [udisks.NVME_CONTROLLER, "SmartGetAttributes", "a{sv}", "0"]
    for path, interface in ((NVME_PATH, udisks.DRIVE), ("/etc/passwd", udisks.ATA),
                            (HDD_PATH, "org.freedesktop.UDisks2.Drive.Ata.SmartSelftestStart")):
        with pytest.raises(udisks.UDisksError):
            bus.read_smart(path, interface)
    assert len(calls) == 1


def test_no_self_test_can_be_started():
    source = Path(dh.__file__).read_text() + Path(udisks.__file__).read_text()
    assert "SmartSelftestStart" not in source and "SmartUpdate\"" not in source


# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------


def test_helpers():
    assert dh.size_text(8001563222016) == "8 TB"
    assert dh.size_text(2048408248320) == "2 TB"
    assert dh.size_text(500107862016) == "500 GB"
    assert dh.size_text(1_500_000_000_000) == "1.5 TB"
    assert dh.use_text(8161) == "about 11 months of use"
    assert dh.use_text(30) == "less than 2 days of use"
    assert dh.use_text(24 * 40) == "about 40 days of use"
    assert dh.use_text(24 * 365 * 3) == "about 3 years of use"
    assert dh.celsius(308.15) == pytest.approx(35.0)
    assert dh.celsius(0) is None


# ----------------------------------------------------------------------
# The Health service and the command bar: one card per drive
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_service_shows_one_card_per_drive(app, ctx):
    from horizon.health.service import HealthService
    from horizon.health.checks import CheckSpec

    bus = FakeBus(hdd_attrs=ata_attrs(pending=1))
    ctx.drive_bus = bus
    spec = next(s for s in CHECKS if s.id == "drive_health")
    other = CheckSpec("memory", "Memory", lambda c: CheckResult("memory", "Memory", Status.OK, "fine"))
    service = HealthService(context=ctx, checks=(other, spec))
    service.refresh()
    deadline = time.time() + 5
    while service.checking and time.time() < deadline:
        app.processEvents()
        time.sleep(0.005)
    ids = [r["id"] for r in service.results]
    assert ids[0] == "drive_health:BACKUP_HDD_1_00BXBB0_WD_RD2U71SH"     # the problem comes first
    assert set(ids) == {"memory", "drive_health:BACKUP_HDD_1_00BXBB0_WD_RD2U71SH",
                        "drive_health:TEAM_TM8FPW002T_TPBF2401170030202317"}
    assert service.overall == "problem" and service.headline == "1 problem needs your attention."
    assert service.results[0]["page"] == "recentProblems"


def test_command_bar_shows_the_drive_cards(app):
    from horizon.assistant.assistant import AssistantService
    from horizon.assistant.matcher import Matcher

    from PySide6.QtCore import QObject, Signal

    class Settings:
        def value(self, key, default=None):
            return default

        def setValue(self, key, value):
            pass

    class Health(QObject):
        resultsChanged = Signal()

        def __init__(self):
            super().__init__()
            self.results = [
                {"id": "drive_health:A", "status": "ok", "actionIds": []},
                {"id": "drive_health:B", "status": "problem", "actionIds": []},
                {"id": "memory", "status": "ok", "actionIds": []},
            ]

        def recheck(self, ids):
            return True

    match = Matcher().match("is my hard drive failing")
    assert match.intent.id == "drive_health"
    health = Health()
    service = AssistantService(health=health, settings=Settings(), help_topics=[])
    service._answer = {"checks": ["drive_health"], "actions": []}
    service._update_checks()
    assert [r["id"] for r in service.checkResults] == ["drive_health:A", "drive_health:B"]


# ----------------------------------------------------------------------
# One rule for the drive card and Recent problems (Dec 10)
# ----------------------------------------------------------------------

from horizon import error_explainer  # noqa: E402
from horizon.system import drive_links  # noqa: E402
from horizon.system import error_patterns as ep  # noqa: E402
from horizon.system.problem_logs import LogEntry  # noqa: E402

# What Recent problems gets for the 10:00 hiccup: the error-level lines only.
HICCUP_ERRORS = [
    "ata3.00: exception Emask 0x0 SAct 0x8 SErr 0x50000 action 0x6 frozen",
    "ata3: SError: { PHYRdyChg CommWake }",
    "ata3.00: failed command: READ FPDMA QUEUED",
    "ata3.00: cmd 60/08:18:00:08:00/00:00:00:00:00/40 tag 3 ncq dma 4096 in",
    "ata3.00: status: { DRDY }",
]


def recent_drive_group(lines, crc=False):
    entries = [LogEntry(NOW + i, "kernel", line, "journal") for i, line in enumerate(lines)]
    groups, _hidden = error_explainer.group_problems(entries, ep.load_patterns(),
                                                     new_crc_errors=lambda: crc)
    return next(g for g in groups if g["reading"]["id"] == "sata_link")


def test_shared_rule():
    assert drive_links.is_hiccup(1, False) and not drive_links.needs_attention(1, False)
    assert drive_links.needs_attention(2, False) and not drive_links.is_hiccup(2, False)
    assert drive_links.needs_attention(1, True) and not drive_links.is_hiccup(1, True)
    assert not drive_links.is_hiccup(0, False) and not drive_links.needs_attention(0, False)
    assert drive_links.incidents_by_port(HICCUP_ERRORS) == {"ata3": 1}
    assert drive_links.incidents_by_port(HICCUP.splitlines()) == {"ata1": 1, "ata3": 1}


def test_one_hiccup_is_worth_knowing_in_recent_problems():
    group = recent_drive_group(HICCUP_ERRORS)
    assert group["seriousness"] == "info" and group["seriousnessText"] == "Worth knowing"
    assert "nothing to do unless it happens again" in group["reading"]["explanation"]
    assert group["reading"]["steps"][0] == "Nothing to do now."


def test_repeats_or_new_crc_errors_need_attention_in_recent_problems():
    assert recent_drive_group(HICCUP_ERRORS * 2)["seriousness"] == "attention"
    assert recent_drive_group(HICCUP_ERRORS, crc=True)["seriousness"] == "attention"
    assert "Back up" in recent_drive_group(HICCUP_ERRORS * 2)["reading"]["steps"][0]


@pytest.mark.parametrize("times, crc", [(1, False), (2, False), (1, True), (3, True)])
def test_card_and_recent_problems_agree(ctx, times, crc):
    """The same events give the same verdict on the drive card and in Recent problems."""
    hdd_attrs = ata_attrs(crc=0)
    if crc:                                  # a first look, then new CRC errors
        run(ctx, FakeBus(hdd_attrs=ata_attrs(crc=1)))
        hdd_attrs = ata_attrs(crc=5)
    card = by_kind(run(ctx, FakeBus(hdd_attrs=hdd_attrs), kernel="\n".join([HICCUP] * times)))["hdd"]
    fresh = drive_links.any_new_crc_errors(dh._state_file(ctx), NOW)
    assert fresh is crc
    recent = recent_drive_group(HICCUP_ERRORS * times, crc=fresh)
    if drive_links.needs_attention(times, crc):
        assert card.status is Status.ATTENTION and recent["seriousness"] == "attention"
    else:
        assert card.status is Status.OK and recent["seriousness"] == "info"


def test_nvme_single_reset_is_a_hiccup(ctx):
    nvme = by_kind(run(ctx, FakeBus(), kernel="nvme nvme0: I/O 12 QID 3 timeout, reset controller"))["nvme"]
    assert nvme.status is Status.OK and "Nothing to do unless it happens again" in nvme.summary
    assert nvme.page == "recentProblems"
