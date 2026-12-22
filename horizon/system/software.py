# SPDX-License-Identifier: GPL-3.0-or-later
"""Software catalogs and package tools, the parts that differ between distros
(CLAUDE.md principle 6). Used by Install apps (docs/design/INSTALL_APPS.md).

- Searching: `appstreamcli` reads the AppStream catalogs already on the PC
  (apt's, in /var/lib/swcatalog, and each Flatpak remote's). Nothing is sent
  to any server.
- Flatpak: which remotes are Flathub (found by address, since distros name
  them differently), which apps Flathub has (from Flatpak's cached list, no
  internet), which apps are installed, and the install/uninstall commands.
- Snap: only removing apps that are already installed.
- apt: only "is this package installed?" (read from the status file). Installing with apt
  is step I2, through PackageKit.

Every command is an argument list with an absolute program path, a time
limit, and "--" before anything that came from a catalog or the user.
"""

from __future__ import annotations

import configparser
import http.client
import json
import re
import shutil
import socket
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

# Flathub, whatever a distro calls its remote.
FLATHUB_HOST = "dl.flathub.org"
# Added for the user (with approval) when they have no Flathub remote of their own.
FLATHUB_REPO_FILE = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATHUB_USER_REMOTE = "flathub"

# Where catalog icons are kept (apt's, then Flatpak's), newest layout first.
APT_ICON_FOLDERS = ("/var/lib/swcatalog/icons", "/var/lib/app-info/icons", "/usr/share/swcatalog/icons",
                    "/usr/share/app-info/icons")
FLATPAK_FOLDERS = {
    "system": Path("/var/lib/flatpak"),
    "user": Path.home() / ".local/share/flatpak",
}

QUICK = 20           # seconds: reading local lists
NETWORK = 60         # seconds: one small download (an app's permissions, catalog refresh)
INSTALL = 3600       # seconds: downloading and installing an app

# What Everstead accepts as an app id, package or snap name, or Flatpak ref.
APP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,254}$")
PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]{0,127}$")
SNAP_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FLATPAK_REF = re.compile(r"^app/[A-Za-z0-9._-]+/[A-Za-z0-9_]+/[A-Za-z0-9._-]+$")
REMOTE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class ToolError(Exception):
    """A tool is missing, timed out or failed. The message is plain English."""


