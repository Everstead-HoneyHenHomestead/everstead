# SPDX-License-Identifier: GPL-3.0-or-later
"""Steam: installed games and non-Steam games, read from Steam's own files.

Everything specific to Steam lives here:

- where Steam keeps its files: the .deb Steam (~/.steam/steam,
  ~/.steam/root, ~/.local/share/Steam, ~/.steam/debian-installation) and
  the Flatpak (~/.var/app/com.valvesoftware.Steam/...);
- installed games: steamapps/appmanifest_*.acf in every library listed
  in steamapps/libraryfolders.vdf, without Steam's own tools (Proton,
  Steam Linux Runtime, Steamworks redistributables);
- non-Steam games: userdata/<account>/config/shortcuts.vdf (binary VDF);
- icons from Steam's own picture cache, where it has them;
- starting a game: always through Steam (steam://rungameid/<id>), with
  argument lists only and a number Everstead worked out itself;
- adding a non-Steam game ("Open with Steam"): only while Steam is closed,
  with a copy of shortcuts.vdf kept first, an all-or-nothing write, and
  the file read back to check it.

Reading never runs anything. Every file is size-limited and parsed with
the bounded parsers in horizon.system.vdf.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

from horizon.system import bottles, vdf

FLATPAK_ID = "com.valvesoftware.Steam"
DEB = "deb"
FLATPAK = "flatpak"
KIND_TEXT = {DEB: "Steam", FLATPAK: "Steam (Flatpak)"}

MAX_LIBRARIES = 64
MAX_MANIFESTS = 5000
MAX_MANIFEST_BYTES = 256 * 1024
MAX_SMALL_FILE_BYTES = 2 * 1024 * 1024
MAX_SHORTCUTS = 2000
MAX_USERS = 32

# steamid64 -> the account number used for userdata/<account>.
STEAMID64_BASE = 76561197960265728
# A non-Steam game's id in steam://rungameid/ is (its appid << 32) | this.
SHORTCUT_GAME_ID_FLAG = 0x02000000

# Steam's own tools, never shown as games (app ids, plus names below).
TOOL_APP_IDS = frozenset({
    "228980",                                     # Steamworks Common Redistributables
    "1070560", "1391110", "1628350", "4183110",   # Steam Linux Runtime 1.0, 2.0, 3.0, 4.0
    "858280", "930400", "961940", "996510", "1054830", "1113280", "1245040",
    "1420170", "1580130", "1887720", "2348590", "2805730", "3658110",  # Proton versions
    "1493710", "2180100",                         # Proton Experimental, Proton Hotfix
    "1826330", "1161040",                         # Proton EasyAntiCheat / BattlEye Runtime
})
TOOL_NAME = re.compile(
    r"^(Proton( [0-9][0-9.\-a-z]*| Experimental| Hotfix| Next| EasyAntiCheat Runtime| BattlEye Runtime)?"
    r"|Steam Linux Runtime\b.*|Steamworks Common Redistributables|Steamworks Shared)$",
    re.IGNORECASE)
GAME_ID = re.compile(r"^[0-9]{1,20}$")


class SteamError(Exception):
    """Something about Steam didn't work. The message is plain language."""


# ----------------------------------------------------------------------
# Where Steam keeps its files
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class SteamRoot:
    """One Steam installation's data folder."""

    kind: str          # DEB or FLATPAK
    path: Path         # the real folder (links followed)


def flatpak_folder(home: Path) -> Path:
    return Path(home) / ".var" / "app" / FLATPAK_ID


def candidate_roots(home: Path) -> list[tuple[str, Path]]:
    """Every place a Steam data folder can be, .deb Steam first."""
    home = Path(home)
    flat = flatpak_folder(home)
    return [
        (DEB, home / ".steam" / "steam"),
        (DEB, home / ".steam" / "root"),
        (DEB, home / ".local" / "share" / "Steam"),
        (DEB, home / ".steam" / "debian-installation"),
        (FLATPAK, flat / ".local" / "share" / "Steam"),
        (FLATPAK, flat / "data" / "Steam"),
        (FLATPAK, flat / ".steam" / "steam"),
    ]


