# SPDX-License-Identifier: GPL-3.0-or-later
"""Install apps, step I1 (docs/design/INSTALL_APPS.md): the decisions, no Qt.

- `merge()`: one result per app across apt and Flathub (by AppStream id).
- `recommend()`: the safest source (decision 2a).
- `describe_permissions()`: what a Flatpak can access, in plain language, with
  a warning for broad access (decision 4a).
- `install_card()` / `uninstall_card()`: what the approval card says.
- `uninstall_target()`: which installed apps Everstead may remove, and why not.

Installing and removing apt packages (step I2, through PackageKit) is in
horizon/apt_apps.py.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from horizon.system import software as sw
from horizon.system.app_sources import APT as SOURCE_APT
from horizon.system.app_sources import USER as SOURCE_USER
from horizon.system.app_sources import WINE as SOURCE_WINE
from horizon.system.app_sources import FLATPAK as SOURCE_FLATPAK
from horizon.system.app_sources import SNAP as SOURCE_SNAP
from horizon.system.app_sources import STEAM as SOURCE_STEAM

FLATHUB = "flathub"
APT = "apt"

# Only these kinds are shown: things a person opens. Drivers, codecs, fonts
# and add-ons come with "Install missing tools" (step I2).
APP_KINDS = ("desktop-application", "console-application")

MAX_RESULTS = 30

UNVERIFIED_WARNING = "The developer of this app hasn't been verified by Flathub."


# ----------------------------------------------------------------------
# One result per app
# ----------------------------------------------------------------------


@dataclass
class Source:
    key: str                        # FLATHUB or APT
    package: str = ""               # apt package
    ref: str = ""                   # Flatpak ref (app/<id>/<arch>/<branch>)
    verified: bool = False
    size: str = ""                  # download size, when known (Flathub)

    @property
    def label(self) -> str:
        if self.key == FLATHUB:
            return "Flathub (verified developer)" if self.verified else "Flathub"
        return "Your system's software (apt)"

    @property
    def can_install(self) -> bool:
        return self.key == FLATHUB or bool(self.package)


@dataclass
class App:
    id: str
    name: str = ""
    summary: str = ""
    kind: str = ""
    icon: str = ""                  # a file on the PC, or ""
    developer: str = ""
    license: str = ""
    homepage: str = ""
    description: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    installed: str = ""             # "" or how: "flathub-user", "flathub-system", "apt", "app"
    launchable: str = ""
    # Every catalog id this app was found under (the system's catalog may
    # still use the old "….desktop" form of the same id).
    aliases: list[str] = field(default_factory=list)

    def source(self, key: str) -> Source | None:
        return next((s for s in self.sources if s.key == key), None)


def merge(entries: Sequence[sw.Entry], components: dict[str, list[sw.Component]],
          flathub_ids: dict[str, str], installed_flatpaks: dict[str, str],
          installed_packages: Iterable[str], installed_desktop_ids: Iterable[str] = (),
          icon_for=lambda name, origin: "") -> list[App]:
    """Search entries -> one App per AppStream id, in search order.

    `components` are the full catalog entries (appstreamcli dump) by id;
    `flathub_ids` are the apps Flathub has, with their download size. A
    Flatpak that isn't on Flathub (for example a distro's own remote) isn't
    offered.
    """
    packages = set(installed_packages)
    desktop_ids = set(installed_desktop_ids)
    apps: dict[str, App] = {}           # by same_app_key
    for entry in entries:
        if entry.kind not in APP_KINDS:
            continue
        if entry.origin == sw.FLATPAK and entry.id not in flathub_ids:
            continue
        key = same_app_key(entry.id)
        app = apps.get(key)
        if app is None:
            app = apps[key] = App(id=entry.id, name=entry.name, summary=entry.summary,
                                  kind=entry.kind, homepage=entry.homepage,
                                  developer=entry.developer)
            if len(apps) > MAX_RESULTS:
                del apps[key]
                break
        if entry.id not in app.aliases:
            app.aliases.append(entry.id)
        # Flatpak installs, permissions and the Flathub check use Flathub's id.
        if entry.origin == sw.FLATPAK:
            app.id = entry.id
        if not app.icon and entry.icon:
            app.icon = icon_for(entry.icon, entry.origin)
        if entry.origin == sw.FLATPAK and not app.source(FLATHUB):
            app.sources.append(Source(FLATHUB, ref=entry.bundle, size=flathub_ids.get(entry.id, "")))
        elif entry.origin == sw.APT and entry.package and not app.source(APT):
            app.sources.append(Source(APT, package=entry.package))

    for app in apps.values():
        for alias in app.aliases or [app.id]:
            for component in components.get(alias, []):
                _fill(app, component)
        if app.id in installed_flatpaks:
            app.installed = "flathub-" + installed_flatpaks[app.id]
        elif any(s.key == APT and s.package in packages for s in app.sources):
            app.installed = "apt"
        elif app.launchable and app.launchable in desktop_ids:
            app.installed = "app"
        # Flathub first when it's the safest; the order is the choice order.
        best = recommend(app)[0]
        app.sources.sort(key=lambda s: s.key != best)
    return [app for app in apps.values() if app.sources]


def same_app_key(app_id: str) -> str:
    """One key for the same app in both catalogs: AppStream's old ids end in
    ".desktop" (org.gnome.Calculator.desktop is org.gnome.Calculator)."""
    return app_id[:-len(".desktop")] if app_id.endswith(".desktop") else app_id


def rank(apps: Sequence[App], text: str) -> list[App]:
    """Best matches first: the app called exactly what was typed, then names
    that start with it, then names containing every word; otherwise the
    catalog's own order. Within each, installed apps come first."""
    wanted = " ".join(text.lower().split())
    words = wanted.split()

    def tier(app: App) -> int:
        name = " ".join((app.name or "").lower().split())
        if not wanted:
            return 3
        if name == wanted:
            return 0
        if name.startswith(wanted):
            return 1
        if words and all(w in name.split() for w in words):
            return 2
        return 3

    order = {id(app): index for index, app in enumerate(apps)}
    return sorted(apps, key=lambda a: (tier(a), tier(a) < 3 and not a.installed, order[id(a)]))