@dataclass
class Tools:
    """Runs the package tools. Tests replace `run` and `which`."""

    which: Callable[[str], str | None] = shutil.which
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run

    def program(self, name: str) -> str:
        path = self.which(name)
        if not path:
            raise ToolError(MISSING.get(name, f"This computer doesn't have {name}."))
        return path

    def has(self, name: str) -> bool:
        return bool(self.which(name))

    def output(self, argv: Sequence[str], timeout: int, ok_codes: Iterable[int] = (0,)) -> str:
        try:
            result = self.run(list(argv), capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ToolError("That took too long, so Everstead stopped waiting.")
        except OSError:
            raise ToolError("Everstead couldn't start the software tool.")
        if result.returncode not in tuple(ok_codes):
            raise ToolError(_last_line(result.stderr) or "The software tool reported a problem.")
        return result.stdout


MISSING = {
    "appstreamcli": "This computer can't search for apps yet: it needs the free “appstream” package.",
    "flatpak": "Flatpak isn't installed on this computer, so Flathub apps can't be installed.",
    "snap": "Snap isn't installed on this computer.",
}

# The free package that brings each tool back ("Install missing tools").
MISSING_PACKAGE = {"appstreamcli": "appstream", "flatpak": "flatpak"}


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    line = lines[-1] if lines else ""
    return line.removeprefix("error: ").removeprefix("Error: ")


def _words(text: str) -> list[str]:
    """Search words, without anything a tool could read as an option."""
    words = re.findall(r"[\w+.#]+", text or "", flags=re.UNICODE)
    return [word for word in words if not word.startswith("-")][:8]


# ----------------------------------------------------------------------
# AppStream (searching and details, all local)
# ----------------------------------------------------------------------

APT = "apt"
FLATPAK = "flatpak"
SNAP = "snap"


@dataclass
class Entry:
    """One app from one catalog, as appstreamcli lists it."""

    id: str
    kind: str = ""                  # desktop-application, console-application, addon, ...
    origin: str = ""                # APT or FLATPAK
    name: str = ""
    summary: str = ""
    package: str = ""               # apt package name
    bundle: str = ""                # Flatpak ref: app/<id>/<arch>/<branch>
    icon: str = ""                  # cached icon file name
    homepage: str = ""
    developer: str = ""


def search_argv(tools: Tools, text: str) -> list[str] | None:
    words = _words(text)
    if not words:
        return None
    return [tools.program("appstreamcli"), "search", "--details", "--", *words]


def parse_search(text: str) -> list[Entry]:
    """appstreamcli search --details output -> entries (apt and Flatpak only)."""
    entries: list[Entry] = []
    for block in re.split(r"^---\s*$", text or "", flags=re.MULTILINE):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            match = re.match(r"^([A-Z][A-Za-z ]+):\s?(.*)$", line)
            if match:
                fields[match.group(1)] = match.group(2).strip()
        head = re.match(r"^(\S+)\s+\[([a-z-]+)\]$", fields.get("Identifier", ""))
        if not head:
            continue
        internal = fields.get("Internal ID", "")
        if internal.startswith("system/package/"):
            origin = APT
        elif internal.startswith(("system/flatpak/", "user/flatpak/")):
            origin = FLATPAK
        else:
            continue                    # installed apps' own files, web apps, ...
        bundle = fields.get("Bundle", "").removeprefix("flatpak:")
        entries.append(Entry(
            id=head.group(1), kind=head.group(2), origin=origin,
            name=fields.get("Name", ""), summary=fields.get("Summary", ""),
            package=fields.get("Package", ""), bundle=bundle,
            icon=fields.get("Icon", ""), homepage=fields.get("Homepage", ""),
            developer=fields.get("Developer", ""),
        ))
    return entries


def dump_argv(tools: Tools, app_id: str) -> list[str]:
    if not APP_ID.match(app_id or ""):
        raise ToolError("That isn't an app Everstead knows.")
    return [tools.program("appstreamcli"), "dump", "--", app_id]


@dataclass
class Component:
    """One catalog's full entry for an app (from appstreamcli dump)."""

    id: str
    kind: str = ""
    origin: str = ""                # APT or FLATPAK
    name: str = ""
    summary: str = ""
    description: list[str] = field(default_factory=list)   # paragraphs and list items
    developer: str = ""
    license: str = ""
    categories: list[str] = field(default_factory=list)
    package: str = ""
    bundle: str = ""
    homepage: str = ""
    icon: str = ""
    verified: bool = False          # Flathub verified the developer
    launchable: str = ""            # desktop file id


def _text(element: ET.Element | None) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def parse_dump(text: str) -> list[Component]:
    """appstreamcli dump output (one XML document per catalog) -> components."""
    components = []
    for chunk in re.split(r"(?=<\?xml)", text or ""):
        if "<component" not in chunk:
            continue
        try:
            root = ET.fromstring(chunk.strip().encode("utf-8"))
        except ET.ParseError:
            continue
        for node in ([root] if root.tag == "component" else root.findall("component")):
            components.append(_component(node))
    return components


def _component(node: ET.Element) -> Component:
    # Untranslated text only (no xml:lang attribute).
    def plain(tag: str) -> ET.Element | None:
        for child in node.findall(tag):
            if not any(key.endswith("lang") for key in child.attrib):
                return child
        return None

    description: list[str] = []
    desc = plain("description")
    if desc is not None:
        for part in desc:
            if any(key.endswith("lang") for key in part.attrib):
                continue
            if part.tag == "p":
                description.append(_text(part))
            elif part.tag in ("ul", "ol"):
                description += ["• " + _text(item) for item in part.findall("li")
                                if not any(key.endswith("lang") for key in item.attrib)]
    bundle = ""
    for item in node.findall("bundle"):
        if item.get("type") == "flatpak":
            bundle = (item.text or "").strip()
    custom = {value.get("key"): (value.text or "").strip()
              for value in node.findall("custom/value")}
    developer = _text(plain("developer/name")) or _text(plain("developer_name"))
    icon = ""
    for item in node.findall("icon"):
        if item.get("type") == "cached" and not icon:
            icon = (item.text or "").strip()
    launch = node.find("launchable[@type='desktop-id']")
    return Component(
        id=_text(node.find("id")),
        kind=node.get("type", ""),
        origin=FLATPAK if bundle else APT,
        name=_text(plain("name")),
        summary=_text(plain("summary")),
        description=[line for line in description if line.strip("• ")],
        developer=developer,
        license=_text(node.find("project_license")),
        categories=[_text(item) for item in node.findall("categories/category")],
        package=_text(node.find("pkgname")),
        bundle=bundle,
        homepage=_text(node.find("url[@type='homepage']")),
        icon=icon,
        verified=custom.get("flathub::verification::verified") == "true",
        launchable=_text(launch),
    )


def icon_file(name: str, origin: str, flathub_folders: Sequence[Path] = (),
              apt_folders: Sequence[str] = APT_ICON_FOLDERS) -> str:
    """The catalog's cached icon for an app, if it's on the PC ("" if not)."""
    if not name or "/" in name or name.startswith("."):
        return ""
    candidates: list[Path] = []
    if origin == FLATPAK:
        for folder in flathub_folders:
            candidates += [folder / "icons" / size / name for size in ("128x128", "64x64")]
    else:
        for base in apt_folders:
            root = Path(base)
            try:
                origins = sorted(root.iterdir())
            except OSError:
                continue
            for catalog in origins:
                candidates += [catalog / size / name for size in ("128x128", "64x64", "48x48")]
    for path in candidates:
        if path.is_file():
            return str(path)
    return ""


# ----------------------------------------------------------------------
# Flatpak
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Remote:
    name: str
    installation: str               # "system" or "user"
    url: str

    @property
    def flathub(self) -> bool:
        return FLATHUB_HOST in self.url


def remotes(tools: Tools) -> list[Remote]:
    """Every Flatpak remote, system-wide and the user's own."""
    if not tools.has("flatpak"):
        return []
    found = []
    for installation in ("system", "user"):
        try:
            text = tools.output([tools.program("flatpak"), "remotes", f"--{installation}",
                                 "--columns=name,url"], QUICK)
        except ToolError:
            continue
        found += [Remote(name, installation, url) for name, url in _columns(text, 2)
                  if REMOTE_NAME.match(name)]
    return found


def _columns(text: str, count: int) -> list[list[str]]:
    rows = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split("\t")]
        if len(parts) >= count and parts[0]:
            rows.append(parts[:count])
    return rows


