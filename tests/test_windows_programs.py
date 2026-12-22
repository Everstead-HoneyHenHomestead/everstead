# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Windows programs, step W1: the card instead of running a .exe/.msi.

Everything is pretend: sample Windows program headers are built here byte
by byte, download origins come from a fake attribute reader, and flatpak /
bottles-cli are fake. No Windows program is run and no real bottle is made.
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon import windows_programs as wp
from horizon.actions.history import ActionHistory
from horizon.system import bottles as bt
from horizon.system import file_origin
from horizon.system.pe_version import ProgramInfo, parse_version_resource, read_program_info

# ----------------------------------------------------------------------
# Sample Windows programs, built byte by byte
# ----------------------------------------------------------------------


def _pad4(data: bytes) -> bytes:
    return data + b"\0" * (-len(data) % 4)


def block(key: str, value: bytes = b"", value_type: int = 1, children=(), value_length=None) -> bytes:
    """One VS_VERSIONINFO block, laid out as Windows does."""
    head_key = key.encode("utf-16-le") + b"\0\0"
    body = _pad4(struct.pack("<HHH", 0, 0, 0) + head_key)
    body = _pad4(body + value)
    for child in children:
        body = _pad4(body) + child
    if value_length is None:
        value_length = len(value) // 2 if value_type == 1 else len(value)
    return struct.pack("<HHH", len(body), value_length, value_type) + body[6:]


def string(name: str, text: str) -> bytes:
    return block(name, (text + "\0").encode("utf-16-le"))


def version_resource(tables: dict[str, dict[str, str]]) -> bytes:
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, 0x80006, 0, 0x80006, 0, 0x3F, 0, 4, 1, 0, 0, 0)
    string_tables = [block(code, children=[string(k, v) for k, v in fields.items()])
                     for code, fields in tables.items()]
    return block("VS_VERSION_INFO", fixed, value_type=0,
                 children=[block("StringFileInfo", children=string_tables)])


def pe_file(tables=None, wide=False, machine=0x14C, resource: bytes | None = None) -> bytes:
    """A minimal Windows program: headers and one .rsrc section with a version resource."""
    resource = resource if resource is not None else version_resource(tables or {})
    section_rva, section_offset = 0x1000, 0x400
    # Resource directory: type 16 -> name 1 -> language 0x409 -> data entry -> data.
    def directory(entry_id, target, subdirectory):
        return struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1) + struct.pack(
            "<II", entry_id, target | (0x80000000 if subdirectory else 0))
    level1 = directory(16, 24, True)               # each directory is 16 + 8 = 24 bytes
    level2 = directory(1, 48, True)
    level3 = directory(0x409, 72, False)
    data_entry = struct.pack("<IIII", section_rva + 88, len(resource), 0, 0)
    rsrc = level1 + level2 + level3 + data_entry + resource
    optional_size = 240 if wide else 224
    optional = bytearray(optional_size)
    struct.pack_into("<H", optional, 0, 0x20B if wide else 0x10B)
    count_at, dirs_at = (108, 112) if wide else (92, 96)
    struct.pack_into("<I", optional, count_at, 16)
    struct.pack_into("<II", optional, dirs_at + 2 * 8, section_rva, len(rsrc))
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, optional_size, 0x102)
    section = struct.pack("<8sIIIIIIHHI", b".rsrc", len(rsrc), section_rva, len(rsrc),
                          section_offset, 0, 0, 0, 0, 0x40000040)
    dos = bytearray(64)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x80)
    head = bytes(dos) + b"\0" * (0x80 - 64) + b"PE\0\0" + coff + bytes(optional) + section
    return head + b"\0" * (section_offset - len(head)) + rsrc


NOTEPAD = {"040904b0": {"ProductName": "Notepad++", "CompanyName": "Don HO don.h@free.fr",
                        "FileDescription": "Notepad++ : a free (GNU) source code editor",
                        "ProductVersion": "8.6.4", "OriginalFilename": "notepad++.exe"}}


# ----------------------------------------------------------------------
# Reading the version information (never running the file)
# ----------------------------------------------------------------------


def test_reads_a_32_bit_program(tmp_path):
    path = tmp_path / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    info = read_program_info(path)
    assert info.kind == "exe" and info.machine == "32-bit"
    assert info.product == "Notepad++"
    assert info.company == "Don HO don.h@free.fr"
    assert info.version == "8.6.4"
    assert info.get("OriginalFilename") == "notepad++.exe"


