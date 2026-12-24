# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Windows programs, step W2: Steam games, Open with Steam, and
notes on broken or unsuited Wine shortcuts.

Everything is pretend: Steam's folders are built in a temporary home (the
.deb and Flatpak layouts, several libraries), shortcuts.vdf samples are
built byte by byte here, /proc is a fake folder, and nothing is started.
Steam's real files are never touched.
"""

from __future__ import annotations

import os
import struct
import subprocess
import zlib
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon import games
from horizon import install_apps as ia
from horizon import windows_programs as wp
from horizon.actions.history import ActionHistory
from horizon.application_launcher import ApplicationLauncher
from horizon.system import steam as st
from horizon.system import vdf
from horizon.system import wine_shortcuts as ws

# ----------------------------------------------------------------------
# Building Steam's files
# ----------------------------------------------------------------------


def b_str(name: str, value: str) -> bytes:
    return b"\x01" + name.encode() + b"\0" + value.encode() + b"\0"


def b_int(name: str, value: int) -> bytes:
    return b"\x02" + name.encode() + b"\0" + struct.pack("<i", value)


def b_map(name: str, *children: bytes) -> bytes:
    return b"\x00" + name.encode() + b"\0" + b"".join(children) + b"\x08"


def signed(value: int) -> int:
    return value - (1 << 32) if value >= (1 << 31) else value


def shortcut(index: int, name: str, exe: str, app_id: int | None = None, hidden: int = 0,
             options: str = "", icon: str = "") -> bytes:
    """One non-Steam game, laid out the way Steam writes one."""
    parts = []
    if app_id is not None:
        parts.append(b_int("appid", signed(app_id)))
    parts += [b_str("AppName", name), b_str("Exe", exe), b_str("StartDir", "./"), b_str("icon", icon),
              b_str("ShortcutPath", ""), b_str("LaunchOptions", options), b_int("IsHidden", hidden),
              b_int("AllowDesktopConfig", 1), b_int("AllowOverlay", 1), b_int("OpenVR", 0),
              b_int("Devkit", 0), b_str("DevkitGameID", ""), b_int("DevkitOverrideAppID", 0),
              b_int("LastPlayTime", 1760000000), b_str("FlatpakAppID", ""), b_map("tags")]
    return b_map(str(index), *parts)


def shortcuts_vdf(*entries: bytes) -> bytes:
    return b_map("shortcuts", *entries) + b"\x08"


# Like a real PC: a Battle.net shortcut that runs Wine itself, and the
# Battle.net installer that Steam runs with Proton.
WINE_BATTLE = shortcut(0, "Battle.net", '"env"', 3035494521,
                       options='"WINEPREFIX=/home/u/.wine" "wine-stable" "C:\\\\ProgramData\\\\Battle.net.lnk"')
PROTON_BATTLE = shortcut(1, "Battle.net-Setup.exe", '"/home/u/Downloads/Battle.net-Setup.exe"', 2814627679,
                         options="PROTON_NO_ESYNC=1 %command%")
SAMPLE = shortcuts_vdf(WINE_BATTLE, PROTON_BATTLE)


def manifest(app_id: str, name: str, flags: int = 4, folder: str = "") -> str:
    return ('"AppState"\n{\n'
            f'\t"appid"\t\t"{app_id}"\n\t"Universe"\t\t"1"\n\t"name"\t\t"{name}"\n'
            f'\t"StateFlags"\t\t"{flags}"\n\t"installdir"\t\t"{folder or name}"\n}}\n')


def library_vdf(*paths: Path) -> str:
    blocks = "".join(f'\t"{i}"\n\t{{\n\t\t"path"\t\t"{p}"\n\t\t"label"\t\t""\n\t\t"apps"\n\t\t{{\n\t\t}}\n\t}}\n'
                     for i, p in enumerate(paths))
    return f'"libraryfolders"\n{{\n{blocks}}}\n'


ACCOUNT = "792882642"
STEAMID = str(int(ACCOUNT) + st.STEAMID64_BASE)


def make_steam(root: Path, games_by_library: dict[Path, list[tuple]] | None = None,
               shortcuts: bytes | None = SAMPLE, account: str = ACCOUNT) -> Path:
    """A Steam data folder: libraries with manifests, an account, shortcuts."""
    (root / "steamapps").mkdir(parents=True, exist_ok=True)
    games_by_library = games_by_library or {root: []}
    libraries = [root] + [lib for lib in games_by_library if lib != root]
    (root / "steamapps" / "libraryfolders.vdf").write_text(library_vdf(*libraries))
    for library, entries in games_by_library.items():
        (library / "steamapps").mkdir(parents=True, exist_ok=True)
        for entry in entries:
            app_id, name = entry[0], entry[1]
            flags = entry[2] if len(entry) > 2 else 4
            (library / "steamapps" / f"appmanifest_{app_id}.acf").write_text(manifest(app_id, name, flags))
    config = root / "userdata" / account / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "localconfig.vdf").write_text('"UserLocalConfigStore"\n{\n}\n')
    if shortcuts is not None:
        (config / "shortcuts.vdf").write_bytes(shortcuts)
    (root / "config").mkdir(exist_ok=True)
    (root / "config" / "loginusers.vdf").write_text(
        f'"users"\n{{\n\t"{STEAMID}"\n\t{{\n\t\t"MostRecent"\t\t"1"\n\t\t"Timestamp"\t\t"1794393989"\n\t}}\n}}\n')
    return root


def deb_home(tmp_path: Path, layout: str = "debian-installation") -> tuple[Path, Path]:
    """A home with the .deb Steam: Ubuntu/Zorin/Pop!_OS keep it in
    ~/.steam/debian-installation, Valve's own package (Mint) in ~/.local/share/Steam."""
    home = tmp_path / "home"
    root = home / ".steam" / "debian-installation" if layout == "debian-installation" \
        else home / ".local" / "share" / "Steam"
    root.mkdir(parents=True)
    (home / ".steam").mkdir(exist_ok=True)
    os.symlink(root, home / ".steam" / "steam")
    os.symlink(root, home / ".steam" / "root")
    return home, root


