# SPDX-License-Identifier: GPL-3.0-or-later
"""Drives step D1: plain labels, Open, Safely remove and Rename through UDisks2.

The fixtures are UDisks2 object lists in busctl's own JSON format, so the
reader is tested too:

- Zorin 18 (a typical PC): NVMe system drive + internal 8 TB Timeshift drive;
- Linux Mint 22: /home on a second drive, plus a USB stick;
- Pop!_OS 24.04: encrypted system drive with /recovery and swap;
- a busy USB stick, and an exFAT USB stick with two parts.

No real drive is ever touched: every UDisks2 call goes to a fake bus.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from horizon import drives as d
from horizon import file_operations as ops
from horizon.system import storage
from horizon.system import udisks as u

UD = "/org/freedesktop/UDisks2"
HOME = Path("/home/alex")
BASES = [Path("/media/alex"), Path("/run/media/alex")]


# ----------------------------------------------------------------------
# Building UDisks2 object lists like busctl prints them
# ----------------------------------------------------------------------


def _v(value):
    if isinstance(value, bool):
        return {"type": "b", "data": value}
    if isinstance(value, int):
        return {"type": "t", "data": value}
    if isinstance(value, list):
        return {"type": "aay", "data": [list(p.encode()) + [0] for p in value]}
    if isinstance(value, str) and value.startswith(UD):
        return {"type": "o", "data": value}
    return {"type": "s", "data": value}


class Machine:
    """A pretend computer's UDisks2 objects."""

    def __init__(self):
        self.objects: dict[str, dict[str, dict]] = {}

    def drive(self, name, size, model="", vendor="", bus="", removable=False,
              power_off=False, ejectable=False, media=""):
        path = f"{UD}/drives/{name}"
        self.objects[path] = {u.DRIVE: {
            "Vendor": vendor, "Model": model, "Size": size, "ConnectionBus": bus,
            "Removable": removable, "MediaRemovable": removable, "Ejectable": ejectable,
            "CanPowerOff": power_off, "Media": media,
        }}
        return path

    def block(self, name, drive, size, fs="", label="", uuid="", mounts=None,
              partition=True, ignore=False, crypto_backing="/", table=False,
              encrypted=False, swap=False, number=0):
        path = f"{UD}/block_devices/{name}"
        interfaces = {u.BLOCK: {
            "Drive": drive, "Size": size, "IdType": fs, "IdLabel": label, "IdUUID": uuid,
            "IdUsage": "filesystem" if fs else "", "HintIgnore": ignore,
            "CryptoBackingDevice": crypto_backing, "DeviceNumber": number,
        }}
        if partition:
            interfaces[u.PARTITION] = {"Size": size}
        if table:
            interfaces[u.PARTITION_TABLE] = {"Type": "gpt"}
        if mounts is not None:
            interfaces[u.FILESYSTEM] = {"MountPoints": mounts, "Size": size}
        if encrypted:
            interfaces[u.ENCRYPTED] = {}
        if swap:
            interfaces[u.SWAPSPACE] = {"Active": True}
        self.objects[path] = interfaces
        return path

    def busctl_json(self) -> str:
        data = {
            path: {iface: {k: _v(v) for k, v in props.items()} for iface, props in ifaces.items()}
            for path, ifaces in self.objects.items()
        }
        return json.dumps({"type": "a{oa{sa{sv}}}", "data": [data]})

    def snapshot(self, timeshift=(), top=None, free=None, horizon_device=None):
        snap = d.read_snapshot(u.parse_managed_objects(self.busctl_json()))
        return d.describe(snap, timeshift, top or (lambda m: []),
                          free or (lambda m: 10**9), horizon_device)


TB, GB = 10**12, 10**9
TIMESHIFT_UUID = "be608084-cdec-48da-85c5-456b4a204119"


def zorin_pc() -> Machine:
    """A typical PC: Zorin 18, NVMe system drive and an internal 8 TB backup drive."""
    m = Machine()
    nvme = m.drive("TEAM_TM8FPW002T", 2 * TB, model="Example NVMe 2000")
    m.block("nvme0n1", nvme, 2 * TB, partition=False, table=True)
    m.block("nvme0n1p1", nvme, 512 * 10**6, fs="vfat", mounts=["/boot/efi"], ignore=True)
    m.block("nvme0n1p2", nvme, 2 * TB, fs="ext4", mounts=["/"], number=66306)
    wd = m.drive("BACKUP_HDD_1", 8 * TB, model="Example HDD 8000")
    m.block("sda", wd, 8 * TB, partition=False, table=True)
    m.block("sda1", wd, 8 * TB, fs="ext4", uuid=TIMESHIFT_UUID,
            mounts=[f"/media/alex/{TIMESHIFT_UUID}"])
    return m