def test_reads_a_64_bit_program(tmp_path):
    path = tmp_path / "x.exe"
    path.write_bytes(pe_file({"040904b0": {"ProductName": "Paint.NET", "CompanyName": "dotPDN LLC"}},
                             wide=True, machine=0x8664))
    info = read_program_info(path)
    assert (info.machine, info.product, info.company) == ("64-bit", "Paint.NET", "dotPDN LLC")


def test_english_table_wins_and_text_is_cleaned():
    data = version_resource({"040704b0": {"ProductName": "Deutsch"},
                             "040904b0": {"ProductName": "  English\tname\x07 ", "CompanyName": ""}})
    strings = parse_version_resource(data)
    assert strings == {"ProductName": "English name"}


@pytest.mark.parametrize("damage", [
    lambda b: b[:100],                                         # cut short
    lambda b: b[:0x3C] + struct.pack("<I", 0xFFFFFF0) + b[0x40:],  # header far past the end
    lambda b: b[:0x80] + b"XX\0\0" + b[0x84:],                 # not PE
    lambda b: b[:0x400] + b"\xff" * 64 + b[0x440:],             # resource directory garbage
    lambda b: b[:-20],                                          # resource cut short
])
def test_damaged_programs_give_no_information_and_never_fail(tmp_path, damage):
    path = tmp_path / "bad.exe"
    path.write_bytes(damage(pe_file(NOTEPAD)))
    info = read_program_info(path)
    assert info.kind == "exe"
    assert isinstance(info.strings, dict)


def test_looping_version_blocks_are_safe():
    looping = struct.pack("<HHH", 0, 0, 1) + "VS_VERSION_INFO".encode("utf-16-le") + b"\0\0"
    assert parse_version_resource(looping) == {}
    assert parse_version_resource(b"") == {}
    assert parse_version_resource(b"\xff" * 300) == {}


def test_msi_text_and_missing_files(tmp_path):
    msi = tmp_path / "putty.msi"
    msi.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 500)
    assert read_program_info(msi).kind == "msi"
    text = tmp_path / "fake.exe"
    text.write_text("not a program")
    assert read_program_info(text).kind == ""
    assert read_program_info(tmp_path / "missing.exe") == ProgramInfo()


def test_reading_never_executes(tmp_path, monkeypatch):
    def no(*args, **kwargs):
        raise AssertionError("nothing may be started")
    monkeypatch.setattr(subprocess, "Popen", no)
    monkeypatch.setattr(subprocess, "run", no)
    path = tmp_path / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    assert read_program_info(path).product == "Notepad++"


# ----------------------------------------------------------------------
# Where it was downloaded from
# ----------------------------------------------------------------------


def attributes(value: bytes | None):
    def getxattr(path, name):
        assert name == "user.xdg.origin.url"
        if value is None:
            raise OSError(61, "No data available")
        return value
    return getxattr


@pytest.mark.parametrize("url, site", [
    ("https://notepad-plus-plus.org/downloads/v8.6.4/", "notepad-plus-plus.org"),
    ("https://www.Example.COM/a?token=secret", "example.com"),
    ("https://user:password@files.example.net/x.exe", "files.example.net"),
    ("ftp://mirror.example.org/x.exe", "mirror.example.org"),
    ("javascript:alert(1)", ""),
    ("data:application/octet-stream;base64,TVo=", ""),
    ("file:///home/me/x.exe", ""),
    ("not a url", ""),
])
def test_site_of(url, site):
    assert file_origin.site_of(url) == site


def test_origin_sentence(tmp_path):
    path = tmp_path / "x.exe"
    path.write_bytes(b"MZ")
    stamp = time.mktime((2026, 12, 5, 10, 0, 0, 0, 0, -1))
    import os
    os.utime(path, (stamp, stamp))
    now = time.mktime((2026, 12, 6, 10, 0, 0, 0, 0, -1))
    getx = attributes(b"https://www.videolan.org/vlc/download-windows.html\0")
    assert file_origin.origin_sentence(path, now, getx) == "Downloaded from videolan.org on 5 Dec"
    later = time.mktime((2027, 1, 2, 10, 0, 0, 0, 0, -1))
    assert file_origin.origin_sentence(path, later, getx) == "Downloaded from videolan.org on 5 Dec 2026"
    assert file_origin.origin_sentence(path, now, attributes(None)) == ""
    assert file_origin.origin_sentence(path, now, attributes(b"x" * 5000)) == ""