def flatpak_home(tmp_path: Path) -> tuple[Path, Path]:
    home = tmp_path / "home"
    app = home / ".var" / "app" / st.FLATPAK_ID
    root = app / ".local" / "share" / "Steam"
    root.mkdir(parents=True)
    os.symlink(".local/share", app / "data")
    (app / ".steam").mkdir()
    os.symlink(root, app / ".steam" / "steam")
    return home, root


def which_with(*names):
    table = {"steam": "/usr/games/steam", "flatpak": "/usr/bin/flatpak", "gtk-launch": "/usr/bin/gtk-launch"}
    return lambda name: table[name] if name in names else None


# ----------------------------------------------------------------------
# VDF
# ----------------------------------------------------------------------


def test_text_vdf_nesting_escapes_and_comments():
    text = '// a comment\n"a"\n{\n\t"Name"\t"say \\"hi\\"\\n"\n\t"b" { "c" "1" }\n\tbare word\n}\n'
    data = vdf.parse_text(text)
    assert data == {"a": {"Name": 'say "hi"\n', "b": {"c": "1"}, "bare": "word"}}
    assert vdf.lower_keys(data)["a"]["name"] == 'say "hi"\n'


@pytest.mark.parametrize("text", ['"a" {', '"a" "b" }', '"a"', '"a" { "b" }', '"unclosed',
                                  "{" * 40, '"x" ' + "{ \"y\" " * 40])
def test_text_vdf_refuses_broken_files(text):
    with pytest.raises(vdf.VdfError):
        vdf.parse_text(text)


def test_text_vdf_size_limit():
    with pytest.raises(vdf.VdfError):
        vdf.parse_text('"a" "' + "x" * (vdf.MAX_TEXT_BYTES + 1) + '"')


def test_binary_vdf_reads_and_writes_back_exactly():
    root = vdf.parse_binary(SAMPLE)
    entries = root.get("shortcuts").value
    assert [e.text("AppName") for e in entries] == ["Battle.net", "Battle.net-Setup.exe"]
    assert entries[0].number("appid") & 0xFFFFFFFF == 3035494521
    assert vdf.dump_binary(root) == SAMPLE


@pytest.mark.parametrize("data", [
    SAMPLE[:-3],                                   # cut short
    b"\x00shortcuts",                              # a name that runs off the end
    b"\x02n\0\x01",                                # a number that runs off the end
    b"\x0bodd\0\x00\x08\x08",                      # an unknown type
    b"\x00a\0" * 40 + b"\x08" * 41,                # nested too deeply
    SAMPLE + b"junk",                              # extra bytes
])
def test_binary_vdf_refuses_broken_files(data):
    with pytest.raises(vdf.VdfError):
        vdf.parse_binary(data)


def test_binary_vdf_never_writes_zero_bytes_in_text():
    root = vdf.mapping("", [vdf.mapping("shortcuts", [vdf.string("AppName", "bad\0name")])])
    with pytest.raises(vdf.VdfError):
        vdf.dump_binary(root)


# ----------------------------------------------------------------------
# Finding Steam, its libraries and games
# ----------------------------------------------------------------------


def test_deb_steam_several_libraries_without_tools(tmp_path):
    home, root = deb_home(tmp_path)
    second = tmp_path / "Games drive" / "SteamLibrary"
    make_steam(root, {
        root: [("1493710", "Proton Experimental"), ("1628350", "Steam Linux Runtime 3.0 (sniper)"),
               ("228980", "Steamworks Common Redistributables"), ("620", "Portal 2"),
               ("9999990", "Proton 11.0"), ("440", "Team Fortress 2", 1026)],   # 1026: still downloading
        second: [("413150", "Stardew Valley")],
    })
    roots = st.steam_roots(home)
    assert roots == [st.SteamRoot(st.DEB, root.resolve())]
    assert st.library_folders(roots[0]) == [root.resolve(), second.resolve()]
    found = st.installed_games(roots[0])
    assert [(g.name, g.game_id) for g in found] == [("Portal 2", "620"), ("Stardew Valley", "413150")]


