# SPDX-License-Identifier: GPL-3.0-or-later
"""The Privacy dashboard's facts (Dec 14). Read-only.

- Flatpak apps' file and device access, read from their metadata and
  override files (the same files `flatpak` merges), flagged in plain language
  only for the risky kinds: the whole computer, the whole home folder, all
  devices. Network, sound and display are normal and not flagged.
- Expected access is "Normal for this kind of app" (by its desktop
  categories), so ordinary things don't look alarming.
- Camera and microphone: what's connected, which apps can reach them, and
  what is using them right now (PipeWire).
- A calm overall summary.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence
from horizon import brand

APP_ID = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}$")


@dataclass(frozen=True)
class Flag:
    key: str
    text: str             # what the app can do, in plain language
    normal_for: frozenset   # desktop categories for which this is expected
    kind: str               # how to name those apps


FLAGS = (
    Flag("computer", "Can open all the files on this computer",
         frozenset({"Office", "Graphics", "AudioVideo", "Audio", "Video", "Development",
                    "FileManager", "FileTransfer", "Viewer", "TextEditor", "FileTools"}),
         "apps that open your files"),
    Flag("home", "Can open everything in your home folder",
         frozenset({"Office", "Graphics", "AudioVideo", "Audio", "Video", "Development",
                    "FileManager", "FileTransfer", "Viewer", "TextEditor", "FileTools", "Game"}),
         "apps that open your files"),
    Flag("devices", "Can use all devices directly, including any camera",
         frozenset({"Game", "WebBrowser", "InstantMessaging", "Chat", "VideoConference",
                    "Telephony", "AudioVideo", "Graphics"}),
         "games, browsers, video calls and creative apps"),
)
FLAG_BY_KEY = {flag.key: flag for flag in FLAGS}


@dataclass
class FlatpakPaths:
    home: Path = field(default_factory=Path.home)
    system: Path = Path("/var/lib/flatpak")

    @property
    def user(self) -> Path:
        return self.home / ".local/share/flatpak"

    def installations(self) -> list[Path]:
        return [self.system, self.user]

    def user_override(self, app_id: str) -> Path:
        return self.user / "overrides" / app_id


def _keyfile(path: Path) -> dict[str, list[str]]:
    """The [Context] lists of a flatpak metadata or override file."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read_string(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, configparser.Error):
        return {}
    if not parser.has_section("Context"):
        return {}
    return {key: [v for v in value.split(";") if v] for key, value in parser.items("Context")}


def _merge(base: dict[str, set], layer: dict[str, list[str]]) -> None:
    for key, values in layer.items():
        target = base.setdefault(key, set())
        for value in values:
            name = value.split(":")[0] if key == "filesystems" else value
            if name.startswith("!"):
                target.discard(name[1:])
            else:
                target.add(name)


def effective_access(paths: FlatpakPaths, app_id: str) -> dict[str, set]:
    """An app's filesystems / devices / sockets / shared, with overrides applied."""
    access: dict[str, set] = {}
    for root in paths.installations():
        metadata = root / "app" / app_id / "current" / "active" / "metadata"
        if metadata.is_file():
            _merge(access, _keyfile(metadata))
            break
    for root in paths.installations():
        for name in ("global", app_id):
            override = root / "overrides" / name
            if override.is_file():
                _merge(access, _keyfile(override))
    return access


def _desktop(paths: FlatpakPaths, app_id: str) -> tuple[str, set[str]]:
    for root in paths.installations():
        entry = root / "exports/share/applications" / f"{app_id}.desktop"
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        try:
            parser.read_string(entry.read_text(encoding="utf-8", errors="replace"))
        except (OSError, configparser.Error):
            continue
        if parser.has_section("Desktop Entry"):
            section = parser["Desktop Entry"]
            return (section.get("Name", "").strip(),
                    {c for c in section.get("Categories", "").split(";") if c})
    return "", set()