# ----------------------------------------------------------------------
# The list of Windows programs
# ----------------------------------------------------------------------


def test_the_list_is_complete_and_well_formed():
    data = json.loads(wp.ALTERNATIVES_FILE.read_text(encoding="utf-8"))
    programs = data["programs"]
    assert len(programs) >= 50
    known = wp.load_known()
    assert len(known) == len(programs)
    names = [k.name for k in known]
    assert len(names) == len(set(names))
    app_id = re.compile(r"^[A-Za-z0-9_.-]+\.[A-Za-z0-9_.-]+$")
    for entry in known:
        assert entry.kind in ("alternative", "same", "steam", "horizon"), entry.name
        assert entry.reason.strip() and entry.patterns
        assert entry.alternatives or entry.page, entry.name
        for alternative in entry.alternatives:
            assert app_id.match(alternative["id"]) and alternative["name"]
    for name in ("Notepad++", "Paint.NET", "Adobe Photoshop", "Microsoft Office", "Microsoft Outlook",
                 "iTunes", "VLC", "7-Zip", "WinRAR", "PuTTY", "CCleaner", "Windows Media Player",
                 "Adobe Acrobat Reader", "Zoom", "Discord", "Steam", "Battle.net"):
        assert name in names, name


def test_a_missing_or_broken_list_gives_nothing(tmp_path):
    assert wp.load_known(tmp_path / "missing.json") == []
    broken = tmp_path / "broken.json"
    broken.write_text('{"programs": [{"name": "x"}, {"name": "Ok", "kind": "same", "reason": "r", "match": ["ok"]}]}')
    assert [k.name for k in wp.load_known(broken)] == ["Ok"]


KNOWN = wp.load_known()


@pytest.mark.parametrize("file_name, expected, bottle", [
    ("npp.8.6.4.Installer.x64.exe", "Notepad++", "Notepad++"),
    ("Battle.net-Setup.exe", "Battle.net", "Battle.net"),
    ("paint.net.5.0.13.install.anycpu.web.exe", "Paint.NET", "Paint.NET"),
    ("mspaint.exe", "Microsoft Paint", "Microsoft Paint"),
    ("7z2408-x64.exe", "7-Zip", "7-Zip"),
    ("ChromeSetup.exe", "Google Chrome", "Google Chrome"),
    ("VSCodeUserSetup-x64-1.95.exe", "Visual Studio Code", "Visual Studio Code"),
    ("vlc-3.0.21-win64.exe", "VLC", "VLC"),
    ("CCleaner_setup.exe", "CCleaner", "CCleaner"),
    ("OfficeSetup.exe", "Microsoft Office", "Microsoft Office"),
    ("ZoomInstallerFull.exe", "Zoom", "Zoom"),
    ("EpicInstaller-15.17.1.msi", "Epic Games Launcher", "Epic Games Launcher"),
    ("putty-64bit-0.81-installer.msi", "PuTTY", "PuTTY"),
    ("operation_setup.exe", None, "operation"),
    ("MyTool_Setup_v2.1.exe", None, "MyTool"),
    ("setup.exe", None, "Windows program"),
])
def test_recognised_by_file_name(file_name, expected, bottle):
    match = wp.recognise(file_name, ProgramInfo(kind="exe"), KNOWN)
    assert (match.name if match else None) == expected
    assert wp.bottle_name(file_name, ProgramInfo(kind="exe"), match) == bottle


def test_version_information_beats_the_file_name():
    info = ProgramInfo(kind="exe", strings={"ProductName": "Notepad++", "CompanyName": "Don HO"})
    assert wp.recognise("setup.exe", info, KNOWN).name == "Notepad++"
    # The file is called "vlc-setup" but says it's Paint.NET: believe the inside.
    info = ProgramInfo(kind="exe", strings={"ProductName": "Paint.NET"})
    assert wp.recognise("vlc-setup.exe", info, KNOWN).name == "Paint.NET"


def test_unknown_program_named_from_inside():
    info = ProgramInfo(kind="exe", strings={"ProductName": "Acme Widget Studio", "CompanyName": "Acme"})
    assert wp.recognise("setup.exe", info, KNOWN) is None
    assert wp.bottle_name("setup.exe", info, None) == "Acme Widget Studio"
    assert wp.about_sentence(info, None) == "It looks like Acme Widget Studio (by Acme)."


