# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for application groups: desktop-file categories -> plain-language groups."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication, QSettings

from horizon import application_discovery as ad
from horizon.application_groups import ApplicationGroups
from horizon.system.app_groups import (
    group_for_app,
    launches_windows_program,
    APP_OVERRIDES,
    GROUP_LABELS,
    GROUP_RULES,
    GROUPS,
    OTHER,
    available_groups,
    group_for_categories,
    parse_categories,
)

# Categories= lines copied from real desktop files.
ZORIN_GNOME = {
    "Firefox": ("GNOME;GTK;Network;WebBrowser;", "internet"),
    "Files": ("GNOME;GTK;Utility;Core;FileManager;", "system"),
    "Help": ("GNOME;GTK;Core;Documentation;Utility;", "system"),
    "Text Editor": ("GNOME;GTK;Utility;TextEditor;", "accessories"),
    "Settings": ("GNOME;GTK;Settings;", "system"),
    "Terminal": ("GNOME;GTK;System;TerminalEmulator;", "system"),
    "Software": ("GNOME;GTK;System;PackageManager;", "system"),
    "System Monitor": ("GNOME;GTK;System;Monitor;", "system"),
    "Steam": ("FileTransfer;Game;Network;", "games"),
    "Image Viewer": ("GNOME;GTK;Graphics;2DGraphics;RasterGraphics;Viewer;", "photos_video"),
    "Document Viewer": ("GNOME;GTK;Office;Viewer;Graphics;2DGraphics;VectorGraphics;", "office"),
    "Rhythmbox": ("GNOME;GTK;AudioVideo;Audio;Player;", "music"),
    "Videos": ("GTK;GNOME;AudioVideo;Player;Video;", "photos_video"),
    "Calculator": ("GNOME;GTK;Utility;Calculator;", "accessories"),
    "Visual Studio Code": ("TextEditor;Development;IDE;", "programming"),
    "Discord": ("Network;InstantMessaging;", "internet"),
}

MINT_CINNAMON = {
    "Nemo": ("GNOME;GTK;Utility;Core;FileManager;", "system"),
    "Caja": ("GTK;Utility;Core;FileManager;MATE;", "system"),
    "Printers": ("GTK;Settings;HardwareSettings;Printing;", "system"),
    "System Settings": ("Settings;", "system"),
    "Update Manager": ("GTK;System;", "system"),
    "Software Manager": ("GTK;System;Settings;PackageManager;", "system"),
    "Celluloid": ("GTK;GNOME;AudioVideo;Player;Video;", "photos_video"),
    "Hypnotix": ("AudioVideo;Video;Player;TV;", "photos_video"),
    "Xed": ("GTK;Utility;TextEditor;", "accessories"),
    "Pix": ("GTK;Graphics;Viewer;RasterGraphics;2DGraphics;Photography;", "photos_video"),
    "Timeshift": ("System;", "system"),
    "Warpinator": ("GTK;Network;FileTransfer;P2P;", "internet"),
    "Thingy": ("GTK;Office;", "office"),
    "Sticky Notes": ("GTK;Utility;", "accessories"),
}

UBUNTU = {
    "Thunderbird": ("Office;Network;Email;", "internet"),
    "LibreOffice Writer": ("Office;WordProcessor;X-Red-Hat-Base;X-MandrivaLinux-Office-Wordprocessors;", "office"),
    "Shotwell": ("Graphics;Photography;GNOME;GTK;", "photos_video"),
    "Remmina": ("GTK;GNOME;X-GNOME-NetworkSettings;Network;RemoteAccess;", "internet"),
    "Transmission": ("GTK;Utility;Network;FileTransfer;P2P;", "internet"),
    "GNOME Chess": ("GNOME;GTK;Game;BoardGame;", "games"),
    "Cheese": ("GNOME;AudioVideo;Video;Recorder;", "photos_video"),
    "Audacity": ("AudioVideo;Audio;AudioVideoEditing;", "music"),
    "GCompris": ("Qt;Game;Education;KidsGame;", "games"),
    "KAlgebra": ("Qt;KDE;Education;Math;", "learning"),
    "Stellarium": ("Astronomy;Education;Science;", "learning"),
    "Printers (Ubuntu)": ("System;Settings;HardwareSettings;Printing;GTK;", "system"),
    "A printer tool that only says Utility and Printing": ("Utility;Printing;", "system"),
    "Evolution": ("GNOME;GTK;Office;Email;Calendar;ContactManagement;X-Red-Hat-Base;", "internet"),
}


@pytest.mark.parametrize(
    "name,line,group",
    [(name, line, group) for samples in (ZORIN_GNOME, MINT_CINNAMON, UBUNTU)
     for name, (line, group) in samples.items()],
)
def test_real_desktop_files_land_in_the_right_group(name, line, group):
    assert group_for_categories(parse_categories(line)) == group, name