def _looks_like_steam(folder: Path) -> bool:
    return (folder / "steamapps").is_dir() or (folder / "userdata").is_dir()


def steam_roots(home: Path) -> list[SteamRoot]:
    """The Steam data folders on this computer (each real folder once)."""
    roots: list[SteamRoot] = []
    seen: set[Path] = set()
    flat = flatpak_folder(home)
    for kind, folder in candidate_roots(home):
        try:
            real = folder.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if real in seen or not real.is_dir() or not _looks_like_steam(real):
            continue
        # A .deb link can point into the Flatpak's folder: the real place decides.
        try:
            real.relative_to(flat.resolve(strict=False))
            kind = FLATPAK
        except (ValueError, OSError, RuntimeError):
            kind = DEB
        seen.add(real)
        roots.append(SteamRoot(kind, real))
    return roots


def _read_small(path: Path, limit: int = MAX_SMALL_FILE_BYTES) -> bytes | None:
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    return None if len(data) > limit else data


def _read_text_vdf(path: Path, limit: int = MAX_SMALL_FILE_BYTES) -> dict:
    data = _read_small(path, limit)
    if data is None:
        return {}
    try:
        return vdf.lower_keys(vdf.parse_text(data.decode("utf-8", "replace")))
    except vdf.VdfError:
        return {}


def library_folders(root: SteamRoot) -> list[Path]:
    """Every Steam library: the data folder itself, then libraryfolders.vdf's."""
    folders: list[Path] = [root.path]
    for name in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
        data = _read_text_vdf(root.path / name)
        block = data.get("libraryfolders")
        if not isinstance(block, dict):
            continue
        for key, entry in list(block.items())[:MAX_LIBRARIES]:
            if isinstance(entry, dict):
                value = entry.get("path", "")
            elif key.isdigit() and isinstance(entry, str):      # the old format
                value = entry
            else:
                continue
            if isinstance(value, str) and value.startswith("/"):
                path = Path(value)
                try:
                    path = path.resolve(strict=False)
                except (OSError, RuntimeError):
                    continue
                if path not in folders:
                    folders.append(path)
        break
    return folders


# ----------------------------------------------------------------------
# Games
# ----------------------------------------------------------------------


@dataclass
class SteamGame:
    """A game Steam can start: an installed Steam game or a non-Steam game."""

    kind: str                     # the Steam it belongs to: DEB or FLATPAK
    game_id: str                  # the number for steam://rungameid/
    name: str
    icon: str = ""                # a picture file, or "" if Steam has none
    non_steam: bool = False
    app_id: str = ""              # Steam app id (Steam games)
    exe: str = ""                 # what a non-Steam game starts (read only)
    launch_options: str = ""
    install_folder: str = ""      # where a Steam game is installed

    @property
    def runs_wine(self) -> bool:
        """A non-Steam game that starts Wine itself (not through Proton)."""
        words = (self.exe.strip('"') + " " + self.launch_options).lower().replace('"', " ").split()
        return any(os.path.basename(word) in ("wine", "wine64", "wine-stable", "wine-staging",
                                              "wine-development") for word in words)

    @property
    def windows_program(self) -> bool:
        """A non-Steam game that is a Windows program (Steam runs it with Proton)."""
        return self.exe.strip().strip('"').lower().endswith((".exe", ".msi", ".bat", ".lnk"))


def is_steam_tool(app_id: str, name: str) -> bool:
    return str(app_id) in TOOL_APP_IDS or bool(TOOL_NAME.match((name or "").strip()))


