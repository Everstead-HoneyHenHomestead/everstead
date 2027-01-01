# SPDX-License-Identifier: GPL-3.0-or-later
"""Bottles: runs Windows programs, each in its own separate space ("bottle").

Everstead uses the Bottles Flatpak (com.usebottles.bottles, from Flathub) and
never the system's own Wine (docs/design/WINDOWS_PROGRAMS.md, decision 1a).
Everything specific to Bottles lives here:

- whether it's installed, and which folders its Flatpak sandbox can see
  (read from `flatpak info`; Everstead never widens its permissions);
- which bottles exist, read from Bottles' own files (bottle.yml) without
  running anything;
- the two `bottles-cli` commands Everstead uses, as argument lists only:
  `new` (one bottle per program, the "application" environment) and
  `run -e <file>`. Bottle names are checked against a strict pattern, so a
  name can never be read as an option or contain anything unexpected.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

APP_ID = "com.usebottles.bottles"
QUICK = 15                  # seconds for flatpak info
CREATE_TIMEOUT = 15 * 60    # making a bottle can download Windows parts the first time

# A bottle name Everstead will pass to bottles-cli: starts with a letter or
# digit (never "-"), then letters, digits, spaces and a few safe marks.
BOTTLE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 +._()&-]{0,39}$")

# Flatpak's names for the user's folders -> the key in user-dirs.dirs.
XDG_DIRS = {
    "xdg-desktop": "XDG_DESKTOP_DIR",
    "xdg-documents": "XDG_DOCUMENTS_DIR",
    "xdg-download": "XDG_DOWNLOAD_DIR",
    "xdg-music": "XDG_MUSIC_DIR",
    "xdg-pictures": "XDG_PICTURES_DIR",
    "xdg-public-share": "XDG_PUBLICSHARE_DIR",
    "xdg-templates": "XDG_TEMPLATES_DIR",
    "xdg-videos": "XDG_VIDEOS_DIR",
}
XDG_DEFAULTS = {
    "XDG_DESKTOP_DIR": "Desktop", "XDG_DOCUMENTS_DIR": "Documents", "XDG_DOWNLOAD_DIR": "Downloads",
    "XDG_MUSIC_DIR": "Music", "XDG_PICTURES_DIR": "Pictures", "XDG_PUBLICSHARE_DIR": "Public",
    "XDG_TEMPLATES_DIR": "Templates", "XDG_VIDEOS_DIR": "Videos",
}
# Where the user's own drives are mounted (seen by "host").
MOUNT_FOLDERS = ("/media", "/run/media", "/mnt")


class BottlesError(Exception):
    """Something about Bottles didn't work. The message is plain language."""


def valid_bottle_name(name: str) -> bool:
    return isinstance(name, str) and bool(BOTTLE_NAME.match(name)) and name == name.strip()


def app_folder(home: Path) -> Path:
    """Bottles' own folder inside the user's home (its sandbox can always see it)."""
    return Path(home) / ".var" / "app" / APP_ID


def bottles_folder(home: Path) -> Path:
    """Where Bottles keeps its bottles (Paths.bottles in Bottles' own code)."""
    return app_folder(home) / "data" / "bottles" / "bottles"


def runners_folder(home: Path) -> Path:
    return app_folder(home) / "data" / "bottles" / "runners"


def inbox_folder(home: Path) -> Path:
    """Where Everstead copies a program that Bottles can't otherwise reach."""
    return app_folder(home) / "data" / "Windows programs from Everstead"


# ----------------------------------------------------------------------
# Which folders the Bottles sandbox can see
# ----------------------------------------------------------------------


def user_dirs(home: Path, config_home: Path | None = None) -> dict[str, Path]:
    """The user's folders (Downloads, Documents, ...) from user-dirs.dirs."""
    home = Path(home)
    config_home = Path(config_home or os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    try:
        text = (config_home / "user-dirs.dirs").read_text(errors="replace")
    except OSError:
        text = ""
    folders = {key: home / name for key, name in XDG_DEFAULTS.items()}
    for key, value in re.findall(r'^(XDG_[A-Z]+_DIR)="([^"]*)"', text, re.MULTILINE):
        value = value.replace("$HOME", str(home))
        if value.startswith("/"):
            folders[key] = Path(value)
    return folders


def parse_permissions(text: str) -> list[str]:
    """`flatpak info --show-permissions` -> its filesystems= entries."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("filesystems="):
            return [item for item in line.split("=", 1)[1].split(";") if item]
    return []


def reachable_folders(filesystems: Iterable[str], home: Path,
                      folders: dict[str, Path] | None = None,
                      own_folder: Path | None = None) -> list[Path]:
    """The folders a Flatpak's sandbox can see, from its filesystems= entries.

    The app's own folder (Bottles' unless `own_folder` says otherwise) is
    always included. "!" entries take a folder away.
    """
    home = Path(home)
    folders = folders if folders is not None else user_dirs(home)
    allowed: list[Path] = [Path(own_folder) if own_folder else app_folder(home)]
    removed: list[Path] = []
    for raw in filesystems:
        entry = raw.strip()
        negate = entry.startswith("!")
        entry = entry.lstrip("!").split(":", 1)[0]
        paths: list[Path] = []
        if entry in ("host", "host-os"):
            paths = [home] + [Path(m) for m in MOUNT_FOLDERS] if entry == "host" else []
        elif entry == "home":
            paths = [home]
        elif entry.split("/", 1)[0] in XDG_DIRS:
            base, _, rest = entry.partition("/")
            target = folders.get(XDG_DIRS[base])
            if target is not None:
                paths = [target / rest if rest else target]
        elif entry.startswith(("xdg-data", "xdg-config", "xdg-cache")):
            base, _, rest = entry.partition("/")
            root = {"xdg-data": home / ".local" / "share", "xdg-config": home / ".config",
                    "xdg-cache": home / ".cache"}[base]
            paths = [root / rest if rest else root]
        elif entry.startswith("~/"):
            paths = [home / entry[2:]]
        elif entry.startswith("/"):
            paths = [Path(entry)]
        (removed if negate else allowed).extend(paths)
    return [path for path in allowed if path not in removed]


def _inside(path: Path, folder: Path) -> bool:
    try:
        Path(path).relative_to(folder)
        return True
    except ValueError:
        return False


def can_reach(file_path: Path, reachable: Sequence[Path]) -> bool:
    """Whether Bottles can see this file's folder."""
    try:
        real = Path(file_path).resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    for folder in reachable:
        try:
            folder_real = Path(folder).resolve(strict=False)
        except (OSError, RuntimeError):
            continue
        if _inside(real, folder_real):
            return True
    return False


