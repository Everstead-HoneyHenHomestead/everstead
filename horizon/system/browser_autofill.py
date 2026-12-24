# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser autofill through KeePassXC (Phase 3).

The browser extension KeePassXC-Browser talks to KeePassXC (never to
Everstead), through a small "connection file" the browser reads (a native
messaging manifest) and KeePassXC's own "Browser integration" setting.
Autofill therefore works while KeePassXC has the vault open (Dec 11:
"Autofill = KeePassXC open").

This module finds the browsers on this PC, reports how far the setup has
got, and makes or removes exactly two changes, only from an approved
action: the [Browser] Enabled line of KeePassXC's settings file, and the
browser's connection file for KeePassXC. What it changed is written down so
"Turn off" puts back exactly what was there. Brave (system package) is the
first supported browser; Flatpak and Snap browsers are sealed off and need
more setup, so they are listed as "not yet".
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence
from horizon import brand

# The KeePassXC-Browser extension (Chrome Web Store; the second id is the
# Microsoft Edge store's copy, which KeePassXC also allows).
EXTENSION_ID = "oboonakemofpalcgghocfoadofidjkkk"
EDGE_EXTENSION_ID = "pdffhmdngciaglkoonimfcmckehcpafo"
STORE_URL = "https://chromewebstore.google.com/detail/keepassxc-browser/" + EXTENSION_ID
HOST_NAME = "org.keepassxc.keepassxc_browser"
CONNECTION_FILE = HOST_NAME + ".json"
# Prefix of the connections KeePassXC saves inside the vault after "Connect".
CONNECTION_PREFIX = "KPXC_BROWSER_"

SNAP_BIN = "/snap/bin/"
FLATPAK_FOLDERS = (Path("/var/lib/flatpak/app"), Path.home() / ".local/share/flatpak/app")


@dataclass(frozen=True)
class BrowserInfo:
    """A browser Everstead knows about. Paths are relative to the home folder."""

    id: str
    name: str
    commands: tuple[str, ...]          # system program names
    flatpak_ids: tuple[str, ...]
    snap_names: tuple[str, ...]
    supported: bool                    # Everstead can set autofill up for it (system package)
    config_dir: str = ""               # Chromium-family profile folder
    hosts_dir: str = ""                # where its connection files go


BROWSERS: tuple[BrowserInfo, ...] = (
    BrowserInfo("brave", "Brave", ("brave-browser", "brave-browser-stable", "brave"),
                ("com.brave.Browser",), ("brave",), True,
                ".config/BraveSoftware/Brave-Browser",
                ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts"),
    BrowserInfo("firefox", "Firefox", ("firefox",), ("org.mozilla.firefox",), ("firefox",), False),
    BrowserInfo("chrome", "Google Chrome", ("google-chrome-stable", "google-chrome"),
                ("com.google.Chrome",), (), False),
    BrowserInfo("chromium", "Chromium", ("chromium", "chromium-browser"),
                ("org.chromium.Chromium",), ("chromium",), False),
    BrowserInfo("librewolf", "LibreWolf", ("librewolf",), ("io.gitlab.librewolf-community",), (),
                False),
    BrowserInfo("edge", "Microsoft Edge", ("microsoft-edge-stable", "microsoft-edge"),
                ("com.microsoft.Edge",), (), False),
    BrowserInfo("vivaldi", "Vivaldi", ("vivaldi-stable", "vivaldi"), ("com.vivaldi.Vivaldi",), (),
                False),
)

FIRST_BROWSER = BROWSERS[0]


@dataclass(frozen=True)
class InstalledBrowser:
    """A browser found on this PC and how it was installed."""

    info: BrowserInfo
    kind: str                # "system", "flatpak" or "snap"
    program: str = ""        # absolute path for a system browser

    @property
    def can_set_up(self) -> bool:
        return self.info.supported and self.kind == "system"

    @property
    def label(self) -> str:
        how = {"flatpak": " (Flatpak)", "snap": " (Snap)"}.get(self.kind, "")
        return self.info.name + how


# The copy of keepassxc.ini kept before Everstead first changes it: the new name,
# then the name used before 0.6.12 (Horizon's).
KEEPASSXC_BACKUPS = ("keepassxc.ini.before-everstead", "keepassxc.ini.before-horizon")


def find_browsers(which: Callable[[str], Optional[str]] = shutil.which,
                  flatpak_folders: Sequence[Path] = FLATPAK_FOLDERS) -> list[InstalledBrowser]:
    """Every known browser on this PC, each way it is installed."""
    found = []
    for info in BROWSERS:
        for command in info.commands:
            program = which(command)
            if not program:
                continue
            resolved = os.path.realpath(program)
            if program.startswith(SNAP_BIN) or resolved.endswith("/usr/bin/snap"):
                found.append(InstalledBrowser(info, "snap", program))
            else:
                found.append(InstalledBrowser(info, "system", program))
            break
        else:
            for name in info.snap_names:
                if which(name) and which(name).startswith(SNAP_BIN):
                    found.append(InstalledBrowser(info, "snap", which(name)))
                    break
        if any((Path(folder) / app / "current").exists()
               for folder in flatpak_folders for app in info.flatpak_ids):
            found.append(InstalledBrowser(info, "flatpak"))
    return found


# ----------------------------------------------------------------------
# KeePassXC's settings file: only the [Browser] Enabled line is touched
# ----------------------------------------------------------------------

def keepassxc_settings_file(home: Path) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") if home == Path.home() else None
    return Path(base or home / ".config") / "keepassxc" / "keepassxc.ini"


def ini_value(text: str, section: str, key: str) -> Optional[str]:
    """The value of ``key`` in ``[section]``, or None if it isn't there."""
    current = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1]
        elif current == section and "=" in stripped:
            name, _, value = stripped.partition("=")
            if name.strip() == key:
                return value.strip()
    return None