def usb_stick(m: Machine, mounted=True, name="sdc", label="SANDISK") -> tuple[str, str]:
    stick = m.drive("SanDisk_Cruzer", 64 * GB, model="Cruzer Blade", vendor="SanDisk",
                    bus="usb", removable=True, power_off=True)
    m.block(name, stick, 64 * GB, partition=False, table=True)
    part = m.block(name + "1", stick, 64 * GB, fs="vfat", label=label,
                   mounts=[f"/media/alex/{label}"] if mounted else [])
    return stick, part


def mint_pc() -> Machine:
    """Linux Mint 22: / on one drive, /home on a second, and a USB stick."""
    m = Machine()
    ssd = m.drive("Samsung_SSD_870", 500 * GB, model="Samsung SSD 870 EVO")
    m.block("sda", ssd, 500 * GB, partition=False, table=True)
    m.block("sda1", ssd, 512 * 10**6, fs="vfat", mounts=["/boot/efi"], ignore=True)
    m.block("sda2", ssd, 499 * GB, fs="ext4", mounts=["/"])
    hdd = m.drive("ST1000DM010", 1 * TB, model="ST1000DM010-2EP102")
    m.block("sdb", hdd, 1 * TB, partition=False, table=True)
    m.block("sdb1", hdd, 1 * TB, fs="ext4", mounts=["/home"])
    usb_stick(m)
    return m


def pop_pc() -> Machine:
    """Pop!_OS 24.04: /boot/efi, /recovery, encrypted / (LVM inside) and encrypted swap."""
    m = Machine()
    nvme = m.drive("Samsung_SSD_980", 1 * TB, model="Samsung SSD 980 1TB")
    m.block("nvme0n1", nvme, 1 * TB, partition=False, table=True)
    m.block("nvme0n1p1", nvme, 1 * GB, fs="vfat", mounts=["/boot/efi"], ignore=True)
    m.block("nvme0n1p2", nvme, 4 * GB, fs="vfat", label="RECOVERY", mounts=["/recovery"])
    luks = m.block("nvme0n1p3", nvme, 990 * GB, fs="crypto_LUKS", encrypted=True)
    m.block("dm_2d0", "/", 990 * GB, fs="LVM2_member", partition=False, crypto_backing=luks)
    m.block("nvme0n1p4", nvme, 4 * GB, fs="swap", swap=True)
    return m


def internal_data_drive(m: Machine) -> str:
    """An internal, non-system drive that isn't opened yet."""
    data = m.drive("WDC_WD20EZBX", 2 * TB, model="WDC WD20EZBX")
    m.block("sdd", data, 2 * TB, partition=False, table=True)
    m.block("sdd1", data, 2 * TB, fs="ntfs", label="Data", mounts=[])
    return data


class FakeBus:
    """Records UDisks2 calls. Every path must be one discovery returned."""

    def __init__(self, machine: Machine, busy=False, mount_to="/media/alex/NEW", fail=None, stuck=False):
        self.known = set(machine.objects)
        self.machine = machine
        self.stuck = stuck          # Unmount "works" but the drive stays open (0.6.34)
        self.calls: list[tuple] = []
        self.busy = busy
        self.mount_to = mount_to
        self.fail = fail or {}
        self.no_tools: set[str] = set()

    def format_call(self, permit, path, interface, method, *args, options=None):
        assert path in self.known, f"{path} was not returned by discovery"
        assert isinstance(permit, u.FormatPermit) and permit.allows(path, method)
        assert u.ALLOWED_CALLS[(interface, method)].guarded
        permit.use(method)
        self.calls.append((path, interface.split(".")[-1], method, *args) + ((options,) if options else ()))
        if method in self.fail:
            raise self.fail[method]
        return [path + "1"] if method == "CreatePartitionAndFormat" else None

    def call(self, path, interface, method, *args, options=None):
        if interface == u.MANAGER:
            assert path == u.MANAGER_PATH and method == "CanFormat"
            self.calls.append(("Manager", method, *args))
            return [[args[0] not in self.no_tools, "mkfs." + args[0]]]
        assert path in self.known, f"{path} was not returned by discovery"
        assert u.OBJECT_PATH.match(path)
        spec = u.ALLOWED_CALLS[(interface, method)]
        assert not spec.guarded, "erasing methods must go through format_call"
        self.calls.append((path, interface.split(".")[-1], method, *args) + ((options,) if options else ()))
        if method in self.fail:
            raise self.fail[method]
        if method == "Unmount" and self.busy:
            raise u.UDisksError("Error unmounting /dev/sdc1: target is busy", "DeviceBusy")
        # Like the real thing: Unmount closes the part, PowerOff makes the drive go away.
        if method == "Unmount" and not self.stuck and path in self.machine.objects:
            self.machine.objects[path].get(u.FILESYSTEM, {})["MountPoints"] = []
        if method == "PowerOff" and not self.stuck:
            for other, ifaces in list(self.machine.objects.items()):
                if other == path or ifaces.get(u.BLOCK, {}).get("Drive") == path:
                    del self.machine.objects[other]
        if method == "Mount":
            return [self.mount_to]
        return None


