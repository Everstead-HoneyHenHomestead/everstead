"""0.6.33: USB drives and discs in Home, with fake UDisks2 drives.

Covers each drive state and its words, the disc kinds and their buttons'
data, Eject (never forced), the Fast Startup explanation, Home's routing,
and that internal drives are never shown or formatted from Home.
"""

import os

import pytest

from horizon import drive_help as dh
from horizon.assistant import drive_words as dw
from horizon.system import udisks as u
from tests.test_drives import (BASES, GB, HOME, TB, TIMESHIFT_UUID, FakeBus, Machine, ServiceBus,
                               app, mint_pc, pop_pc, usb_stick, wait_until, zorin_pc)

MEDIA = str(BASES[0])          # the fixtures' /media/<user> folder


def home(machine, read_only=(), dirs=(), **snapshot_args):
    snap = machine.snapshot(timeshift={TIMESHIFT_UUID}, **snapshot_args)
    return dh.home_drives(snap, BASES, HOME, read_only=set(read_only), is_dir=lambda p: p in dirs)


def only(drives_found, title=None):
    if title is None:
        assert len(drives_found) == 1, drives_found
        return drives_found[0]
    return next(d for d in drives_found if d["title"] == title)


def optical(m: Machine, media=True, blank=False, audio=0, data=0, mounted=None, label="DISC", kind="optical_dvd"):
    drive = m.drive("HL_DT_ST_DVDRAM", 0, model="DVDRAM GH24NSD1", vendor="HL-DT-ST", bus="",
                    removable=True, ejectable=True, media=kind if media else "")
    m.objects[drive][u.DRIVE].update({"Optical": True, "MediaAvailable": media, "OpticalBlank": blank,
                                      "OpticalNumAudioTracks": audio, "OpticalNumDataTracks": data,
                                      "MediaCompatibility": ["optical_cd", "optical_dvd"]})
    if media and (data or mounted is not None):
        m.block("sr0", drive, 4 * GB, fs="iso9660", label=label, partition=False,
                mounts=[mounted] if mounted else [])
    else:
        m.block("sr0", drive, 0, partition=False)
    return drive


# ---------------------------------------------------------------- USB drives

def test_a_ready_usb_stick_with_its_size_and_free_space():
    m = zorin_pc()
    usb_stick(m)
    found = home(m, free=lambda point: 12 * GB if "SANDISK" in point else TB)
    stick = only(found)
    assert stick["title"] == "SANDISK" and stick["sizeText"] == "64 GB · 12 GB free"
    assert stick["state"] == "ready" and stick["canOpen"] and stick["canEject"] and stick["canFormat"]
    assert stick["message"] == ""


def test_internal_drives_are_never_shown_in_home():
    assert home(zorin_pc()) == []            # the 8 TB backup drive and the system drive stay out
    for machine in (mint_pc(), pop_pc()):
        found = home(machine)
        assert all(d["removable"] and not d["internal"] for d in found), found


def test_a_stick_not_opened_yet_offers_open():
    m = zorin_pc()
    usb_stick(m, mounted=False)
    stick = only(home(m))
    assert stick["state"] == "notOpened" and stick["canOpen"] and stick["sizeText"] == "64 GB"


def test_a_windows_drive_opened_read_only_explains_fast_startup():
    m = zorin_pc()
    stick = m.drive("Kingston", 32 * GB, vendor="Kingston", bus="usb", removable=True, power_off=True)
    m.block("sdc", stick, 32 * GB, partition=False, table=True)
    m.block("sdc1", stick, 32 * GB, fs="ntfs", label="WINDATA", mounts=[MEDIA + "/WINDATA"])
    found = only(home(m, read_only={MEDIA + "/WINDATA"}))
    assert found["state"] == "fastStartup"
    assert "Fast Startup" in found["message"] and "Shut down while holding the Shift key" in found["message"]
    assert "won't try to repair" in found["message"]


def test_a_read_only_fat_stick_and_a_locked_card():
    m = zorin_pc()
    usb_stick(m)
    assert only(home(m, read_only={MEDIA + "/SANDISK"}))["state"] == "readOnly"
    m2 = zorin_pc()
    _, part = usb_stick(m2)
    m2.objects[f"{u.MANAGER_PATH.rsplit('/', 1)[0]}/block_devices/sdc"][u.BLOCK]["ReadOnly"] = True
    locked = only(home(m2))
    assert locked["state"] == "readOnly" and "lock switch" in locked["message"]