def set_ini_value(text: str, section: str, key: str, value: Optional[str]) -> str:
    """``text`` with ``key`` in ``[section]`` set to ``value`` (None removes
    the line). Every other line is kept exactly as it was."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    new_line = f"{key}={value}\n" if value is not None else ""
    out: list[str] = []
    current, seen, done = None, False, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if current == section and not done:
                out.append(new_line)          # the key wasn't in the section: add it at its end
                done = True
            current = stripped[1:-1]
            seen = seen or current == section
        elif current == section and "=" in stripped \
                and stripped.partition("=")[0].strip() == key:
            if not done:
                out.append(new_line)
                done = True
            continue
        out.append(line)
    if not done and value is not None:
        if not seen:
            if out and out[-1].strip():
                out.append("\n")
            out.append(f"[{section}]\n")
        out.append(new_line)
    return "".join(out)


def integration_on(home: Path) -> bool:
    try:
        text = keepassxc_settings_file(home).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    return (ini_value(text, "Browser", "Enabled") or "").lower() == "true"


# ----------------------------------------------------------------------
# The browser's connection file for KeePassXC
# ----------------------------------------------------------------------

def connection_file(home: Path, browser: BrowserInfo = FIRST_BROWSER) -> Path:
    return home / browser.hosts_dir / CONNECTION_FILE


def connection_contents(proxy: str) -> dict:
    """The same file KeePassXC writes itself when you tick the browser."""
    return {
        "allowed_origins": [f"chrome-extension://{EDGE_EXTENSION_ID}/",
                            f"chrome-extension://{EXTENSION_ID}/"],
        "description": "KeePassXC integration with native messaging support",
        "name": HOST_NAME,
        "path": proxy,
        "type": "stdio",
    }


def connection_ok(home: Path, browser: BrowserInfo = FIRST_BROWSER) -> bool:
    """The connection file is there and points at a program that exists."""
    try:
        data = json.loads(connection_file(home, browser).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return False
    return (isinstance(data, dict) and data.get("name") == HOST_NAME
            and isinstance(data.get("path"), str) and os.access(data["path"], os.X_OK))


def extension_added(home: Path, browser: BrowserInfo = FIRST_BROWSER) -> bool:
    """KeePassXC-Browser is in at least one of the browser's profiles (only
    folder names are looked at)."""
    base = home / browser.config_dir
    try:
        profiles = [p for p in base.iterdir()
                    if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile "))]
    except OSError:
        return False
    return any((p / "Extensions" / EXTENSION_ID).is_dir() for p in profiles)


def keepassxc_running(proc: Path = Path("/proc")) -> bool:
    """Is KeePassXC open right now (any user process named keepassxc)?"""
    try:
        entries = list(proc.iterdir())
    except OSError:
        return False
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "comm").read_text().strip() == "keepassxc":
                return True
        except OSError:
            continue
    return False


# ----------------------------------------------------------------------
# What was changed, so "Turn off" puts back exactly that
# ----------------------------------------------------------------------

def record_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return brand.pick(Path(base)) / "browser_autofill.json"


def _read_record(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".everstead-new")
    with open(temp, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temp, mode)
    os.replace(temp, path)


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str


NOT_INSTALLED = ("KeePassXC isn't installed. Get it from Software first (the Get KeePassXC "
                 "button on the Passwords page). Nothing was changed.")
FLATPAK_KEEPASSXC = ("Everstead can't set up autofill for the Flatpak version of KeePassXC yet. "
                     "In KeePassXC, open Settings, then Browser Integration, and tick Brave. "
                     "Nothing was changed.")
CLOSE_KEEPASSXC = ("Close KeePassXC first (it would undo the change when it closes), then try "
                   "again. Nothing was changed.")
NO_BRAVE = "Brave isn't installed as a standard app on this PC. Nothing was changed."
NO_PROXY = ("Part of KeePassXC (its browser helper, keepassxc-proxy) is missing. Reinstall "
            "KeePassXC from Software. Nothing was changed.")


def set_up(home: Path, keepassxc_kind: str, browsers: Iterable[InstalledBrowser],
           which: Callable[[str], Optional[str]] = shutil.which,
           running: Optional[Callable[[], bool]] = None,
           record: Optional[Path] = None) -> Result:
    """Turn on KeePassXC's browser integration and its connection for Brave."""
    if keepassxc_kind == "flatpak":
        return Result(False, FLATPAK_KEEPASSXC)
    if keepassxc_kind != "system":
        return Result(False, NOT_INSTALLED)
    if not any(b.info.id == FIRST_BROWSER.id and b.can_set_up for b in browsers):
        return Result(False, NO_BRAVE)
    proxy = which("keepassxc-proxy")
    if not proxy:
        return Result(False, NO_PROXY)
    if (running or keepassxc_running)():
        return Result(False, CLOSE_KEEPASSXC)
    record = record or record_file()
    previous = _read_record(record)

    settings = keepassxc_settings_file(home)
    try:
        text = settings.read_text(encoding="utf-8")
        existed = True
    except FileNotFoundError:
        text, existed = "", False
    old_value = ini_value(text, "Browser", "Enabled")
    target = connection_file(home)
    had_connection = target.exists()

    changes = dict(previous) if previous.get("set_up") else {
        "set_up": True,
        "settings_existed": existed,
        "enabled_before": old_value,
        "wrote_connection": False,
    }
    if (old_value or "").lower() != "true":
        # One safety copy of the person's own settings, ever. Copies made before
        # 0.6.12 have Horizon's name; either one counts (Dec 23).
        if existed and not any((settings.parent / name).exists() for name in KEEPASSXC_BACKUPS):
            shutil.copy2(settings, settings.parent / KEEPASSXC_BACKUPS[0])
        _write_atomic(settings, set_ini_value(text, "Browser", "Enabled", "true"))
    if not connection_ok(home):
        contents = json.dumps(connection_contents(proxy), indent=4) + "\n"
        _write_atomic(target, contents, 0o644)
        if not had_connection:
            changes["wrote_connection"] = True
    _write_atomic(record, json.dumps(changes, indent=2) + "\n")
    return Result(True, "KeePassXC is set up for Brave. Next, add KeePassXC-Browser to Brave.")


