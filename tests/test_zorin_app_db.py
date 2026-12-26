# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading Zorin OS's Windows-app list where it is (horizon/system/zorin_app_db.py;
Dec 26, 0.6.14). Fixtures in Zorin's format; the real file only if this PC
has it, and only read."""

import json

import pytest

from horizon.system import zorin_app_db as z

ENTRIES = [
    {"regex": {"windows": "spotifysetup.*.exe"}, "name": "Spotify",
     "flatpak": {"remote": "flathub", "id": "com.spotify.Client"}, "desktopLauncher": "spotify_spotify.desktop"},
    {"regex": {"windows": "apache_openoffice.*.exe"}, "name": "Apache OpenOffice",
     "desktopLauncher": "libreoffice-startcenter.desktop", "apt": "libreoffice", "alternative": {"name": "LibreOffice"}},
    {"regex": {"windows": "msteamssetup.*.exe"}, "name": "Microsoft Teams",
     "webLink": {"href": "https://teams.microsoft.com/"}, "mainMessage": "You can use Microsoft Teams on the web"},
    {"regex": {"windows": "dropbox.*.exe"}, "name": "Dropbox website",
     "webLink": {"href": "https://www.dropbox.com/install?os=lnx"}},
    {"regex": {"windows": ".*(avast|norton).*.exe"}, "mainMessage": "Zorin OS is already resistant to Windows viruses",
     "noButton": True},
    {"regex": {"windows": "euro.*.exe"}, "name": "Euro-Office download page",
     "desktopLauncher": "euro-office.desktop", "webLink": {"href": "https://example.org/releases"}},
    {"regex": {"windows": "distance.*.exe"}, "name": "Distance", "steam": "233610",
     "desktopLauncher": "steam.desktop", "alternative": {"name": "on Steam"}},
    # Not usable: no name, a plain-http link, a strange flatpak id, a package name with spaces.
    {"regex": {"windows": "x.exe"}, "flatpak": {"remote": "flathub", "id": "org.example.App"}},
    {"regex": {"windows": "y.exe"}, "name": "Plain Link", "webLink": {"href": "http://example.org"}},
    {"regex": {"windows": "z.exe"}, "name": "Odd", "flatpak": {"remote": "flathub", "id": "rm -rf /"},
     "apt": "two words"},
    "not an entry",
]


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app_db.json"
    path.write_text(json.dumps(ENTRIES), encoding="utf-8")
    return path


def test_reads_apps_and_websites(db):
    apps = {a.name: a for a in z.load(db)}
    assert set(apps) == {"Spotify", "Apache OpenOffice", "Microsoft Teams", "Dropbox", "Euro-Office"}
    assert apps["Spotify"].has_linux_app and apps["Spotify"].app_id == "com.spotify.Client"
    office = apps["Apache OpenOffice"]
    assert office.linux_name == "LibreOffice" and office.package == "libreoffice"
    assert office.app_id == "libreoffice-startcenter"          # the launcher's AppStream id
    teams = apps["Microsoft Teams"]
    assert not teams.has_linux_app and teams.web_href == "https://teams.microsoft.com/"
    assert teams.web_message == "You can use Microsoft Teams on the web."


def test_names_lose_link_words():
    assert z.clean_name("Dropbox website") == "Dropbox"
    assert z.clean_name("Nextcloud Office download page") == "Nextcloud Office"
    assert z.clean_name("Adobe Photoshop CS6 installer") == "Adobe Photoshop CS6"


def test_a_launcher_alone_is_not_an_app_to_install(db):
    euro = next(a for a in z.load(db) if a.name == "Euro-Office")
    assert not euro.has_linux_app and euro.web_href     # offered as its website


def test_skips_the_antivirus_note_and_anything_odd(db):
    names = [a.name for a in z.load(db)]
    assert "Plain Link" not in names and "Odd" not in names and "Distance" not in names
    assert all(names)


@pytest.mark.parametrize("content", ["", "{not json", json.dumps({"apps": []}), json.dumps([1, 2, 3]),
                                     "\udcff"])
def test_broken_files_give_nothing(tmp_path, content):
    path = tmp_path / "app_db.json"
    path.write_bytes(content.encode("utf-8", "surrogateescape"))
    assert z.load(path) == []


def test_missing_or_huge_files_give_nothing(tmp_path):
    assert z.load(tmp_path / "nowhere.json") == []
    big = tmp_path / "big.json"
    big.write_text("[" + " " * (z.MAX_BYTES + 1) + "]")
    assert z.load(big) == []
    assert z.load(tmp_path) == []                       # a folder


def test_only_reads(db, monkeypatch):
    before = db.read_bytes()
    opened = []
    real_open = open

    def watch(file, mode="r", *args, **kwargs):
        opened.append(mode)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", watch)
    z.load(db)
    assert all("w" not in m and "a" not in m and "+" not in m for m in opened)
    assert db.read_bytes() == before
    assert list(db.parent.iterdir()) == [db]            # no copy made


@pytest.mark.skipif(not z.ZORIN_APP_DB.is_file(), reason="Zorin's list is only on Zorin OS")
def test_this_zorin_pc_s_list_reads():
    apps = z.load()
    assert len(apps) > 300
    assert any(a.name == "Spotify" and a.has_linux_app for a in apps)