def test_mint_layout_and_icons(tmp_path):
    home, root = deb_home(tmp_path, layout="local-share")
    make_steam(root, {root: [("620", "Portal 2"), ("570", "Dota 2")]})
    new_icon = root / "appcache" / "librarycache" / "620" / ("ab" * 20 + ".jpg")
    new_icon.parent.mkdir(parents=True)
    new_icon.write_bytes(b"jpg")
    (root / "appcache" / "librarycache" / "620" / "header.jpg").write_bytes(b"jpg")
    old_icon = root / "appcache" / "librarycache" / "570_icon.jpg"
    old_icon.write_bytes(b"jpg")
    icons = {g.name: g.icon for g in st.all_games(home)}
    assert icons["Portal 2"] == str(new_icon.resolve()) or Path(icons["Portal 2"]).name == new_icon.name
    assert Path(icons["Dota 2"]).name == "570_icon.jpg"
    assert icons["Battle.net"] == ""


def test_flatpak_steam_and_both_kinds(tmp_path):
    home, flat_root = flatpak_home(tmp_path)
    make_steam(flat_root, {flat_root: [("620", "Portal 2")]}, shortcuts=None)
    deb_root = home / ".steam" / "debian-installation"
    deb_root.mkdir(parents=True)
    os.symlink(deb_root, home / ".steam" / "steam")
    make_steam(deb_root, {deb_root: [("620", "Portal 2")]})
    kinds = [(r.kind, r.path) for r in st.steam_roots(home)]
    assert kinds == [(st.DEB, deb_root.resolve()), (st.FLATPAK, flat_root.resolve())]
    found = st.all_games(home)
    assert sorted((g.kind, g.name) for g in found) == [
        ("deb", "Battle.net"), ("deb", "Battle.net-Setup.exe"), ("deb", "Portal 2"), ("flatpak", "Portal 2")]