def turn_off(home: Path, running: Optional[Callable[[], bool]] = None,
             record: Optional[Path] = None) -> Result:
    """Put back what set_up changed, and nothing else."""
    record = record or record_file()
    changes = _read_record(record)
    if not changes.get("set_up"):
        return Result(False, "Everstead didn't set up autofill, so there is nothing to turn off. "
                             "Nothing was changed.")
    if (running or keepassxc_running)():
        return Result(False, CLOSE_KEEPASSXC)
    settings = keepassxc_settings_file(home)
    try:
        text = settings.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    before = changes.get("enabled_before")
    if (ini_value(text, "Browser", "Enabled") or "").lower() == "true" \
            and (before or "").lower() != "true":
        text = set_ini_value(text, "Browser", "Enabled", before)
        if not changes.get("settings_existed") and text.strip() in ("", "[Browser]"):
            settings.unlink(missing_ok=True)     # Everstead made the file: take it away again
        else:
            _write_atomic(settings, text)
    target = connection_file(home)
    if changes.get("wrote_connection"):
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            data = None
        if isinstance(data, dict) and data.get("name") == HOST_NAME:
            target.unlink(missing_ok=True)
    record.unlink(missing_ok=True)
    return Result(True, "Autofill setup is turned off. KeePassXC's settings are back as they "
                        "were. You can remove KeePassXC-Browser from Brave's Extensions page.")


def was_set_up_by_horizon(record: Optional[Path] = None) -> bool:
    return bool(_read_record(record or record_file()).get("set_up"))


def open_store_page(browser: InstalledBrowser,
                    launch: Optional[Callable[[Sequence[str]], bool]] = None) -> bool:
    """Open KeePassXC-Browser's page in the browser (the user clicks Add)."""
    if not browser.program:
        return False
    argv = [browser.program, STORE_URL]
    if launch is not None:
        return bool(launch(argv))
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    return True