def _fill(app: App, component: sw.Component) -> None:
    flathub = component.origin == sw.FLATPAK
    source = app.source(FLATHUB if flathub else APT)
    if source and flathub:
        source.verified = component.verified
        source.ref = source.ref or component.bundle
    # Prefer Flathub's text (usually newer), then apt's.
    if flathub or not app.description:
        app.name = component.name or app.name
        app.summary = component.summary or app.summary
        app.description = component.description or app.description
        app.developer = component.developer or app.developer
        app.license = component.license or app.license
        app.homepage = component.homepage or app.homepage
        app.categories = component.categories or app.categories
    app.launchable = app.launchable or component.launchable


def recommend(app: App) -> tuple[str, str]:
    """(the safest source, a warning or "") - decision 2a.

    - Desktop app with a verified Flathub developer: Flathub (sandboxed).
    - Otherwise apt, if the distro has it.
    - System and command-line tools: apt.
    - Only an unverified Flatpak: Flathub, with a warning.
    """
    flathub, apt = app.source(FLATHUB), app.source(APT)
    if app.kind == "desktop-application" and flathub and flathub.verified:
        return FLATHUB, ""
    if apt:
        return APT, ""
    if flathub:
        return FLATHUB, "" if flathub.verified else UNVERIFIED_WARNING
    return "", ""


INSTALLED_TEXT = {
    "flathub-user": "Installed (Flathub, for you)",
    "flathub-system": "Installed (Flathub, for everyone)",
    "apt": "Installed (your system's software)",
    "app": "Installed",
}


def as_result(app: App) -> dict[str, Any]:
    """Plain data for the results list and the details page."""
    best, warning = recommend(app)
    return {
        "id": app.id,
        "name": app.name or app.id,
        "summary": app.summary,
        "icon": Path(app.icon).as_uri() if app.icon else "",
        "kind": app.kind,
        "installed": bool(app.installed),
        "installedText": INSTALLED_TEXT.get(app.installed, ""),
        "flatpakInstallation": app.installed.removeprefix("flathub-") if app.installed.startswith("flathub-") else "",
        "recommended": best,
        "recommendedText": _source_line(app.source(best)) if best else "",
        "warning": warning,
        "developer": app.developer,
        "license": app.license,
        "homepage": app.homepage,
        "description": app.description,
        "sources": [{
            "key": s.key,
            "label": s.label,
            "verified": s.verified,
            "size": s.size,
            "canInstall": s.can_install,
            "why": "",
            "warning": UNVERIFIED_WARNING if s.key == FLATHUB and not s.verified else "",
            "recommended": s.key == best,
        } for s in app.sources],
    }