def installed_games(root: SteamRoot) -> list[SteamGame]:
    """The installed Steam games in every library of this Steam (no tools)."""
    games: dict[str, SteamGame] = {}
    count = 0
    for library in library_folders(root):
        steamapps = library / "steamapps"
        try:
            names = sorted(entry.name for entry in os.scandir(steamapps)
                           if entry.name.startswith("appmanifest_") and entry.name.endswith(".acf"))
        except OSError:
            continue
        for name in names:
            count += 1
            if count > MAX_MANIFESTS:
                return list(games.values())
            state = _read_text_vdf(steamapps / name, MAX_MANIFEST_BYTES).get("appstate")
            if not isinstance(state, dict):
                continue
            app_id = str(state.get("appid", ""))
            title = str(state.get("name", "")).strip()
            if not GAME_ID.match(app_id) or not title or app_id in games:
                continue
            try:
                flags = int(str(state.get("stateflags", "0")))
            except ValueError:
                flags = 0
            if not flags & 4:                           # not fully installed yet
                continue
            if is_steam_tool(app_id, title):
                continue
            folder = str(state.get("installdir", ""))
            games[app_id] = SteamGame(
                kind=root.kind, game_id=app_id, name=title, app_id=app_id,
                icon=steam_game_icon(root, app_id),
                install_folder=str(steamapps / "common" / folder) if folder and "/" not in folder else "",
            )
    return sorted(games.values(), key=lambda game: game.name.casefold())


def steam_game_icon(root: SteamRoot, app_id: str) -> str:
    """Steam's small icon for a game, from its picture cache ("" if none).

    New Steam: appcache/librarycache/<appid>/<40 hex digits>.jpg.
    Older Steam: appcache/librarycache/<appid>_icon.jpg."""
    cache = root.path / "appcache" / "librarycache"
    folder = cache / app_id
    try:
        for entry in sorted(os.scandir(folder), key=lambda e: e.name):
            stem, _, ext = entry.name.partition(".")
            if ext.lower() in ("jpg", "png") and re.fullmatch(r"[0-9a-f]{40}", stem) and entry.is_file():
                return entry.path
    except OSError:
        pass
    old = cache / f"{app_id}_icon.jpg"
    return str(old) if old.is_file() else ""


# ----------------------------------------------------------------------
# Accounts and non-Steam games
# ----------------------------------------------------------------------


def account_folders(root: SteamRoot) -> list[Path]:
    """userdata/<account> folders, the account that signed in last first."""
    userdata = root.path / "userdata"
    try:
        accounts = [entry for entry in os.scandir(userdata) if entry.name.isdigit() and entry.is_dir()][:MAX_USERS]
    except OSError:
        return []
    recent: dict[str, int] = {}
    users = _read_text_vdf(root.path / "config" / "loginusers.vdf").get("users")
    if isinstance(users, dict):
        for steamid, info in users.items():
            if not steamid.isdigit() or not isinstance(info, dict):
                continue
            account = str(int(steamid) - STEAMID64_BASE)
            try:
                stamp = int(str(info.get("timestamp", "0")))
            except ValueError:
                stamp = 0
            if str(info.get("mostrecent", "0")) == "1":
                stamp += 1 << 40
            recent[account] = stamp

    def order(entry: os.DirEntry) -> tuple[int, float]:
        try:
            changed = os.stat(os.path.join(entry.path, "config", "localconfig.vdf")).st_mtime
        except OSError:
            changed = 0.0
        return (recent.get(entry.name, -1), changed)

    return [Path(entry.path) for entry in sorted(accounts, key=order, reverse=True)]


def shortcuts_file(account: Path) -> Path:
    return Path(account) / "config" / "shortcuts.vdf"