def installed_apps(paths: FlatpakPaths) -> list[str]:
    found = set()
    for root in paths.installations():
        try:
            for entry in (root / "app").iterdir():
                if APP_ID.match(entry.name) and (entry / "current").exists():
                    found.add(entry.name)
        except OSError:
            continue
    return sorted(found)


def flags_for(access: dict[str, set]) -> list[str]:
    files, devices = access.get("filesystems", set()), access.get("devices", set())
    keys = []
    if "host" in files or "host-os" in files:
        keys.append("computer")
    elif "home" in files or "~" in files or "~/" in files:
        keys.append("home")
    if "all" in devices:
        keys.append("devices")
    return keys


def scan_apps(paths: FlatpakPaths, fine: Iterable[str] = ()) -> list[dict]:
    """Every Flatpak app with its flags. `fine` holds "app/flag" marked as fine."""
    fine = set(fine)
    apps = []
    for app_id in installed_apps(paths):
        access = effective_access(paths, app_id)
        name, categories = _desktop(paths, app_id)
        name = name or app_id.rsplit(".", 1)[-1]
        flags = []
        for key in flags_for(access):
            flag = FLAG_BY_KEY[key]
            normal = bool(categories & flag.normal_for)
            flags.append({
                "key": key, "text": flag.text,
                "normal": normal,
                "normalText": f"Normal for {flag.kind}." if normal else "",
                "fine": f"{app_id}/{key}" in fine,
            })
        apps.append({
            "id": app_id, "name": name, "flags": flags,
            "sound": "pulseaudio" in access.get("sockets", set()),
            "allDevices": "all" in access.get("devices", set()),
            "suggestions": sum(1 for f in flags if not f["normal"] and not f["fine"]),
        })
    return apps


