# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for device Settings buttons: which settings page each device opens,
on Zorin/GNOME, Linux Mint (Cinnamon) and Pop!_OS (COSMIC)."""

from __future__ import annotations

from pathlib import Path

import pytest

from horizon.device_discovery import bluetooth_adapters, parse_input_devices, usb_kind
from horizon.system import settings_panels as sp
from horizon.system.settings_app import SettingsSystem, open_settings_panel

# Panels installed on Zorin OS 18 (gnome-control-center 46), from /usr/share/applications.
ZORIN_GNOME_PANELS = [
    "about", "applications", "background", "bluetooth", "color", "datetime", "display",
    "keyboard", "mouse", "multitasking", "network", "notifications", "online-accounts",
    "power", "printers", "privacy", "region", "search", "sharing", "sound", "system",
    "universal-access", "users", "wacom", "wifi", "wwan",
]

# Cinnamon settings modules on Linux Mint 22 (/usr/share/cinnamon/cinnamon-settings/modules).
MINT_CINNAMON_MODULES = [
    "accessibility", "actions", "applets", "backgrounds", "calendar", "default", "desklets",
    "desktop", "display", "effects", "extensions", "fonts", "general", "gestures", "hotcorner",
    "info", "keyboard", "mouse", "network", "nightlight", "notifications", "panel", "power",
    "privacy", "screensaver", "sound", "startup", "themes", "user", "windows", "workspaces",
]

ALL_DEVICE_KINDS = ["display", "audio", "wired", "wifi", "bluetooth", "printer",
                    "keyboard", "mouse", "touchpad", "storage", "other"]


def which_from(*programs):
    found = {name: f"/usr/bin/{name}" for name in programs}
    return lambda name: found.get(name)


@pytest.fixture
def zorin(tmp_path):
    share = tmp_path / "zorin-share"
    (share / "applications").mkdir(parents=True)
    for panel in ZORIN_GNOME_PANELS:
        (share / "applications" / f"gnome-{panel}-panel.desktop").write_text("[Desktop Entry]\n")
    return share


@pytest.fixture
def mint(tmp_path):
    share = tmp_path / "mint-share"
    modules = share / "cinnamon" / "cinnamon-settings" / "modules"
    modules.mkdir(parents=True)
    for module in MINT_CINNAMON_MODULES:
        (modules / f"cs_{module}.py").write_text("")
    return share


# ----------------------------------------------------------------------
# Which desktop
# ----------------------------------------------------------------------


@pytest.mark.parametrize("value,desktop", [
    ("zorin:GNOME", sp.GNOME),
    ("ubuntu:GNOME", sp.GNOME),
    ("GNOME", sp.GNOME),
    ("X-Cinnamon", sp.CINNAMON),
    ("pop:COSMIC", sp.COSMIC),
    ("COSMIC", sp.COSMIC),
    ("KDE", None),
    ("", None),
])
def test_detect_desktop(value, desktop):
    assert sp.detect_desktop(value) == desktop


# ----------------------------------------------------------------------
# Device -> settings page, per desktop
# ----------------------------------------------------------------------


EXPECTED_PAGES = {
    "display": "display", "audio": "sound", "wired": "network", "wifi": "wifi",
    "bluetooth": "bluetooth", "printer": "printers", "keyboard": "keyboard",
    "mouse": "mouse", "touchpad": "mouse", "storage": "", "other": "",
}


def test_zorin_gnome_every_device(zorin):
    pages = sp.available_pages(sp.GNOME, which_from("gnome-control-center"), [zorin])
    for kind in ALL_DEVICE_KINDS:
        assert sp.settings_for_device(kind, pages) == EXPECTED_PAGES[kind], kind
    assert pages["wifi"].argv == ("/usr/bin/gnome-control-center", "wifi")
    assert pages["mouse"].name == "Mouse & Touchpad"
    assert pages["printers"].argv == ("/usr/bin/gnome-control-center", "printers")


def test_gnome_panel_that_is_not_installed_gets_no_button(zorin):
    (zorin / "applications" / "gnome-wifi-panel.desktop").unlink()
    pages = sp.available_pages(sp.GNOME, which_from("gnome-control-center"), [zorin])
    assert sp.settings_for_device("wifi", pages) == ""
    assert sp.settings_for_device("wired", pages) == "network"


def test_gnome_without_settings_app_gets_no_buttons(zorin):
    pages = sp.available_pages(sp.GNOME, which_from(), [zorin])
    assert pages == {}
    assert all(sp.settings_for_device(kind, pages) == "" for kind in ALL_DEVICE_KINDS)


def test_mint_cinnamon_every_device(mint):
    pages = sp.available_pages(
        sp.CINNAMON, which_from("cinnamon-settings", "blueman-manager", "system-config-printer"), [mint])
    for kind in ALL_DEVICE_KINDS:
        assert sp.settings_for_device(kind, pages) == EXPECTED_PAGES[kind], kind
    assert pages["display"].argv == ("/usr/bin/cinnamon-settings", "display")
    assert pages["wifi"].argv == ("/usr/bin/cinnamon-settings", "network")
    assert pages["bluetooth"].argv == ("/usr/bin/blueman-manager",)
    assert pages["printers"].argv == ("/usr/bin/system-config-printer",)
    assert pages["background"].argv == ("/usr/bin/cinnamon-settings", "backgrounds")


def test_mint_without_blueman_or_printer_tool(mint):
    pages = sp.available_pages(sp.CINNAMON, which_from("cinnamon-settings"), [mint])
    assert sp.settings_for_device("bluetooth", pages) == ""
    assert sp.settings_for_device("printer", pages) == ""
    assert sp.settings_for_device("audio", pages) == "sound"


def test_mint_missing_module_gets_no_button(mint):
    (mint / "cinnamon" / "cinnamon-settings" / "modules" / "cs_mouse.py").unlink()
    pages = sp.available_pages(sp.CINNAMON, which_from("cinnamon-settings"), [mint])
    assert sp.settings_for_device("mouse", pages) == ""
    assert sp.settings_for_device("touchpad", pages) == ""


def test_pop_cosmic_every_device(tmp_path):
    pages = sp.available_pages(sp.COSMIC, which_from("cosmic-settings", "system-config-printer"), [tmp_path])
    for kind in ALL_DEVICE_KINDS:
        assert sp.settings_for_device(kind, pages) == EXPECTED_PAGES[kind], kind
    assert pages["wifi"].argv == ("/usr/bin/cosmic-settings", "wireless")
    assert pages["network"].argv == ("/usr/bin/cosmic-settings", "wired")
    assert pages["printers"].argv == ("/usr/bin/system-config-printer",)


def test_cosmic_without_printer_tool_has_no_printer_button(tmp_path):
    pages = sp.available_pages(sp.COSMIC, which_from("cosmic-settings"), [tmp_path])
    assert sp.settings_for_device("printer", pages) == ""
    assert sp.settings_for_device("display", pages) == "display"


def test_unknown_desktop_gets_no_buttons(zorin):
    pages = sp.available_pages(None, which_from("gnome-control-center"), [zorin])
    assert pages == {}


def test_tables_are_complete_and_only_use_known_pages():
    for desktop, table in sp.PAGES.items():
        # Every page but Sharing is on every desktop (Linux Mint has no Sharing module).
        assert set(table) | {"sharing"} == set(sp.SETTINGS_PAGES), desktop
    assert "sharing" in sp.PAGES[sp.GNOME]
    for kind, page in sp.DEVICE_SETTINGS.items():
        assert page is None or page in sp.SETTINGS_PAGES, kind
    assert sp.DEVICE_SETTINGS["storage"] is None          # Drives page comes later


def test_unapproved_page_is_never_resolved(zorin):
    assert sp.resolve("users", sp.GNOME, which_from("gnome-control-center"), [zorin]) is None
    assert sp.resolve("; reboot", sp.GNOME, which_from("gnome-control-center"), [zorin]) is None


# ----------------------------------------------------------------------
# Opening: GNOME keeps its bring-to-front fix; others simply start
# ----------------------------------------------------------------------


def _system(desktop, which, folders, launched, ran, tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir(exist_ok=True)
    return SettingsSystem(
        which=which, uid=lambda: 1000, proc_root=proc,
        run=lambda argv, timeout: ran.append(list(argv)) or True,
        launch=lambda argv: launched.append(list(argv)) or True,
        send=lambda pid, sig: None, sleep=lambda s: None,
        desktop=lambda: desktop, folders=folders,
    )


def test_opening_on_cinnamon_starts_cinnamon_settings(tmp_path, mint):
    launched, ran = [], []
    system = _system(sp.CINNAMON, which_from("cinnamon-settings"), [mint], launched, ran, tmp_path)
    result = open_settings_panel("keyboard", system)
    assert result.ok and result.message == "Opening Keyboard settings…"
    assert launched == [["/usr/bin/cinnamon-settings", "keyboard"]] and ran == []


def test_opening_on_cosmic_starts_cosmic_settings(tmp_path):
    launched, ran = [], []
    system = _system(sp.COSMIC, which_from("cosmic-settings"), [tmp_path], launched, ran, tmp_path)
    assert open_settings_panel("wifi", system).ok
    assert launched == [["/usr/bin/cosmic-settings", "wireless"]]


def test_opening_a_missing_page_says_so(tmp_path, mint):
    launched, ran = [], []
    system = _system(sp.CINNAMON, which_from("cinnamon-settings"), [mint], launched, ran, tmp_path)
    result = open_settings_panel("bluetooth", system)          # no Blueman
    assert not result.ok and "Could not find the Bluetooth settings" in result.message
    assert launched == []


def test_opening_on_an_unknown_desktop_says_so(tmp_path):
    launched, ran = [], []
    system = _system(None, which_from("gnome-control-center"), [tmp_path], launched, ran, tmp_path)
    result = open_settings_panel("sound", system)
    assert not result.ok and "doesn't know how to open settings" in result.message
    assert launched == []


def test_new_pages_are_approved():
    from horizon.application_launcher import ApplicationLauncher
    for page in ("wifi", "keyboard", "mouse"):
        assert page in ApplicationLauncher.SETTINGS_PANELS


# ----------------------------------------------------------------------
# Finding keyboards, mice, touchpads and Bluetooth adapters
# ----------------------------------------------------------------------

# From a real PC (Zorin 18), shortened.
DESKTOP_INPUT = """I: Bus=0019 Vendor=0000 Product=0001 Version=0000
N: Name="Power Button"
S: Sysfs=/devices/LNXSYSTM:00/LNXPWRBN:00/input/input0
H: Handlers=kbd event0

