# SPDX-License-Identifier: GPL-3.0-or-later
"""Discover visible Linux applications from XDG application directories."""

import configparser
import os
import shutil
from pathlib import Path

from horizon.system.app_groups import (
    GROUP_LABELS,
    group_for_app,
    launches_windows_program,
    parse_categories,
)
from horizon.system.app_sources import SOURCE_TEXT, app_source


# System-wide Flatpak and Snap application folders. Their session
# scripts normally add them to XDG_DATA_DIRS, but not every launch
# environment runs those scripts, so they are always scanned as well.
SYSTEM_FLATPAK_DATA_DIR = Path("/var/lib/flatpak/exports/share")
SNAP_DATA_DIR = Path("/var/lib/snapd/desktop")


def packaged_data_directories(data_home):
    """Return the Flatpak (user, then system) and Snap data directories."""
    return [
        Path(data_home) / "flatpak" / "exports" / "share",
        SYSTEM_FLATPAK_DATA_DIR,
        SNAP_DATA_DIR,
    ]


def data_directories():
    """Return XDG data directories in application precedence order.

    The standard XDG directories come first. Flatpak and Snap folders
    that were not already listed are added at the end, so they never
    override an application found in a normal location.
    """
    home = Path(os.environ.get(
        "XDG_DATA_HOME", str(Path.home() / ".local/share")
    ))

    directories = [home]
    directories.extend(
        Path(p) for p in os.environ.get(
            "XDG_DATA_DIRS", "/usr/local/share:/usr/share"
        ).split(":") if p
    )
    directories.extend(packaged_data_directories(home))

    result = []
    seen = set()

    for directory in directories:
        key = str(directory.expanduser().resolve())
        if key not in seen:
            seen.add(key)
            result.append(directory.expanduser())

    return result


def desktop_value(value):
    """Decode common Desktop Entry string escapes."""
    return (
        value.replace(r"\s", " ")
        .replace(r"\n", "\n")
        .replace(r"\t", "\t")
        .replace(r"\r", "\r")
        .replace(r"\\", "\\")
    )


def localized_value(entry, key):
    """Select the best available localized value."""
    language = os.environ.get("LANG", "C").split(".")[0]
    candidates = []

    if language and language != "C":
        candidates.append(f"{key}[{language}]")

        base_language = language.split("_")[0]
        if base_language != language:
            candidates.append(f"{key}[{base_language}]")

    candidates.append(key)

    for candidate in candidates:
        value = entry.get(candidate)
        if value:
            return desktop_value(value)

    return ""


def executable_available(command):
    """Check a TryExec executable without executing it."""
    if not command:
        return True

    if "/" in command:
        path = Path(command)
        return path.is_file() and os.access(path, os.X_OK)

    return shutil.which(command) is not None


def discover_applications():
    """Return visible applications, respecting XDG precedence."""
    current_desktops = {
        item.strip()
        for item in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
        if item.strip()
    }

    selected = {}

    for base in data_directories():
        app_dir = base / "applications"

        if not app_dir.is_dir():
            continue

        for file_path in sorted(app_dir.rglob("*.desktop")):
            if not file_path.is_file():
                continue

            relative = file_path.relative_to(app_dir)
            desktop_id = str(relative).replace("/", "-")

            # Higher-priority directories win, including Hidden entries.
            if desktop_id in selected:
                continue

            parser = configparser.ConfigParser(
                interpolation=None,
                strict=False,
            )
            parser.optionxform = str

            try:
                with file_path.open(encoding="utf-8") as desktop_file:
                    parser.read_file(desktop_file)
                entry = parser["Desktop Entry"]
            except (OSError, UnicodeError, KeyError, configparser.Error):
                continue

            if entry.get("Hidden", "false").lower() == "true":
                selected[desktop_id] = None
                continue

            if entry.get("Type", "") != "Application":
                selected[desktop_id] = None
                continue

            if entry.get("NoDisplay", "false").lower() == "true":
                selected[desktop_id] = None
                continue

            only_show = {
                item.strip()
                for item in entry.get("OnlyShowIn", "").split(";")
                if item.strip()
            }
            not_show = {
                item.strip()
                for item in entry.get("NotShowIn", "").split(";")
                if item.strip()
            }

            if only_show and not (only_show & current_desktops):
                selected[desktop_id] = None
                continue

            if not_show & current_desktops:
                selected[desktop_id] = None
                continue

            if not executable_available(entry.get("TryExec", "").strip()):
                selected[desktop_id] = None
                continue

            name = localized_value(entry, "Name")
            if not name:
                selected[desktop_id] = None
                continue

            selected[desktop_id] = {
                "desktop_id": desktop_id.removesuffix(".desktop"),
                "name": name,
                "description": localized_value(entry, "Comment"),
                "generic_name": localized_value(entry, "GenericName"),
                "icon": entry.get("Icon", ""),
                "categories": parse_categories(entry.get("Categories", "")),
                # The kinds of file the app can open (for "Open with…").
                "mime_types": parse_categories(entry.get("MimeType", "")),
                # Only read to spot Windows programs' shortcuts; never run here.
                "exec": entry.get("Exec", ""),
                "source_file": str(file_path),
            }

    return sorted(
        (app for app in selected.values() if app is not None),
        key=lambda app: app["name"].casefold(),
    )


if __name__ == "__main__":
    applications = discover_applications()

    print(f"Visible applications found: {len(applications)}")
    print()

    for app in applications[:25]:
        print(f'{app["name"]}  [{app["desktop_id"]}]')

    if len(applications) > 25:
        print(f"\n...and {len(applications) - 25} more.")


def group_applications(applications):
    """Group installations by display name without losing their details."""
    grouped = {}

    for app in applications:
        key = app["name"].casefold()

        source = app_source(
            app["source_file"], launches_windows_program(app.get("exec", ""))
        )

        if key not in grouped:
            group = group_for_app(
                app.get("categories", []),
                app["desktop_id"],
                app.get("exec", ""),
            )
            grouped[key] = {
                "name": app["name"],
                "description": app["description"],
                "generic_name": app["generic_name"],
                "icon": app["icon"],
                # The first (highest-priority) installation decides the group.
                "group": group,
                "group_label": GROUP_LABELS.get(group, "Other"),
                "categories": list(app.get("categories", [])),
                "installations": [],
            }

        grouped[key]["installations"].append({
            "desktop_id": app["desktop_id"],
            "source_file": app["source_file"],
            "icon": app["icon"],
            "mime_types": app.get("mime_types", []),
            "source": source,
            "source_text": SOURCE_TEXT[source],
        })

    return sorted(
        grouped.values(),
        key=lambda app: app["name"].casefold(),
    )