def as_results(apps: Sequence[App]) -> list[dict[str, Any]]:
    """Search results. Different apps with the same name (Files is both
    GNOME's Nautilus and Cinnamon's Nemo) get a short tag to tell them apart:
    the developer, else the last part of the id, else the package; the first
    of these that differs for every app of that name."""
    results = [as_result(app) for app in apps]
    groups: dict[str, list[int]] = {}
    for index, result in enumerate(results):
        groups.setdefault(result["name"].lower(), []).append(index)

    def tags(app: App) -> list[str]:
        apt_source = app.source(APT)
        return [app.developer.strip(),
                same_app_key(app.id).split(".")[-1],
                apt_source.package if apt_source else "",
                same_app_key(app.id)]

    for members in groups.values():
        if len(members) < 2:
            continue
        options = [tags(apps[i]) for i in members]
        name = results[members[0]]["name"].lower()
        for kind in range(4):
            values = [o[kind] for o in options]
            if (all(values) and len({v.lower() for v in values}) == len(values)
                    and name not in {v.lower() for v in values}):
                for i, value in zip(members, values):
                    results[i]["name"] = f"{results[i]['name']} ({value})"
                break
    return results


def _source_line(source: Source | None) -> str:
    if source is None:
        return ""
    if source.key == FLATHUB:
        return "From Flathub" + (", verified developer" if source.verified else "")
    return "From your system's software"


# ----------------------------------------------------------------------
# What a Flatpak can access (decision 4a)
# ----------------------------------------------------------------------

FOLDERS = {
    "xdg-download": "Downloads", "xdg-documents": "Documents", "xdg-pictures": "Pictures",
    "xdg-music": "Music", "xdg-videos": "Videos", "xdg-desktop": "Desktop",
    "xdg-templates": "Templates", "xdg-public-share": "Public",
}