I: Bus=0003 Vendor=1a2c Product=4094 Version=0110
N: Name="SEMICO USB Keyboard"
S: Sysfs=/devices/pci0000:00/usb1/1-5/1-5:1.0/input/input3
H: Handlers=sysrq kbd event3 leds

I: Bus=0003 Vendor=1a2c Product=4094 Version=0110
N: Name="SEMICO USB Keyboard Consumer Control"
S: Sysfs=/devices/pci0000:00/usb1/1-5/1-5:1.1/input/input4
H: Handlers=kbd event4

I: Bus=0003 Vendor=1a2c Product=4094 Version=0110
N: Name="SEMICO USB Keyboard"
S: Sysfs=/devices/pci0000:00/usb1/1-5/1-5:1.1/input/input6
H: Handlers=sysrq kbd event6

I: Bus=0003 Vendor=04d9 Product=a241 Version=0111
N: Name="HT MS"
S: Sysfs=/devices/pci0000:00/usb1/1-6/1-6:1.0/input/input7
H: Handlers=mouse0 event7

I: Bus=0003 Vendor=04d9 Product=a241 Version=0111
N: Name="HT MS Keyboard"
S: Sysfs=/devices/pci0000:00/usb1/1-6/1-6:1.1/input/input8
H: Handlers=sysrq kbd event8