@pytest.mark.parametrize("stem", ["-rf", "--help", "\";rm", "....", "+++", "ü"])
def test_bottle_names_are_always_safe(stem):
    name = wp.bottle_name(stem + ".exe", ProgramInfo(), None)
    assert bt.valid_bottle_name(name)
    assert not name.startswith("-")


# ----------------------------------------------------------------------
# Bottles (pretend flatpak and bottles-cli)
# ----------------------------------------------------------------------


def test_bottle_name_rules():
    for good in ("Notepad++", "Battle.net", "Microsoft Office", "7-Zip", "A (x86) & B"):
        assert bt.valid_bottle_name(good), good
    for bad in ("", "-rf", " lead", "trail ", "a;b", "a/b", '"q"', "x" * 41, "a\nb", None):
        assert not bt.valid_bottle_name(bad), bad


def test_permissions_and_reachable_folders(tmp_path):
    home = tmp_path / "home"
    folders = {"XDG_DOWNLOAD_DIR": home / "Téléchargements", "XDG_DOCUMENTS_DIR": home / "Documents"}
    text = "[Context]\nshared=network;ipc;\nfilesystems=xdg-download;~/Games:create;!~/Games/private;" \
           "xdg-data/applications;/opt/games:ro;\n"
    filesystems = bt.parse_permissions(text)
    assert filesystems == ["xdg-download", "~/Games:create", "!~/Games/private",
                           "xdg-data/applications", "/opt/games:ro"]
    reach = bt.reachable_folders(filesystems, home, folders)
    assert reach == [bt.app_folder(home), home / "Téléchargements", home / "Games",
                     home / ".local" / "share" / "applications", Path("/opt/games")]
    assert bt.reachable_folders([], home, folders) == [bt.app_folder(home)]
    assert home in bt.reachable_folders(["home"], home, folders)
    assert Path("/media") in bt.reachable_folders(["host"], home, folders)
    assert bt.reachable_folders(["home", "!home"], home, folders) == [bt.app_folder(home)]


def test_can_reach_follows_links(tmp_path):
    home = tmp_path / "home"
    downloads = home / "Downloads"
    downloads.mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "x.exe").write_bytes(b"MZ")
    (downloads / "x.exe").write_bytes(b"MZ")
    (downloads / "link").symlink_to(outside)
    assert bt.can_reach(downloads / "x.exe", [downloads])
    assert not bt.can_reach(downloads / "link" / "x.exe", [downloads])
    assert not bt.can_reach(home / "Desktop" / "x.exe", [downloads])


def make_bottle(home: Path, folder: str, name: str) -> None:
    path = bt.bottles_folder(home) / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / "bottle.yml").write_text(f"Arch: win64\nName: {name}\nPath: {folder}\n")


def test_bottle_names_from_bottles_own_files(tmp_path):
    assert bt.bottle_names(tmp_path) == set()
    make_bottle(tmp_path, "Notepad++", "Notepad++")
    make_bottle(tmp_path, "WoW-Fixed", "'WoW Fixed'")
    (bt.bottles_folder(tmp_path) / "broken").mkdir()
    assert bt.bottle_names(tmp_path) == {"Notepad++", "WoW Fixed"}
    assert not bt.has_runner(tmp_path)
    (bt.runners_folder(tmp_path) / "soda-9.0-1").mkdir(parents=True)
    assert bt.has_runner(tmp_path)


class FakeFlatpak:
    """Answers flatpak info like a computer with (or without) Bottles."""

    def __init__(self, installation="system", filesystems="", home: Path | None = None, create=True):
        self.installation = installation
        self.filesystems = filesystems
        self.home = home
        self.create = create
        self.calls: list[list[str]] = []
        self.launched: list[list[str]] = []

    def run(self, argv, **kwargs):
        assert isinstance(argv, list) and kwargs.get("timeout") and "shell" not in kwargs
        self.calls.append(list(argv))
        if argv[1:3] == ["info", bt.APP_ID]:
            if not self.installation:
                return subprocess.CompletedProcess(argv, 1, "", "error: com.usebottles.bottles not installed")
            return subprocess.CompletedProcess(argv, 0, f"Bottles\n  Installation: {self.installation}\n", "")
        if argv[1:3] == ["info", "--show-permissions"]:
            text = "[Context]\nshared=network;ipc;\n" + (f"filesystems={self.filesystems}\n" if self.filesystems else "")
            return subprocess.CompletedProcess(argv, 0, text, "")
        if "new" in argv:
            if self.create:
                make_bottle(self.home, argv[argv.index("--bottle-name") + 1].replace(" ", "-"),
                            argv[argv.index("--bottle-name") + 1])
                return subprocess.CompletedProcess(argv, 0, "", "")
            return subprocess.CompletedProcess(argv, 1, "", "Runner not found")
        raise AssertionError(f"unexpected command {argv}")

    def launch(self, argv):
        self.launched.append(list(argv))
        return True