def run_read_only(argv: Sequence[str], timeout: float) -> Optional[tuple[int, str]]:
    """Run a fixed read-only command (absolute path); None if missing or too slow."""
    program = shutil.which(argv[0])
    if program is None:
        return None
    try:
        done = subprocess.run([program, *argv[1:]], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout


# ----------------------------------------------------------------------
# Camera and microphone
# ----------------------------------------------------------------------


@dataclass
class DevicePaths:
    video: Path = Path("/sys/class/video4linux")
    sound_cards: Path = Path("/proc/asound")


def cameras(paths: DevicePaths) -> list[str]:
    names = []
    try:
        entries = sorted(paths.video.iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            if (entry / "index").read_text().strip() not in ("", "0"):
                continue        # one camera has several video nodes; count the first
        except OSError:
            pass
        try:
            name = (entry / "name").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            name = ""
        names.append(name or "Camera")
    return list(dict.fromkeys(names))


def microphones_from_pipewire(pw_dump: str) -> Optional[list[str]]:
    """Microphones really connected, from pw-dump JSON (None if it can't be read).

    A sound card's input only counts when a microphone is plugged into it (or
    built in): its microphone jacks must not say "not available". Line-in jacks
    never count. Inputs without jacks (USB and webcam microphones, Bluetooth
    headsets) count as they are."""
    try:
        objects = json.loads(pw_dump)
    except ValueError:
        return None
    if not isinstance(objects, list):
        return None
    devices = {o.get("id"): o for o in objects
               if isinstance(o, dict) and o.get("type") == "PipeWire:Interface:Device"}
    names: list[str] = []
    for node in objects:
        if not isinstance(node, dict) or node.get("type") != "PipeWire:Interface:Node":
            continue
        props = (node.get("info") or {}).get("props") or {}
        if props.get("media.class") != "Audio/Source" or "device.id" not in props:
            continue
        device = devices.get(props.get("device.id")) or {}
        info = device.get("info") or {}
        routes = [r for r in ((info.get("params") or {}).get("EnumRoute") or [])
                  if isinstance(r, dict) and r.get("direction") == "Input"]
        name = str((info.get("props") or {}).get("device.description")
                   or props.get("node.description") or "Microphone")
        if routes:
            mics = [r for r in routes if "mic" in str(r.get("name", "")).lower()
                    or "headset" in str(r.get("name", "")).lower()]
            plugged = [r for r in mics if r.get("available") != "no"]
            if not plugged:
                continue
            name = f"{plugged[0].get('description') or 'Microphone'} ({name})"
        if name not in names:
            names.append(name)
    return names


def portal_grants(output: str) -> dict[str, list[str]]:
    """App -> ["camera", "microphone", ...] granted in the desktop's permission store
    (`flatpak permissions devices`)."""
    grants: dict[str, list[str]] = {}
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) >= 4 and parts[0] == "devices" and parts[3].strip().startswith("yes"):
            grants.setdefault(parts[2], []).append(parts[1])
    return grants


def in_use(pw_dump: str) -> dict[str, list[str]]:
    """{"camera": [apps], "microphone": [apps]} recording right now, from pw-dump JSON."""
    try:
        objects = json.loads(pw_dump)
    except ValueError:
        return {"camera": [], "microphone": []}
    using = {"camera": [], "microphone": []}
    for item in objects if isinstance(objects, list) else []:
        if not isinstance(item, dict) or item.get("type") != "PipeWire:Interface:Node":
            continue
        props = (item.get("info") or {}).get("props") or {}
        media = props.get("media.class", "")
        if media == "Stream/Input/Audio":
            which = "microphone"
        elif media == "Stream/Input/Video":
            which = "camera"
        else:
            continue
        if (item.get("info") or {}).get("state") not in ("running", None):
            continue
        name = str(props.get("application.name") or props.get("pipewire.access.portal.app_id")
                   or props.get("application.process.binary") or "An app")
        if name not in using[which]:
            using[which].append(name)
    return using


def camera_mic(apps: list[dict], devices: DevicePaths, grants: dict[str, list[str]],
               using: dict[str, list[str]], mics: Optional[list[str]] = None) -> dict:
    """`mics`: from microphones_from_pipewire; None while unknown."""
    names = {app["id"]: app["name"] for app in apps}
    return {
        "cameras": cameras(devices),
        "microphones": mics or [],
        "micsKnown": mics is not None,
        # Flatpak apps that can reach them: direct device access or a desktop permission.
        "cameraApps": sorted({a["name"] for a in apps if a["allDevices"]}
                             | {names.get(i, i) for i, g in grants.items() if "camera" in g}),
        "micApps": sorted({a["name"] for a in apps if a["sound"]}
                          | {names.get(i, i) for i, g in grants.items() if "microphone" in g}),
        "cameraInUse": using.get("camera", []),
        "micInUse": using.get("microphone", []),
        "otherApps": "Apps installed from your system's own software store can use them like any program.",
    }


# ----------------------------------------------------------------------
# The other sections and the overall summary
# ----------------------------------------------------------------------


def shield_section(status: dict) -> dict:
    """Tracker Shield and encrypted DNS, from TrackerShieldService.status."""
    if not status:
        return {"state": "checking", "text": "Checking…", "dns": ""}
    if status.get("foreign"):
        return {"state": "info", "text": "Another blocker was already set up on this PC, so "
                "Everstead leaves it alone.", "dns": "Your lookups go through that blocker."}
    if not status.get("on"):
        return {"state": "suggest", "text": "Off. Turning it on blocks ads and trackers in your "
                "apps and browsers.", "dns": "Your PC's normal lookups (not encrypted)."}
    if not status.get("running") or status.get("fellBack"):
        return {"state": "problem", "text": "On, but not working right now. Your internet still "
                "works; open Tracker Shield to see what's wrong.",
                "dns": "Using your normal lookups for now (not encrypted)."}
    provider = status.get("provider") or "your chosen service"
    dns = f"Encrypted, sent to {provider}."
    if status.get("vpnLinks"):
        # Dec 31: not "are blocked" while the VPN answers lookups too.
        dns += " While your VPN is on, it handles lookups for its connection."
        return {"state": "good", "text": "On. Your VPN also answers lookups, so some ads and "
                "trackers may get through.", "dns": dns}
    return {"state": "good", "text": "On: ads and trackers are blocked in your apps and browsers.", "dns": dns}


def vault_section(screen: str) -> dict:
    vault = {"unlocked": "Unlocked (it locks itself when you're away).",
             "locked": "Set up and locked.",
             "missing": "Its file is missing: open Passwords to see what to do.",
             "setup": "Not set up yet. It's optional."}.get(screen, "Checking…")
    return {"state": "problem" if screen == "missing" else "info", "text": vault}


def summary(shield: dict, vault: dict, apps: list[dict],
            files: Sequence[dict] = ()) -> dict:
    """Calm: red only when something is really off; otherwise a count of suggestions."""
    problems = [s for s in (shield, vault) if s.get("state") == "problem"]
    suggestions = sum(app["suggestions"] for app in apps)
    suggestions += sum(1 for f in files if not f.get("fine"))
    suggestions += 1 if shield.get("state") == "suggest" else 0
    if problems:
        return {"state": "problem", "count": suggestions,
                "text": "Something needs a look: " + problems[0]["text"]}
    if suggestions:
        return {"state": "suggest", "count": suggestions,
                "text": f"Looking fine. {suggestions} thing{'s' if suggestions != 1 else ''} "
                        "worth a look, if you like."}
    return {"state": "good", "count": 0, "text": "Looking good. Nothing needs your attention."}


# ----------------------------------------------------------------------
# Possible password files (Dec 14). NAMES ONLY: never opened or read.
# ----------------------------------------------------------------------

PASSWORD_FOLDERS = ("Documents", "Desktop", "Downloads")
PASSWORD_DEPTH = 2          # the folder itself and one level of subfolders
PASSWORD_WORDS = re.compile(r"passwor[dt]|passwd|\blogins?\b")
MANAGER_WORDS = re.compile(r"bitwarden|keepass|lastpass|1password|dashlane|nordpass|"
                           r"roboform|chrome|brave|firefox|edge|google")
# Encrypted formats are fine where they are: never flagged.
ENCRYPTED = {".kdbx", ".kdb", ".gpg", ".pgp", ".age", ".asc", ".aes", ".enc", ".7z", ".zip"}
TEXT_LIKE = {"", ".csv", ".txt", ".json", ".xml", ".1pux", ".1pif", ".xls", ".xlsx", ".ods",
             ".doc", ".docx", ".odt", ".rtf", ".md", ".html", ".htm"}


def looks_like_password_file(name: str) -> bool:
    """By its name alone."""
    lower = name.lower()
    suffix = Path(lower).suffix if "." in lower.lstrip(".") else ""
    if lower.startswith(".") or suffix in ENCRYPTED or suffix not in TEXT_LIKE:
        return False
    if PASSWORD_WORDS.search(lower):
        return True
    # A password manager's or browser's export: "bitwarden_export_2026.json", "lastpass.csv".
    if MANAGER_WORDS.search(lower) and ("export" in lower or suffix in (".csv", ".1pux", ".1pif")):
        return True
    return False


def password_files(home: Path, fine: Iterable[str] = ()) -> list[dict]:
    """Possible password files in Documents, Desktop and Downloads. Links are never followed."""
    fine = set(fine)
    found = []
    for folder_name in PASSWORD_FOLDERS:
        top = Path(home) / folder_name
        todo = [(top, 1)]
        while todo:
            folder, depth = todo.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in sorted(entries, key=lambda e: e.name):
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < PASSWORD_DEPTH and not entry.name.startswith("."):
                            todo.append((Path(entry.path), depth + 1))
                    elif entry.is_file(follow_symlinks=False) and looks_like_password_file(entry.name):
                        found.append({"path": entry.path, "name": entry.name,
                                      "folder": str(Path(entry.path).parent.relative_to(home)),
                                      "fine": f"file:{entry.path}" in fine})
                except (OSError, ValueError):
                    continue
    return found


# ----------------------------------------------------------------------
# "Mark as fine" (an Everstead setting, not a system change)
# ----------------------------------------------------------------------


def settings_file(home: Path) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path(home) / ".config")
    return brand.pick(Path(base)) / "privacy.json"


