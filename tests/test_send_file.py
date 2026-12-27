# SPDX-License-Identifier: GPL-3.0-or-later
"""Send a big file (horizon/system/sharing_apps.py, horizon/send_file_service.py;
Dec 26, 0.6.20). Everstead only points to apps and installs them through
the usual Install apps card: it never sends files itself."""

import pytest

from horizon.send_file_service import SendFileService
from horizon.system import sharing_apps as sa


def status(known, firewall=False, dirs=(), paired=None, vpn=False):
    return SendFileService(lambda: known, firewall=lambda: firewall, dirs=lambda: list(dirs),
                           paired=lambda app: paired, vpn=lambda: vpn).status()


def test_nothing_installed_offers_both_apps_through_install_apps():
    st = status([])
    assert st["localsend"] == {"key": "localsend", "name": "LocalSend", "installed": False, "desktopId": "",
                               "installId": "org.localsend.localsend_app", "search": "LocalSend"}
    assert st["warp"]["installId"] == "app.drey.Warp" and not st["warp"]["installed"]
    assert st["phoneLink"] == {} and st["firewall"] is False


def test_installed_apps_open():
    st = status(["org.localsend.localsend_app.desktop", "app.drey.Warp.desktop"])
    assert st["localsend"]["installed"] and st["localsend"]["desktopId"] == "org.localsend.localsend_app.desktop"
    assert st["warp"]["desktopId"] == "app.drey.Warp.desktop"


@pytest.mark.parametrize("desktop_id, name", [
    ("zorin-connect.desktop", "Zorin Connect"),                                       # Zorin OS
    ("org.gnome.Shell.Extensions.GSConnect.Preferences.desktop", "GSConnect"),        # Ubuntu, Pop!_OS
    ("org.kde.kdeconnect.app.desktop", "KDE Connect"),                                # others
])
def test_the_systems_own_phone_link_is_named(desktop_id, name):
    link = status([desktop_id])["phoneLink"]
    assert link["name"] == name and link["desktopId"] == desktop_id and link["paired"] == "unknown"


def test_phone_links_are_never_offered_for_install():
    assert all(not app.install_id for app in sa.PHONE_LINKS)


def test_firewall_is_read_never_changed(tmp_path):
    conf = tmp_path / "ufw.conf"
    assert sa.firewall_on(conf) is False                     # no firewall installed
    conf.write_text("# comment\nENABLED=no\nLOGLEVEL=low\n")
    assert sa.firewall_on(conf) is False
    conf.write_text("ENABLED=yes\n")
    assert sa.firewall_on(conf) is True
    assert status([], firewall=True)["firewall"] is True


def test_a_broken_app_list_shows_get_buttons():
    def broken():
        raise RuntimeError
    st = SendFileService(broken, firewall=lambda: False, dirs=lambda: []).status()
    assert not st["localsend"]["installed"] and not st["warp"]["installed"]


def test_the_page_says_it_uses_the_internet_and_restarts_plainly():
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "qml" / "SendFilePage.qml").read_text()
    assert "This uses the internet." in page
    assert "If the transfer is interrupted, it starts again from the beginning." in page
    assert "no internet and no account" in page
    assert "A VPN, or its kill switch, can stop devices on your Wi-Fi finding each" in page


# --- 0.6.21 ---------------------------------------------------

def test_the_app_lists_ids_without_desktop_are_matched():
    """The app list names apps "zorin-connect", not "zorin-connect.desktop"."""
    st = status(["zorin-connect", "org.localsend.localsend_app", "app.drey.Warp"])
    assert st["localsend"]["installed"] and st["localsend"]["desktopId"] == "org.localsend.localsend_app.desktop"
    assert st["warp"]["installed"]
    assert st["phoneLink"]["name"] == "Zorin Connect" and st["phoneLink"]["desktopId"] == "zorin-connect.desktop"


@pytest.mark.parametrize("folder", ["user_flatpak", "system_flatpak", "snap"])
def test_a_just_installed_app_is_seen_from_its_desktop_file(tmp_path, folder):
    """Installed a moment ago, before the app list was read again."""
    d = tmp_path / folder
    d.mkdir()
    name = "localsend_localsend.desktop" if folder == "snap" else "org.localsend.localsend_app.desktop"
    (d / name).write_text("[Desktop Entry]\n")
    (d / "app.drey.Warp.desktop").write_text("[Desktop Entry]\n")
    st = status([], dirs=[d])
    assert st["localsend"]["installed"] and st["localsend"]["desktopId"] == name
    assert st["warp"]["installed"]