# ----------------------------------------------------------------------
# Bottles' own files (read only)
# ----------------------------------------------------------------------


def bottle_names(home: Path) -> set[str]:
    """The names of the bottles that exist, from each bottle's bottle.yml."""
    names: set[str] = set()
    try:
        entries = list(os.scandir(bottles_folder(home)))
    except OSError:
        return names
    for entry in entries[:500]:
        try:
            with open(os.path.join(entry.path, "bottle.yml"), encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    match = re.match(r"^Name:\s*(.*?)\s*$", line)
                    if match:
                        name = match.group(1)
                        if len(name) >= 2 and name[0] == name[-1] and name[0] in "'\"":
                            name = name[1:-1]
                        names.add(name)
                        break
        except OSError:
            continue
    return names


def has_runner(home: Path) -> bool:
    """Whether Bottles already has its Windows parts (a "runner")."""
    try:
        return any(os.scandir(runners_folder(home)))
    except OSError:
        return False


# ----------------------------------------------------------------------
# flatpak and bottles-cli
# ----------------------------------------------------------------------


@dataclass
class BottlesSetup:
    """How Bottles is set up on this computer."""

    installed: bool = False
    installation: str = ""                       # "user" or "system"
    reachable: list[Path] = field(default_factory=list)
    bottles: set[str] = field(default_factory=set)
    runner: bool = False                         # its Windows parts are already there
    problem: str = ""                            # why Everstead couldn't tell, if it couldn't


@dataclass
class BottlesSystem:
    """Talks to flatpak and bottles-cli. Tests replace `run`, `which` and `launch`."""

    home: Path = field(default_factory=Path.home)
    which: Callable[[str], "str | None"] = shutil.which
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run
    launch: Callable[[Sequence[str]], bool] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.launch is None:
            self.launch = _launch_detached

    def _flatpak(self) -> str:
        flatpak = self.which("flatpak")
        if not flatpak:
            raise BottlesError("Flatpak isn't installed on this computer, so Bottles can't be used.")
        return flatpak

    def _output(self, argv: Sequence[str], timeout: int) -> subprocess.CompletedProcess:
        try:
            return self.run(list(argv), capture_output=True, text=True, timeout=timeout,
                            stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise BottlesError("Bottles took too long to answer.")
        except OSError:
            raise BottlesError("Everstead couldn't start Flatpak.")

    def setup(self) -> BottlesSetup:
        """Is Bottles installed, what can it see, which bottles exist. Never raises."""
        try:
            flatpak = self._flatpak()
            info = self._output([flatpak, "info", APP_ID], QUICK)
            if info.returncode != 0:
                return BottlesSetup(installed=False)
            match = re.search(r"^\s*Installation:\s*(\S+)", info.stdout or "", re.MULTILINE)
            installation = match.group(1) if match else ""
            permissions = self._output([flatpak, "info", "--show-permissions", APP_ID], QUICK)
            filesystems = parse_permissions(permissions.stdout if permissions.returncode == 0 else "")
        except BottlesError as error:
            return BottlesSetup(installed=False, problem=str(error))
        return BottlesSetup(
            installed=True,
            installation=installation,
            reachable=reachable_folders(filesystems, self.home),
            bottles=bottle_names(self.home),
            runner=has_runner(self.home),
        )

    def new_argv(self, name: str) -> list[str]:
        if not valid_bottle_name(name):
            raise BottlesError("That isn't a name Everstead can give a bottle.")
        return [self._flatpak(), "run", "--command=bottles-cli", APP_ID,
                "new", "--bottle-name", name, "--environment", "application"]

    def run_argv(self, name: str, program: Path) -> list[str]:
        if not valid_bottle_name(name):
            raise BottlesError("That isn't a name Everstead can give a bottle.")
        program = Path(program)
        if not program.is_absolute():
            raise BottlesError("Everstead needs the program's full location.")
        return [self._flatpak(), "run", "--command=bottles-cli", APP_ID,
                "run", "-b", name, "-e", str(program)]

    def create(self, name: str) -> None:
        """Make a new bottle and wait for it (it can take a few minutes)."""
        result = self._output(self.new_argv(name), CREATE_TIMEOUT)
        if name not in bottle_names(self.home):
            detail = ((result.stderr or "") + (result.stdout or "")).strip().splitlines()
            raise BottlesError(
                "Bottles couldn't make the separate space for this program."
                + (f" It said: {detail[-1][:200]}" if detail else "")
            )

    def start(self, name: str, program: Path) -> None:
        """Start the program in its bottle and return at once (it keeps running)."""
        if not self.launch(self.run_argv(name, program)):
            raise BottlesError("Bottles couldn't be started.")


def _launch_detached(argv: Sequence[str]) -> bool:
    try:
        process = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    import threading

    threading.Thread(target=process.wait, name="bottles-wait", daemon=True).start()
    return True