@pytest.mark.parametrize("desktop_id", [
    "org.gnome.font-viewer", "gnome-font-viewer", "org.gnome.FontManager", "font-manager",
])
def test_font_viewers_go_to_system_tools(desktop_id):
    # GNOME Fonts' real line: nothing in it says "fonts".
    categories = parse_categories("GTK;GNOME;Utility;X-GNOME-Utilities;")
    assert group_for_categories(categories) == "accessories"
    assert group_for_categories(categories, desktop_id) == "system"


@pytest.mark.parametrize("desktop_id", ["cnsetuputil2", "cngplp2"])
def test_canon_printer_tools_go_to_system_tools(desktop_id):
    # Their real line is "Application;Utility;".
    assert group_for_categories(["Application", "Utility"], desktop_id) == "system"


def test_overrides_are_few_and_name_real_groups():
    assert len(APP_OVERRIDES) <= 10
    for desktop_id, group in APP_OVERRIDES.items():
        assert not desktop_id.endswith(".desktop")
        assert group in GROUP_LABELS and group not in ("all", OTHER)


def test_other_utilities_stay_in_accessories():
    for line in ("GNOME;GTK;Utility;TextEditor;", "GNOME;GTK;Utility;Calculator;", "GTK;Utility;"):
        assert group_for_categories(parse_categories(line), "some.app") == "accessories"


# Exec lines copied from real Wine and Bottles shortcuts.
WINDOWS_SHORTCUTS = [
    'env WINEPREFIX="/home/alex/.wine" wine-stable C:\\\\ProgramData\\\\Microsoft\\\\Windows'
    '\\\\Start\\ Menu\\\\Programs\\\\Battle.net\\\\Battle.net.lnk',
    'env WINEPREFIX="/home/u/.wine" wine C:\\\\Program\\ Files\\\\Notepad++\\\\notepad++.exe',
    "/usr/bin/wine64 start /unix /home/u/setup.exe",
    "bottles-cli run -p 'Game' -b 'Gaming' -- %u",
    "flatpak run --command=bottles-cli com.usebottles.bottles run -p Game -b Gaming -- %u",
    'env "WINEPREFIX=/home/u/.wine" wine-staging "C:/odd \'quote.exe"',
]


@pytest.mark.parametrize("exec_line", WINDOWS_SHORTCUTS)
def test_windows_program_shortcuts_go_to_accessories(exec_line):
    assert launches_windows_program(exec_line)
    assert group_for_app([], "wine-Programs-Some-App", exec_line) == "accessories"
    # Even if the shortcut lists a category, it's a Windows program first.
    assert group_for_app(["Game"], "x", exec_line) == "accessories"


@pytest.mark.parametrize("exec_line", [
    "", "firefox %u", "flatpak run org.mozilla.firefox", "winecfg-helper",
    "env FOO=1 gedit", "env", "steam %U", "/usr/bin/winetricks",
])
def test_other_exec_lines_are_not_windows_programs(exec_line):
    assert not launches_windows_program(exec_line)


@pytest.mark.parametrize("name,line,group", [
    ("Configure Wine", "Wine;", "accessories"),
    ("Browse C: Drive", "Wine;", "accessories"),
    ("Uninstall Wine Software", "Wine;", "accessories"),
    ("Bottles (Zorin)", "Application;Wine;", "accessories"),
    ("Bottles (Flathub)", "Utility;GNOME;GTK;", "accessories"),
])
def test_wine_tools_and_bottles_go_to_accessories(name, line, group):
    assert group_for_app(parse_categories(line)) == group, name


@pytest.mark.parametrize("line", ["", ";", "GNOME;GTK;", "X-Cinnamon;", "Qt;KDE;"])
def test_no_usable_category_goes_to_other(line):
    assert group_for_categories(parse_categories(line)) == OTHER


def test_parse_categories():
    assert parse_categories("GNOME; GTK ;Utility;;") == ["GNOME", "GTK", "Utility"]
    assert parse_categories("") == []
    assert parse_categories(None) == []


def test_category_names_are_case_sensitive_like_the_spec():
    assert group_for_categories(["network"]) == OTHER


def test_audio_video_split():
    assert group_for_categories(["AudioVideo", "Audio"]) == "music"
    assert group_for_categories(["AudioVideo", "Video"]) == "photos_video"
    assert group_for_categories(["AudioVideo", "Audio", "Video"]) == "photos_video"
    assert group_for_categories(["AudioVideo"]) == "photos_video"
    assert group_for_categories(["Graphics"]) == "photos_video"


def test_order_of_categories_in_the_file_does_not_matter():
    assert group_for_categories(["Network", "Game"]) == group_for_categories(["Game", "Network"])


def test_rules_only_name_real_groups():
    for _category, group in GROUP_RULES:
        assert group in GROUP_LABELS and group not in ("all", OTHER)


def test_groups_are_in_the_agreed_order():
    assert [label for _id, label in GROUPS] == [
        "All", "Internet", "Office", "Photos & Video", "Music", "Games",
        "Learning", "Programming", "System tools", "Accessories", "Other",
    ]