def system_with(home, **kwargs):
    fake = FakeFlatpak(home=home, **kwargs)
    which = lambda name: "/usr/bin/flatpak" if name == "flatpak" else None
    return bt.BottlesSystem(home=home, which=which, run=fake.run, launch=fake.launch), fake


# Zorin 18: Bottles from Flathub for the whole system, no folder access (Bottles 62).
# Linux Mint 22: Bottles for the user only, Downloads allowed (older Bottles or an override).
# Pop!_OS: Bottles for the user, whole home allowed except ~/.ssh.
SYSTEMS = {
    "zorin": dict(installation="system", filesystems=""),
    "mint": dict(installation="user", filesystems="xdg-download;"),
    "pop": dict(installation="user", filesystems="home;!~/.ssh;"),
}


@pytest.mark.parametrize("system, reaches_downloads", [("zorin", False), ("mint", True), ("pop", True)])
def test_setup_per_system(tmp_path, system, reaches_downloads):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    bottles, _fake = system_with(home, **SYSTEMS[system])
    setup = bottles.setup()
    assert setup.installed and setup.installation == SYSTEMS[system]["installation"]
    assert bt.can_reach(home / "Downloads" / "x.exe", setup.reachable) is reaches_downloads
    assert bt.can_reach(bt.inbox_folder(home) / "x.exe", setup.reachable)


def test_setup_without_bottles_or_flatpak(tmp_path):
    bottles, _fake = system_with(tmp_path, installation="")
    assert bottles.setup().installed is False
    no_flatpak = bt.BottlesSystem(home=tmp_path, which=lambda name: None)
    setup = no_flatpak.setup()
    assert setup.installed is False and "Flatpak isn't installed" in setup.problem


def test_bottles_commands_are_fixed_argument_lists(tmp_path):
    bottles, _fake = system_with(tmp_path)
    assert bottles.new_argv("Notepad++") == [
        "/usr/bin/flatpak", "run", "--command=bottles-cli", "com.usebottles.bottles",
        "new", "--bottle-name", "Notepad++", "--environment", "application"]
    assert bottles.run_argv("Notepad++", Path("/home/me/Downloads/npp setup.exe")) == [
        "/usr/bin/flatpak", "run", "--command=bottles-cli", "com.usebottles.bottles",
        "run", "-b", "Notepad++", "-e", "/home/me/Downloads/npp setup.exe"]
    for bad in ("-b", "x;y", ""):
        with pytest.raises(bt.BottlesError):
            bottles.new_argv(bad)
    with pytest.raises(bt.BottlesError):
        bottles.run_argv("ok", Path("relative.exe"))


def test_create_checks_the_bottle_really_exists(tmp_path):
    bottles, _fake = system_with(tmp_path)
    bottles.create("Notepad++")
    assert "Notepad++" in bt.bottle_names(tmp_path)
    failing, _ = system_with(tmp_path, create=False)
    with pytest.raises(bt.BottlesError, match="Runner not found"):
        failing.create("Other")


# ----------------------------------------------------------------------
# The card and running a program (service)
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_for(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def make_service(tmp_path, system="zorin", **kwargs):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True, exist_ok=True)
    bottles, fake = system_with(home, **{**SYSTEMS[system], **kwargs})
    pool = QThreadPool()
    origin = lambda path, now: "Downloaded from notepad-plus-plus.org on 5 Dec"
    service = wp.WindowsPrograms(home=home, history=ActionHistory(tmp_path / "history.jsonl"),
                                 bottles=bottles, origin=origin, pool=pool)
    return service, fake, home, pool