def card(cards, title):
    return next(c for c in cards if c["title"] == title)


# ----------------------------------------------------------------------
# Labels and what each drive allows
# ----------------------------------------------------------------------


def test_zorin_system_drive_and_8tb_backup_drive():
    snap = zorin_pc().snapshot(timeshift={TIMESHIFT_UUID}, free=lambda m: 7 * TB if "media" in m else TB)
    cards = d.as_cards(snap, BASES, HOME)
    assert [c["title"] for c in cards] == ["This computer's main drive", "Backup drive"]
    main, backup = cards
    assert main["summary"] == "2 TB · 1 TB free" and main["system"]
    assert main["openHome"] and not main["canRemove"] and main["renamePart"] == ""
    assert backup["summary"] == "8 TB · 7 TB free" and backup["status"] == "Ready"
    # Internal: no Safely remove; it isn't a system drive, so it can be renamed.
    assert not backup["canRemove"] and backup["renamePart"].endswith("/sda1")
    assert main["partsText"] == ""          # the hidden EFI part isn't counted


def test_backup_drive_spotted_by_its_contents():
    snap = zorin_pc().snapshot(top=lambda m: ["Project-Everstead.bundle", "Photos"])
    assert card(d.as_cards(snap, BASES, HOME), "Backup drive")["backup"]
    snap = zorin_pc().snapshot(top=lambda m: ["Photos", "Music"])
    assert card(d.as_cards(snap, BASES, HOME), "Internal drive")["kind"] == "Internal drive"


def test_mint_home_on_a_second_drive():
    snap = mint_pc().snapshot()
    cards = d.as_cards(snap, BASES, HOME)
    home = card(cards, "Your home folder's drive")
    assert home["system"] and home["openHome"]
    assert not home["canRemove"] and home["renamePart"] == ""
    assert [c["title"] for c in cards] == [
        "This computer's main drive", "Your home folder's drive", "SANDISK"]


def test_usb_stick_is_removable_and_renamable():
    m = Machine()
    usb_stick(m)
    stick = d.as_cards(m.snapshot(free=lambda _: 41 * GB), BASES, HOME)[0]
    assert stick["title"] == "SANDISK"
    assert stick["summary"] == "USB drive · 64 GB · 41 GB free"
    assert stick["canRemove"] and stick["renamePart"].endswith("/sdc1") and stick["fsType"] == "vfat"


def test_unnamed_usb_stick_uses_the_maker():
    m = Machine()
    usb_stick(m, label="")
    stick = d.as_cards(m.snapshot(), BASES, HOME)[0]
    assert stick["title"] == "SanDisk USB drive"
    assert stick["summary"].startswith("64 GB")


def test_unopened_drive_says_so():
    m = Machine()
    usb_stick(m, mounted=False)
    stick = d.as_cards(m.snapshot(), BASES, HOME)[0]
    assert stick["status"] == "Connected, not opened" and stick["canOpen"]


def test_pop_os_encrypted_system_drive():
    snap = pop_pc().snapshot()
    cards = d.as_cards(snap, BASES, HOME)
    assert len(cards) == 1
    main = cards[0]
    assert main["title"] == "This computer's main drive" and main["system"]
    assert main["openHome"] and main["canOpen"]
    assert not main["canRemove"] and main["renamePart"] == ""


def test_drive_horizon_runs_from_cannot_be_removed():
    m = Machine()
    usb_stick(m)
    m.objects[f"{UD}/block_devices/sdc1"][u.BLOCK]["DeviceNumber"] = 2081
    snap = m.snapshot(horizon_device=2081)
    stick = d.as_cards(snap, BASES, HOME)[0]
    assert not stick["canRemove"] and stick["renamePart"] == ""


def test_two_parts_are_shown_inside_the_drive():
    m = Machine()
    stick = m.drive("Kingston", 128 * GB, vendor="Kingston", bus="usb", removable=True)
    m.block("sde", stick, 128 * GB, partition=False, table=True)
    m.block("sde1", stick, 64 * GB, fs="exfat", label="Photos", mounts=["/media/alex/Photos"])
    m.block("sde2", stick, 64 * GB, fs="ext4", label="", mounts=[])
    c = d.as_cards(m.snapshot(), BASES, HOME)[0]
    assert c["partsText"] == "2 parts"
    assert [p["name"] for p in c["parts"]] == ["Photos", "Part 2"]
    assert all(p["canOpen"] and p["canRename"] for p in c["parts"])


@pytest.mark.parametrize("size,text", [
    (8001563222016, "8 TB"), (2048408248320, "2 TB"), (64 * GB, "64 GB"),
    (int(7.1 * TB), "7.1 TB"), (512 * 10**6, "512 MB"), (1_500_000_000, "1.5 GB"),
])
def test_size_text(size, text):
    assert d.size_text(size) == text