def test_empty_groups_are_hidden():
    apps = [{"group": "games"}, {"group": "games"}, {"group": OTHER}]
    assert available_groups(apps) == [
        {"id": "all", "label": "All", "count": 3},
        {"id": "games", "label": "Games", "count": 2},
        {"id": OTHER, "label": "Other", "count": 1},
    ]
    assert available_groups([]) == [{"id": "all", "label": "All", "count": 0}]


# ----------------------------------------------------------------------
# From desktop files on disk to grouped apps
# ----------------------------------------------------------------------


def write_desktop(directory: Path, filename: str, name: str, **extra: str) -> None:
    apps = directory / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    extra.setdefault("Exec", "true")
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}"]
    lines += [f"{key}={value}" for key, value in extra.items()]
    (apps / filename).parent.mkdir(parents=True, exist_ok=True)
    (apps / filename).write_text("\n".join(lines) + "\n")


@pytest.fixture
def mint_dirs(tmp_path, monkeypatch):
    usr = tmp_path / "usr/share"
    home = tmp_path / "home/.local/share"
    usr.mkdir(parents=True)
    home.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    monkeypatch.setenv("XDG_DATA_DIRS", str(usr))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "X-Cinnamon")
    monkeypatch.setenv("LANG", "C")
    monkeypatch.setattr(ad, "SYSTEM_FLATPAK_DATA_DIR", tmp_path / "none1")
    monkeypatch.setattr(ad, "SNAP_DATA_DIR", tmp_path / "none2")
    return {"usr": usr, "home": home}


def test_discovered_apps_get_one_group_each(mint_dirs):
    write_desktop(mint_dirs["usr"], "nemo.desktop", "Files", Categories="GNOME;GTK;Utility;Core;FileManager;")
    write_desktop(mint_dirs["usr"], "org.gnome.font-viewer.desktop", "Fonts",
                  Categories="GTK;GNOME;Utility;X-GNOME-Utilities;")
    write_desktop(mint_dirs["usr"], "xed.desktop", "Text Editor", Categories="GTK;Utility;TextEditor;")
    write_desktop(mint_dirs["usr"], "celluloid.desktop", "Celluloid", Categories="GTK;GNOME;AudioVideo;Player;Video;")
    write_desktop(mint_dirs["usr"], "mystery.desktop", "Mystery")
    write_desktop(mint_dirs["usr"], "wine-winecfg.desktop", "Configure Wine",
                  Exec="winecfg", Categories="Wine;")
    write_desktop(mint_dirs["home"], "wine/Programs/Battle.net/Battle.net.desktop", "Battle.net",
                  Exec='env WINEPREFIX="/home/u/.wine" wine-stable C:\\\\Battle.net.lnk')
    apps = ad.group_applications(ad.discover_applications())
    assert {app["name"]: app["group"] for app in apps} == {
        "Celluloid": "photos_video", "Files": "system", "Fonts": "system",
        "Text Editor": "accessories", "Mystery": OTHER,
        "Configure Wine": "accessories", "Battle.net": "accessories",
    }


def test_first_installation_decides_the_group(mint_dirs):
    # Same name twice: the user's own copy comes first and wins.
    write_desktop(mint_dirs["home"], "a.desktop", "Editor", Categories="Development;")
    write_desktop(mint_dirs["usr"], "b.desktop", "Editor", Categories="Utility;")
    apps = ad.group_applications(ad.discover_applications())
    assert len(apps) == 1
    assert apps[0]["group"] == "programming"
    assert len(apps[0]["installations"]) == 2


# ----------------------------------------------------------------------
# Remembering the chosen group
# ----------------------------------------------------------------------


@pytest.fixture
def settings_dir(tmp_path):
    """Keep test settings away from your real Everstead settings."""
    QCoreApplication.instance() or QCoreApplication([])
    folder = tmp_path / "settings"
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(folder))
    yield folder
    QSettings.setPath(
        QSettings.NativeFormat,
        QSettings.UserScope,
        os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")),
    )


APPS = [{"group": "games"}, {"group": "internet"}, {"group": OTHER}]


def test_all_is_selected_by_default(settings_dir):
    groups = ApplicationGroups(APPS)
    assert groups.selectedGroup == "all"
    assert [g["id"] for g in groups.groups] == ["all", "internet", "games", OTHER]


def test_choice_is_remembered(settings_dir):
    ApplicationGroups(APPS).select("games")
    assert ApplicationGroups(APPS).selectedGroup == "games"


def test_hidden_or_unknown_group_cannot_be_chosen(settings_dir):
    groups = ApplicationGroups(APPS)
    groups.select("music")          # no music apps, so no button
    groups.select("rm -rf")
    assert groups.selectedGroup == "all"


def test_remembered_group_with_no_apps_left_shows_all(settings_dir):
    ApplicationGroups(APPS).select("games")
    assert ApplicationGroups([{"group": "internet"}]).selectedGroup == "all"