def test_the_mountinfo_reader():
    text = ("36 35 8:33 / /media/someone/WIN\\040DATA ro,nosuid,nodev,relatime shared:1 - ntfs3 /dev/sdc1 ro\n"
            "37 35 8:34 / /media/someone/STICK rw,nosuid,nodev shared:2 - vfat /dev/sdd1 rw\n")
    assert dh.read_only_mounts(text) == {"/media/someone/WIN DATA"}


def test_blank_unformatted_and_empty_card_reader():
    m = zorin_pc()
    stick = m.drive("Generic_Flash", 16 * GB, vendor="Generic", bus="usb", removable=True, power_off=True)
    m.block("sdc", stick, 16 * GB, partition=False)
    blank = only(home(m))
    assert blank["state"] == "unformatted" and "Formatting it makes it usable" in blank["message"]
    assert blank["canFormat"] and not blank["canOpen"]
    m2 = zorin_pc()
    m2.drive("Card_Reader", 0, vendor="Generic", bus="usb", removable=True)
    assert only(home(m2))["state"] == "noCard"


def test_bitlocker_password_and_mac_drives():
    m = zorin_pc()
    stick = m.drive("Lexar", 64 * GB, vendor="Lexar", bus="usb", removable=True, power_off=True)
    m.block("sdc", stick, 64 * GB, partition=False, table=True)
    m.block("sdc1", stick, 64 * GB, fs="BitLocker", encrypted=True)
    found = only(home(m))
    assert found["state"] == "bitlocker" and "BitLocker" in found["message"]
    m2 = zorin_pc()
    stick = m2.drive("Lexar", 64 * GB, vendor="Lexar", bus="usb", removable=True, power_off=True)
    m2.block("sdc", stick, 64 * GB, partition=False, table=True)
    m2.block("sdc1", stick, 64 * GB, fs="crypto_LUKS", encrypted=True)
    assert only(home(m2))["state"] == "locked"
    m3 = zorin_pc()
    stick = m3.drive("WD_Passport", 2 * TB, vendor="WD", bus="usb", removable=True, power_off=True)
    m3.block("sdc", stick, 2 * TB, partition=False, table=True)
    m3.block("sdc1", stick, 2 * TB, fs="apfs")
    mac = only(home(m3))
    assert mac["state"] == "unreadable" and "set up on a Mac" in mac["message"] and mac["canFormat"]


# ---------------------------------------------------------------- discs

@pytest.mark.parametrize("kwargs, dirs, kind, can_open", [
    (dict(media=False), (), "empty", False),
    (dict(blank=True), (), "blank", False),
    (dict(audio=12), (), "music", False),
    (dict(data=1, mounted=MEDIA + "/DISC"), (), "data", True),
    (dict(data=1, mounted=MEDIA + "/DISC"), (MEDIA + "/DISC/VIDEO_TS",), "movieDvd", True),
    (dict(data=1, mounted=MEDIA + "/DISC", kind="optical_bd"), (MEDIA + "/DISC/BDMV",), "movieBluray", True),
])
def test_what_is_in_the_disc_drive(kwargs, dirs, kind, can_open):
    m = zorin_pc()
    optical(m, **kwargs)
    disc = only(home(m, dirs=dirs))
    assert disc["optical"] and disc["disc"] == kind and disc["canOpen"] == can_open
    assert disc["canFormat"] is False                     # never from Home
    assert disc["message"] == dh.DISC_TEXT[kind]
    if kind.startswith("movie"):
        assert "copy-protected" in disc["message"] and "doesn't install it" in disc["message"]


def test_disc_drive_names():
    m = zorin_pc()
    optical(m, media=False)
    assert only(home(m))["title"] == "DVD drive"


# ---------------------------------------------------------------- Eject

def test_eject_a_disc_opens_the_tray_even_when_empty():
    m = zorin_pc()
    drive = optical(m, media=False)
    bus = FakeBus(m)
    snap = m.snapshot(timeshift={TIMESHIFT_UUID})
    result = dh.eject(bus, snap, drive, lambda point: [], m.snapshot)
    assert result.ok and result.message == "The disc tray is opening."
    assert (drive, "Drive", "Eject") in bus.calls