def remote_apps(tools: Tools, remote: Remote) -> dict[str, str]:
    """{app id: download size} for a remote, from Flatpak's cached list (no internet)."""
    try:
        text = tools.output([tools.program("flatpak"), "remote-ls", f"--{remote.installation}",
                             "--cached", "--app", "--columns=application,download-size",
                             remote.name], QUICK)
    except ToolError:
        return {}
    return {app_id: size for app_id, size in _columns(text, 2)}


def installed_flatpaks(tools: Tools) -> dict[str, str]:
    """{app id: "system" or "user"} for installed Flatpak apps (the user's own win)."""
    if not tools.has("flatpak"):
        return {}
    try:
        text = tools.output([tools.program("flatpak"), "list", "--app",
                             "--columns=application,installation"], QUICK)
    except ToolError:
        return {}
    installed: dict[str, str] = {}
    for app_id, installation in _columns(text, 2):
        if installation in ("system", "user") and installed.get(app_id) != "user":
            installed[app_id] = installation
    return installed


def metadata_argv(tools: Tools, remote: Remote, ref: str) -> list[str]:
    """Fetch an app's permissions from its remote. USES THE INTERNET."""
    if not FLATPAK_REF.match(ref or ""):
        raise ToolError("That isn't an app Everstead knows.")
    return [tools.program("flatpak"), "remote-info", f"--{remote.installation}",
            "--show-metadata", "--", remote.name, ref]


def installed_permissions_argv(tools: Tools, app_id: str, installation: str) -> list[str]:
    if not APP_ID.match(app_id or "") or installation not in ("system", "user"):
        raise ToolError("That isn't an app Everstead knows.")
    return [tools.program("flatpak"), "info", f"--{installation}", "--show-permissions",
            "--", app_id]