# ----------------------------------------------------------------------
# Name checks per file system
# ----------------------------------------------------------------------


@pytest.mark.parametrize("fs,name,ok,final", [
    ("vfat", "My Stick", True, "MY STICK"),
    ("vfat", "ABCDEFGHIJK", True, "ABCDEFGHIJK"),
    ("vfat", "ABCDEFGHIJKL", False, ""),        # 12 > 11
    ("vfat", "Fotos.2026", False, ""),          # "." not allowed
    ("vfat", "Café", False, ""),                # plain letters only
    ("exfat", "Holiday Photos", True, "Holiday Photos"),
    ("exfat", "Holiday Photos 26", False, ""),  # 17 > 15
    ("exfat", "a:b", False, ""),
    ("exfat", "Café Fotos 2026", True, "Café Fotos 2026"),
    ("ext4", "Backups 2026", True, "Backups 2026"),
    ("ext4", "My backups 2026!!", False, ""),   # 17 > 16
    ("ext4", "Ééééééééé", False, ""),           # 18 bytes
    ("ntfs", "Data", True, "Data"),
    ("xfs", "two words", False, ""),
    ("ext4", "", False, ""),
    ("ext4", " Backups", False, ""),
    ("ext4", "Back\nups", False, ""),
    ("iso9660", "DVD", False, ""),
])
def test_label_rules(fs, name, ok, final):
    problem, result = d.check_label(name, fs)
    assert (problem == "") is ok, problem
    assert result == final


def test_label_hint_mentions_capitals_and_closing():
    assert "capitals" in d.label_hint("vfat") and "closes the drive" in d.label_hint("vfat")
    assert d.label_hint("ext4") == "Up to 16 characters."


# ----------------------------------------------------------------------
# Open
# ----------------------------------------------------------------------


def test_open_mounts_an_unopened_drive_then_shows_it():
    m = Machine()
    _, part = usb_stick(m, mounted=False)
    bus = FakeBus(m, mount_to="/media/alex/SANDISK")
    result = d.open_part(bus, m.snapshot(), part, BASES, HOME)
    assert result.ok and result.folder == "/media/alex/SANDISK"
    assert bus.calls == [(part, "Filesystem", "Mount")]


def test_open_an_open_drive_needs_no_call():
    m = zorin_pc()
    bus = FakeBus(m)
    snap = m.snapshot()
    result = d.open_part(bus, snap, f"{UD}/block_devices/sda1", BASES, HOME)
    assert result.ok and result.folder == f"/media/alex/{TIMESHIFT_UUID}" and bus.calls == []
    result = d.open_part(bus, snap, f"{UD}/block_devices/nvme0n1p2", BASES, HOME)
    assert result.ok and result.folder == str(HOME)


def test_open_internal_drive_password_cancelled():
    m = Machine()
    internal_data_drive(m)
    bus = FakeBus(m, fail={"Mount": u.UDisksError("Not authorized", "NotAuthorized")})
    result = d.open_part(bus, m.snapshot(), f"{UD}/block_devices/sdd1", BASES, HOME)
    assert not result.ok and "didn't allow" in result.message


def test_open_somewhere_my_files_cannot_show():
    m = Machine()
    _, part = usb_stick(m, mounted=False)
    bus = FakeBus(m, mount_to="/mnt/stick")
    result = d.open_part(bus, m.snapshot(), part, BASES, HOME)
    assert not result.ok and "/mnt/stick" in result.message


# ----------------------------------------------------------------------
# Safely remove
# ----------------------------------------------------------------------


def test_safely_remove_unmounts_every_part_then_powers_off():
    m = Machine()
    stick = m.drive("Kingston", 128 * GB, vendor="Kingston", bus="usb", removable=True, power_off=True)
    m.block("sde", stick, 128 * GB, partition=False, table=True)
    p1 = m.block("sde1", stick, 64 * GB, fs="exfat", label="Photos", mounts=["/media/alex/Photos"])
    p2 = m.block("sde2", stick, 64 * GB, fs="ext4", label="Linux", mounts=["/media/alex/Linux"])
    bus = FakeBus(m)
    result = d.safely_remove(bus, m.snapshot(), stick, lambda point: [], m.snapshot)
    assert result.ok and result.message.endswith("is safe to unplug.")
    assert bus.calls == [(p1, "Filesystem", "Unmount"), (p2, "Filesystem", "Unmount"),
                         (stick, "Drive", "PowerOff")]


def test_busy_drive_names_the_app_and_stops():
    m = Machine()
    stick, part = usb_stick(m)
    bus = FakeBus(m, busy=True)
    seen = []
    result = d.safely_remove(bus, m.snapshot(), stick,
                             lambda point: seen.append(point) or ["Text Editor"], m.snapshot)
    assert not result.ok and result.busy
    assert result.message == ("Something is still using this drive: Text Editor. Close it (and let any "
                              "copying finish), then try again. Everstead won't force it, so nothing is lost.")
    assert seen == ["/media/alex/SANDISK"]
    assert bus.calls == []          # 0.6.34: checked first, so the drive isn't even touched