def test_eject_a_data_disc_closes_it_first():
    m = zorin_pc()
    drive = optical(m, data=1, mounted=MEDIA + "/DISC")
    bus = FakeBus(m)
    result = dh.eject(bus, m.snapshot(timeshift={TIMESHIFT_UUID}), drive, lambda point: [], m.snapshot)
    methods = [call[2] for call in bus.calls]
    assert result.ok and methods == ["Unmount", "Eject"]


def test_a_busy_stick_is_explained_and_never_touched():
    """0.6.34: a Terminal in the drive's folder. Found before anything is closed."""
    m = zorin_pc()
    stick, _ = usb_stick(m)
    bus = FakeBus(m)
    result = dh.eject(bus, m.snapshot(timeshift={TIMESHIFT_UUID}), stick,
                      lambda point: ["a Terminal window"], m.snapshot)
    assert not result.ok and result.busy
    assert result.message.startswith("Something is still using this drive: a Terminal window.")
    assert "won't force it" in result.message and "safe" not in result.message
    assert bus.calls == []                                      # not unmounted, not switched off


def test_busy_found_only_by_the_system_is_still_stopped():
    m = zorin_pc()
    stick, _ = usb_stick(m)
    bus = FakeBus(m, busy=True)
    result = dh.eject(bus, m.snapshot(timeshift={TIMESHIFT_UUID}), stick, lambda point: [], m.snapshot)
    assert not result.ok and result.busy and "safe" not in result.message
    assert [call[2] for call in bus.calls] == ["Unmount"]      # no PowerOff, nothing forced


def test_a_busy_disc_is_not_ejected():
    m = zorin_pc()
    drive = optical(m, data=1, mounted=MEDIA + "/DISC")
    bus = FakeBus(m)
    result = dh.eject(bus, m.snapshot(timeshift={TIMESHIFT_UUID}), drive, lambda point: ["VLC"], m.snapshot)
    assert not result.ok and result.busy and "VLC" in result.message and bus.calls == []


def test_eject_a_usb_stick_safely():
    m = zorin_pc()
    stick, _ = usb_stick(m)
    bus = FakeBus(m)
    result = dh.eject(bus, m.snapshot(timeshift={TIMESHIFT_UUID}), stick, lambda point: [], m.snapshot)
    assert result.ok and result.message == "SANDISK is safe to unplug."
    assert [call[2] for call in bus.calls] == ["Unmount", "PowerOff"]


def test_internal_drives_cannot_be_ejected():
    m = zorin_pc()
    snap = m.snapshot(timeshift={TIMESHIFT_UUID})
    backup = next(d.path for d in snap.drives if not d.system)
    result = dh.eject(FakeBus(m), snap, backup, lambda point: [], m.snapshot)
    assert not result.ok and "part of your computer" in result.message


# ---------------------------------------------------------------- the service

def test_service_lists_home_drives_and_explains_a_windows_drive_that_wont_open(app, tmp_path):
    from PySide6.QtCore import QThreadPool

    from horizon.actions.history import ActionHistory
    from horizon.drive_service import DriveService
    m = zorin_pc()
    stick = m.drive("Kingston", 32 * GB, vendor="Kingston", bus="usb", removable=True, power_off=True)
    m.block("sdc", stick, 32 * GB, partition=False, table=True)
    part = m.block("sdc1", stick, 32 * GB, fs="ntfs", label="WINDATA", mounts=[])
    optical(m, media=False)
    bus = ServiceBus(m)
    bus.fail = {"Mount": u.UDisksError("wrong fs type, bad option", "Failed")}
    service = DriveService(bus=bus, history=ActionHistory(tmp_path / "h.jsonl"), pool=QThreadPool())
    assert service.homeLooked is False
    service.refresh()
    assert wait_until(app, lambda: service.homeLooked and not service.busy)
    titles = [d["title"] for d in service.homeDrives]
    assert titles == ["WINDATA", "DVD drive"]
    opened = []
    service.openFinished.connect(opened.append)
    assert service.open(part)
    assert wait_until(app, lambda: opened and not service.working)
    assert not opened[0]["ok"] and opened[0]["message"] == dh.FAST_STARTUP_OPEN
    ejected = []
    service.homeEjectFinished.connect(ejected.append)
    disc = next(d["path"] for d in service.homeDrives if d["optical"])
    assert service.ejectHome(disc)
    assert wait_until(app, lambda: ejected and not service.working)
    assert ejected[0]["ok"] and ejected[0]["message"] == "The disc tray is opening."