def add_flathub_argv(tools: Tools) -> list[str]:
    """Add Flathub for this user only (no password). USES THE INTERNET."""
    return [tools.program("flatpak"), "remote-add", "--user", "--if-not-exists",
            FLATHUB_USER_REMOTE, FLATHUB_REPO_FILE]


def install_argv(tools: Tools, remote_name: str, ref: str) -> list[str]:
    """Install for this user only (decision 3a). USES THE INTERNET."""
    if not FLATPAK_REF.match(ref or "") or not REMOTE_NAME.match(remote_name or ""):
        raise ToolError("That isn't an app Everstead knows.")
    return [tools.program("flatpak"), "install", "--user", "--noninteractive", "-y",
            "--", remote_name, ref]


def uninstall_flatpak_argv(tools: Tools, app_id: str, installation: str,
                           delete_data: bool) -> list[str]:
    """Remove a Flatpak app. A system-wide app asks for a password (Flatpak's own window)."""
    if not APP_ID.match(app_id or "") or installation not in ("system", "user"):
        raise ToolError("That isn't an app Everstead knows.")
    argv = [tools.program("flatpak"), "uninstall", f"--{installation}", "-y"]
    if installation == "user":
        argv.append("--noninteractive")
    if delete_data:
        argv.append("--delete-data")
    return argv + ["--", app_id]


def remove_snap_argv(tools: Tools, name: str, delete_data: bool) -> list[str]:
    """The `snap remove` command, shown on the approval card as what will run.
    (Everstead asks snapd directly, see snapd_remove, which does the same.)

    Without --purge, snapd keeps a snapshot of the app's data."""
    if not SNAP_NAME.match(name or ""):
        raise ToolError("That isn't an app Everstead knows.")
    argv = [tools.program("snap"), "remove"]
    if delete_data:
        argv.append("--purge")
    return argv + ["--", name]


# snapd's own local socket: `snap remove` refuses to ask for a password
# when it isn't run in a terminal, so Everstead asks snapd directly and lets
# it show the system's normal password window (X-Allow-Interaction).
SNAPD_SOCKET = "/run/snapd.socket"


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def _snapd(method: str, path: str, body: dict | None, socket_path: str, timeout: float,
           connect=None) -> dict:
    connection = (connect or _UnixConnection)(socket_path, timeout)
    try:
        headers = {"X-Allow-Interaction": "true"}
        data = None
        if body is not None:
            data = json.dumps(body)
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=data, headers=headers)
        reply = connection.getresponse()
        return json.loads(reply.read().decode("utf-8") or "{}")
    except (OSError, ValueError, http.client.HTTPException):
        raise ToolError("Everstead couldn't reach the Snap service on this computer.")
    finally:
        connection.close()


def snapd_remove(name: str, delete_data: bool, socket_path: str = SNAPD_SOCKET,
                 timeout: float = INSTALL, connect=None, sleep=time.sleep,
                 clock=time.monotonic) -> None:
    """Remove a Snap through snapd (it asks for a password in its own window).

    Without delete_data ("purge"), snapd keeps a snapshot of the app's data.
    Raises ToolError (message "Cancelled" if the password window was closed).
    """
    if not SNAP_NAME.match(name or ""):
        raise ToolError("That isn't an app Everstead knows.")
    reply = _snapd("POST", f"/v2/snaps/{name}", {"action": "remove", "purge": bool(delete_data)},
                   socket_path, timeout, connect)
    if reply.get("type") == "error":
        result = reply.get("result") or {}
        if result.get("kind") in ("auth-cancelled", "login-required") or reply.get("status-code") in (401, 403):
            raise ToolError("Cancelled")
        raise ToolError(str(result.get("message") or "The Snap service refused."))
    change = str(reply.get("change", ""))
    if not change.isdigit():
        raise ToolError("The Snap service gave an answer Everstead couldn't read.")
    deadline = clock() + timeout
    while clock() < deadline:
        status = _snapd("GET", f"/v2/changes/{change}", None, socket_path, 30, connect)
        result = status.get("result") or {}
        if result.get("ready"):
            if result.get("status") != "Done":
                raise ToolError(str(result.get("err") or "The Snap service couldn't remove it."))
            return
        sleep(1.0)
    raise ToolError("That took too long, so Everstead stopped waiting.")


