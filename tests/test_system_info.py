# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the system abstraction layer's SystemInfo service."""

import pytest

from horizon.system.system_info import (
    KNOWN_TOOLS,
    SystemInfo,
    distro_from_os_release,
    parse_desktops,
    parse_meminfo,
    parse_os_release,
    parse_session_type,
)

ZORIN = """\
PRETTY_NAME="Zorin OS 18.1"
NAME="Zorin OS"
VERSION_ID="18"
VERSION="18.1"
VERSION_CODENAME=noble
ID=zorin
ID_LIKE="ubuntu debian"
UBUNTU_CODENAME=noble
"""

MINT = """\
NAME="Linux Mint"
VERSION="22 (Wilma)"
ID=linuxmint
ID_LIKE="ubuntu debian"
PRETTY_NAME="Linux Mint 22"
VERSION_ID="22"
VERSION_CODENAME=wilma
UBUNTU_CODENAME=noble
"""

UBUNTU = """\
PRETTY_NAME="Ubuntu 24.04.1 LTS"
NAME="Ubuntu"
VERSION_ID="24.04"
ID=ubuntu
ID_LIKE=debian
"""

FEDORA = """\
NAME="Fedora Linux"
VERSION_ID=41
ID=fedora
"""


def make_info(tmp_path, os_release=ZORIN, meminfo="MemTotal:       16303112 kB\n",
              gpus=(), environ=None, which=None, tools=KNOWN_TOOLS):
    """Build a SystemInfo that reads only fake files in tmp_path."""
    os_path = tmp_path / "os-release"
    if os_release is not None:
        os_path.write_text(os_release)

    mem_path = tmp_path / "meminfo"
    if meminfo is not None:
        mem_path.write_text(meminfo)

    drm = tmp_path / "drm"
    drm.mkdir(exist_ok=True)
    for name, vendor in gpus:
        device = drm / name / "device"
        device.mkdir(parents=True)
        if vendor is not None:
            (device / "vendor").write_text(vendor + "\n")

    return SystemInfo(
        os_release_paths=(os_path, tmp_path / "missing-os-release"),
        meminfo_path=mem_path,
        drm_dir=drm,
        environ=environ if environ is not None else {},
        which=which or (lambda name: None),
        tools=tools,
    )


# ---------------------------------------------------------------- distro

def test_parses_zorin_as_ubuntu_family(tmp_path):
    distro = make_info(tmp_path).snapshot().distro
    assert distro.id == "zorin"
    assert distro.pretty_name == "Zorin OS 18.1"
    assert distro.version_id == "18"
    assert distro.ubuntu_codename == "noble"
    assert distro.id_like == ("ubuntu", "debian")
    assert distro.is_ubuntu_family
    assert distro.is_debian_family


@pytest.mark.parametrize("text, ubuntu_family", [
    (MINT, True), (UBUNTU, True), (FEDORA, False),
])
def test_ubuntu_family_detection(text, ubuntu_family):
    distro = distro_from_os_release(parse_os_release(text))
    assert distro.is_ubuntu_family is ubuntu_family


def test_falls_back_to_second_os_release_path(tmp_path):
    fallback = tmp_path / "usr-lib-os-release"
    fallback.write_text(UBUNTU)
    info = SystemInfo(
        os_release_paths=(tmp_path / "nope", fallback),
        meminfo_path=tmp_path / "nope", drm_dir=tmp_path / "nope",
        environ={}, which=lambda n: None,
    )
    assert info.distro.id == "ubuntu"


def test_missing_os_release_gives_generic_linux(tmp_path):
    distro = make_info(tmp_path, os_release=None).snapshot().distro
    assert distro.id == "linux"
    assert distro.name == "Linux"
    assert not distro.is_ubuntu_family


def test_os_release_quoting_comments_and_junk():
    values = parse_os_release(
        "# comment\n\nNAME='Single Quoted'\nBROKEN LINE\n"
        'PRETTY_NAME="Has \\"escaped\\" quotes"\nBAD="unterminated\n'
    )
    assert values["NAME"] == "Single Quoted"
    assert values["PRETTY_NAME"] == 'Has "escaped" quotes'
    assert "BAD" not in values


# --------------------------------------------------------------- desktop