# ---------------------------------------------------------------- Home's words

@pytest.mark.parametrize("question, intent", [
    ("where's my usb", "usb_where"), ("where did my pen drive go", "usb_where"), ("thumb drive", "usb_where"),
    ("memory stick", "usb_where"), ("where is my E: drive", "usb_where"), ("my external drive", "usb_where"),
    ("eject usb", "usb_eject"), ("safely remove my flash drive", "usb_eject"), ("can i unplug my usb now", "usb_eject"),
    ("can't save to usb", "usb_read_only"), ("usb read only", "usb_read_only"),
    ("my sd card is write protected", "usb_read_only"),
    ("usb not showing", "usb_not_showing"), ("usb not working", "usb_not_showing"),
    ("flash drive not recognized", "usb_not_showing"), ("computer can't see my usb", "usb_not_showing"),
    ("format usb", "usb_format"), ("wipe my thumb drive", "usb_format"),
    ("my cd", "disc_drive"), ("eject the disc", "disc_drive"), ("open the tray", "disc_drive"),
    ("play a dvd", "disc_drive"), ("watch a movie disc", "disc_drive"), ("burn a cd", "disc_drive"),
    ("cd won't eject", "disc_drive"), ("copy songs from a cd", "disc_drive"),
])
def test_drive_words(question, intent):
    assert dw.parse(question) == intent


@pytest.mark.parametrize("question", ["rescue usb", "make a bootable usb", "usb mouse not working", "usb printer",
                                      "usb tethering", "my hard drive is full", "format a document",
                                      "joystick not working", "stick figure"])
def test_not_drive_questions(question):
    assert dw.parse(question) is None


def test_every_drive_answer_exists():
    from horizon.assistant.matcher import load_intents
    ids = {i.id for i in load_intents()}
    assert dw.INTENTS <= ids


from tests.test_home_answers_0631 import ask  # noqa: E402,F401  (Home search, with and without the model)


@pytest.mark.parametrize("question, intent", [
    ("where's my usb", "usb_where"), ("where did my pen drive go", "usb_where"), ("eject usb", "usb_eject"),
    ("can't save to usb", "usb_read_only"), ("usb not showing", "usb_not_showing"), ("format usb", "usb_format"),
    ("play a dvd", "disc_drive"), ("burn a cd", "disc_drive"), ("rescue usb", "rescue_usb"),
])
def test_home_search_gives_the_drive_answers(ask, question, intent):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == (intent, True), question


def test_home_card_is_wired():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    panel = (root / "qml" / "AssistantPanel.qml").read_text()
    assert "DriveHelpCard {" in panel and '"usb_format": "format"' in panel
    main = (root / "qml" / "Main.qml").read_text()
    assert 'page === "drivesFormat"' in main and "formatOnOpen: folder" in main
    card = (root / "qml" / "DriveHelpCard.qml").read_text()
    # Format only opens the Drives page's own checks and approval card.
    assert "formatRequested(modelData.path)" in card and "driveService.format(" not in card
    assert "Get Brasero" in card and "Copy songs to my computer" in card


# ---------------------------------------------------------------- a real busy drive

@pytest.fixture
def real_busy_mount(tmp_path):
    """A real mounted drive (a loop device made by UDisks2, no admin rights) with a
    process sitting in its folder, like a Terminal opened there. Skipped where
    UDisks2 won't make one (no desktop session, or a build machine)."""
    import shutil
    import subprocess
    import time
    udisksctl, mkfs = shutil.which("udisksctl"), shutil.which("mkfs.vfat") or "/usr/sbin/mkfs.vfat"
    if not udisksctl or not os.path.exists(mkfs):
        pytest.skip("udisksctl or mkfs.vfat isn't installed")
    image = tmp_path / "stick.img"
    with open(image, "wb") as f:
        f.truncate(32 * 1024 * 1024)
    subprocess.run([mkfs, "-n", "BUSYTEST", str(image)], check=True, capture_output=True, timeout=30)
    made = subprocess.run([udisksctl, "loop-setup", "-f", str(image), "--no-user-interaction"],
                          capture_output=True, text=True, timeout=30)
    if made.returncode != 0 or "/dev/loop" not in made.stdout:
        pytest.skip("UDisks2 won't make a loop device here: " + (made.stderr or made.stdout).strip())
    device = made.stdout.strip().rstrip(".").split()[-1]
    block = "/org/freedesktop/UDisks2/block_devices/" + device.rsplit("/", 1)[-1]
    sleeper = None
    try:
        point = ""
        for _ in range(40):                      # the desktop may open it by itself
            point = subprocess.run(["findmnt", "-n", "-o", "TARGET", device],
                                   capture_output=True, text=True).stdout.strip()
            if point:
                break
            subprocess.run([udisksctl, "mount", "-b", device, "--no-user-interaction"],
                           capture_output=True, timeout=30)
            time.sleep(0.25)
        if not point:
            pytest.skip("couldn't open the test drive")
        sleeper = subprocess.Popen(["sleep", "300"], cwd=point)
        time.sleep(0.3)
        yield device, block, point, sleeper
    finally:
        if sleeper is not None:
            sleeper.kill()
            sleeper.wait()
        subprocess.run([udisksctl, "unmount", "-b", device, "--no-user-interaction"],
                       capture_output=True, timeout=30)
        subprocess.run([udisksctl, "loop-delete", "-b", device, "--no-user-interaction"],
                       capture_output=True, timeout=30)