def snap_available(socket_path: str = SNAPD_SOCKET) -> bool:
    return Path(socket_path).exists()


def refresh_catalog_argv(tools: Tools, remote: Remote) -> list[str]:
    """Download a remote's newest app list. USES THE INTERNET."""
    return [tools.program("flatpak"), "update", "--appstream", f"--{remote.installation}",
            "--noninteractive", "--", remote.name]


def appstream_folder(remote: Remote, arch: str = "x86_64") -> Path:
    return FLATPAK_FOLDERS[remote.installation] / "appstream" / remote.name / arch / "active"


def default_arch(tools: Tools) -> str:
    try:
        return tools.output([tools.program("flatpak"), "--default-arch"], QUICK).strip() or "x86_64"
    except ToolError:
        return "x86_64"


# Flatpak prints "Installing 1/2… ████  45%  3.2 MB/s"
PROGRESS = re.compile(r"(\d{1,3})%")


def progress_of(line: str) -> int | None:
    found = PROGRESS.findall(line or "")
    if not found:
        return None
    value = int(found[-1])
    return value if 0 <= value <= 100 else None


# ----------------------------------------------------------------------
# Flatpak permissions (an app's metadata, as an INI file)
# ----------------------------------------------------------------------


def parse_metadata(text: str) -> dict[str, Any]:
    """{"shared", "sockets", "devices", "filesystems", "session", "system"} from metadata."""
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=False)
    parser.optionxform = str
    try:
        parser.read_string(text or "")
    except configparser.Error:
        return {}

    def items(section: str, key: str) -> list[str]:
        if not parser.has_option(section, key):
            return []
        return [part for part in parser.get(section, key).split(";") if part]

    def policy(section: str) -> dict[str, str]:
        return dict(parser.items(section)) if parser.has_section(section) else {}

    return {
        "shared": items("Context", "shared"),
        "sockets": items("Context", "sockets"),
        "devices": items("Context", "devices"),
        "filesystems": items("Context", "filesystems"),
        "session": policy("Session Bus Policy"),
        "system": policy("System Bus Policy"),
    }


# ----------------------------------------------------------------------
# apt (only asking what's installed) and the default browser
# ----------------------------------------------------------------------


def installed_packages(packages: Iterable[str], read=None) -> set[str]:
    """Which apt packages are installed, read from the package database's
    status file (no apt or dpkg command is run)."""
    from horizon.system import debian_packages
    names = {name for name in packages if PACKAGE.match(name or "")}
    if not names:
        return set()
    return set((read or debian_packages.installed_packages)(names)) & names


def default_browser(tools: Tools) -> str:
    """The default web browser's desktop file id ("" if unknown)."""
    if not tools.has("xdg-settings"):
        return ""
    try:
        return tools.output([tools.program("xdg-settings"), "get", "default-web-browser"],
                            QUICK).strip()
    except ToolError:
        return ""


def flatpak_id_of(desktop_file: str) -> str:
    """The Flatpak app id behind an exported desktop file ("" if none)."""
    try:
        text = Path(desktop_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r"^X-Flatpak=(\S+)\s*$", text, flags=re.MULTILINE)
    if match and APP_ID.match(match.group(1)):
        return match.group(1)
    return ""


def snap_name_of(desktop_file: str) -> str:
    """The Snap behind a desktop file ("firefox" for .../firefox_firefox.desktop)."""
    try:
        text = Path(desktop_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    match = re.search(r"^X-SnapInstanceName=(\S+)\s*$", text, flags=re.MULTILINE)
    name = match.group(1) if match else Path(desktop_file).name.split("_", 1)[0]
    return name if SNAP_NAME.match(name) else ""


def flatpak_installation_of(desktop_file: str) -> str:
    """"system" or "user", from where the desktop file is exported."""
    path = str(desktop_file)
    if path.startswith(str(FLATPAK_FOLDERS["system"]) + "/"):
        return "system"
    if "/.local/share/flatpak/" in path:
        return "user"
    return ""