@pytest.mark.parametrize("env, friendly", [
    ({"XDG_CURRENT_DESKTOP": "zorin:GNOME"}, "GNOME"),
    ({"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, "Cinnamon"),
    ({"XDG_CURRENT_DESKTOP": "pop:COSMIC"}, "COSMIC"),
    ({"XDG_CURRENT_DESKTOP": "KDE"}, "KDE Plasma"),
    ({"XDG_CURRENT_DESKTOP": "SomethingNew"}, "SomethingNew"),
    ({"DESKTOP_SESSION": "xfce"}, "Xfce"),
    ({}, "Unknown"),
])
def test_desktop_detection(env, friendly):
    assert parse_desktops(env)[1] == friendly


def test_desktops_keeps_raw_list():
    assert parse_desktops({"XDG_CURRENT_DESKTOP": "zorin:GNOME"})[0] == ("zorin", "GNOME")


@pytest.mark.parametrize("env, session", [
    ({"XDG_SESSION_TYPE": "wayland"}, "wayland"),
    ({"XDG_SESSION_TYPE": "x11"}, "x11"),
    ({"XDG_SESSION_TYPE": "tty", "WAYLAND_DISPLAY": "wayland-0"}, "wayland"),
    ({"DISPLAY": ":0"}, "x11"),
    ({}, "unknown"),
])
def test_session_type(env, session):
    assert parse_session_type(env) == session


def test_snapshot_reports_wayland(tmp_path):
    snap = make_info(tmp_path, environ={"XDG_SESSION_TYPE": "wayland"}).snapshot()
    assert snap.is_wayland


# ------------------------------------------------------------------- GPU

def test_hybrid_gpus_and_connectors_ignored(tmp_path):
    info = make_info(tmp_path, gpus=[
        ("card0", "0x8086"),
        ("card1", "0x10de"),
        ("card0-eDP-1", "0x8086"),   # a connector, not a card
        ("renderD128", "0x8086"),
    ])
    snap = info.snapshot()
    assert [g.card for g in snap.gpus] == ["card0", "card1"]
    assert snap.gpu_vendors == ("Intel", "NVIDIA")


def test_gpu_vendors_are_distinct_and_unknown_is_other(tmp_path):
    snap = make_info(tmp_path, gpus=[
        ("card0", "0x1002"), ("card1", "0x1002"), ("card2", "0xabcd"),
    ]).snapshot()
    assert snap.gpu_vendors == ("AMD", "Other")


def test_cards_sorted_numerically(tmp_path):
    snap = make_info(tmp_path, gpus=[("card10", "0x1002"), ("card2", "0x8086")]).snapshot()
    assert [g.card for g in snap.gpus] == ["card2", "card10"]


def test_missing_drm_and_vendor_files_are_safe(tmp_path):
    snap = make_info(tmp_path, gpus=[("card0", None)]).snapshot()
    assert snap.gpus == ()
    info = SystemInfo(os_release_paths=(), meminfo_path=tmp_path / "x",
                      drm_dir=tmp_path / "no-drm", environ={}, which=lambda n: None)
    assert info.snapshot().gpus == ()


# ------------------------------------------------------------------- RAM

def test_ram(tmp_path):
    snap = make_info(tmp_path, meminfo="MemTotal:       16303112 kB\nMemFree: 1 kB\n").snapshot()
    assert snap.ram_bytes == 16303112 * 1024
    assert snap.ram_gib == pytest.approx(15.5, abs=0.1)


def test_ram_missing(tmp_path):
    snap = make_info(tmp_path, meminfo=None).snapshot()
    assert snap.ram_bytes is None
    assert snap.ram_gib is None
    assert parse_meminfo("garbage") is None


# ----------------------------------------------------------------- tools

def test_tools_found_and_missing(tmp_path):
    installed = {"apt": "/usr/bin/apt", "flatpak": "/usr/bin/flatpak"}
    snap = make_info(tmp_path, which=installed.get).snapshot()
    assert set(snap.tools) == set(KNOWN_TOOLS)
    assert snap.has_tool("apt")
    assert snap.tool_path("flatpak") == "/usr/bin/flatpak"
    assert not snap.has_tool("timeshift")
    assert snap.tool_path("snap") is None
    assert snap.as_dict()["tools"]["timeshift"] is False


def test_which_errors_count_as_missing(tmp_path):
    def broken(name):
        raise OSError("PATH unreadable")

    info = make_info(tmp_path, which=broken)
    assert not info.has_tool("apt")
    assert not info.has_tool("something-else")


def test_tools_are_never_run(tmp_path, monkeypatch):
    import subprocess

    def forbidden(*args, **kwargs):
        raise AssertionError("SystemInfo must not run programs")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    SystemInfo().snapshot()  # the real system, read-only


# --------------------------------------------------------------- caching

def test_snapshot_is_cached_until_refresh(tmp_path):
    calls = []

    def which(name):
        calls.append(name)
        return None

    info = make_info(tmp_path, which=which)
    first = info.snapshot()
    assert info.snapshot() is first
    assert len(calls) == len(KNOWN_TOOLS)

    (tmp_path / "os-release").write_text(UBUNTU)
    assert info.snapshot().distro.id == "zorin"
    assert info.refresh().distro.id == "ubuntu"
    assert info.snapshot() is not first


def test_snapshot_is_read_only(tmp_path):
    snap = make_info(tmp_path).snapshot()
    with pytest.raises(Exception):
        snap.desktop = "Other"
    with pytest.raises(TypeError):
        snap.tools["apt"] = "/bin/evil"


def test_as_dict_is_plain_data(tmp_path):
    data = make_info(tmp_path, gpus=[("card0", "0x8086")]).snapshot().as_dict()
    assert data["distro"]["id"] == "zorin"
    assert data["gpu_vendors"] == ["Intel"]
    assert isinstance(data["tools"], dict)


def test_real_system_does_not_crash():
    snap = SystemInfo().snapshot()
    assert snap.distro.id
    assert snap.session_type in ("wayland", "x11", "unknown")
