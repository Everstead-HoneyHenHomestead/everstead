# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for application discovery (no display needed)."""

from pathlib import Path

import pytest

from horizon import application_discovery as ad


def write_desktop(directory: Path, filename: str, name: str, **extra: str) -> Path:
    """Write a minimal .desktop file into directory/applications."""
    apps = directory / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}", "Exec=true"]
    lines += [f"{key}={value}" for key, value in extra.items()]
    path = apps / filename
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def fake_dirs(tmp_path, monkeypatch):
    """Isolated XDG, Flatpak and Snap folders under tmp_path."""
    dirs = {
        "data_home": tmp_path / "home/.local/share",
        "usr": tmp_path / "usr/share",
        "flatpak": tmp_path / "var/lib/flatpak/exports/share",
        "snap": tmp_path / "var/lib/snapd/desktop",
    }
    for directory in dirs.values():
        directory.mkdir(parents=True)

    monkeypatch.setenv("XDG_DATA_HOME", str(dirs["data_home"]))
    monkeypatch.setenv("XDG_DATA_DIRS", str(dirs["usr"]))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "zorin:GNOME")
    monkeypatch.setenv("LANG", "C")
    monkeypatch.setattr(ad, "SYSTEM_FLATPAK_DATA_DIR", dirs["flatpak"])
    monkeypatch.setattr(ad, "SNAP_DATA_DIR", dirs["snap"])
    dirs["user_flatpak"] = dirs["data_home"] / "flatpak/exports/share"
    return dirs


def names(apps):
    return [app["name"] for app in apps]


def test_flatpak_and_snap_found_when_not_in_xdg_dirs(fake_dirs):
    write_desktop(fake_dirs["usr"], "gedit.desktop", "Text Editor")
    write_desktop(fake_dirs["flatpak"], "org.mozilla.firefox.desktop", "Firefox")
    write_desktop(fake_dirs["snap"], "spotify_spotify.desktop", "Spotify")
    write_desktop(fake_dirs["user_flatpak"], "com.example.Mine.desktop", "My App")

    apps = ad.discover_applications()
    assert names(apps) == ["Firefox", "My App", "Spotify", "Text Editor"]
    by_name = {app["name"]: app for app in apps}
    assert by_name["Spotify"]["desktop_id"] == "spotify_spotify"


def test_no_duplicates_when_already_in_xdg_dirs(fake_dirs, monkeypatch):
    monkeypatch.setenv(
        "XDG_DATA_DIRS",
        f"{fake_dirs['usr']}:{fake_dirs['flatpak']}/:{fake_dirs['snap']}",
    )
    write_desktop(fake_dirs["flatpak"], "org.mozilla.firefox.desktop", "Firefox")
    write_desktop(fake_dirs["snap"], "spotify_spotify.desktop", "Spotify")

    directories = [str(d.resolve()) for d in ad.data_directories()]
    assert len(directories) == len(set(directories))
    assert names(ad.discover_applications()) == ["Firefox", "Spotify"]


def test_xdg_folders_come_before_packaged_folders(fake_dirs):
    directories = ad.data_directories()
    assert directories[0] == fake_dirs["data_home"]
    assert directories[1] == fake_dirs["usr"]
    assert directories[-3:] == [
        fake_dirs["user_flatpak"], fake_dirs["flatpak"], fake_dirs["snap"],
    ]


def test_same_desktop_id_keeps_higher_priority_copy(fake_dirs):
    write_desktop(fake_dirs["usr"], "app.desktop", "From System")
    write_desktop(fake_dirs["flatpak"], "app.desktop", "From Flatpak")
    apps = ad.discover_applications()
    assert names(apps) == ["From System"]


def test_user_hidden_entry_hides_system_app(fake_dirs):
    write_desktop(fake_dirs["usr"], "app.desktop", "Thing")
    write_desktop(fake_dirs["data_home"], "app.desktop", "Thing", Hidden="true")
    assert ad.discover_applications() == []


@pytest.mark.parametrize("extra", [
    {"NoDisplay": "true"},
    {"Hidden": "true"},
    {"OnlyShowIn": "KDE;"},
    {"NotShowIn": "GNOME;"},
    {"TryExec": "definitely-not-a-real-program-xyz"},
    {"Type": "Link"},
])
def test_entries_that_must_be_hidden(fake_dirs, extra):
    write_desktop(fake_dirs["usr"], "app.desktop", "Thing", **extra)
    assert ad.discover_applications() == []


def test_only_show_in_current_desktop_is_shown(fake_dirs):
    write_desktop(fake_dirs["usr"], "app.desktop", "Thing", OnlyShowIn="GNOME;")
    assert names(ad.discover_applications()) == ["Thing"]


def test_broken_desktop_file_is_skipped(fake_dirs):
    apps = fake_dirs["usr"] / "applications"
    apps.mkdir()
    (apps / "broken.desktop").write_bytes(b"\xff\xfe not valid")
    (apps / "nosection.desktop").write_text("Name=Nope\n")
    write_desktop(fake_dirs["usr"], "good.desktop", "Good")
    assert names(ad.discover_applications()) == ["Good"]


def test_subfolder_desktop_id(fake_dirs):
    sub = fake_dirs["usr"] / "applications" / "kde4"
    sub.mkdir(parents=True)
    (sub / "thing.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Thing\nExec=true\n"
    )
    assert ad.discover_applications()[0]["desktop_id"] == "kde4-thing"


def test_localized_name(fake_dirs, monkeypatch):
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    write_desktop(fake_dirs["usr"], "app.desktop", "Files", **{"Name[de]": "Dateien"})
    assert names(ad.discover_applications()) == ["Dateien"]


def test_missing_folders_are_safe(fake_dirs, monkeypatch, tmp_path):
    monkeypatch.setattr(ad, "SYSTEM_FLATPAK_DATA_DIR", tmp_path / "gone")
    monkeypatch.setattr(ad, "SNAP_DATA_DIR", tmp_path / "also-gone")
    assert ad.discover_applications() == []


def test_group_applications_merges_same_name():
    apps = [
        {"desktop_id": "firefox", "name": "Firefox", "description": "Web",
         "generic_name": "Browser", "icon": "firefox", "source_file": "/a"},
        {"desktop_id": "org.mozilla.firefox", "name": "firefox", "description": "",
         "generic_name": "", "icon": "org.mozilla.firefox", "source_file": "/b"},
        {"desktop_id": "gedit", "name": "Text Editor", "description": "",
         "generic_name": "", "icon": "", "source_file": "/c"},
    ]
    grouped = ad.group_applications(apps)
    assert [g["name"] for g in grouped] == ["Firefox", "Text Editor"]
    assert [i["desktop_id"] for i in grouped[0]["installations"]] == [
        "firefox", "org.mozilla.firefox",
    ]
