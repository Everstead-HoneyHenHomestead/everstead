# SPDX-License-Identifier: GPL-3.0-or-later
"""Drives step D2: Format, with every safety rule from docs/design/DRIVES.md.

Uses the same pretend computers as test_drives.py (Zorin, Mint, Pop!_OS,
an internal data drive, a busy drive, USB sticks). Every UDisks2 call goes
to a fake bus, except the opt-in loop-device test at the end, which formats
only an image file it makes itself (HORIZON_LOOP_TESTS=1).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from horizon import drive_format as f
from horizon import drives as d
from horizon.system import storage
from horizon.system import udisks as u

from test_drives import (
    BASES,
    GB,
    TB,
    TIMESHIFT_UUID,
    UD,
    FakeBus,
    Machine,
    Runner,
    ServiceBus,
    app,  # noqa: F401  (pytest fixture)
    internal_data_drive,
    make_bus,
    mint_pc,
    pop_pc,
    usb_stick,
    wait_until,
    zorin_pc,
)

NO_USERS = lambda point: []          # noqa: E731
ALL_TOOLS = {"exfat": "", "ext4": "", "vfat": ""}


def counter(files=3, size=5 * GB, complete=True):
    return lambda root: (files, size, complete)


def lister(*names):
    return lambda root: list(names)


def forged_plan(drive: d.Drive, fs_type="exfat") -> f.Plan:
    """A plan made without the checks, to prove format_drive checks again."""
    return f.Plan(drive.path, drive.block, drive.size, "x", fs_type, "X", "dos", "0x07", False)


def erasing_calls(bus: FakeBus) -> list:
    return [call for call in bus.calls if call[2] in ("Format", "CreatePartitionAndFormat")]


def stick_machine(**kwargs) -> tuple[Machine, str, str]:
    m = Machine()
    stick, part = usb_stick(m, **kwargs)
    return m, stick, part


# ----------------------------------------------------------------------
# Never offered (decision 1a), enforced in Python
# ----------------------------------------------------------------------


def _refused_drives():
    """(name, machine, drive path, snapshot options): drives that must never be formatted."""
    out = []
    z = zorin_pc()
    out.append(("Zorin system drive", z, f"{UD}/drives/TEAM_TM8FPW002T", {}))
    out.append(("Zorin internal 8 TB backup drive", z, f"{UD}/drives/BACKUP_HDD_1",
                {"timeshift": {TIMESHIFT_UUID}}))
    mint = mint_pc()
    out.append(("Mint system drive", mint, f"{UD}/drives/Samsung_SSD_870", {}))
    out.append(("Mint /home on a second drive", mint, f"{UD}/drives/ST1000DM010", {}))
    out.append(("Pop!_OS system drive", pop_pc(), f"{UD}/drives/Samsung_SSD_980", {}))
    m = Machine()
    out.append(("internal data drive", m, internal_data_drive(m) and f"{UD}/drives/WDC_WD20EZBX", {}))

    m, stick, part = stick_machine()
    m.objects[part][u.BLOCK]["DeviceNumber"] = 2081
    out.append(("the drive Everstead runs from", m, stick, {"horizon_device": 2081}))

    m, stick, part = stick_machine()
    m.objects[part][u.FILESYSTEM]["MountPoints"] = ["/"]
    out.append(("a USB drive holding /", m, stick, {}))

    m, stick, part = stick_machine()
    m.objects[part][u.FILESYSTEM]["MountPoints"] = ["/mnt/usb"]
    out.append(("a USB drive the system mounted elsewhere", m, stick, {}))

    m, stick, _ = stick_machine()
    m.block("sdc2", stick, 2 * GB, fs="swap", swap=True)
    out.append(("a USB drive with swap", m, stick, {}))

    m, stick, _ = stick_machine()
    m.objects[f"{UD}/block_devices/sdc"][u.BLOCK]["ReadOnly"] = True
    out.append(("a write-protected card", m, stick, {}))

    m, stick, part = stick_machine()
    m.objects[part][u.BLOCK]["IdType"] = "LVM2_member"
    del m.objects[part][u.FILESYSTEM]
    out.append(("a USB drive in a storage group", m, stick, {}))
    return out


REFUSED = _refused_drives()


@pytest.mark.parametrize("name,machine,path,options", REFUSED, ids=[r[0] for r in REFUSED])
def test_never_offered_and_refused_in_python(name, machine, path, options):
    snap = machine.snapshot(**options)
    drive = snap.drive(path)
    assert drive is not None
    assert not d.can_format(drive, BASES)
    assert d.format_refusal(drive, BASES)                   # a plain reason

    cards = d.as_cards(snap, BASES, Path("/home/alex"))
    assert not next(c for c in cards if c["path"] == path)["canFormat"]

    bus = FakeBus(machine)
    assert not f.prepare(bus, snap, path, BASES, NO_USERS, ALL_TOOLS,
                         counter(), lister()).ok
    plan, problem = f.plan_format(snap, path, "exfat", "NEW", f.confirm_name(drive), BASES, ALL_TOOLS)
    assert plan is None and problem
    # Even a plan that skipped the checks is refused before anything is closed.
    result = f.format_drive(bus, snap, forged_plan(drive), BASES, NO_USERS)
    assert not result.ok and "Nothing was changed" in result.message
    assert bus.calls == []


def test_the_reasons_are_plain_english():
    snap = zorin_pc().snapshot(timeshift={TIMESHIFT_UUID})
    assert d.format_refusal(snap.drive(f"{UD}/drives/TEAM_TM8FPW002T"), BASES) == \
        "This drive runs your computer, so it can't be formatted."
    assert d.format_refusal(snap.drive(f"{UD}/drives/BACKUP_HDD_1"), BASES) == \
        "Only USB drives and memory cards can be formatted in Everstead."


@pytest.mark.parametrize("build", [mint_pc, lambda: stick_machine(mounted=False)[0]])
def test_usb_stick_is_allowed(build):
    m = build()
    snap = m.snapshot()
    stick = snap.drive(f"{UD}/drives/SanDisk_Cruzer")
    assert d.can_format(stick, BASES)
    assert stick.block == f"{UD}/block_devices/sdc"
    cards = d.as_cards(snap, BASES, Path("/home/alex"))
    assert [c["title"] for c in cards if c["canFormat"]] == [d.title(stick)]


def test_only_the_usb_stick_on_mint_offers_format():
    cards = d.as_cards(mint_pc().snapshot(), BASES, Path("/home/alex"))
    assert {c["kind"]: c["canFormat"] for c in cards} == {
        "This computer's main drive": False, "Your home folder's drive": False, "USB drive": True}


# ----------------------------------------------------------------------
# Busy drives
# ----------------------------------------------------------------------


def test_busy_drive_is_refused_before_looking_naming_the_app():
    m, stick, _ = stick_machine()
    bus = FakeBus(m)
    check = f.prepare(bus, m.snapshot(), stick, BASES, lambda point: ["Text Editor"], ALL_TOOLS,
                      counter(), lister())
    assert not check.ok and check.busy
    assert "Text Editor" in check.message
    assert bus.calls == []


def test_drive_that_becomes_busy_stops_before_erasing():
    m, stick, part = stick_machine()
    snap = m.snapshot()
    plan, _ = f.plan_format(snap, stick, "exfat", "NEW", "SANDISK", BASES, ALL_TOOLS)
    bus = FakeBus(m, busy=True)
    result = f.format_drive(bus, snap, plan, BASES, lambda point: ["Videos"])
    assert not result.ok and result.busy and "Videos" in result.message
    assert erasing_calls(bus) == []



def test_a_busy_drive_is_never_formatted_even_when_the_system_would_allow_it():
    """0.6.36: a Terminal in the stick. Format stops before sending anything at
    all, instead of relying on the system refusing to close the drive."""
    m, stick, part = stick_machine()
    snap = m.snapshot()
    plan, _ = f.plan_format(snap, stick, "exfat", "NEW", "SANDISK", BASES, ALL_TOOLS)
    bus = FakeBus(m)                                    # Unmount would succeed
    result = f.format_drive(bus, snap, plan, BASES, lambda point: ["a Terminal window"])
    assert not result.ok and result.busy
    assert result.message.startswith("Something is still using this drive: a Terminal window.")
    assert "Nothing was changed." in result.message
    assert bus.calls == []


# ----------------------------------------------------------------------
# What's on the drive, and the backup warning
# ----------------------------------------------------------------------


def test_contents_of_an_open_drive(tmp_path):
    (tmp_path / "Photos").mkdir()
    (tmp_path / "Photos" / "a.jpg").write_bytes(b"x" * 1000)
    (tmp_path / "Project-Everstead-backups").mkdir()
    (tmp_path / "notes.txt").write_text("hi")
    (tmp_path / ".hidden").write_text("no")
    (tmp_path / "lost+found").mkdir()
    (tmp_path / "link").symlink_to("/usr")            # never followed
    assert f.count_files(str(tmp_path)) == (3, 1004, True)
    assert f.top_level_names(str(tmp_path)) == ["link", "notes.txt", "Photos", "Project-Everstead-backups"]

    m, stick, _ = stick_machine()
    m.objects[f"{UD}/block_devices/sdc1"][u.FILESYSTEM]["MountPoints"] = [str(tmp_path)]
    bus = FakeBus(m)
    contents = f.look_inside(bus, m.snapshot().drive(stick))
    assert bus.calls == []                              # it was open: no Mount needed
    assert f.contents_text(contents) == (
        "3 files, 1 KB, including “link”, “notes.txt”, “Photos” and 1 other. "
        "Formatting erases everything on it.")


def test_unopened_drive_is_opened_read_only_then_closed():
    m, stick, part = stick_machine(mounted=False)
    bus = FakeBus(m, mount_to="/media/alex/SANDISK")
    contents = f.look_inside(bus, m.snapshot().drive(stick), counter(1204, 38 * GB),
                             lister("Project-Everstead-backups", "Music", "Photos", "Videos"))
    assert bus.calls == [
        (part, "Filesystem", "Mount", {"options": "ro"}),
        (part, "Filesystem", "Unmount"),
    ]
    assert f.contents_text(contents).startswith(
        "1,204 files, 38 GB, including “Project-Everstead-backups”, “Music”, “Photos” and 1 other.")


def test_cant_look_inside():
    m, stick, _ = stick_machine(mounted=False)
    bus = FakeBus(m, fail={"Mount": u.UDisksError("can't", "")})
    contents = f.look_inside(bus, m.snapshot().drive(stick))
    assert f.contents_text(contents) == (
        "Everstead couldn't look inside this drive. Formatting erases whatever is on it.")


def test_locked_encrypted_stick_cant_be_looked_into():
    m = Machine()
    stick = m.drive("Kingston_DT", 32 * GB, vendor="Kingston", bus="usb", removable=True)
    m.block("sde", stick, 32 * GB, partition=False, table=True)
    m.block("sde1", stick, 32 * GB, fs="crypto_LUKS", encrypted=True)
    bus = FakeBus(m)
    contents = f.look_inside(bus, m.snapshot().drive(stick))
    assert not contents.looked and bus.calls == []
    assert "couldn't look inside" in f.contents_text(contents)


def test_unreadable_folder_means_couldnt_look(tmp_path):
    m, stick, _ = stick_machine()
    m.objects[f"{UD}/block_devices/sdc1"][u.FILESYSTEM]["MountPoints"] = [str(tmp_path / "gone")]
    contents = f.look_inside(FakeBus(m), m.snapshot().drive(stick))
    assert f.contents_text(contents).startswith("Everstead couldn't look inside this drive.")
    with pytest.raises(OSError):
        f.count_files(str(tmp_path / "gone"))


def test_empty_and_too_many_to_count():
    assert f.contents_text(f.Contents()) == "This drive looks empty. Formatting erases everything on it."
    text = f.contents_text(f.Contents(files=500000, size=2 * TB, complete=False))
    assert text.startswith("More than 500,000 files, 2 TB.")


def test_count_stops_in_time(tmp_path):
    for n in range(5):
        (tmp_path / f"d{n}").mkdir()
    ticks = iter(range(100))
    files, size, complete = f.count_files(str(tmp_path), seconds=1, clock=lambda: next(ticks))
    assert not complete


@pytest.mark.parametrize("label,names,warned", [
    ("SANDISK", [], False),
    ("MY BACKUP", [], True),                          # the label says so
    ("SANDISK", ["horizon-2026.bundle"], True),       # git bundles inside
    ("SANDISK", ["timeshift"], True),
])
def test_backup_warning(label, names, warned):
    m, stick, _ = stick_machine(mounted=False, label=label)
    check = f.prepare(FakeBus(m), m.snapshot(), stick, BASES, NO_USERS, ALL_TOOLS,
                      counter(), lister(*names))
    assert check.ok
    assert (check.backupWarning == f.BACKUP_WARNING) is warned


# ----------------------------------------------------------------------
# Choices, names and the typed confirmation
# ----------------------------------------------------------------------


def test_choices_and_default():
    m, stick, _ = stick_machine()
    check = f.prepare(FakeBus(m), m.snapshot(), stick, BASES, NO_USERS, ALL_TOOLS,
                      counter(), lister())
    assert [c["key"] for c in check.choices] == ["exfat", "ext4", "vfat"]
    assert [c["title"] for c in check.choices] == [
        "Use on any computer (exFAT)", "Best for Linux backups (ext4)", "Older devices (FAT32)"]
    assert all(c["available"] and c["explanation"] for c in check.choices)
    assert check.defaultChoice == "exfat"
    assert check.confirmName == "SANDISK" and check.suggestedName == "SANDISK"


def test_missing_exfat_tools_are_explained_and_fat32_is_picked():
    m, stick, _ = stick_machine()
    bus = FakeBus(m)
    bus.no_tools = {"exfat"}
    missing = f.available_formats(bus)
    assert missing == {"exfat": "mkfs.exfat", "ext4": "", "vfat": ""}
    check = f.prepare(bus, m.snapshot(), stick, BASES, NO_USERS, missing, counter(), lister())
    exfat = check.choices[0]
    assert not exfat["available"]
    assert "“exfatprogs”" in exfat["why"] and "Install it" in exfat["why"]
    assert exfat["package"] == "exfatprogs"            # "Install missing tools" offers it
    assert check.choices[1]["package"] == ""
    assert check.defaultChoice == "vfat"
    plan, problem = f.plan_format(m.snapshot(), stick, "exfat", "NEW", "SANDISK", BASES, missing)
    assert plan is None and "exfatprogs" in problem


def test_no_tools_at_all():
    m, stick, _ = stick_machine()
    missing = {"exfat": "mkfs.exfat", "ext4": "mkfs.ext4", "vfat": "mkfs.vfat"}
    check = f.prepare(FakeBus(m), m.snapshot(), stick, BASES, NO_USERS, missing, counter(), lister())
    assert not check.ok and "exfatprogs" in check.message


def test_old_udisks_falls_back_to_looking_for_the_program():
    m, stick, _ = stick_machine()

    class OldBus(FakeBus):
        def call(self, path, interface, method, *args, options=None):
            if method == "CanFormat":
                raise u.UDisksError("No such method “CanFormat”", "")
            return super().call(path, interface, method, *args, options=options)

    found = {"/usr/sbin/mkfs.vfat", "/usr/sbin/mkfs.ext4"}
    missing = f.available_formats(OldBus(m), which=lambda name: next(
        (p for p in found if p.endswith("/" + name)), None))
    assert missing == {"exfat": "mkfs.exfat", "ext4": "", "vfat": ""}


def test_big_drives_get_gpt_and_no_fat32():
    m = Machine()
    big = m.drive("WD_Passport", 4 * TB, vendor="WD", bus="usb", removable=True)
    m.block("sdf", big, 4 * TB, partition=False, table=True)
    m.block("sdf1", big, 4 * TB, fs="ntfs", label="Passport", mounts=[])
    snap = m.snapshot()
    choices = {c["key"]: c for c in f.choices_for(snap.drive(big), ALL_TOOLS)}
    assert not choices["vfat"]["available"] and "too big" in choices["vfat"]["why"]
    plan, _ = f.plan_format(snap, big, "exfat", "Passport", "Passport", BASES, ALL_TOOLS)
    assert plan.table == "gpt" and plan.part_type == f.GPT_BASIC_DATA


@pytest.mark.parametrize("typed,ok", [
    ("SANDISK", True),
    ("sandisk", False),
    (" SANDISK", False),
    ("SANDISK ", False),
    ("SANDIS", False),
    ("", False),
    ("Cruzer Blade", False),
])
def test_typed_name_must_match_exactly(typed, ok):
    m, stick, _ = stick_machine()
    snap = m.snapshot()
    assert f.confirmed(typed, snap.drive(stick)) is ok
    plan, problem = f.plan_format(snap, stick, "exfat", "NEW", typed, BASES, ALL_TOOLS)
    assert (plan is not None) is ok
    if not ok:
        assert problem == "Type “SANDISK” exactly to confirm."


def test_no_label_means_typing_the_model_name():
    m, stick, _ = stick_machine(label="")
    drive = m.snapshot().drive(stick)
    assert f.confirm_name(drive) == "Cruzer Blade"
    assert f.confirmed("Cruzer Blade", drive)


@pytest.mark.parametrize("fs_type,name,problem", [
    ("exfat", "Holiday photos", ""),
    ("exfat", "A" * 16, "exFAT drive names can be at most 15 characters."),
    ("vfat", "MY STICK", ""),
    ("vfat", "my.stick", "FAT32 drive names can't contain: ."),
    ("vfat", "A" * 12, "FAT32 drive names can be at most 11 characters."),
    ("ext4", "Backups", ""),
    ("ext4", "B" * 17, "ext4 drive names can be at most 16 characters."),
    ("ext4", "", "Please type a name."),
])
def test_new_name_is_checked_for_the_chosen_file_system(fs_type, name, problem):
    m, stick, _ = stick_machine()
    plan, why = f.plan_format(m.snapshot(), stick, fs_type, name, "SANDISK", BASES, ALL_TOOLS)
    assert why == problem
    assert (plan is not None) is (problem == "")


def test_unknown_choice_is_refused():
    m, stick, _ = stick_machine()
    plan, why = f.plan_format(m.snapshot(), stick, "ntfs", "X", "SANDISK", BASES, ALL_TOOLS)
    assert plan is None and why


# ----------------------------------------------------------------------
# Formatting (fake bus)
# ----------------------------------------------------------------------


@pytest.mark.parametrize("fs_type,table,part_type,name,options", [
    ("exfat", "dos", "0x07", "", {"label": "Holiday"}),
    ("vfat", "dos", "0x0c", "", {"label": "HOLIDAY"}),
    ("ext4", "gpt", f.GPT_LINUX, "Holiday", {"label": "Holiday", "take-ownership": True}),
])
def test_format_closes_the_drive_then_writes_table_and_file_system(fs_type, table, part_type, name, options):
    m, stick, part = stick_machine()
    snap = m.snapshot()
    plan, problem = f.plan_format(snap, stick, fs_type, "Holiday", "SANDISK", BASES, ALL_TOOLS)
    assert problem == ""
    bus = FakeBus(m)
    steps = []
    result = f.format_drive(bus, snap, plan, BASES, NO_USERS, steps.append)
    assert result.ok and options["label"] in result.message
    whole = f"{UD}/block_devices/sdc"
    assert bus.calls == [
        (part, "Filesystem", "Unmount"),
        (whole, "Block", "Format", table),
        (whole, "PartitionTable", "CreatePartitionAndFormat", 0, 0, part_type, name, {}, fs_type, options),
    ]
    assert steps[0] == "Closing the drive…" and steps[1] == "Erasing the drive…"


def test_encrypted_stick_is_locked_before_formatting():
    m = Machine()
    stick = m.drive("Kingston_DT", 32 * GB, model="DataTraveler", vendor="Kingston",
                    bus="usb", removable=True)
    m.block("sde", stick, 32 * GB, partition=False, table=True)
    luks = m.block("sde1", stick, 32 * GB, fs="crypto_LUKS", encrypted=True)
    clear = m.block("dm_2d3", "/", 32 * GB, fs="ext4", label="Secret",
                    mounts=["/media/alex/Secret"], partition=False, crypto_backing=luks)
    snap = m.snapshot()
    plan, _ = f.plan_format(snap, stick, "exfat", "NEW", "Secret", BASES, ALL_TOOLS)
    bus = FakeBus(m)
    assert f.format_drive(bus, snap, plan, BASES, NO_USERS).ok
    assert [c[:3] for c in bus.calls[:2]] == [(clear, "Filesystem", "Unmount"), (luks, "Encrypted", "Lock")]


def test_a_different_drive_in_the_same_place_is_refused():
    m, stick, _ = stick_machine()
    plan, _ = f.plan_format(m.snapshot(), stick, "exfat", "NEW", "SANDISK", BASES, ALL_TOOLS)
    # The stick is swapped for a bigger one before Approve.
    m.objects[stick][u.DRIVE]["Size"] = 128 * GB
    bus = FakeBus(m)
    result = f.format_drive(bus, m.snapshot(), plan, BASES, NO_USERS)
    assert not result.ok and "changed since you checked" in result.message
    assert bus.calls == []
    # ...or unplugged.
    assert not f.format_drive(bus, Machine().snapshot(), plan, BASES, NO_USERS).ok


def test_failed_format_says_what_happened():
    m, stick, _ = stick_machine()
    snap = m.snapshot()
    plan, _ = f.plan_format(snap, stick, "exfat", "NEW", "SANDISK", BASES, ALL_TOOLS)
    bus = FakeBus(m, fail={"CreatePartitionAndFormat": u.UDisksError("mkfs failed", "")})
    result = f.format_drive(bus, snap, plan, BASES, NO_USERS)
    assert not result.ok and "erased, but setting it up didn't finish" in result.message
    bus = FakeBus(m, fail={"Format": u.UDisksError("Not authorized", "NotAuthorized")})
    result = f.format_drive(bus, m.snapshot(), plan, BASES, NO_USERS)
    assert result.message == "Your computer didn't allow Everstead to format this drive."


def test_approval_card_says_what_will_happen():
    m, stick, _ = stick_machine()
    plan, _ = f.plan_format(m.snapshot(), stick, "exfat", "Holiday", "SANDISK", BASES, ALL_TOOLS)
    info = f.card_info(plan)
    assert info["title"] == "Format “SANDISK”?"
    assert info["whatItDoes"] == "Erases everything on SANDISK (64 GB) and sets it up as exFAT, named “Holiday”."
    assert info["risk"] == "high" and info["riskText"] == "High risk"
    assert "can't be undone" in info["undoHint"]
    assert f"{UD}/block_devices/sdc" in info["operation"] and "Block.Format(\"dos\")" in info["operation"]


def test_every_format_call_in_every_fixture_uses_discovered_paths():
    # FakeBus asserts every path is a discovered object, and that erasing
    # methods only go through format_call with a permit for that device.
    for build in (zorin_pc, mint_pc, pop_pc, lambda: stick_machine(mounted=False)[0]):
        m = build()
        snap = m.snapshot()
        for drive in snap.drives:
            bus = FakeBus(m)
            f.prepare(bus, snap, drive.path, BASES, NO_USERS, ALL_TOOLS, counter(), lister())
            plan, _ = f.plan_format(snap, drive.path, "exfat", "NEW", f.confirm_name(drive), BASES, ALL_TOOLS)
            f.format_drive(bus, snap, plan or forged_plan(drive), BASES, NO_USERS)
            if not d.can_format(drive, BASES):
                assert erasing_calls(bus) == []


# ----------------------------------------------------------------------
# The D-Bus side: guarded methods and argument encoding
# ----------------------------------------------------------------------

SDC = f"{UD}/block_devices/sdc"


def test_call_refuses_the_erasing_methods():
    runner = Runner()
    bus = make_bus(runner)
    with pytest.raises(u.UDisksError):
        bus.call(SDC, u.BLOCK, "Format", "dos")
    with pytest.raises(u.UDisksError):
        bus.call(SDC, u.PARTITION_TABLE, "CreatePartitionAndFormat", 0, 0, "0x07", "", {}, "exfat")
    assert runner.argv == []


@pytest.mark.parametrize("permit,path,method,args", [
    (None, SDC, "Format", ("dos",)),
    ("not a permit", SDC, "Format", ("dos",)),
    (u.FormatPermit(f"{UD}/block_devices/sda"), SDC, "Format", ("dos",)),     # another drive
    (u.FormatPermit(SDC), SDC, "CreatePartitionAndFormat",                    # out of order
     (0, 0, "0x07", "", {}, "exfat")),
    (u.FormatPermit(SDC), SDC, "Format", ("msdos; reboot",)),
    (u.FormatPermit(SDC), SDC, "Format", ("dos", "extra")),
    (u.FormatPermit(SDC), SDC, "Delete", ()),
])
def test_format_call_refuses_without_the_right_permit(permit, path, method, args):
    runner = Runner()
    iface = u.BLOCK if method != "CreatePartitionAndFormat" else u.PARTITION_TABLE
    with pytest.raises(u.UDisksError):
        make_bus(runner).format_call(permit, path, iface, method, *args)
    assert runner.argv == []


def test_permit_is_single_use_and_checks_the_file_system():
    runner = Runner()
    bus = make_bus(runner)
    permit = u.FormatPermit(SDC)
    with pytest.raises(u.UDisksError):          # ntfs isn't one of the choices
        bus.format_call(permit, SDC, u.BLOCK, "Format", "dos")
        bus.format_call(permit, SDC, u.PARTITION_TABLE, "CreatePartitionAndFormat",
                        0, 0, "0x07", "", {}, "ntfs")
    with pytest.raises(u.UDisksError):          # Format again with the same permit
        bus.format_call(permit, SDC, u.BLOCK, "Format", "dos")
    assert len(runner.argv) == 1


def test_format_arguments_reach_busctl_exactly():
    runner = Runner('{"type":"o","data":["/org/freedesktop/UDisks2/block_devices/sdc1"]}')
    bus = make_bus(runner)
    permit = u.FormatPermit(SDC)
    bus.format_call(permit, SDC, u.BLOCK, "Format", "dos")
    bus.format_call(permit, SDC, u.PARTITION_TABLE, "CreatePartitionAndFormat",
                    0, 0, "0x07", "", {}, "exfat", options={"label": "--help"})
    first, second = runner.argv
    assert first[-4:] == ["Format", "sa{sv}", "dos", "0"]
    assert "--timeout=895" in first
    tail = second[second.index("--"):]
    assert tail[tail.index("CreatePartitionAndFormat"):] == [
        "CreatePartitionAndFormat", "ttssa{sv}sa{sv}", "0", "0", "0x07", "", "0", "exfat",
        "1", "label", "s", "--help"]


def test_mount_read_only_and_nothing_else():
    runner = Runner('{"type":"s","data":["/media/alex/SANDISK"]}')
    bus = make_bus(runner)
    bus.call(f"{SDC}1", u.FILESYSTEM, "Mount", options={"options": "ro"})
    assert runner.argv[0][-5:] == ["a{sv}", "1", "options", "s", "ro"]
    for options in ({"options": "rw"}, {"options": "ro,exec"}, {"fstype": "ext4"},
                    {"take-ownership": True}):
        with pytest.raises(u.UDisksError):
            bus.call(f"{SDC}1", u.FILESYSTEM, "Mount", options=options)
    with pytest.raises(u.UDisksError):
        bus.call(f"{SDC}1", u.FILESYSTEM, "Unmount", options={"force": True})
    assert len(runner.argv) == 1


def test_can_format_question():
    runner = Runner('{"type":"(bs)","data":[[false,"mkfs.exfat"]]}')
    bus = make_bus(runner)
    assert bus.call(u.MANAGER_PATH, u.MANAGER, "CanFormat", "exfat") == [[False, "mkfs.exfat"]]
    assert runner.argv[0][-5:] == [u.MANAGER_PATH, u.MANAGER, "CanFormat", "s", "exfat"]
    with pytest.raises(u.UDisksError):          # the Manager only answers CanFormat
        bus.call(u.MANAGER_PATH, u.FILESYSTEM, "Mount")
    with pytest.raises(u.UDisksError):
        bus.call(f"{UD}/Manager2", u.MANAGER, "CanFormat", "exfat")


def test_format_packages_for_missing_tools():
    assert storage.format_package("mkfs.exfat") == "exfatprogs"
    assert storage.format_package("mkfs.vfat") == "dosfstools"
    assert storage.format_package("mkfs.ext4") == "e2fsprogs"
    assert storage.format_package("mkfs.zzz") == ""
    assert storage.format_tool_installed("ext4", which=lambda n: "/usr/sbin/" + n)
    assert not storage.format_tool_installed("exfat", which=lambda n: None)
    assert not storage.format_tool_installed("ntfs", which=lambda n: "/x")


# ----------------------------------------------------------------------
# The service QML uses
# ----------------------------------------------------------------------


def test_service_prepares_confirms_and_formats(app, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QThreadPool

    from horizon.actions.history import ActionHistory
    from horizon.drive_service import DriveService

    monkeypatch.setattr(storage, "mount_bases", lambda user=None: BASES)
    m, stick, part = stick_machine(mounted=False)
    bus = ServiceBus(m)
    bus.no_tools = {"exfat"}
    history = ActionHistory(tmp_path / "history.jsonl")
    service = DriveService(bus=bus, history=history, pool=QThreadPool())
    service.refresh()
    assert wait_until(app, lambda: len(service.cards) == 1 and not service.busy)
    assert service.cards[0]["canFormat"]

    ready, finished, steps = [], [], []
    service.formatReady.connect(ready.append)
    service.formatFinished.connect(finished.append)
    service.formatStepChanged.connect(lambda: steps.append(service.formatStep))
    assert service.prepareFormat(stick)
    assert wait_until(app, lambda: ready and not service.working)
    check = ready[0]
    assert check["ok"] and check["confirmName"] == "SANDISK" and check["defaultChoice"] == "vfat"

    # Wrong typed name, or exFAT without its tools: no card, no token.
    assert service.formatCard(stick, "vfat", "NEW", "sandisk")["problem"]
    assert "exfatprogs" in service.formatCard(stick, "exfat", "NEW", "SANDISK")["problem"]
    assert not service.format("made-up-token")

    info = service.formatCard(stick, "vfat", "Holiday", "SANDISK")
    assert info["problem"] == "" and info["risk"] == "high"
    assert service.format(info["token"])
    assert wait_until(app, lambda: finished and not service.working)
    assert finished[0]["ok"]
    assert (f"{UD}/block_devices/sdc", "Block", "Format", "dos") in bus.calls
    assert "Erasing the drive…" in steps and service.formatStep == ""
    entry = history.entries()[0]
    assert entry.action_id == "drive_format" and entry.result == "done" and "HOLIDAY" in entry.message
    assert not service.format(info["token"])                # single use


def test_service_cancel_forgets_the_plan(app, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QThreadPool

    from horizon.drive_service import DriveService

    monkeypatch.setattr(storage, "mount_bases", lambda user=None: BASES)
    m, stick, _ = stick_machine(mounted=False)
    service = DriveService(bus=ServiceBus(m), pool=QThreadPool())
    service.refresh()
    assert wait_until(app, lambda: service.cards and not service.busy)
    service._missing = dict(ALL_TOOLS)
    info = service.formatCard(stick, "exfat", "NEW", "SANDISK")
    service.cancelFormat(info["token"])
    assert not service.format(info["token"])


def test_service_refuses_internal_drive(app, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QThreadPool

    from horizon.drive_service import DriveService

    monkeypatch.setattr(storage, "mount_bases", lambda user=None: BASES)
    m = zorin_pc()
    bus = ServiceBus(m)
    service = DriveService(bus=bus, pool=QThreadPool())
    service.refresh()
    assert wait_until(app, lambda: service.cards and not service.busy)
    assert not any(card["canFormat"] for card in service.cards)
    ready = []
    service.formatReady.connect(ready.append)
    assert service.prepareFormat(f"{UD}/drives/BACKUP_HDD_1")
    assert wait_until(app, lambda: ready and not service.working)
    assert not ready[0]["ok"]
    service._missing = dict(ALL_TOOLS)
    name = "Example HDD 8000"
    assert service.formatCard(f"{UD}/drives/BACKUP_HDD_1", "ext4", "X", name)["problem"]
    assert [c for c in bus.calls if c[0] != "Manager" and c[2] != "Mount"] == []


# ----------------------------------------------------------------------
# Real formatting, only on a loop device made from an image file here.
# Opt in with HORIZON_LOOP_TESTS=1 (it briefly adds a "drive" to the
# desktop). Skipped if udisksctl is missing or the system doesn't allow it.
# ----------------------------------------------------------------------


def _udisksctl(*args, timeout=30):
    program = shutil.which("udisksctl")
    return subprocess.run([program, *args, "--no-user-interaction"],
                          capture_output=True, text=True, timeout=timeout)


@pytest.mark.skipif(os.environ.get("HORIZON_LOOP_TESTS") != "1",
                    reason="opt-in: set HORIZON_LOOP_TESTS=1 to format a loop-device image file")
@pytest.mark.parametrize("fs_type", ["vfat", "ext4", "exfat"])
def test_real_format_on_a_loop_device_image(tmp_path, fs_type):
    if not shutil.which("udisksctl"):
        pytest.skip("udisksctl isn't installed")
    bus = u.UDisksBus()
    if f.available_formats(bus).get(fs_type):
        pytest.skip(f"this computer can't make {fs_type}")
    image = tmp_path / "horizon-test-stick.img"
    with open(image, "wb") as handle:
        handle.truncate(64 * 1024 * 1024)
    setup = _udisksctl("loop-setup", "--file", str(image))
    match = re.search(r"(/dev/loop\d+)", setup.stdout)
    if setup.returncode != 0 or not match:
        pytest.skip("the system didn't allow a loop device: " + (setup.stderr or setup.stdout).strip())
    device = match.group(1)
    loop_path = f"{UD}/block_devices/{device.rsplit('/', 1)[1]}"
    try:
        # Safety: format nothing unless this object really is our image file.
        objects = bus.managed_objects()
        backing = objects.get(loop_path, {}).get(u.LOOP, {}).get("BackingFile", "")
        assert backing == str(image), f"{loop_path} isn't our image ({backing!r}); not formatting"

        choice = f.CHOICES[fs_type]
        table = f.table_for(choice, 64 * 1024 * 1024)
        plan = f.Plan("", loop_path, 64 * 1024 * 1024, "Test image", fs_type,
                      d.check_label("Everstead T", fs_type)[1], table,
                      choice.gpt_type if table == "gpt" else choice.mbr_type, choice.take_ownership)
        result = f._write_layout(bus, plan, lambda step: None)
        assert result.ok, result.message

        made = None
        deadline = time.time() + 15
        while time.time() < deadline and made is None:
            for path, interfaces in bus.managed_objects().items():
                block = interfaces.get(u.BLOCK, {})
                if (u.PARTITION in interfaces and interfaces[u.PARTITION].get("Table") == loop_path
                        and block.get("IdType") == fs_type):
                    made = (path, block)
            time.sleep(0.3)
        assert made, "the new partition didn't appear"
        assert made[1]["IdLabel"] == plan.label
        table_type = bus.managed_objects()[loop_path][u.PARTITION_TABLE]["Type"]
        assert table_type == table
    finally:
        # The desktop may have opened the new drive; close it, then remove the loop device.
        for suffix in ("p1",):
            _udisksctl("unmount", "-b", device + suffix)
        _udisksctl("loop-delete", "-b", device)


def test_service_no_approval_card_while_the_drive_is_busy(app, monkeypatch):  # noqa: F811
    """0.6.36: a Terminal opened in the stick after the Format window appeared."""
    from PySide6.QtCore import QThreadPool

    from horizon.drive_service import DriveService

    monkeypatch.setattr(storage, "mount_bases", lambda user=None: BASES)
    m, stick, _ = stick_machine()
    bus = ServiceBus(m)
    service = DriveService(bus=bus, pool=QThreadPool())
    service.refresh()
    assert wait_until(app, lambda: service.cards and not service.busy)
    service._missing = dict(ALL_TOOLS)
    monkeypatch.setattr(storage, "processes_using", lambda point, uid=None, proc_root=None: [(7, "bash", "")])
    info = service.formatCard(stick, "vfat", "NEW", "SANDISK")
    assert info["busy"] and "token" not in info
    assert info["problem"].startswith("Something is still using this drive: a Terminal window.")
    assert not any(call[2] in ("Format", "Unmount") for call in bus.calls)