def test_card_for_a_known_program(tmp_path):
    service, _fake, home, _pool = make_service(tmp_path)
    path = home / "Downloads" / "npp.8.6.4.Installer.x64.exe"
    path.write_bytes(pe_file(NOTEPAD))
    card = service.inspect(str(path))
    assert card["ok"] and card["title"] == "“npp.8.6.4.Installer.x64.exe” is a Windows program."
    assert card["intro"] == "Linux can't run it directly. Here's what you can do:"
    assert card["about"] == "It looks like Notepad++ (by Don HO don.h@free.fr, version 8.6.4)."
    assert card["origin"] == "Downloaded from notepad-plus-plus.org on 5 Dec"
    assert card["caution"] == "Only run programs from websites you trust."
    assert card["match"]["heading"] == "Use a Linux app instead"
    assert [a["id"] for a in card["match"]["alternatives"]] == ["org.kde.kate", "org.gnome.TextEditor"]
    bottles = card["bottles"]
    assert bottles["state"] == "ready" and bottles["bottleName"] == "Notepad++"
    # Zorin's Bottles can't see Downloads: offer to copy, and say so.
    assert bottles["needsCopy"] and "copy “npp.8.6.4.Installer.x64.exe” into Bottles' own folder" in bottles["text"]
    assert bottles["usesInternet"]          # no Windows parts yet
    assert "Everstead read this from the file without running it." in card["details"]
    assert "safe" not in json.dumps(card).lower()      # never claims a file is safe


def test_card_when_bottles_is_missing(tmp_path):
    service, _fake, home, _pool = make_service(tmp_path, installation="")
    path = home / "Downloads" / "Battle.net-Setup.exe"
    path.write_bytes(pe_file({}))
    card = service.inspect(str(path))
    assert card["match"]["heading"] == "Works best through Steam"
    assert card["match"]["alternatives"][0]["id"] == "com.valvesoftware.Steam"
    assert card["bottles"]["state"] == "missing"
    assert "Everstead can install it from Flathub" in card["bottles"]["text"]


def test_card_for_mint_with_downloads_allowed_and_an_existing_bottle(tmp_path):
    service, _fake, home, _pool = make_service(tmp_path, "mint")
    make_bottle(home, "Notepad++", "Notepad++")
    (bt.runners_folder(home) / "soda").mkdir(parents=True)
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    bottles = service.inspect(str(path))["bottles"]
    assert bottles["bottleExists"] and not bottles["needsCopy"] and not bottles["usesInternet"]
    assert "which already exists" in bottles["text"]


def test_unknown_program_offers_a_search(tmp_path):
    service, _fake, home, _pool = make_service(tmp_path)
    path = home / "Downloads" / "setup.exe"
    path.write_bytes(pe_file({"040904b0": {"ProductName": "Acme Widget Studio"}}))
    card = service.inspect(str(path))
    assert card["match"] is None and card["search"] == "Acme Widget Studio"


def test_only_windows_programs_inside_home_are_looked_at(tmp_path):
    service, _fake, home, _pool = make_service(tmp_path)
    outside = tmp_path / "outside.exe"
    outside.write_bytes(b"MZ")
    assert service.inspect(str(outside))["ok"] is False
    text = home / "notes.txt"
    text.write_text("x")
    assert service.inspect(str(text))["ok"] is False
    assert service.inspect(str(home / "missing.exe"))["ok"] is False


def test_open_answers_in_the_background(app, tmp_path):
    service, _fake, home, pool = make_service(tmp_path)
    path = home / "Downloads" / "7z2408-x64.exe"
    path.write_bytes(pe_file({}))
    cards = []
    service.cardReady.connect(cards.append)
    service.open(str(path))
    assert wait_for(app, lambda: cards)
    pool.waitForDone()
    assert cards[0]["match"]["name"] == "7-Zip"


def run_and_wait(app, service, pool, path, name, copy_first):
    finished = []
    service.bottlesFinished.connect(finished.append)
    assert service.runWithBottles(str(path), name, copy_first) is True
    assert wait_for(app, lambda: finished, 10)
    pool.waitForDone()
    return finished[0]