def test_no_steam_at_all(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert st.steam_roots(home) == [] and st.all_games(home) == []
    assert st.installed_kinds(home, which_with()) == []
    setup = st.choose_setup(home, which_with())
    assert setup.kind == "" and setup.shortcuts is None


def test_installed_kinds_are_read_without_running_anything(tmp_path):
    home = tmp_path / "home"
    (home / ".local/share/flatpak/app" / st.FLATPAK_ID).mkdir(parents=True)
    assert st.installed_kinds(home, which_with("steam", "flatpak")) == [st.DEB, st.FLATPAK]
    assert st.installed_kinds(home, which_with("flatpak")) == [st.FLATPAK]
    assert st.installed_kinds(home, which_with("steam")) == [st.DEB]


def test_non_steam_games_have_steams_own_game_ids(tmp_path):
    home, root = deb_home(tmp_path)
    no_id = shortcut(2, "Old game", '"/games/old.exe"')               # an older Steam wrote no appid
    hidden = shortcut(3, "Hidden", '"/games/hidden.exe"', 0x80000001, hidden=1)
    make_steam(root, shortcuts=shortcuts_vdf(WINE_BATTLE, PROTON_BATTLE, no_id, hidden))
    found = {g.name: g for g in st.all_games(home)}
    assert "Hidden" not in found
    # (appid << 32) | 0x02000000, the number Steam itself uses.
    assert found["Battle.net-Setup.exe"].game_id == str((2814627679 << 32) | 0x02000000)
    legacy = (zlib.crc32(b'"/games/old.exe"Old game') & 0xFFFFFFFF) | 0x80000000
    assert found["Old game"].game_id == str((legacy << 32) | 0x02000000)
    assert found["Battle.net"].runs_wine and not found["Battle.net"].windows_program
    assert found["Battle.net-Setup.exe"].windows_program and not found["Battle.net-Setup.exe"].runs_wine


def test_a_broken_shortcuts_file_lists_no_non_steam_games(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root, {root: [("620", "Portal 2")]}, shortcuts=SAMPLE[:-5])
    assert [g.name for g in st.all_games(home)] == ["Portal 2"]


def test_the_account_used_last_is_chosen(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root)
    other = root / "userdata" / "12345" / "config"
    other.mkdir(parents=True)
    os.utime(root / "userdata", None)
    accounts = st.account_folders(st.steam_roots(home)[0])
    assert accounts[0].name == ACCOUNT


# ----------------------------------------------------------------------
# Starting games and Steam
# ----------------------------------------------------------------------


def test_games_start_only_through_steam():
    assert st.play_argv(st.DEB, "620", which_with("steam")) == ["/usr/games/steam", "steam://rungameid/620"]
    assert st.play_argv(st.FLATPAK, "620", which_with("flatpak")) == [
        "/usr/bin/flatpak", "run", st.FLATPAK_ID, "steam://rungameid/620"]
    for bad in ("620; rm -rf ~", "-h", "", "62 0"):
        with pytest.raises(st.SteamError):
            st.play_argv(st.DEB, bad, which_with("steam"))
    with pytest.raises(st.SteamError):
        st.play_argv(st.DEB, "620", which_with())
    with pytest.raises(st.SteamError):
        st.steam_argv("windows", which_with("steam"))


def test_launch_environment_drops_library_paths():
    env = st.launch_environment({"LD_LIBRARY_PATH": "/x", "LD_PRELOAD": "y", "HOME": "/h"})
    assert env == {"HOME": "/h"}


def fake_proc(tmp_path: Path, names: list[str]) -> Path:
    proc = tmp_path / "proc"
    for pid, name in enumerate(names, start=100):
        (proc / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "comm").write_text(name + "\n")
    (proc / "self").mkdir(parents=True, exist_ok=True)
    return proc


def test_steam_running_from_proc(tmp_path):
    assert not st.steam_running(fake_proc(tmp_path / "a", ["bash", "python3", "steam-runtime-l"]))
    assert st.steam_running(fake_proc(tmp_path / "b", ["bash", "steam"]))
    assert st.steam_running(fake_proc(tmp_path / "c", ["steamwebhelper"]))
    assert st.steam_running(tmp_path / "no-proc")       # can't tell: treated as open


class FakePopen:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return None


def test_launcher_starts_steam_games_through_steam(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root, {root: [("620", "Portal 2")]})
    apps = games.add_games([], [], st.all_games(home))
    popen = FakePopen()
    launcher = ApplicationLauncher(apps, popen=popen, which=which_with("steam"), home=home)
    portal = next(a for a in apps if a["name"] == "Portal 2")
    message = launcher.launch(portal["installations"][0]["desktop_id"])
    assert message == "Launch request sent: Portal 2 (through Steam)"
    argv, kwargs = popen.calls[0]
    assert argv == ["/usr/games/steam", "steam://rungameid/620"]
    assert "LD_LIBRARY_PATH" not in kwargs["env"] and kwargs["start_new_session"]
    assert launcher.launch("steam-game-deb-999") == "This application is not in the approved application list."


def test_open_steam(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    popen = FakePopen()
    launcher = ApplicationLauncher([], popen=popen, which=which_with("steam"), home=home)
    assert launcher.openSteam("flatpak") == "Launch request sent: Steam"     # falls back to the one installed
    assert popen.calls[0][0] == ["/usr/games/steam"]
    none = ApplicationLauncher([], popen=popen, which=which_with(), home=home)
    assert "isn't installed" in none.openSteam("")


# ----------------------------------------------------------------------
# Adding a non-Steam game safely
# ----------------------------------------------------------------------


def test_add_shortcut_keeps_a_copy_and_checks_the_result(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root)
    file = root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf"
    program = home / "Downloads" / "EA app installer.exe"
    result = st.add_shortcut(file, "EA app", program, running=lambda: False, clock=lambda: 1764930000)
    assert result.added and result.name == "EA app"
    backup = Path(result.backup)
    assert backup.read_bytes() == SAMPLE and backup.name.startswith("shortcuts.vdf.everstead-backup-")
    parsed = vdf.parse_binary(file.read_bytes())
    entries = parsed.get("shortcuts").value
    assert [e.name for e in entries] == ["0", "1", "2"]
    added = entries[2]
    assert added.text("Exe") == f'"{program}"' and added.text("StartDir") == f'"{program.parent}/"'
    app_id = added.number("appid") & 0xFFFFFFFF
    assert app_id == st.legacy_app_id(f'"{program}"', "EA app") and app_id & 0x80000000
    assert result.game_id == str((app_id << 32) | 0x02000000)
    # Old entries are byte-for-byte the same.
    assert file.read_bytes().startswith(SAMPLE[:-2])
    assert not list(file.parent.glob(".*tmp"))


def test_add_shortcut_never_changes_anything_while_steam_is_open(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root)
    file = root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf"
    with pytest.raises(st.SteamError, match="Steam is open"):
        st.add_shortcut(file, "EA app", home / "x.exe", running=lambda: True)
    assert file.read_bytes() == SAMPLE and len(list(file.parent.iterdir())) == 2
    # Opened between the first check and the write: still nothing written.
    answers = iter([False, True])
    with pytest.raises(st.SteamError, match="Steam was opened"):
        st.add_shortcut(file, "EA app", home / "x.exe", running=lambda: next(answers))
    assert file.read_bytes() == SAMPLE


def test_add_shortcut_already_there_or_unreadable(tmp_path):
    home, root = deb_home(tmp_path)
    make_steam(root)
    file = root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf"
    result = st.add_shortcut(file, "Battle.net", Path("/home/u/Downloads/Battle.net-Setup.exe"),
                             running=lambda: False)
    assert not result.added and result.name == "Battle.net-Setup.exe" and not result.backup
    assert file.read_bytes() == SAMPLE
    file.write_bytes(SAMPLE[:-4])
    with pytest.raises(st.SteamError, match="didn't recognise"):
        st.add_shortcut(file, "EA app", home / "x.exe", running=lambda: False)
    assert file.read_bytes() == SAMPLE[:-4]


def test_add_shortcut_creates_the_list_and_avoids_used_ids(tmp_path):
    home, root = deb_home(tmp_path)
    program = home / "Downloads" / "game.exe"
    taken = st.legacy_app_id(f'"{program}"', "Game")
    make_steam(root, shortcuts=shortcuts_vdf(shortcut(0, "Other", '"/x.exe"', taken)))
    file = root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf"
    result = st.add_shortcut(file, "Game", program, running=lambda: False)
    assert result.added and int(result.game_id) >> 32 != taken
    fresh = root / "userdata" / "1" / "config"
    fresh.mkdir(parents=True)
    result = st.add_shortcut(fresh / "shortcuts.vdf", "Game", program, running=lambda: False)
    assert result.added and result.backup == ""
    assert [e.text("AppName") for e in vdf.parse_binary((fresh / "shortcuts.vdf").read_bytes())
            .get("shortcuts").value] == ["Game"]
    with pytest.raises(st.SteamError, match="sign in"):
        st.add_shortcut(root / "userdata" / "2" / "config" / "shortcuts.vdf", "Game", program,
                        running=lambda: False)


def test_add_shortcut_puts_the_old_list_back_if_the_check_fails(tmp_path, monkeypatch):
    home, root = deb_home(tmp_path)
    make_steam(root)
    file = root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf"
    monkeypatch.setattr(st, "_verify", lambda *args: False)
    with pytest.raises(st.SteamError, match="put the old one back"):
        st.add_shortcut(file, "EA app", home / "x.exe", running=lambda: False)
    assert file.read_bytes() == SAMPLE


# ----------------------------------------------------------------------
# Wine and Bottles shortcuts
# ----------------------------------------------------------------------

MIKES_EXEC = ('env WINEPREFIX="{prefix}" wine-stable C:\\\\\\\\ProgramData\\\\\\\\Microsoft\\\\\\\\Windows'
              '\\\\\\\\Start\\\\ Menu\\\\\\\\Programs\\\\\\\\Battle.net\\\\\\\\Battle.net.lnk')


def wine_prefix(home: Path) -> Path:
    prefix = home / ".wine"
    lnk = prefix / "drive_c" / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Battle.net"
    lnk.mkdir(parents=True)
    (lnk / "battle.NET.lnk").write_text("lnk")      # Windows ignores case
    (prefix / "dosdevices").mkdir()
    os.symlink("../drive_c", prefix / "dosdevices" / "c:")
    return prefix


def test_exec_line_is_read_like_the_desktop_does(tmp_path):
    words = ws.exec_words(MIKES_EXEC.format(prefix="/home/u/.wine"))
    assert words == ["env", "WINEPREFIX=/home/u/.wine", "wine-stable",
                     "C:\\ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\\Battle.net\\Battle.net.lnk"]


def test_wine_shortcut_checks(tmp_path):
    home = tmp_path / "home"
    prefix = wine_prefix(home)
    good = MIKES_EXEC.format(prefix=prefix)
    assert ws.check_shortcut(good, home).state == ws.OK
    gone = good.replace("Battle.net.lnk", "Gone.lnk")
    check = ws.check_shortcut(gone, home)
    assert check.state == ws.MISSING and "Gone.lnk" in check.missing
    no_prefix = MIKES_EXEC.format(prefix=home / "deleted-prefix")
    assert ws.check_shortcut(no_prefix, home).state == ws.MISSING
    # No WINEPREFIX: ~/.wine.
    assert ws.check_shortcut("wine C:\\\\\\\\nothing.exe", home).state == ws.MISSING
    unix = f"wine start /unix {prefix}/drive_c/ProgramData/Microsoft/Windows/'Start Menu'/Programs/Battle.net/battle.NET.lnk"
    assert ws.check_shortcut(unix, home).state == ws.OK
    assert ws.check_shortcut(f"wine start /unix {home}/gone.lnk", home).state == ws.MISSING
    assert ws.check_shortcut("wine", home).state == ws.UNKNOWN
    assert ws.check_shortcut("gedit %U", home).state == ws.UNKNOWN


def test_bottles_shortcut_checks(tmp_path):
    home = tmp_path / "home"
    line = "flatpak run --command=bottles-cli com.usebottles.bottles run -p Notepad++ -b 'Notepad++' -- %u"
    assert ws.check_shortcut(line, home, {"Notepad++"}).state == ws.OK
    check = ws.check_shortcut(line, home, set())
    assert check.state == ws.MISSING and check.missing == "Bottle: Notepad++"
    native = home / ".local/share/bottles/bottles/Games"
    native.mkdir(parents=True)
    assert ws.check_shortcut("bottles-cli run -b Games -p x", home).state == ws.OK


@pytest.mark.parametrize("name, exec_line, launcher", [
    ("Battle.net", "", "Battle.net"),
    ("Blizzard", "wine C:\\\\\\\\Battle.net\\\\\\\\Battle.net Launcher.exe", "Battle.net"),
    ("EA", "wine C:\\\\\\\\EA\\\\\\\\EADesktop.exe", "EA app"),
    ("Ubisoft Connect", "", "Ubisoft Connect"),
    ("Uplay", "", "Ubisoft Connect"),
    ("Notepad++", "wine notepad++.exe", None),
])
def test_known_launchers(name, exec_line, launcher):
    found = ws.known_launcher(name, exec_line)
    assert (found.name if found else None) == launcher


# ----------------------------------------------------------------------
# Applications: Games entries and notes
# ----------------------------------------------------------------------


def raw_app(desktop_id: str, name: str, exec_line: str, folder: str = "/home/u/.local/share/applications") -> dict:
    return {"desktop_id": desktop_id, "name": name, "description": "", "generic_name": "", "icon": "",
            "categories": [], "mime_types": [], "exec": exec_line, "source_file": f"{folder}/{desktop_id}.desktop"}


def test_games_are_added_without_duplicating_steams_own_shortcuts(tmp_path):
    from horizon.application_discovery import group_applications

    home, root = deb_home(tmp_path)
    make_steam(root, {root: [("620", "Portal 2"), ("570", "Dota 2")]})
    raw = [raw_app("Portal 2", "Portal 2", "steam steam://rungameid/620")]
    apps = games.add_games(group_applications(raw), raw, st.all_games(home))
    names = [a["name"] for a in apps]
    assert names.count("Portal 2") == 1 and "Dota 2" in names
    dota = next(a for a in apps if a["name"] == "Dota 2")
    assert dota["group"] == "games" and dota["subtitle"] == "In Steam" and dota["icon"] == "steam"
    assert dota["steam"] == {"kind": "deb", "gameId": "570", "nonSteam": False}
    assert dota["installations"][0]["desktop_id"] == "steam-game-deb-570"
    setup_exe = next(a for a in apps if a["name"] == "Battle.net-Setup.exe")
    assert setup_exe["steam"]["nonSteam"] and "non-Steam" in setup_exe["description"]


def test_notes_on_wine_shortcuts(tmp_path):
    from horizon.application_discovery import group_applications

    home, root = deb_home(tmp_path)
    make_steam(root)
    prefix = wine_prefix(home)
    raw = [
        raw_app("wine-Programs-Battle.net-Battle.net", "Battle.net", MIKES_EXEC.format(prefix=prefix),
                "/home/u/.local/share/applications/wine/Programs/Battle.net"),
        raw_app("wine-Programs-Old-Old", "Old Program", "wine C:\\\\\\\\Old\\\\\\\\old.exe"),
        raw_app("wine-Programs-Notepad", "Notepad++", f'env WINEPREFIX="{prefix}" wine C:\\\\\\\\ProgramData\\\\\\\\Microsoft'),
        raw_app("org.gnome.Calculator", "Calculator", "gnome-calculator", "/usr/share/applications"),
    ]
    found = st.all_games(home)
    apps = games.add_games(group_applications(raw), raw, found)
    games.annotate_shortcuts(apps, raw, found, home, [st.DEB])
    by_name = {}
    for app in apps:
        by_name.setdefault(app["name"], app)
    battle = next(a for a in apps if a["name"] == "Battle.net" and not a.get("steam"))
    assert battle["noteKind"] == "steam" and battle["subtitle"] == "Works best through Steam"
    # The entry Steam runs with Proton, not the one that starts Wine itself.
    assert battle["steamEntryName"] == "Battle.net-Setup.exe"
    assert battle["steamEntryId"] == f"steam-game-deb-{(2814627679 << 32) | 0x02000000}"
    assert battle["steamKind"] == "deb"
    old = by_name["Old Program"]
    assert old["noteKind"] == "missing" and old["note"] == ws.MISSING_NOTE
    assert "note" not in by_name["Calculator"] and "note" not in by_name["Notepad++"]


def test_launcher_note_without_steam(tmp_path):
    home = tmp_path / "home"
    prefix = wine_prefix(home)
    raw = [raw_app("wine-Battle", "Battle.net", MIKES_EXEC.format(prefix=prefix))]
    from horizon.application_discovery import group_applications

    apps = group_applications(raw)
    games.annotate_shortcuts(apps, raw, [], home, [])
    assert apps[0]["steamKind"] == "" and "Install Steam" in apps[0]["note"]


def test_load_applications_survives_broken_steam_files(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "all_games", lambda home: (_ for _ in ()).throw(OSError("boom")))
    monkeypatch.setattr("horizon.application_discovery.discover_applications", lambda: [])
    assert games.load_applications(tmp_path) == []


# ----------------------------------------------------------------------
# Uninstall: shortcuts hiding the real app, and Steam games
# ----------------------------------------------------------------------


def test_uninstall_skips_a_users_own_shortcut(tmp_path):
    """A real PC: the user's own steam.desktop comes first, the Steam Flatpak second."""
    steam_app = {"name": "Steam", "installations": [
        {"desktop_id": "steam", "source": "user", "source_file": "/home/u/.local/share/applications/steam.desktop"},
        {"desktop_id": "com.valvesoftware.Steam", "source": "flatpak",
         "source_file": "/var/lib/flatpak/exports/share/applications/com.valvesoftware.Steam.desktop"},
    ]}
    plan, why = ia.uninstall_target(steam_app, flatpak_id_of=lambda f: "com.valvesoftware.Steam",
                                    installation_of=lambda f: "system")
    assert why == "" and plan.kind == "flatpak" and plan.target == "com.valvesoftware.Steam"
    assert plan.installation == "system" and "shortcut in your home folder isn't changed" in plan.browser_note
    only_shortcut = {"name": "Tool", "installations": [steam_app["installations"][0]]}
    plan, why = ia.uninstall_target(only_shortcut)
    assert plan is None and "is a shortcut" in why


def test_steam_games_are_uninstalled_in_steam():
    game = games.game_entry(st.SteamGame(kind="deb", game_id="620", name="Portal 2"))
    plan, why = ia.uninstall_target(game)
    assert plan is None and "Manage › Uninstall" in why
    other = games.game_entry(st.SteamGame(kind="deb", game_id="1", name="X", non_steam=True))
    plan, why = ia.uninstall_target(other)
    assert plan is None and "Remove non-Steam game" in why


# ----------------------------------------------------------------------
# "Open with Steam" on the Windows-program card
# ----------------------------------------------------------------------


def status_for(home: Path, *, kind="deb", running=False, reachable=True, readable=True, existing="",
               account=True) -> st.ProgramStatus:
    shortcuts = home / "steam" / "shortcuts.vdf" if account else None
    setup = st.SteamSetup(kind=kind, installed=[kind] if kind else [], shortcuts=shortcuts)
    return st.ProgramStatus(setup=setup, running=running, reachable=reachable, readable=readable,
                            existing=existing, names={"Battle.net"})


def test_steam_part_states(tmp_path):
    home = tmp_path
    path = home / "Downloads" / "Battle.net-Setup.exe"
    assert wp.steam_part(None, path, "Battle.net", home)["state"] == "none"
    assert wp.steam_part(status_for(home, kind=""), path, "Battle.net", home)["state"] == "none"
    ready = wp.steam_part(status_for(home), path, "Battle.net", home)
    # "Battle.net" is taken in Steam already, so the file name is used.
    assert ready["state"] == "ready" and ready["name"] == "Battle.net-Setup.exe"
    assert wp.steam_part(status_for(home), path, "EA app", home)["name"] == "EA app"
    open_part = wp.steam_part(status_for(home, running=True), path, "Battle.net", home)
    assert open_part["state"] == "explain" and open_part["canRetry"] and "Steam is open" in open_part["text"]
    assert "“Battle.net-Setup.exe” (in “Downloads”)" in open_part["steps"][1]
    assert "Add a Non-Steam Game" in open_part["steps"][0]
    for kwargs, words in (({"reachable": False, "kind": "flatpak"}, "isn't allowed to see"),
                          ({"account": False}, "sign in"), ({"readable": False}, "didn't recognise")):
        part = wp.steam_part(status_for(home, **kwargs), path, "Battle.net", home)
        assert part["state"] == "explain" and words in part["text"] and not part["canRetry"]
    added = wp.steam_part(status_for(home, existing="Battle.net-Setup.exe"), path, "Battle.net", home)
    assert added["state"] == "added" and "already in your Steam library" in added["text"]


def test_steam_approval_card():
    card = wp.steam_card(Path("/home/u/Downloads/x.exe"), "X", Path("/s/shortcuts.vdf"), "deb")
    assert card["risk"] == "low" and card["canApprove"] and not card["needsAdmin"]
    assert "shortcuts.vdf.everstead-backup" in card["operation"] and "Remove non-Steam game" in card["undoHint"]


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_for(app, condition, timeout=5.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


class SpyAdd:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def __call__(self, shortcuts, name, program):
        self.calls.append((shortcuts, name, program))
        if self.error:
            raise self.error
        return self.result


def steam_service(tmp_path, status, add):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    path = home / "Downloads" / "EAappInstaller.exe"
    path.write_bytes(b"MZ")
    history = ActionHistory(tmp_path / "history.jsonl")
    pool = QThreadPool()

    class NoBottles:
        def setup(self):
            from horizon.system.bottles import BottlesSetup
            return BottlesSetup(installed=False)

    service = wp.WindowsPrograms(home=home, history=history, bottles=NoBottles(), origin=lambda p, now: "",
                                 steam_status=lambda h, p: status(h), add_to_steam=add, pool=pool)
    return service, path, history, pool


def test_card_includes_the_steam_part(tmp_path):
    service, path, _history, _pool = steam_service(tmp_path, lambda h: status_for(h), SpyAdd())
    card = service.inspect(str(path))
    assert card["steam"]["state"] == "ready" and card["steam"]["name"] == "EA app"


def test_open_with_steam_asks_then_adds(app, tmp_path):
    spy = SpyAdd(st.AddResult(True, "EA app", "123", "/s/shortcuts.vdf.everstead-backup-1"))
    service, path, history, pool = steam_service(tmp_path, lambda h: status_for(h), spy)
    cards, results = [], []
    service.steamReady.connect(cards.append)
    service.steamFinished.connect(results.append)
    service.prepareSteam(str(path))
    assert wait_for(app, lambda: cards)
    card = cards[0]
    assert card["token"] and card["title"] == "Add “EA app” to Steam?" and spy.calls == []
    assert not service.addToSteam("not-the-token")
    assert service.addToSteam(card["token"])
    pool.waitForDone()
    assert wait_for(app, lambda: results)
    assert results[0]["ok"] and results[0]["added"] and "shortcuts.vdf.everstead-backup-1" in results[0]["message"]
    assert spy.calls == [(tmp_path / "home" / "steam" / "shortcuts.vdf", "EA app", path.resolve())]
    assert not service.addToSteam(card["token"])                  # a token works once
    text = (tmp_path / "history.jsonl").read_text()
    assert '"add_to_steam"' in text and '"done"' in text


def test_open_with_steam_while_steam_is_open_explains(app, tmp_path):
    spy = SpyAdd()
    service, path, _history, pool = steam_service(tmp_path, lambda h: status_for(h, running=True), spy)
    cards = []
    service.steamReady.connect(cards.append)
    service.prepareSteam(str(path))
    assert wait_for(app, lambda: cards)
    assert "token" not in cards[0] and cards[0]["steam"]["state"] == "explain" and spy.calls == []


def test_open_with_steam_reports_a_refusal(app, tmp_path):
    spy = SpyAdd(error=st.SteamError("Steam was opened, so Everstead changed nothing."))
    service, path, history, pool = steam_service(tmp_path, lambda h: status_for(h), spy)
    cards, results = [], []
    service.steamReady.connect(cards.append)
    service.steamFinished.connect(results.append)
    service.prepareSteam(str(path))
    assert wait_for(app, lambda: cards)
    service.addToSteam(cards[0]["token"])
    pool.waitForDone()
    assert wait_for(app, lambda: results)
    assert not results[0]["ok"] and "Steam was opened" in results[0]["message"]
    assert '"failed"' in (tmp_path / "history.jsonl").read_text()


def test_open_with_steam_refuses_files_outside_home(app, tmp_path):
    service, _path, _history, pool = steam_service(tmp_path, lambda h: status_for(h), SpyAdd())
    outside = tmp_path / "elsewhere.exe"
    outside.write_bytes(b"MZ")
    cards = []
    service.steamReady.connect(cards.append)
    service.prepareSteam(str(outside))
    assert wait_for(app, lambda: cards)
    assert cards[0].get("problem")


# ----------------------------------------------------------------------
# Real Steam layouts per system (Zorin, Mint, Pop!_OS), end to end
# ----------------------------------------------------------------------

SYSTEMS = {
    # Zorin 18 and Ubuntu: Ubuntu's steam-installer package.
    "zorin": {"layout": "debian-installation", "flatpak": False},
    # Linux Mint 22: Valve's own steam-launcher package.
    "mint": {"layout": "local-share", "flatpak": False},
    # Pop!_OS: often the Flatpak from Pop!_Shop.
    "pop": {"layout": None, "flatpak": True},
}


@pytest.mark.parametrize("system", sorted(SYSTEMS))
def test_status_and_adding_per_system(tmp_path, system):
    info = SYSTEMS[system]
    if info["flatpak"]:
        home, root = flatpak_home(tmp_path)
        which = which_with("flatpak")
        (home / ".local/share/flatpak/app" / st.FLATPAK_ID).mkdir(parents=True)
    else:
        home, root = deb_home(tmp_path, info["layout"])
        which = which_with("steam")
    make_steam(root, {root: [("620", "Portal 2")]})
    program = home / "Downloads" / "UbisoftConnectInstaller.exe"
    program.parent.mkdir(parents=True)
    program.write_bytes(b"MZ")

    def run(argv, **kwargs):     # flatpak info --show-permissions: the Flatpak's usual folders
        return subprocess.CompletedProcess(argv, 0, "[Context]\nfilesystems=xdg-music:ro;xdg-pictures:ro;\n", "")

    status = st.program_status(home, program, which, run, running=lambda: False)
    assert status.setup.kind == (st.FLATPAK if info["flatpak"] else st.DEB)
    assert status.setup.shortcuts == (root / "userdata" / ACCOUNT / "config" / "shortcuts.vdf").resolve()
    part = wp.steam_part(status, program, "Ubisoft Connect", home)
    if info["flatpak"]:
        # The Steam Flatpak can't see Downloads: explained, nothing written.
        assert part["state"] == "explain" and "isn't allowed to see" in part["text"]
        return
    assert part["state"] == "ready"
    result = st.add_shortcut(status.setup.shortcuts, part["name"], program, running=lambda: False)
    assert result.added
    names = [g.name for g in st.all_games(home)]
    assert "Ubisoft Connect" in names and "Portal 2" in names