def test_busy_drive_without_a_known_app():
    m = Machine()
    stick, _ = usb_stick(m)
    result = d.safely_remove(FakeBus(m, busy=True), m.snapshot(), stick, lambda point: [], m.snapshot)
    assert result.busy and result.message.startswith("Something is still using this drive: a Terminal window")


def test_power_off_failure_never_says_safe():
    """0.6.34: "safe to unplug" only once the drive is closed AND switched off."""
    m = Machine()
    stick, _ = usb_stick(m)
    bus = FakeBus(m, fail={"PowerOff": u.UDisksError("not supported")})
    result = d.safely_remove(bus, m.snapshot(), stick, lambda point: [], m.snapshot)
    assert "safe to unplug" not in result.message
    assert result.message == ("SANDISK is closed. Everstead couldn't switch it off, so wait until its "
                              "light stops blinking, then unplug it.")


def test_a_drive_still_open_after_unmount_is_never_called_safe():
    m = Machine()
    stick, _ = usb_stick(m)
    bus = FakeBus(m, stuck=True)            # Unmount "works", but the drive is still open
    result = d.safely_remove(bus, m.snapshot(), stick, lambda point: [], m.snapshot)
    assert not result.ok and result.message == d.NOT_CLOSED
    assert [c[2] for c in bus.calls] == ["Unmount"]          # never switched off while open


def test_still_in_the_kernels_mount_list_is_never_called_safe():
    m = Machine()
    stick, _ = usb_stick(m)
    bus = FakeBus(m)
    result = d.safely_remove(bus, m.snapshot(), stick, lambda point: [], m.snapshot,
                             mounted_now=lambda: {"/media/alex/SANDISK"})
    assert not result.ok and result.message == d.NOT_CLOSED
    assert "PowerOff" not in [c[2] for c in bus.calls]


def test_a_drive_that_does_not_go_away_after_power_off_is_never_called_safe():
    m = Machine()
    stick, _ = usb_stick(m)
    bus = FakeBus(m)
    keep = m.snapshot()                              # the drive "is still there" afterwards
    looks = iter([m.snapshot] + [lambda: keep] * 100)
    result = d.safely_remove(bus, m.snapshot(), stick, lambda point: [],
                             lambda: next(looks)(), sleep=lambda s: None, wait=1.0)
    assert result.ok and "safe to unplug" not in result.message and "couldn't switch it off" in result.message


@pytest.mark.parametrize("which", ["system", "home", "internal 8 TB", "pop"])
def test_safely_remove_refused_for_fixed_drives(which):
    if which == "system":
        m, path = zorin_pc(), f"{UD}/drives/TEAM_TM8FPW002T"
    elif which == "home":
        m, path = mint_pc(), f"{UD}/drives/ST1000DM010"
    elif which == "internal 8 TB":
        m, path = zorin_pc(), f"{UD}/drives/BACKUP_HDD_1"
    else:
        m, path = pop_pc(), f"{UD}/drives/Samsung_SSD_980"
    bus = FakeBus(m)
    result = d.safely_remove(bus, m.snapshot(), path, lambda point: [], m.snapshot)
    assert not result.ok and bus.calls == []


def test_encrypted_usb_drive_is_locked_after_unmounting():
    m = Machine()
    stick = m.drive("Lexar", 32 * GB, vendor="Lexar", bus="usb", removable=True, power_off=True)
    m.block("sdf", stick, 32 * GB, partition=False, table=True)
    luks = m.block("sdf1", stick, 32 * GB, fs="crypto_LUKS", encrypted=True)
    clear = m.block("dm_2d3", "/", 32 * GB, fs="ext4", label="Secret", partition=False,
                    crypto_backing=luks, mounts=["/media/alex/Secret"])
    snap = m.snapshot()
    assert d.as_cards(snap, BASES, HOME)[0]["title"] == "Secret"
    bus = FakeBus(m)
    assert d.safely_remove(bus, snap, stick, lambda point: [], m.snapshot).ok
    assert bus.calls == [(clear, "Filesystem", "Unmount"), (luks, "Encrypted", "Lock"),
                         (stick, "Drive", "PowerOff")]


# ----------------------------------------------------------------------
# Rename
# ----------------------------------------------------------------------


def test_rename_fat32_stick_closes_renames_and_reopens():
    m = Machine()
    _, part = usb_stick(m)
    bus = FakeBus(m)
    result = d.rename_part(bus, m.snapshot(), part, "My Stick", lambda point: [])
    assert result.ok and "MY STICK" in result.message
    assert bus.calls == [(part, "Filesystem", "Unmount"),
                         (part, "Filesystem", "SetLabel", "MY STICK"),
                         (part, "Filesystem", "Mount")]