def test_desktop_folders_include_both_flatpaks_and_snap(tmp_path):
    dirs = [str(d) for d in sa.desktop_dirs({"XDG_DATA_DIRS": "/usr/share"}, home=tmp_path)]
    assert str(tmp_path / ".local/share/flatpak/exports/share/applications") in dirs
    assert "/var/lib/flatpak/exports/share/applications" in dirs
    assert "/var/lib/snapd/desktop/applications" in dirs
    assert "/usr/share/applications" in dirs and str(tmp_path / ".local/share/applications") in dirs


def test_zorin_connect_is_found_from_its_hidden_extension_files_too(tmp_path):
    (tmp_path / "org.gnome.Shell.Extensions.ZorinConnect.Preferences.desktop").write_text("[Desktop Entry]\n")
    link = status([], dirs=[tmp_path])["phoneLink"]
    assert link["name"] == "Zorin Connect"
    assert link["desktopId"] == "org.gnome.Shell.Extensions.ZorinConnect.Preferences.desktop"


@pytest.mark.parametrize("paired, said", [(True, "yes"), (False, "no"), (None, "unknown")])
def test_the_phone_link_says_whether_a_phone_is_paired(paired, said):
    assert status(["zorin-connect"], paired=paired)["phoneLink"]["paired"] == said


@pytest.mark.parametrize("text, paired", [("@as []", False), ("['a1b2c3']", True), ("", None),
                                          ("No such schema", None)])
def test_pairing_is_read_from_gsettings(text, paired):
    zorin = sa.PHONE_LINKS[0]
    assert sa.phone_paired(zorin, run=lambda schema: text) is paired


def test_open_starts_only_fixed_desktop_ids():
    started = []
    service = SendFileService(lambda: ["zorin-connect"], firewall=lambda: False, dirs=lambda: [],
                              paired=lambda app: False, popen=lambda argv, **kw: started.append(argv),
                              which=lambda name: "/usr/bin/" + name)
    service.status()
    assert service.open("zorin_connect") == ""
    assert started == [["/usr/bin/gtk-launch", "zorin-connect"]]
    assert service.open("localsend") != "" and service.open("rm -rf") != ""
    assert len(started) == 1


def test_the_page_checks_again_when_shown_and_on_focus():
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "qml" / "SendFilePage.qml").read_text()
    assert "StackView.onActivated: { shownAt = Date.now(); refresh() }" in page
    assert "Qt.ApplicationActive" in page
    assert '"Pair your phone first"' in page


def _net(tmp_path, devices):
    for name, kind, flags in devices:
        d = tmp_path / name
        d.mkdir()
        (d / "type").write_text(kind + "\n")
        (d / "flags").write_text(flags + "\n")
    return tmp_path


@pytest.mark.parametrize("devices, on", [
    ([("lo", "772", "0x9"), ("enp8s0", "1", "0x1003")], False),                        # no VPN
    ([("enp8s0", "1", "0x1003"), ("surfshark_wg", "65534", "0x91")], True),            # Surfshark (WireGuard)
    ([("tun0", "65534", "0x1091")], True),                                             # OpenVPN
    ([("wg0", "65534", "0x90")], False),                                               # switched off
    ([("nordlynx", "65534", "0x91")], True),
    ([("docker0", "1", "0x1003")], False),
])
def test_a_vpn_is_noticed_read_only(tmp_path, devices, on):
    assert sa.vpn_active(_net(tmp_path, devices)) is on


def test_the_vpn_note_shows_only_while_a_vpn_is_on():
    assert status([], vpn=True)["vpn"] is True and status([])["vpn"] is False
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "qml" / "SendFilePage.qml").read_text()
    assert "visible: sendPage.st.vpn === true" in page


def test_the_page_names_other_ways_if_localsend_doesnt_open():
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "qml" / "SendFilePage.qml").read_text()
    assert '"If LocalSend doesn\'t open, try " + sendPage.st.phoneLink.name' in page
    assert '"If LocalSend doesn\'t open, try Warp instead."' in page