def describe_permissions(meta: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(what it can access, warnings for broad access), in plain language."""
    items: list[str] = []
    warnings: list[str] = []

    def add(text: str) -> None:
        if text not in items:
            items.append(text)

    def warn(text: str) -> None:
        if text not in warnings:
            warnings.append(text)

    if "network" in meta.get("shared", []):
        add("The internet")
    sockets = meta.get("sockets", [])
    if "pulseaudio" in sockets:
        add("Sound, and your microphone")
    if "cups" in sockets:
        add("Printing")
    if "pcsc" in sockets:
        add("Smart cards")
    if "ssh-auth" in sockets:
        add("Your SSH keys")
    if "gpg-agent" in sockets:
        add("Your GPG encryption keys")
    if "session-bus" in sockets:
        warn("It can talk to any program you're running, without limits.")
    if "system-bus" in sockets:
        warn("It can talk to your computer's system services, without limits.")

    devices = meta.get("devices", [])
    if "all" in devices:
        add("All devices (camera, USB devices and more)")
        warn("It can use all your devices, including your camera and USB devices.")
    if "input" in devices:
        add("Game controllers and other input devices")
    if "kvm" in devices:
        add("Virtual machines")

    for item in meta.get("filesystems", []):
        path, _, mode = item.partition(":")
        read_only = mode == "ro"
        suffix = " (read only)" if read_only else ""
        if path.startswith("!"):
            continue
        if path in ("host", "/"):
            add("Every file on your computer" + suffix)
            warn("It can " + ("read" if read_only else "read and change") + " every file on your computer.")
        elif path in ("host-os", "host-etc", "/usr", "/etc"):
            add("Your system's files" + suffix)
            warn("It can " + ("read" if read_only else "read and change") + " your system's own files.")
        elif path in ("home", "~", "~/"):
            add("Your whole home folder" + suffix)
            warn("It can " + ("read" if read_only else "read and change") + " everything in your home folder.")
        elif path.split("/")[0] in FOLDERS:
            name = FOLDERS[path.split("/")[0]]
            add(f"Your {name} folder" + suffix)
        elif path.startswith(("/media", "/run/media", "/mnt")):
            add("USB drives and other drives" + suffix)
        elif path.startswith("~/"):
            add(f"The “{path[2:].rstrip('/')}” folder in your home folder" + suffix)
        elif path.startswith(("xdg-config", "xdg-data", "xdg-cache", "xdg-run")):
            add("Some settings files" + suffix)
        else:
            add(f"The folder {path}" + suffix)

    session = meta.get("session", {})
    for name, level in session.items():
        if level not in ("talk", "own"):
            continue
        if name in ("org.freedesktop.Flatpak", "org.freedesktop.Flatpak.*") or name.startswith("org.freedesktop.Flatpak.Development"):
            warn("It can run commands outside its sandbox.")
        elif name in ("*", "org.*", "org.freedesktop.*"):
            warn("It can talk to any program you're running, without limits.")
        elif name == "org.freedesktop.Notifications":
            add("Notifications")
        elif name == "org.freedesktop.secrets":
            add("Your saved passwords (the keyring)")
    system = meta.get("system", {})
    for name, level in system.items():
        if level not in ("talk", "own"):
            continue
        if name in ("*", "org.*", "org.freedesktop.*"):
            warn("It can talk to your computer's system services, without limits.")
        elif name == "org.freedesktop.NetworkManager":
            add("Your network connections")
        elif name == "org.freedesktop.UDisks2":
            add("Your drives")
    if not items and not warnings:
        items.append("Nothing beyond its own window and settings")
    return items, warnings


# ----------------------------------------------------------------------
# Installing (Flathub, for the user only)
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class InstallPlan:
    app_id: str
    name: str
    ref: str
    remote: str                     # the user's Flathub remote name
    add_remote: bool                # add Flathub for the user first
    size: str
    verified: bool
    permissions: tuple[str, ...]
    warnings: tuple[str, ...]


def plan_install(app: App, user_remotes: Sequence[sw.Remote], meta: dict[str, Any] | None) -> tuple[InstallPlan | None, str]:
    """(plan, "") or (None, why not). `meta` is the app's permissions (None if they couldn't be read)."""
    if app.installed:
        return None, f"{app.name} is already installed."
    source = app.source(FLATHUB)
    if source is None or not sw.FLATPAK_REF.match(source.ref or ""):
        return None, f"{app.name} isn't on Flathub."
    if source.ref.split("/")[1] != app.id:
        return None, "That isn't an app Everstead knows."
    if meta is None:
        return None, ("Everstead couldn't ask Flathub what this app can access, so it won't "
                      "install it. Check your internet connection and try again.")
    remote = next((r for r in user_remotes if r.installation == "user" and r.flathub), None)
    items, warnings = describe_permissions(meta)
    if not source.verified:
        warnings = [UNVERIFIED_WARNING] + warnings
    return InstallPlan(
        app_id=app.id, name=app.name, ref=source.ref,
        remote=remote.name if remote else sw.FLATHUB_USER_REMOTE,
        add_remote=remote is None, size=source.size, verified=source.verified,
        permissions=tuple(items), warnings=tuple(warnings),
    ), ""


def install_card(plan: InstallPlan, tools: sw.Tools) -> dict[str, Any]:
    steps = []
    if plan.add_remote:
        steps.append(shlex.join(sw.add_flathub_argv(tools)))
    steps.append(shlex.join(sw.install_argv(tools, plan.remote, plan.ref)))
    size = (f"Download: about {plan.size}, plus any shared parts it needs that aren't on "
            "your computer yet." if plan.size else "")
    notes = ["This uses the internet.", "No password needed: it's installed for you only."]
    if plan.add_remote:
        notes.append("Flathub is added for you first.")
    risky = bool(plan.warnings)
    return {
        "id": "app_install",
        "title": f"Install {plan.name}?",
        "whatItDoes": (f"Downloads {plan.name} from Flathub and installs it for you only. "
                       "It runs in a sandbox and appears in Applications. " + size).strip(),
        "risk": "medium" if risky else "low",
        "riskText": "Medium risk" if risky else "Low risk",
        "notes": notes,
        "detailsTitle": "What it can access",
        "details": list(plan.permissions),
        "warnings": list(plan.warnings),
        "undoHint": "Uninstall it from Applications (right-click → Uninstall).",
        "estimatedTime": "A few minutes, depending on your internet.",
        "operation": "\n".join(steps),
        "needsAdmin": False,
        "canApprove": True,
    }


# ----------------------------------------------------------------------
# Uninstalling (Flatpak and Snap apps in Applications)
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class UninstallPlan:
    name: str
    kind: str                       # "flatpak", "snap" or "apt"
    target: str                     # Flatpak app id, snap name, or (apt) the app's launcher file
    installation: str = ""          # Flatpak: "system" or "user"
    browser_note: str = ""          # it's the default browser, and another one is installed
    app_names: tuple[str, ...] = ()  # apt: names to look for the user's settings folders under

    @property
    def needs_password(self) -> bool:
        return self.kind in ("snap", "apt") or self.installation == "system"


def _launcher_id(desktop_id: str) -> str:
    """"brave-browser.desktop" and "brave-browser" are the same launcher."""
    return desktop_id[:-len(".desktop")] if desktop_id.endswith(".desktop") else desktop_id


def other_browsers(app: dict[str, Any], applications: Iterable[dict[str, Any]]) -> list[str]:
    """Names of the other web browsers installed (Applications' WebBrowser category;
    real installed apps only, not shortcuts the user made)."""
    names = []
    for other in applications:
        if other is app or other.get("name") == app.get("name"):
            continue
        installed = any(i.get("source") in (SOURCE_APT, SOURCE_FLATPAK, SOURCE_SNAP)
                        for i in other.get("installations") or [])
        if installed and "WebBrowser" in (other.get("categories") or []) and other.get("name"):
            names.append(other["name"])
    return sorted(set(names))


# Apps the system or Everstead itself needs (decision: never offered, with a reason).
PROTECTED_SNAPS = frozenset({"snapd", "snap-store", "snapd-desktop-integration", "firmware-updater"})


def uninstall_target(app: dict[str, Any], default_browser: str = "",
                     flatpak_id_of=sw.flatpak_id_of, snap_name_of=sw.snap_name_of,
                     installation_of=sw.flatpak_installation_of,
                     applications: Iterable[dict[str, Any]] = ()) -> tuple[UninstallPlan | None, str]:
    """(plan, "") for an app from Applications, or (None, the plain reason).

    apt apps get a plan of kind "apt" here; which package it is, and what
    removing it would take with it, is worked out with PackageKit
    (horizon/apt_apps.py)."""
    name = app.get("name", "This app")
    installations = app.get("installations") or []
    if not installations:
        return None, "Everstead doesn't know how this app was installed."
    first = installations[0]
    browser_note = ""
    if default_browser and any(_launcher_id(i.get("desktop_id", "")) == _launcher_id(default_browser)
                               for i in installations):
        others = other_browsers(app, applications)
        if not others:
            return None, (f"{name} is your default web browser, and it's the only one on this "
                          "computer. Install another browser first, then you can uninstall it.")
        browser_note = (f"{name} is your default web browser. Afterwards, choose "
                        f"{' or '.join(others[:2])} as your default browser in your computer's Settings.")
    if any(name in first.get("desktop_id", "").lower() for name in ("horizon", "everstead")):
        return None, "Everstead can't uninstall itself."
    # A shortcut the user made can hide the app it starts (on a test PC, the user's
    # own steam.desktop hides the system's, and the Steam Flatpak is listed
    # second). Uninstall the real installation, and say the shortcut stays.
    real = [i for i in installations if i.get("source") in (SOURCE_FLATPAK, SOURCE_SNAP, SOURCE_APT)]
    if first.get("source") == SOURCE_USER and real:
        first = real[0]
        kept = f"Your own {name} shortcut in your home folder isn't changed."
        browser_note = f"{browser_note} {kept}".strip()
    source = first.get("source")
    if source == SOURCE_FLATPAK:
        app_id = flatpak_id_of(first.get("source_file", ""))
        installation = installation_of(first.get("source_file", ""))
        if not app_id or not installation:
            return None, "Everstead couldn't tell which Flatpak this is."
        return UninstallPlan(name, "flatpak", app_id, installation, browser_note), ""
    if source == SOURCE_SNAP:
        snap = snap_name_of(first.get("source_file", ""))
        if not snap:
            return None, "Everstead couldn't tell which Snap this is."
        if snap in PROTECTED_SNAPS:
            return None, f"Your system needs {name}, so it can't be uninstalled here."
        return UninstallPlan(name, "snap", snap, browser_note=browser_note), ""
    if source == SOURCE_APT and first.get("source_file", "").startswith("/usr/share/"):
        stem = Path(first.get("desktop_id", "")).stem
        return UninstallPlan(name, "apt", first["source_file"], browser_note=browser_note,
                             app_names=tuple(dict.fromkeys(n for n in (name, stem) if n))), ""
    if source == SOURCE_STEAM:
        if (app.get("steam") or {}).get("nonSteam"):
            return None, (f"{name} is a non-Steam game in Steam. To take it off, right-click it in "
                          "Steam's Library, then choose Manage › Remove non-Steam game from your library.")
        return None, (f"{name} is a Steam game, so Steam uninstalls it: right-click it in Steam's "
                      "Library, then choose Manage › Uninstall.")
    if source == SOURCE_USER:
        return None, (f"{name} is a shortcut, not an installed app, so there's nothing to uninstall. "
                      "Remove it from Applications with your Files app (it's in your home folder's "
                      ".local/share/applications).")
    if source == SOURCE_WINE:
        return None, (f"{name} is a Windows program. Everstead can't uninstall Windows programs yet: "
                      "use the program that runs it (Wine or Bottles).")
    return None, f"Everstead doesn't know how {name} was installed, so it can't uninstall it."


def uninstall_argv(tools: sw.Tools, plan: UninstallPlan, delete_data: bool) -> list[str]:
    """The command (for Snap: the equivalent `snap remove`, done through snapd)."""
    if plan.kind == "flatpak":
        return sw.uninstall_flatpak_argv(tools, plan.target, plan.installation, delete_data)
    return sw.remove_snap_argv(tools, plan.target, delete_data)


def run_uninstall(tools: sw.Tools, plan: UninstallPlan, delete_data: bool, snapd_remove=sw.snapd_remove) -> None:
    """Uninstall. Raises sw.ToolError ("Canceled" if the password window was closed)."""
    if plan.kind == "snap":
        snapd_remove(plan.target, delete_data)
        return
    tools.output(uninstall_argv(tools, plan, delete_data),
                 sw.INSTALL if plan.needs_password else sw.NETWORK * 5)


def uninstall_card(plan: UninstallPlan, tools: sw.Tools, authorize: str = "unknown") -> dict[str, Any]:
    """`authorize`: polkit's answer for this person ("yes" means the system
    lets them do it without a password, e.g. Flatpak for the sudo group)."""
    kind = "Flatpak" if plan.kind == "flatpak" else "Snap"
    notes = []
    if plan.needs_password and authorize == "yes":
        notes.append("No password needed: your computer allows you to do this.")
    elif plan.needs_password:
        notes.append("You'll be asked for your password"
                     + (" (it was installed for everyone on this computer)." if plan.kind == "flatpak" else "."))
    else:
        notes.append("No password needed.")
    keep = ("Its settings and data are kept, so they come back if you install it again."
            if plan.kind == "flatpak" else
            "Snap keeps a copy of its settings and data for a while, so they can come back.")
    return {
        "id": "app_uninstall",
        "warnings": [plan.browser_note] if plan.browser_note else [],
        "title": f"Uninstall {plan.name}?",
        "whatItDoes": f"Removes {plan.name} ({kind}) from this computer. {keep}",
        "risk": "low",
        "riskText": "Low risk",
        "notes": notes,
        "optionText": "Also remove its settings and data",
        "optionHint": "Its saved settings, sign-ins and files it keeps for itself are deleted for good.",
        "undoHint": "Install it again from Install apps.",
        "estimatedTime": "Under a minute.",
        "operation": shlex.join(uninstall_argv(tools, plan, False)),
        "operationWithOption": shlex.join(uninstall_argv(tools, plan, True)),
        "needsAdmin": plan.needs_password,
        "canApprove": True,
    }