def test_rename_ext4_drive_while_open():
    m = zorin_pc()
    bus = FakeBus(m)
    part = f"{UD}/block_devices/sda1"
    result = d.rename_part(bus, m.snapshot(), part, "Backups", lambda point: [])
    assert result.ok and bus.calls == [(part, "Filesystem", "SetLabel", "Backups")]


def test_rename_busy_stick_says_which_app():
    m = Machine()
    _, part = usb_stick(m)
    bus = FakeBus(m, busy=True)
    result = d.rename_part(bus, m.snapshot(), part, "PHOTOS", lambda point: ["Files"])
    assert result.busy and "Files" in result.message
    assert [c[2] for c in bus.calls] == ["Unmount"]


def test_rename_refuses_bad_names_before_any_call():
    m = Machine()
    _, part = usb_stick(m)
    bus = FakeBus(m)
    result = d.rename_part(bus, m.snapshot(), part, "much too long name", lambda point: [])
    assert not result.ok and "11" in result.message and bus.calls == []


@pytest.mark.parametrize("which,part", [
    ("zorin", "nvme0n1p2"), ("mint", "sdb1"), ("mint", "sda2"), ("pop", "nvme0n1p2"),
])
def test_rename_refused_on_system_drives(which, part):
    m = {"zorin": zorin_pc, "mint": mint_pc, "pop": pop_pc}[which]()
    bus = FakeBus(m)
    result = d.rename_part(bus, m.snapshot(), f"{UD}/block_devices/{part}", "Mine", lambda p: [])
    assert not result.ok and bus.calls == []


# ----------------------------------------------------------------------
# Only paths from discovery
# ----------------------------------------------------------------------


@pytest.mark.parametrize("path", [
    "/dev/sdc1", "sdc1", f"{UD}/block_devices/sdz9", f"{UD}/drives/Unknown",
    f"{UD}/block_devices/sdc1/../sda1", "", "/media/alex/SANDISK",
])
def test_paths_not_from_discovery_are_refused(path):
    m = Machine()
    usb_stick(m)
    bus = FakeBus(m)
    snap = m.snapshot()
    assert not d.open_part(bus, snap, path, BASES, HOME).ok
    assert not d.safely_remove(bus, snap, path, lambda p: [], m.snapshot).ok
    assert not d.rename_part(bus, snap, path, "OK", lambda p: []).ok
    assert bus.calls == []


def test_every_call_in_every_fixture_uses_discovered_paths():
    # FakeBus asserts each path is a discovered UDisks2 object.
    for build in (zorin_pc, mint_pc, pop_pc):
        m = build()
        bus = FakeBus(m)
        snap = m.snapshot()
        for drive in snap.drives:
            d.safely_remove(bus, snap, drive.path, lambda p: [], m.snapshot)
            for part in drive.parts:
                d.open_part(bus, snap, part.path, BASES, HOME)
                d.rename_part(bus, snap, part.path, "NAME", lambda p: [])


# ----------------------------------------------------------------------
# The D-Bus side (busctl), with a fake runner
# ----------------------------------------------------------------------


class Runner:
    def __init__(self, stdout="", returncode=0, stderr=""):
        self.argv = []
        self.result = subprocess.CompletedProcess([], returncode, stdout, stderr)

    def __call__(self, argv, **kwargs):
        assert isinstance(argv, list) and kwargs["timeout"] > 0 and "shell" not in kwargs
        self.argv.append(argv)
        return self.result


def make_bus(runner):
    return u.UDisksBus(which=lambda name: f"/usr/bin/{name}", run=runner)


def test_reading_objects_through_busctl():
    runner = Runner(zorin_pc().busctl_json())
    objects = make_bus(runner).managed_objects()
    assert objects[f"{UD}/block_devices/sda1"][u.FILESYSTEM]["MountPoints"] == [
        f"/media/alex/{TIMESHIFT_UUID}"]
    assert runner.argv[0][:5] == ["/usr/bin/busctl", "--system", "--json=short", "--timeout=10", "call"]


def test_set_label_argument_comes_after_double_dash():
    runner = Runner('{"type":"","data":[]}')
    make_bus(runner).call(f"{UD}/block_devices/sdc1", u.FILESYSTEM, "SetLabel", "--help")
    argv = runner.argv[0]
    assert argv.index("--") < argv.index("--help")
    assert argv[-4:] == ["SetLabel", "sa{sv}", "--help", "0"]
    assert "--allow-interactive-authorization=yes" in argv


def test_mount_reply_gives_the_folder():
    runner = Runner('{"type":"s","data":["/media/alex/SANDISK"]}')
    reply = make_bus(runner).call(f"{UD}/block_devices/sdc1", u.FILESYSTEM, "Mount")
    assert reply == ["/media/alex/SANDISK"]