def legacy_app_id(exe: str, name: str) -> int:
    """The id Steam gives a non-Steam game (also used for one Everstead adds)."""
    return (zlib.crc32((exe + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000


def shortcut_game_id(app_id: int) -> str:
    """steam://rungameid/ number for a non-Steam game's 32-bit app id."""
    return str(((app_id & 0xFFFFFFFF) << 32) | SHORTCUT_GAME_ID_FLAG)


def _shortcut_list(root_node: vdf.Node) -> vdf.Node:
    block = root_node.get("shortcuts")
    if block is None or block.kind != vdf.MAP:
        raise vdf.VdfError("No shortcuts list.")
    return block


def read_shortcuts(path: Path) -> vdf.Node | None:
    """The parsed shortcuts.vdf, or None if it's missing or not readable."""
    data = _read_small(path, vdf.MAX_BINARY_BYTES)
    if data is None:
        return None
    try:
        root_node = vdf.parse_binary(data)
        _shortcut_list(root_node)
    except vdf.VdfError:
        return None
    return root_node


def shortcut_app_id(entry: vdf.Node) -> int:
    """A shortcut's unsigned 32-bit app id (worked out if the file has none)."""
    node = entry.get("appid")
    if node is not None and node.kind in (vdf.INT32, vdf.POINTER, vdf.COLOR, vdf.UINT64, vdf.INT64):
        value = int(node.value) & 0xFFFFFFFF
        if value:
            return value
    return legacy_app_id(entry.text("Exe"), entry.text("AppName") or entry.text("appname"))


def non_steam_games(root: SteamRoot, account: Path) -> list[SteamGame]:
    """The non-Steam games in one account's library (hidden ones left out)."""
    parsed = read_shortcuts(shortcuts_file(account))
    if parsed is None:
        return []
    games: list[SteamGame] = []
    for entry in _shortcut_list(parsed).value[:MAX_SHORTCUTS]:
        if entry.kind != vdf.MAP:
            continue
        name = (entry.text("AppName") or entry.text("appname")).strip()
        if not name or entry.number("IsHidden"):
            continue
        app_id = shortcut_app_id(entry)
        games.append(SteamGame(
            kind=root.kind, game_id=shortcut_game_id(app_id), name=name, non_steam=True,
            app_id=str(app_id), exe=entry.text("Exe"), launch_options=entry.text("LaunchOptions"),
            icon=shortcut_icon(entry.text("icon"), account, app_id),
        ))
    return games


def shortcut_icon(icon: str, account: Path, app_id: int) -> str:
    """A non-Steam game's picture: its own icon file, or Steam's grid picture."""
    icon = (icon or "").strip().strip('"')
    if icon.lower().endswith((".png", ".jpg", ".jpeg", ".svg", ".ico", ".xpm")) and icon.startswith("/"):
        if Path(icon).is_file():
            return icon
    grid = Path(account) / "config" / "grid"
    for name in (f"{app_id}_icon.png", f"{app_id}_icon.jpg", f"{app_id}_logo.png"):
        if (grid / name).is_file():
            return str(grid / name)
    return ""


def all_games(home: Path) -> list[SteamGame]:
    """Every Steam game and non-Steam game on this computer, each once."""
    games: list[SteamGame] = []
    seen: set[tuple[str, str]] = set()
    for root in steam_roots(home):
        found = installed_games(root)
        accounts = account_folders(root)
        if accounts:
            found += non_steam_games(root, accounts[0])
        for game in found:
            key = (root.kind, game.game_id)
            if key not in seen:
                seen.add(key)
                games.append(game)
    return games


# ----------------------------------------------------------------------
# Is Steam installed, is it running, starting it
# ----------------------------------------------------------------------

FLATPAK_APP_FOLDERS = ("/var/lib/flatpak/app",)


def installed_kinds(home: Path, which: Callable[[str], "str | None"] = shutil.which) -> list[str]:
    """Which Steams are installed: DEB if the `steam` command exists, FLATPAK
    if the Flatpak is installed (for the user or everyone). No command is run."""
    kinds = []
    if which("steam"):
        kinds.append(DEB)
    flatpak_places = [Path(folder) / FLATPAK_ID for folder in FLATPAK_APP_FOLDERS]
    flatpak_places.append(Path(home) / ".local" / "share" / "flatpak" / "app" / FLATPAK_ID)
    if which("flatpak") and any(place.is_dir() for place in flatpak_places):
        kinds.append(FLATPAK)
    return kinds


STEAM_PROCESS_NAMES = frozenset({"steam", "steamwebhelper", "steam.sh"})


def steam_running(proc: Path = Path("/proc")) -> bool:
    """Whether any Steam (either kind) is running, from /proc (read only)."""
    try:
        entries = [entry for entry in os.scandir(proc) if entry.name.isdigit()]
    except OSError:
        return True                 # can't tell: act as if it is, to be safe
    for entry in entries[:20000]:
        try:
            with open(os.path.join(entry.path, "comm"), encoding="utf-8", errors="replace") as handle:
                name = handle.read(64).strip()
        except OSError:
            continue
        if name in STEAM_PROCESS_NAMES:
            return True
    return False


def steam_url(game_id: str) -> str:
    if not GAME_ID.match(str(game_id)):
        raise SteamError("That isn't a game Steam knows.")
    return f"steam://rungameid/{game_id}"


def steam_argv(kind: str, which: Callable[[str], "str | None"] = shutil.which,
               url: str = "") -> list[str]:
    """The command that opens this Steam (with a steam:// address, if given)."""
    extra = [url] if url else []
    if kind == DEB:
        steam = which("steam")
        if not steam:
            raise SteamError("Steam isn't installed any more.")
        return [steam] + extra
    if kind == FLATPAK:
        flatpak = which("flatpak")
        if not flatpak:
            raise SteamError("Flatpak isn't installed, so Steam can't be opened.")
        return [flatpak, "run", FLATPAK_ID] + extra
    raise SteamError("Everstead doesn't know that Steam.")


def play_argv(kind: str, game_id: str, which: Callable[[str], "str | None"] = shutil.which) -> list[str]:
    """Start a game through its Steam: never the game's own program."""
    return steam_argv(kind, which, steam_url(game_id))


def launch_environment(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Everstead's environment without library paths that can upset Steam."""
    env = dict(os.environ if environ is None else environ)
    env.pop("LD_LIBRARY_PATH", None)
    env.pop("LD_PRELOAD", None)
    return env


# ----------------------------------------------------------------------
# Adding a non-Steam game (only while Steam is closed)
# ----------------------------------------------------------------------


@dataclass
class AddResult:
    added: bool                  # False if it was already there
    name: str
    game_id: str
    backup: str = ""             # the copy kept of the old shortcuts.vdf ("" if there was none)


def quoted(path: str) -> str:
    return '"' + path + '"'


def new_shortcut(index: int, name: str, exe: str, start_dir: str, app_id: int) -> vdf.Node:
    """A non-Steam game entry, laid out the way Steam writes one."""
    signed = app_id - (1 << 32) if app_id >= (1 << 31) else app_id
    return vdf.mapping(str(index), [
        vdf.int32("appid", signed),
        vdf.string("AppName", name),
        vdf.string("Exe", exe),
        vdf.string("StartDir", start_dir),
        vdf.string("icon", ""),
        vdf.string("ShortcutPath", ""),
        vdf.string("LaunchOptions", ""),
        vdf.int32("IsHidden", 0),
        vdf.int32("AllowDesktopConfig", 1),
        vdf.int32("AllowOverlay", 1),
        vdf.int32("OpenVR", 0),
        vdf.int32("Devkit", 0),
        vdf.string("DevkitGameID", ""),
        vdf.int32("DevkitOverrideAppID", 0),
        vdf.int32("LastPlayTime", 0),
        vdf.string("FlatpakAppID", ""),
        vdf.mapping("tags"),
    ])


def find_shortcut(parsed: vdf.Node, exe: str) -> vdf.Node | None:
    for entry in _shortcut_list(parsed).value:
        if entry.kind == vdf.MAP and entry.text("Exe").strip() == exe:
            return entry
    return None


def add_shortcut(file: Path, name: str, program: Path, running: Callable[[], bool] = steam_running,
                 clock: Callable[[], float] = time.time) -> AddResult:
    """Add `program` to Steam's non-Steam games. Raises SteamError, changing
    nothing, unless every step is safe:

    1. Steam is closed (it rewrites this file when it quits).
    2. The file is read and understood (a file Everstead can't read is left alone).
    3. A copy is kept next to it: shortcuts.vdf.everstead-backup-<date>.
    4. The new file is written to a temporary file and swapped in at once.
    5. It's read back: the new game is there and every old entry is unchanged.
       If not, the copy is put back.
    """
    program = Path(program)
    if not program.is_absolute() or "\x00" in str(program) or "\x00" in name or not name.strip():
        raise SteamError("Everstead needs the program's full location and a name.")
    file = Path(file)
    if not file.parent.is_dir():
        raise SteamError("Steam hasn't set up your library on this computer yet. "
                         "Open Steam and sign in once, then try again.")
    if running():
        raise SteamError("Steam is open, so Everstead won't change its files.")

    exe = quoted(str(program))
    start_dir = quoted(str(program.parent) + "/")
    if file.exists():
        data = _read_small(file, vdf.MAX_BINARY_BYTES)
        if data is None:
            raise SteamError("Everstead couldn't read Steam's list of non-Steam games, so it changed nothing.")
        try:
            parsed = vdf.parse_binary(data)
            entries = _shortcut_list(parsed)
        except vdf.VdfError:
            raise SteamError("Everstead didn't recognize Steam's list of non-Steam games, so it changed nothing.")
        if vdf.dump_binary(parsed) != data:
            raise SteamError("Everstead couldn't read Steam's list exactly, so it changed nothing.")
    else:
        data = None
        parsed = vdf.mapping("", [vdf.mapping("shortcuts")])
        entries = _shortcut_list(parsed)

    existing = find_shortcut(parsed, exe)
    if existing is not None:
        return AddResult(False, existing.text("AppName") or name, shortcut_game_id(shortcut_app_id(existing)))

    used = {shortcut_app_id(e) for e in entries.value if e.kind == vdf.MAP}
    app_id = legacy_app_id(exe, name)
    while app_id in used:                          # never reuse another game's id
        app_id = ((app_id + 1) & 0x7FFFFFFF) | 0x80000000
    indexes = [int(e.name) for e in entries.value if e.name.isdigit()]
    before = [vdf.dump_binary(vdf.mapping("", [e])) for e in entries.value]
    entries.value.append(new_shortcut(max(indexes, default=-1) + 1, name, exe, start_dir, app_id))
    new_data = vdf.dump_binary(parsed)

    backup = ""
    if data is not None:
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
        backup_path = file.with_name(f"{file.name}.everstead-backup-{stamp}")
        number = 1
        while backup_path.exists():
            number += 1
            backup_path = file.with_name(f"{file.name}.everstead-backup-{stamp}-{number}")
        try:
            with open(backup_path, "xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            raise SteamError("Everstead couldn't keep a copy of Steam's list first, so it changed nothing.")
        backup = str(backup_path)

    if running():                                  # checked again just before writing
        raise SteamError("Steam was opened, so Everstead changed nothing.")
    temp = file.with_name(f".{file.name}.everstead-{os.getpid()}.tmp")
    try:
        with open(temp, "wb") as handle:
            handle.write(new_data)
            handle.flush()
            os.fsync(handle.fileno())
        if data is not None:
            try:
                os.chmod(temp, os.stat(file).st_mode & 0o7777)
            except OSError:
                pass
        os.replace(temp, file)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        raise SteamError("Everstead couldn't save Steam's list, so nothing changed.")

    if not _verify(file, exe, before):
        _restore(file, data, backup)
        raise SteamError("Steam's list didn't read back correctly, so Everstead put the old one back.")
    return AddResult(True, name, shortcut_game_id(app_id), backup)


def _verify(file: Path, exe: str, before: Sequence[bytes]) -> bool:
    parsed = read_shortcuts(file)
    if parsed is None:
        return False
    entries = _shortcut_list(parsed).value
    after = [vdf.dump_binary(vdf.mapping("", [e])) for e in entries[:len(before)]]
    return after == list(before) and find_shortcut(parsed, exe) is not None and len(entries) == len(before) + 1


def _restore(file: Path, data: bytes | None, backup: str) -> None:
    try:
        if data is None:
            file.unlink()
        elif backup:
            temp = file.with_name(f".{file.name}.everstead-restore.tmp")
            with open(temp, "wb") as handle:
                handle.write(data)
            os.replace(temp, file)
    except OSError:
        pass


# ----------------------------------------------------------------------
# Which Steam to use, and whether it can see a file
# ----------------------------------------------------------------------


@dataclass
class SteamSetup:
    """The Steam a Windows program would be added to."""

    kind: str = ""                         # DEB or FLATPAK ("" if none)
    installed: list[str] = field(default_factory=list)
    shortcuts: Path | None = None          # its account's shortcuts.vdf
    root: Path | None = None


def choose_setup(home: Path, which: Callable[[str], "str | None"] = shutil.which) -> SteamSetup:
    """The installed Steam whose account was used most recently, if any
    (otherwise the first installed one, with no list to add to)."""
    installed = installed_kinds(home, which)
    setup = SteamSetup(installed=installed)
    best: tuple[float, SteamRoot, Path] | None = None
    for root in steam_roots(home):
        if root.kind not in installed:
            continue
        accounts = account_folders(root)
        if not accounts:
            continue
        try:
            changed = os.stat(accounts[0] / "config" / "localconfig.vdf").st_mtime
        except OSError:
            changed = 0.0
        if best is None or changed > best[0]:
            best = (changed, root, accounts[0])
    if best is not None:
        setup.kind, setup.root, setup.shortcuts = best[1].kind, best[1].path, shortcuts_file(best[2])
    elif installed:
        setup.kind = installed[0]
    return setup


def flatpak_reachable(home: Path, which: Callable[[str], "str | None"] = shutil.which,
                      run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[Path]:
    """The folders the Steam Flatpak can see (its own folder always), from
    `flatpak info --show-permissions`. Everstead never widens them."""
    filesystems: list[str] = []
    flatpak = which("flatpak")
    if flatpak:
        try:
            result = run([flatpak, "info", "--show-permissions", FLATPAK_ID], capture_output=True,
                         text=True, timeout=15, stdin=subprocess.DEVNULL)
            if result.returncode == 0:
                filesystems = bottles.parse_permissions(result.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return bottles.reachable_folders(filesystems, home, own_folder=flatpak_folder(home))


@dataclass
class ProgramStatus:
    """What "Open with Steam" can do for one Windows program."""

    setup: SteamSetup
    running: bool = False
    reachable: bool = True        # Steam can see the program's folder
    readable: bool = True         # Everstead understood Steam's list (or there is none yet)
    existing: str = ""            # the program is already in Steam under this name
    names: set[str] = field(default_factory=set)   # names already in the list


def program_status(home: Path, program: Path, which: Callable[[str], "str | None"] = shutil.which,
                   run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                   running: Callable[[], bool] = steam_running) -> ProgramStatus:
    """Is Steam installed and closed, can it see the file, is it already added?
    Reads files (and `flatpak info` for the Flatpak's folders); changes nothing."""
    setup = choose_setup(home, which)
    status = ProgramStatus(setup=setup)
    if not setup.kind:
        return status
    status.running = running()
    if setup.kind == FLATPAK:
        status.reachable = bottles.can_reach(program, flatpak_reachable(home, which, run))
    if setup.shortcuts is not None and setup.shortcuts.exists():
        parsed = read_shortcuts(setup.shortcuts)
        if parsed is None:
            status.readable = False
        else:
            found = find_shortcut(parsed, quoted(str(program)))
            if found is not None:
                status.existing = found.text("AppName")
            status.names = {e.text("AppName") for e in _shortcut_list(parsed).value if e.kind == vdf.MAP}
    return status