def _loop_snapshot(bus, block):
    """The loop device as a removable drive (it has no UDisks2 drive object of its own)."""
    from horizon import drives as d
    from horizon.system import udisks
    objects = bus.managed_objects()
    fs = objects.get(block, {}).get(udisks.FILESYSTEM)
    points = list(fs.get("MountPoints", [])) if fs else []
    part = d.Part(path=block, fs_type="vfat", label="BUSYTEST", has_filesystem=True, mount_points=points)
    drive = d.Drive(path=block, removable=True, can_power_off=True, parts=[part], block=block)
    return d.Snapshot(drives=[drive], parts={block: part})


def _still_mounted(device):
    import subprocess
    return bool(subprocess.run(["findmnt", "-n", device], capture_output=True, text=True).stdout.strip())


def test_a_real_busy_drive_is_never_called_safe(real_busy_mount):
    from horizon import drives as d
    from horizon.system import storage
    from horizon.system.udisks import UDisksBus
    device, block, point, sleeper = real_busy_mount
    bus = UDisksBus()
    users = lambda p: d.app_names(storage.processes_using(p), {})
    # The check finds the process sitting in the drive's folder, and stops.
    result = d.safely_remove(bus, _loop_snapshot(bus, block), block, users, lambda: _loop_snapshot(bus, block))
    assert not result.ok and result.busy, result.message
    assert "sleep" in result.message and "safe" not in result.message
    assert _still_mounted(device)
    # Even if the check missed it, UDisks2's own plain Unmount refuses, and it stops.
    result = d.safely_remove(bus, _loop_snapshot(bus, block), block, lambda p: [],
                             lambda: _loop_snapshot(bus, block))
    assert not result.ok and result.busy and "safe" not in result.message
    assert _still_mounted(device)
    # Home's Eject says the same.
    result = dh.eject(bus, _loop_snapshot(bus, block), block, users, lambda: _loop_snapshot(bus, block))
    assert not result.ok and result.busy and _still_mounted(device)
    # Once nothing uses it, it closes. A loop device can't be switched off, so it is
    # still not called "safe to unplug": that needs a real switch-off.
    sleeper.kill()
    sleeper.wait()
    result = d.safely_remove(bus, _loop_snapshot(bus, block), block, users, lambda: _loop_snapshot(bus, block))
    assert not _still_mounted(device), result.message
    assert "safe to unplug" not in result.message and "is closed" in result.message


# ---------------------------------------------------------------- the real window

