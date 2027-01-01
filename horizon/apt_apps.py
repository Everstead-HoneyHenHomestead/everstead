# SPDX-License-Identifier: GPL-3.0-or-later
"""Installing and removing apt packages, step I2 (docs/design/INSTALL_APPS.md),
always through PackageKit. No Qt here: the plans, the protections and what
the approval cards say.

- `plan_install()`: an app from Install apps, or a missing tool, with
  everything PackageKit's simulation says comes with it.
- `plan_remove()`: an apt app from Applications. Never packages the system
  needs, the desktop, or Everstead; anything else it would take with it is
  listed by name on the card (leftovers too).
- `settings_folders()`: the user's own settings folders for an app, moved to
  the Trash when "Also remove its settings and data" is ticked. PackageKit
  has no "purge", so system-wide settings files in /etc stay (they're small
  and do nothing once the app is gone).

A change is medium risk or more when it removes anything: then a restore
point is made first, and without restore points it doesn't run (Task B,
decision 2a).
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from horizon.system import debian_packages as dp
from horizon.system import packagekit as pk

RISK_TEXT = {"low": "Low risk", "medium": "Medium risk", "high": "High risk"}
REMOVES = ("removing", "obsoleting")
ADDS = ("installing", "updating", "reinstalling", "downgrading")


def size_text(size_bytes: int) -> str:
    """12345678 -> "12 MB"."""
    if size_bytes <= 0:
        return ""
    for unit, scale in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if size_bytes >= scale:
            value = size_bytes / scale
            return f"{value:.1f} {unit}" if value < 10 else f"{value:.0f} {unit}"
    return f"{size_bytes} bytes"


def plain(package: pk.Package) -> str:
    """"Data files for GIMP (gimp-data)"."""
    summary = (package.summary or "").strip().rstrip(".")
    if summary:
        summary = summary[0].upper() + summary[1:]
        return f"{summary} ({package.name})"
    return package.name


def password_note(authorize: str, restore_point: bool = False, verb: str = "make the change") -> str:
    """The restore point always asks (Everstead's helper); PackageKit may ask
    again for the change itself, so the card says when it's twice."""
    if authorize == "yes":
        return ("You'll be asked for your password once, for the restore point." if restore_point
                else "No password needed: your computer allows you to do this.")
    if restore_point:
        return f"You'll be asked for your password twice: first for the restore point, then to {verb}."
    return "You'll be asked for your password."


# ----------------------------------------------------------------------
# Installing
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class AptInstallPlan:
    name: str                               # what the user calls it
    package: str
    package_id: str
    changes: tuple[str, ...]                # what the client must see again (--expect)
    extras: tuple[str, ...] = ()            # also installed, in plain language
    removals: tuple[str, ...] = ()          # removed or replaced to make room, in plain language
    download: str = ""
    authorize: str = "unknown"
    tool: str = ""                          # set for "Install missing tools"
    purpose: str = ""

    @property
    def risk(self) -> str:
        return "medium" if self.removals else "low"

    @property
    def restore_point(self) -> bool:
        return self.risk != "low"


def plan_install(name: str, package: str, resolved: Mapping[str, pk.Package],
                 simulation: Iterable[pk.Package], details: Mapping[str, Mapping[str, Any]],
                 protection: dp.Protection, facts: Mapping[str, dp.PackageFacts],
                 authorize: str = "unknown", tool: str = "",
                 purpose: str = "") -> tuple[AptInstallPlan | None, str]:
    """(plan, "") or (None, the plain reason)."""
    found = resolved.get(package)
    if found is None:
        return None, (f"{name} isn't in your system's software lists. If you've just added it, "
                      "run “Check for new updates” on the Health page first.")
    if found.info == "installed":
        return None, f"{name} is already installed."
    simulation = list(simulation)
    if not any(p.name == package and p.info in ADDS for p in simulation):
        return None, f"Your system's software couldn't work out how to install {name}."
    # The same package can carry a different last field ("+auto:…") in the
    # simulation than in its details: match on name, version and arch.
    sizes = {";".join(key.split(";")[:3]): value for key, value in details.items()}
    extras, removals, size = [], [], 0
    for item in simulation:
        if item.info in REMOVES or item.info == "downgrading":
            why = protection.reason(item.name, facts.get(item.name))
            if why:
                return None, (f"Installing {name} would remove {plain(item)}, and {why}. "
                              "Everstead won't do that.")
            removals.append(plain(item))
        elif item.info in ADDS and item.name != package:
            extras.append(plain(item))
        if item.info in ADDS:
            try:
                size += int((sizes.get(";".join(item.id.split(";")[:3])) or {}).get("size") or 0)
            except (TypeError, ValueError):
                pass
    return AptInstallPlan(
        name=name, package=package, package_id=found.id,
        changes=tuple(sorted({p.change for p in simulation})),
        extras=tuple(extras), removals=tuple(removals), download=size_text(size),
        authorize=authorize, tool=tool, purpose=purpose), ""


def install_card(plan: AptInstallPlan, kit: pk.PackageKit) -> dict[str, Any]:
    extra = f", with {len(plan.extras)} other piece{'s' if len(plan.extras) != 1 else ''} it needs" if plan.extras else ""
    download = f" Download: about {plan.download}." if plan.download else ""
    what = (f"Installs {plan.name} from your system's software (apt){extra}.{download}")
    if plan.purpose:
        what = f"{plan.purpose} {what}"
    notes = ["This uses the internet.", password_note(plan.authorize, plan.restore_point, "install it")]
    if plan.restore_point:
        notes.append("A restore point is made first, so you can go back.")
    warnings = [f"To make room, it removes: {item}" for item in plan.removals]
    return {
        "id": "tool_install" if plan.tool else "app_install",
        "title": f"Install {plan.name}?",
        "whatItDoes": what,
        "risk": plan.risk,
        "riskText": RISK_TEXT[plan.risk],
        "notes": notes,
        "detailsTitle": "Also installed, because it needs them" if plan.extras else "",
        "details": list(plan.extras),
        "warnings": warnings,
        "undoHint": ("Uninstall it from Applications (right-click → Uninstall)." if not plan.tool
                     else "Your Software app can remove it again."),
        "estimatedTime": "A few minutes, depending on your internet.",
        "operation": "PackageKit: install " + plan.package + "\n"
                     + shlex.join(kit.install_argv([plan.package_id], plan.changes)),
        "needsAdmin": True,
        "canApprove": True,
    }


# ----------------------------------------------------------------------
# Removing
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class AptRemovePlan:
    name: str
    package: str
    package_id: str
    changes: tuple[str, ...]                # what the client must see again (--expect)
    dependents: tuple[str, ...] = ()        # other software that goes too (needs it)
    replacements: tuple[str, ...] = ()      # installed instead, to keep other software working
    leftovers: tuple[str, ...] = ()         # pieces only it used
    folders: tuple[str, ...] = ()           # the user's own settings folders (Trash when ticked)
    browser_note: str = ""
    authorize: str = "unknown"

    @property
    def risk(self) -> str:
        return "high" if (self.dependents or self.replacements) else "medium"

    @property
    def restore_point(self) -> bool:
        return True


def plan_remove(name: str, owner: pk.Package | None, simulation: Iterable[pk.Package],
                protection: dp.Protection, facts: Mapping[str, dp.PackageFacts],
                folders: Iterable[str] = (), browser_note: str = "",
                authorize: str = "unknown") -> tuple[AptRemovePlan | None, str]:
    """(plan, "") or (None, the plain reason)."""
    if owner is None or owner.info != "installed":
        return None, f"Everstead couldn't tell which of your system's software {name} is."
    why = protection.reason(owner.name, facts.get(owner.name))
    if why:
        return None, f"Everstead won't uninstall {name}: {why}."
    simulation = list(simulation)
    deps = [p for p in simulation if p.stage == "deps"]
    auto = [p for p in simulation if p.stage == "auto"]
    if not any(p.name == owner.name and p.info in REMOVES for p in auto):
        return None, f"Your system's software couldn't work out how to remove {name}."
    for item in auto:
        if item.name == owner.name:
            continue
        why = protection.reason(item.name, facts.get(item.name))
        if why and item.info in REMOVES:
            return None, (f"Uninstalling {name} would also remove {plain(item)}, and {why}. "
                          "Everstead won't do that.")
    needed_by = {p.name for p in deps if p.info in REMOVES}
    dependents = [plain(p) for p in auto if p.info in REMOVES and p.name != owner.name and p.name in needed_by]
    leftovers = [plain(p) for p in auto if p.info in REMOVES and p.name not in needed_by]
    replacements = [plain(p) for p in auto if p.info in ADDS]
    return AptRemovePlan(
        name=name, package=owner.name, package_id=owner.id,
        changes=tuple(sorted({p.change for p in auto})),
        dependents=tuple(dependents), replacements=tuple(replacements), leftovers=tuple(leftovers),
        folders=tuple(folders), browser_note=browser_note, authorize=authorize), ""


def remove_card(plan: AptRemovePlan, kit: pk.PackageKit, home: Path | None = None) -> dict[str, Any]:
    home = home or Path.home()
    details: list[str] = []
    warnings: list[str] = []
    if plan.browser_note:
        warnings.append(plan.browser_note)
    if plan.dependents:
        warnings.append(f"This also removes {len(plan.dependents)} other program"
                        f"{'s' if len(plan.dependents) != 1 else ''} that need {plan.name} "
                        "(listed below). They stop working.")
        details += [f"Also removed: {item}" for item in plan.dependents]
    if plan.replacements:
        warnings.append("To keep other software working, it installs something in its place (listed below).")
        details += [f"Installed instead: {item}" for item in plan.replacements]
    details += [f"Leftover nothing else uses: {item}" for item in plan.leftovers]
    shown = [_tilde(folder, home) for folder in plan.folders]
    option_hint = ("These folders are moved to the Trash: " + ", ".join(shown) + "."
                   if shown else "Everstead didn't find any settings folders of yours for it.")
    notes = [password_note(plan.authorize, True, "uninstall it"), "A restore point is made first, so you can go back."]
    return {
        "id": "app_uninstall",
        "title": f"Uninstall {plan.name}?",
        "whatItDoes": (f"Removes {plan.name} ({plan.package}) from your system's software. "
                       "Your own settings for it are kept unless you tick the box."),
        "risk": plan.risk,
        "riskText": RISK_TEXT[plan.risk],
        "notes": notes,
        "detailsTitle": "What else changes" if details else "",
        "details": details,
        "warnings": warnings,
        "optionText": "Also remove its settings and data",
        "optionHint": option_hint,
        "undoHint": "Install it again from Install apps, or go back to the restore point.",
        "estimatedTime": "A minute or two.",
        "operation": "PackageKit: remove " + plan.package + "\n"
                     + shlex.join(kit.remove_argv([plan.package_id], plan.changes)),
        "operationWithOption": "PackageKit: remove " + plan.package + "\n"
                     + shlex.join(kit.remove_argv([plan.package_id], plan.changes))
                     + "\nThen move to the Trash: " + ", ".join(shown or ["(nothing found)"]),
        "needsAdmin": True,
        "canApprove": True,
    }


def _tilde(path: str, home: Path) -> str:
    try:
        return "~/" + str(Path(path).relative_to(home))
    except ValueError:
        return path


def removal_refusal(name: str, owner: pk.Package | None, protection: dp.Protection,
                    facts: Mapping[str, dp.PackageFacts]) -> str:
    """The quick check for the right-click menu (no simulation): why this apt
    app can't be uninstalled, or "" if it may be (the card then checks fully)."""
    if owner is None or owner.info != "installed":
        return f"Everstead couldn't tell which of your system's software {name} is, so it can't uninstall it."
    why = protection.reason(owner.name, facts.get(owner.name))
    return f"Everstead won't uninstall {name}: {why}." if why else ""


# ----------------------------------------------------------------------
# The user's own settings folders for an app
# ----------------------------------------------------------------------

# Folders many apps share, or the desktop needs: never offered.
SHARED = frozenset(name.lower() for name in (
    "autostart", "applications", "Trash", "icons", "fonts", "themes", "mime", "menus", "sounds",
    "gtk-2.0", "gtk-3.0", "gtk-4.0", "dconf", "pulse", "pipewire", "systemd", "keyrings",
    "flatpak", "gnome-shell", "gnome-session", "nautilus", "nemo", "evolution", "fontconfig",
    "ibus", "dbus-1", "gvfs-metadata", "recently-used.xbel", "user-dirs.dirs", "thumbnails",
    "horizon", "everstead", "Everstead", "Everstead", "ssh", "gnupg", "pki", "local", "config", "cache", "share", "mozilla-common",
    "environment.d", "xdg-desktop-portal", "tracker3", "zeitgeist", "goa-1.0", "gnome-control-center",
    "sudo_as_admin_successful", "bash_history", "profile", "bashrc", "java", "python", "pip",
    "npm", "cargo", "dotnet", "wine", "steam", "var", "snap", "bin", "desktop", "documents",
    "downloads", "music", "pictures", "videos", "templates", "public", "settings", "files",
    "terminal", "software", "help", "system", "text editor", "editor", "calculator",
))
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{2,63}$")
# Known extra names: {package: folder names}.
KNOWN = {
    "firefox": ("mozilla",),
    "thunderbird": ("thunderbird",),
    "brave-browser": ("BraveSoftware",),
    "google-chrome-stable": ("google-chrome",),
    "chromium": ("chromium",),
    "libreoffice-core": ("libreoffice",),
}


def folder_names(package: str, app_names: Iterable[str]) -> list[str]:
    """Names an app's settings folders are usually called."""
    names: list[str] = []
    for raw in [package, *KNOWN.get(package, ()), *app_names]:
        raw = (raw or "").strip()
        for candidate in (raw, raw.lower(), raw.split(".")[-1] if "." in raw else ""):
            if (candidate and SAFE_NAME.match(candidate) and candidate.lower() not in SHARED
                    and candidate not in names):
                names.append(candidate)
    return names


def settings_folders(home: Path, package: str, app_names: Iterable[str] = ()) -> list[str]:
    """The user's own folders for this app that exist: ~/.config/<name>,
    ~/.local/share/<name>, ~/.cache/<name> and ~/.<name>. Real folders inside
    the home folder only (links are never followed)."""
    home = Path(home)
    found: list[str] = []
    for name in folder_names(package, app_names):
        for parent, prefix in ((home / ".config", ""), (home / ".local" / "share", ""),
                               (home / ".cache", ""), (home, ".")):
            path = parent / (prefix + name)
            try:
                if path.is_symlink() or not path.is_dir():
                    continue
                path.resolve().relative_to(home.resolve())
            except (OSError, ValueError):
                continue
            if str(path) not in found:
                found.append(str(path))
    return found