@pytest.mark.parametrize("path,iface,method,args", [
    (f"{UD}/block_devices/sdc", u.BLOCK, "Format", ("dos",)),        # guarded: format_call only
    (f"{UD}/block_devices/sdc1", u.FILESYSTEM, "Delete", ()),
    ("/dev/sdc1", u.FILESYSTEM, "Mount", ()),
    (f"{UD}/block_devices/../sdc1", u.FILESYSTEM, "Mount", ()),
    (f"{UD}/block_devices/sdc1; reboot", u.FILESYSTEM, "Mount", ()),
    (f"{UD}/block_devices/sdc1", u.FILESYSTEM, "Mount", ("extra",)),
    (f"{UD}/block_devices/sdc1", u.FILESYSTEM, "SetLabel", ()),
])
def test_bus_refuses_anything_else(path, iface, method, args):
    runner = Runner()
    with pytest.raises(u.UDisksError):
        make_bus(runner).call(path, iface, method, *args)
    assert runner.argv == []


def test_missing_busctl_is_explained():
    bus = u.UDisksBus(which=lambda name: None, run=Runner())
    with pytest.raises(u.UDisksError, match="busctl is missing"):
        bus.managed_objects()


@pytest.mark.parametrize("stderr,name", [
    ("Call failed: Error unmounting /dev/sdc1: target is busy\n", "DeviceBusy"),
    ("Call failed: Not authorized to perform operation\n", "NotAuthorized"),
    ("Call failed: Operation was cancelled\n", "Cancelled"),
    ("Call failed: Object does not exist at path “/org/x”\n", "Gone"),
    ("Call failed: Something odd\n", ""),
])
def test_busctl_errors(stderr, name):
    with pytest.raises(u.UDisksError) as caught:
        make_bus(Runner(returncode=1, stderr=stderr)).call(
            f"{UD}/block_devices/sdc1", u.FILESYSTEM, "Unmount")
    assert caught.value.name == name
    assert not str(caught.value).startswith("Call failed")


# ----------------------------------------------------------------------
# Distro facts (horizon/system/storage.py)
# ----------------------------------------------------------------------

MOUNTINFO = (
    "33 2 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw\n"
    "77 33 259:1 / /boot/efi rw - vfat /dev/nvme0n1p1 rw\n"
    "3984 33 8:1 / /media/alex/be608084 rw,nosuid - ext4 /dev/sda1 rw\n"
    "4000 33 8:33 / /media/alex/My\\040Stick rw,nosuid - vfat /dev/sdc1 rw\n"
    "4001 33 8:49 / /run/media/alex/CARD rw - exfat /dev/mmcblk0p1 rw\n"
    "4002 33 8:50 / /media/other/THEIRS rw - exfat /dev/sdg1 rw\n"
    "4003 33 8:51 / /mnt/data rw - ext4 /dev/sdh1 rw\n"
)


def test_user_drive_mounts_on_ubuntu_style_and_run_media_style():
    found = storage.user_drive_mounts(MOUNTINFO, BASES)
    assert found == [Path("/media/alex/be608084"), Path("/media/alex/My Stick"),
                     Path("/run/media/alex/CARD")]


def test_mount_bases():
    assert storage.mount_bases("alex") == [Path("/media/alex"), Path("/run/media/alex")]


def test_timeshift_uuid(tmp_path):
    current = tmp_path / "timeshift.json"
    current.write_text(json.dumps({"backup_device_uuid": TIMESHIFT_UUID.upper(), "parent_device_uuid": ""}))
    broken = tmp_path / "old.json"
    broken.write_text("{not json")
    assert storage.timeshift_backup_uuids([current, broken, tmp_path / "missing"]) == {TIMESHIFT_UUID}


@pytest.mark.parametrize("props,removable", [
    ({"Removable": True}, True),
    ({"ConnectionBus": "usb"}, True),           # USB hard drives report Removable false
    ({"ConnectionBus": "sdio"}, True),
    ({"Ejectable": True}, True),
    ({"ConnectionBus": ""}, False),
    ({}, False),
])
def test_is_removable(props, removable):
    assert storage.is_removable(props) is removable