def _run_window(tmp_path_factory, busy):
    import json
    import subprocess
    import sys
    from pathlib import Path

    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env
    root = Path(__file__).resolve().parents[1]
    base = tmp_path_factory.mktemp("drive-window")
    result = subprocess.run([sys.executable, str(root / "tests" / "drive_card_driver.py"), str(base / "settings"),
                             "1" if busy else "0"], cwd=root, env=page_env(tmp_path_factory),
                            capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("DRIVECARD ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("DRIVECARD "):])
    assert report["errors"] == []
    return report["steps"]


def test_home_format_opens_the_drives_pages_format_window(tmp_path_factory):
    """0.6.34 (retest item 5): Format… on Home's card opened the Drives page, but its
    Format window never appeared."""
    steps = _run_window(tmp_path_factory, busy=False)
    assert steps["intent"] == "usb_format" and steps["home"] == ["SANDISK"]
    assert steps["button"] == "Format…" and steps["page"] is True
    assert steps["dialog"] is True, steps
    assert steps["contents"].startswith("64 GB")


def test_home_eject_of_a_busy_stick_in_the_window(tmp_path_factory):
    """0.6.34: a Terminal open in the stick. Eject explains, names it, and sends
    nothing at all to the drive."""
    steps = _run_window(tmp_path_factory, busy=True)
    assert steps["intent"] == "usb_eject" and steps["button"] == "Safely remove"   # USB says "Safely remove" (0.6.38)
    assert steps["result"].startswith("Something is still using this drive: a Terminal window.")
    assert "safe" not in steps["result"] and steps["calls"] == []


def test_a_shell_is_never_named_after_an_app_with_no_launcher():
    """0.6.34: a Terminal's shell (no launcher file) was named "Battle.net-Setup.exe"."""
    from horizon import drives as d
    assert d.app_names([(1, "bash", "")], {"": "Battle.net-Setup.exe"}) == ["a Terminal window"]


def test_a_program_running_from_the_drive_counts_as_using_it(tmp_path):
    from horizon.system import storage
    proc = tmp_path / "proc" / "4242"
    (proc / "fd").mkdir(parents=True)
    (proc / "comm").write_text("game\n")
    (proc / "cwd").symlink_to("/home/someone")
    (proc / "root").symlink_to("/")
    (proc / "maps").write_text("00400000-00452000 r-xp 00000000 08:21 1234 /media/someone/STICK/game.bin\n")
    found = storage.processes_using("/media/someone/STICK", uid=os.getuid(), proc_root=tmp_path / "proc")
    assert [(pid, name) for pid, name, _ in found] == [(4242, "game")]


# ---------------------------------------------------------------- friendly names (0.6.37)

@pytest.mark.parametrize("program, shown", [
    ("nautilus", "a Files window showing this drive"),
    ("nemo", "a Files window showing this drive"),
    ("bash", "a Terminal window"),
    ("zsh", "a Terminal window"),
    ("gnome-text-edit", "Text Editor"),     # the system shortens names to 15 characters
    ("vlc", "VLC media player"),
    ("totem", "Videos"),
    ("soffice.bin", "LibreOffice"),         # an open LibreOffice document
    ("mystery-tool", "mystery-tool"),       # no app found: the program's own name
])
def test_apps_using_a_drive_have_friendly_names(program, shown):
    from horizon import drives as d
    files = {
        "/usr/share/applications/org.gnome.TextEditor.desktop":
            "[Desktop Entry]\nName=Text Editor\nExec=gnome-text-editor %U\n",
        "/usr/share/applications/vlc.desktop": "[Desktop Entry]\nName=VLC media player\nExec=/usr/bin/vlc --started-from-file %U\n",
        "/usr/share/applications/org.gnome.Totem.desktop":
            "[Desktop Entry]\nName=Videos\nExec=totem %U\nStartupWMClass=totem\n[Desktop Action new]\nExec=other\n",
    }
    names = {"/usr/share/applications/org.gnome.TextEditor.desktop": "Text Editor",
             "/usr/share/applications/vlc.desktop": "VLC media player",
             "/usr/share/applications/org.gnome.Totem.desktop": "Videos"}
    programs = d.program_names_from(names, read=files.__getitem__)
    assert d.app_names([(1, program, "")], names, programs) == [shown]


def test_an_app_started_from_the_menu_uses_its_own_name():
    from horizon import drives as d
    names = {"/usr/share/applications/org.gnome.Loupe.desktop": "Image Viewer"}
    assert d.app_names([(1, "loupe", "/usr/share/applications/org.gnome.Loupe.desktop")], names, {}) == ["Image Viewer"]


def test_files_and_a_terminal_together():
    from horizon import drives as d
    shown = d.busy_message(d.app_names([(1, "nautilus", ""), (2, "bash", ""), (3, "bash", "")], {}, {}))
    assert shown.startswith("Something is still using this drive: a Files window showing this drive and a Terminal window.")


def test_unreadable_launcher_files_are_skipped():
    from horizon import drives as d

    def read(path):
        raise OSError("gone")
    assert d.program_names_from({"/x/foo.desktop": "Foo"}, read=read) == {"foo": "Foo"}