def test_run_on_zorin_copies_makes_the_bottle_and_starts_it(app, tmp_path):
    service, fake, home, pool = make_service(tmp_path)
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    inbox = bt.inbox_folder(home)
    inbox.mkdir(parents=True)
    (inbox / "npp.exe").write_bytes(b"someone else's")
    result = run_and_wait(app, service, pool, path, "Notepad++", True)
    assert result["ok"], result
    assert "Notepad++ is starting in Bottles" in result["message"]
    copied = inbox / "npp (2).exe"
    assert copied.read_bytes() == path.read_bytes()            # copied, never over another file
    assert (inbox / "npp.exe").read_bytes() == b"someone else's"
    assert path.exists()                                       # the original stays
    assert sum("new" in call for call in fake.calls) == 1
    assert fake.launched == [["/usr/bin/flatpak", "run", "--command=bottles-cli", bt.APP_ID,
                              "run", "-b", "Notepad++", "-e", str(copied)]]
    entry = service._history.entries()[0]
    assert (entry.action_id, entry.result) == ("run_windows_program", "done")


def test_run_on_mint_reuses_the_bottle_without_copying(app, tmp_path):
    service, fake, home, pool = make_service(tmp_path, "mint")
    make_bottle(home, "Notepad++", "Notepad++")
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    result = run_and_wait(app, service, pool, path, "Notepad++", False)
    assert result["ok"]
    assert not any("new" in call for call in fake.calls)
    assert fake.launched[0][-1] == str(path)
    assert not bt.inbox_folder(home).exists()


def test_run_refuses_without_copy_permission_or_bottles(app, tmp_path):
    service, fake, home, pool = make_service(tmp_path)
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(pe_file(NOTEPAD))
    result = run_and_wait(app, service, pool, path, "Notepad++", False)
    assert not result["ok"] and "can't see that folder" in result["message"]
    assert fake.launched == []
    service, fake, home, pool = make_service(tmp_path / "b", installation="")
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(b"MZ")
    result = run_and_wait(app, service, pool, path, "Notepad++", True)
    assert not result["ok"] and "isn't installed" in result["message"]
    assert service._history.entries()[0].result == "failed"


def test_run_refuses_bad_names_and_a_failed_bottle(app, tmp_path):
    service, fake, home, pool = make_service(tmp_path, "mint")
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(b"MZ")
    assert not run_and_wait(app, service, pool, path, "-rf", False)["ok"]
    service, fake, home, pool = make_service(tmp_path / "c", "mint", create=False)
    path = home / "Downloads" / "npp.exe"
    path.write_bytes(b"MZ")
    result = run_and_wait(app, service, pool, path, "Notepad++", False)
    assert not result["ok"] and "Runner not found" in result["message"]
    assert fake.launched == []


# ----------------------------------------------------------------------
# Opening never runs a Windows program
# ----------------------------------------------------------------------


class SpyWindows:
    def __init__(self):
        self.opened = []

    def open(self, path):
        self.opened.append(path)


def test_my_files_and_home_search_show_the_card(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    from horizon.file_manager import FileManager

    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: pytest.fail("must not open a .exe"))
    spy = SpyWindows()
    manager = FileManager(windows_programs=spy)
    manager.home = tmp_path.resolve()
    for name in ("Setup.EXE", "putty.msi"):
        (tmp_path / name).write_bytes(b"MZ")
        assert manager.open_file(str(tmp_path / name)) == f"Windows program: {name}"
    assert spy.opened == [str(tmp_path.resolve() / "Setup.EXE"), str(tmp_path.resolve() / "putty.msi")]


def test_open_with_shows_the_card(tmp_path, monkeypatch):
    from horizon.file_actions import FileActions
    from horizon.system import open_with

    monkeypatch.setattr(open_with, "open_with", lambda *a, **k: pytest.fail("must not open a .exe"))
    spy = SpyWindows()
    apps = [{"name": "Wine", "installations": [{"desktop_id": "wine.desktop", "source_file": "/x/wine.desktop"}]}]
    actions = FileActions(apps, home=tmp_path, windows_programs=spy)
    (tmp_path / "game.exe").write_bytes(b"MZ")
    assert actions.openWith(str(tmp_path / "game.exe"), "wine.desktop") == "Windows program: game.exe"
    assert spy.opened == [str((tmp_path / "game.exe").resolve())]


def test_is_windows_program_by_name_only():
    assert wp.is_windows_program("/a/b/Setup.EXE") and wp.is_windows_program("x.msi")
    for other in ("x.exe.txt", "x.zip", "exe", "", None):
        assert not wp.is_windows_program(other)