def load_fine(path: Path) -> list[str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    values = data.get("fine", []) if isinstance(data, dict) else []
    return [v for v in values if isinstance(v, str) and "/" in v]


def save_fine(path: Path, fine: Iterable[str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"fine": sorted(set(fine))}, indent=2) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------
# Where the Privacy page keeps its requests (used by the local actions)
# ----------------------------------------------------------------------


@dataclass
class ChangePaths:
    home: Path = field(default_factory=Path.home)

    @property
    def folder(self) -> Path:
        base = os.environ.get("XDG_DATA_HOME") or str(self.home / ".local/share")
        return brand.pick(Path(base)) / "privacy"

    @property
    def trash_request(self) -> Path:
        return self.folder / "trash-request.json"


# ----------------------------------------------------------------------
# "What Everstead itself can see" (0.6.49 beta feedback). Each line was checked
# against the code; tests/test_privacy_self.py keeps the internet list complete
# (every action marked uses_internet is named in "actions" here).
# ----------------------------------------------------------------------

SELF_INTRO = ("Everstead runs on this PC and only reads what it needs to help you. Everything it reads "
              "stays on this PC: it has no account, sends no usage data and uploads nothing.")

SELF_READS = (
    ("Health", "How full your drives are, memory, processor load and temperatures, battery, drive health, "
               "waiting updates, background services, restore point settings and your connection's state, "
               "to tell you how your PC is doing."),
    ("Recent problems", "Error messages from the last 24 hours in your system's own logs, to explain what "
                        "went wrong."),
    ("Apps", "Which apps are installed and which are running, for Applications, closing a frozen app and "
             "fixing an app that won't open."),
    ("My Files", "Your home folder and USB drives, only while you have them open in My Files."),
    ("Privacy", "Which apps can reach your files, camera and microphone, and the names (never the contents) "
                "of files in Documents, Desktop and Downloads that look like password lists."),
    ("Passwords", "Your vault, a file encrypted on this PC. Only your password or your Recovery Key opens it."),
    ("Home", "What you type is answered on this PC. Questions Everstead didn't understand are kept only if "
             "you turn that on in Settings, with personal details replaced."),
)

SELF_STAYS = ("Its list of changes (Health → What Everstead changed) and its settings are kept in your home "
              "folder. Nothing is sent anywhere unless you click something below.")

# What uses the internet: only after you click something that says so.
SELF_INTERNET = (
    {"text": "Checking for updates and installing them or the recommended drivers, from your system's own "
             "software sources.",
     "actions": ("refresh_software_lists", "install_recommended_drivers")},
    {"text": "Installing apps from your system's software or Flathub, adding Flathub, and refreshing the "
             "list of apps you can install.",
     "actions": ()},
    {"text": "Firmware: \u201cCheck online for firmware updates\u201d asks fwupd.org for the latest list.",
     "actions": ()},
    {"text": "Tracker Shield: turning it on installs a small blocker and downloads a blocklist from GitHub "
             "(so does updating the list). While it's on, website lookups go encrypted to the provider you "
             "chose, and if websites seem to stop loading it looks up example.com once to check.",
     "actions": ("turn_on_tracker_shield", "update_tracker_blocklist")},
    {"text": "\u201cSearch the web\u201d and \u201cLook up\u201d for a word open your web browser at the "
             "search site or at Wiktionary.",
     "actions": ()},
    {"text": "Links to websites, such as KeePassXC-Browser or Everstead's website, open in your web browser.",
     "actions": ("open_autofill_extension_page",)},
)


def self_view() -> dict:
    """For the Privacy page: what Everstead itself reads and what uses the internet."""
    return {"intro": SELF_INTRO,
            "reads": [{"title": t, "text": x} for t, x in SELF_READS],
            "stays": SELF_STAYS,
            "internet": [entry["text"] for entry in SELF_INTERNET]}