def test_processes_using_a_drive(tmp_path):
    proc = tmp_path / "proc"
    drive = tmp_path / "media" / "STICK"
    (drive / "docs").mkdir(parents=True)
    (drive / "docs" / "notes.txt").write_text("x")

    def process(pid, comm, cwd="/", fds=(), desktop=""):
        entry = proc / str(pid)
        (entry / "fd").mkdir(parents=True)
        (entry / "comm").write_text(comm + "\n")
        env = b"PATH=/usr/bin\0"
        if desktop:
            env += b"GIO_LAUNCHED_DESKTOP_FILE=" + desktop.encode() + b"\0"
        (entry / "environ").write_bytes(env)
        os.symlink(cwd, entry / "cwd")
        os.symlink("/", entry / "root")
        for number, target in enumerate(fds):
            os.symlink(target, entry / "fd" / str(number))

    process(100, "gnome-text-edit", fds=[str(drive / "docs" / "notes.txt")],
            desktop="/usr/share/applications/org.gnome.TextEditor.desktop")
    process(200, "bash", cwd=str(drive / "docs"))
    process(300, "firefox", fds=["/home/alex/x"])
    process(400, "evil", cwd=str(drive) + "-other")          # a different drive's name prefix
    (proc / "self").mkdir()

    found = storage.processes_using(str(drive), os.getuid(), proc)
    assert found == [(100, "gnome-text-edit", "/usr/share/applications/org.gnome.TextEditor.desktop"),
                     (200, "bash", "")]
    names = d.app_names(found, {"/usr/share/applications/org.gnome.TextEditor.desktop": "Text Editor"})
    assert names == ["Text Editor", "a Terminal window"]
    assert d.busy_message(names) == ("Something is still using this drive: Text Editor and a Terminal "
                                     "window. Close it (and let any copying finish), then try again. "
                                     "Everstead won't force it, so nothing is lost.")


# ----------------------------------------------------------------------
# My Files may show drives (and nothing else outside home)
# ----------------------------------------------------------------------


def test_allowed_roots_add_only_given_drive_mounts(tmp_path):
    home = tmp_path / "home"
    stick = tmp_path / "media" / "STICK"
    home.mkdir()
    stick.mkdir(parents=True)
    roots = ops.allowed_roots(home, [stick, tmp_path / "gone"])
    assert roots == [home.resolve(), stick.resolve()]
    (stick / "photo.jpg").write_text("x")
    assert ops.safe_existing(stick / "photo.jpg", roots) == (stick / "photo.jpg").resolve()
    with pytest.raises(ops.Refused):
        ops.safe_existing(stick, roots)                       # the drive itself
    (stick / "escape").symlink_to("/etc")
    with pytest.raises(ops.Refused, match="home folder and on your drives"):
        ops.safe_existing(stick / "escape" / "passwd", roots)


def test_file_manager_shows_a_drive_and_knows_its_top(tmp_path, monkeypatch):
    from horizon.file_manager import FileManager

    home = tmp_path / "home"
    stick = tmp_path / "media" / "STICK"
    (stick / "Photos").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setattr(storage, "user_drive_mounts", lambda *a, **k: [stick])
    manager = FileManager()
    manager.home = home.resolve()
    listing = manager.list_directory(str(stick))
    assert listing["ok"] and [e["name"] for e in listing["entries"]] == ["Photos"]
    assert manager.root_for(str(stick / "Photos")) == str(stick.resolve())
    assert manager.root_for(str(home)) == str(home.resolve())
    assert not manager.list_directory(str(tmp_path / "media"))["ok"]   # not the folder above


# ----------------------------------------------------------------------
# The service QML uses
# ----------------------------------------------------------------------


class ServiceBus(FakeBus):
    def __init__(self, machine):
        super().__init__(machine)
        self.machine = machine

    def managed_objects(self):
        return u.parse_managed_objects(self.machine.busctl_json())


def wait_until(app, condition, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


def test_service_finds_drives_and_renames_in_the_background(app, tmp_path):
    from PySide6.QtCore import QThreadPool

    from horizon.actions.history import ActionHistory
    from horizon.drive_service import DriveService

    m = Machine()
    _, part = usb_stick(m)
    bus = ServiceBus(m)
    history = ActionHistory(tmp_path / "history.jsonl")
    service = DriveService(bus=bus, history=history, pool=QThreadPool())
    service.refresh()
    assert wait_until(app, lambda: len(service.cards) == 1 and not service.busy)
    assert service.cards[0]["title"] == "SANDISK"

    finished = []
    service.renameFinished.connect(finished.append)
    assert service.rename(part, "Holiday")
    assert wait_until(app, lambda: finished and not service.working)
    assert finished[0]["ok"] and (part, "Filesystem", "SetLabel", "HOLIDAY") in bus.calls
    entry = history.entries()[0]
    assert entry.action_id == "drive_rename" and "HOLIDAY" in entry.message

    assert service.checkName("too long for fat", "vfat")["problem"]
    assert service.checkName("ok", "vfat")["name"] == "OK"


def test_only_safely_remove_ever_says_safe_to_unplug():
    """0.6.37: "safe to unplug" must only follow a confirmed close and switch-off,
    so the words come from one place in the code (the end of safely_remove)."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    found = []
    for path in list((root / "horizon").rglob("*.py")) + list((root / "qml").glob("*.qml")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#")[0] if path.suffix == ".py" else line.split("//")[0]
            if re.search(r"is safe to unplug", code):
                found.append(f"{path.relative_to(root)}:{code.strip()}")
    assert found == ['horizon/drives.py:return Result(True, f"{name} is safe to unplug.")'], found