I: Bus=0019 Vendor=0000 Product=0000 Version=0000
N: Name="Eee PC WMI hotkeys"
S: Sysfs=/devices/platform/eeepc-wmi/input/input10
H: Handlers=rfkill kbd event10
"""

# A typical laptop, plus a virtual device that must be ignored.
LAPTOP_INPUT = """N: Name="AT Translated Set 2 keyboard"
S: Sysfs=/devices/platform/i8042/serio0/input/input3
H: Handlers=sysrq kbd leds event3

N: Name="SYNA8004:00 06CB:CD8B Touchpad"
S: Sysfs=/devices/platform/i2c/input/input12
H: Handlers=mouse1 event12

N: Name="SYNA8004:00 06CB:CD8B Mouse"
S: Sysfs=/devices/platform/i2c/input/input11
H: Handlers=mouse0 event11

N: Name="ydotoold virtual device"
S: Sysfs=/devices/virtual/input/input30
H: Handlers=sysrq kbd mouse2 event30
"""


def test_input_devices_on_a_desktop_pc():
    assert parse_input_devices(DESKTOP_INPUT) == [
        ("mouse", "HT MS"),
        ("keyboard", "SEMICO USB Keyboard"),
    ]


def test_input_devices_on_a_laptop():
    assert parse_input_devices(LAPTOP_INPUT) == [
        ("touchpad", "SYNA8004:00 06CB:CD8B Touchpad"),
        ("mouse", "SYNA8004:00 06CB:CD8B Mouse"),
        ("keyboard", "AT Translated Set 2 keyboard"),
    ]


def test_input_devices_empty():
    assert parse_input_devices("") == []


def test_bluetooth_adapters_from_sys(tmp_path):
    root = tmp_path / "bluetooth"
    for hci, product, soft in (("hci0", "Wireless_Device", "0"), ("hci1", "Edimax Bluetooth Adapter", "1")):
        usb = tmp_path / "usb" / hci
        (usb / "iface").mkdir(parents=True)
        (usb / "product").write_text(product + "\n")
        entry = root / hci
        (entry / "rfkill0").mkdir(parents=True)
        (entry / "rfkill0" / "soft").write_text(soft + "\n")
        (entry / "device").symlink_to(usb / "iface")
    (root / "hci0:256").mkdir()                       # a connection, not an adapter
    assert bluetooth_adapters(root) == [("Wireless Device", True), ("Edimax Bluetooth Adapter", False)]
    assert bluetooth_adapters(tmp_path / "missing") == []


@pytest.mark.parametrize("name,kind", [
    ("Edimax Technology Co., Ltd Edimax Bluetooth Adapter", "bluetooth"),
    ("China Resource Semico Co., Ltd USB Keyboard", "keyboard"),
    ("Logitech, Inc. M105 Optical Mouse", "mouse"),
    ("Apple, Inc. Magic Trackpad 2", "touchpad"),
    ("Canon, Inc. D570 UFRII LT", "other"),
])
def test_usb_kind(name, kind):
    assert usb_kind(name) == kind
