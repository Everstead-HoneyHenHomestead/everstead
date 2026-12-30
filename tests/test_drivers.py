# SPDX-License-Identifier: GPL-3.0-or-later
"""Recommended drivers (horizon/system/drivers.py, horizon/drivers_service.py;
Dec 26, 0.6.18). Pretend ubuntu-drivers output: nothing is installed."""

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.drivers_service import DriversService, describe, drivers_tool
from horizon.system import drivers as dr

NVIDIA = """== /sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0 ==
modalias : pci:v000010DEd00001F08sv00001458sd00003FC9bc03sc00i00
vendor   : NVIDIA Corporation
model    : TU106 [GeForce RTX 2060 Rev. A]
driver   : nvidia-driver-550 - distro non-free recommended
driver   : nvidia-driver-535 - distro non-free
driver   : xserver-xorg-video-nouveau - distro free builtin
"""
BROADCOM = """== /sys/devices/pci0000:00/0000:00:1c.2/0000:03:00.0 ==
modalias : pci:v000014E4d000043B1sv00001028sd00000018bc02sc80i00
vendor   : Broadcom Inc. and subsidiaries
model    : BCM4352 802.11ac Wireless Network Adapter
driver   : bcmwl-kernel-source - distro non-free recommended
"""
BUILTIN = """== /sys/devices/pci0000:00/0000:00:02.0 ==
vendor   : Intel Corporation
model    : UHD Graphics 620
driver   : xserver-xorg-video-intel - distro free builtin recommended
"""


class Tools:
    def __init__(self, devices="", installed=(), secure_boot=False, versions=None):
        self.devices, self.installed, self.secure_boot = devices, set(installed), secure_boot
        self.versions = {"nvidia-driver-550": "550.163.01-0ubuntu0.24.04.2",
                         "bcmwl-kernel-source": "6.30.223.271-23ubuntu1"} if versions is None else versions
        self.calls = []

    def run(self, argv, timeout=60):
        self.calls.append(argv)
        tool = Path(argv[0]).name
        if tool == "ubuntu-drivers" and argv[1:] == ["list", "--recommended"]:
            return 0, "".join(d.recommended.package + "\n" for d in dr.parse_devices(self.devices)
                              if d.recommended and not d.recommended.builtin)
        if tool == "ubuntu-drivers":
            return 0, self.devices
        if tool == "apt-cache":
            return 0, "".join(f"{p}:\n  Installed: (none)\n  Candidate: {self.versions.get(p, '(none)')}\n"
                              for p in argv[2:])
        if tool == "dpkg-query":
            return 0, "".join(f"{p} {'install ok installed' if p in self.installed else 'unknown ok not-installed'}\n"
                              for p in argv[3:])
        if tool == "mokutil":
            return 0, "SecureBoot enabled\n" if self.secure_boot else "SecureBoot disabled\n"
        return 1, ""


def which_all(name):
    return f"/usr/bin/{name}"


def scan(tools, which=which_all):
    return dr.scan(run=tools.run, which=which)


TOOL = "Software & Updates → Additional Drivers"


def test_nvidia_card_needs_its_driver_in_plain_words():
    report = scan(Tools(NVIDIA))
    assert report.devices[0].label == "Your NVIDIA graphics card (GeForce RTX 2060)"
    assert [d.recommended.package for d in report.needed] == ["nvidia-driver-550"]
    status = describe(report, TOOL)
    assert status["state"] == "needed" and status["canInstall"] is True
    assert status["text"].startswith("Your NVIDIA graphics card (GeForce RTX 2060) works better with an extra driver")
    assert "restore point first" in status["text"] and "restart" in status["text"]
    assert status["devices"] == [{"label": "Your NVIDIA graphics card (GeForce RTX 2060)",
                                  "state": "Not installed yet", "package": "nvidia-driver-550",
                                  "inUse": "No driver in use now"}]
    assert status["plan"] == [{"package": "nvidia-driver-550", "version": "550.163.01-0ubuntu0.24.04.2"}]
    assert status["planText"] == "nvidia-driver-550=550.163.01-0ubuntu0.24.04.2\n"
    assert status["cardText"] == ("Your NVIDIA graphics card (GeForce RTX 2060): no driver in use now.\n"
                                  "Will install exactly:\n• nvidia-driver-550 version 550.163.01-0ubuntu0.24.04.2")


def test_installed_driver_means_nothing_to_do():
    status = describe(scan(Tools(NVIDIA, installed=("nvidia-driver-550",))), TOOL)
    assert status["state"] == "ok" and not status["canInstall"]
    assert status["devices"][0]["state"] == "Installed"


def test_built_in_drivers_need_nothing():
    status = describe(scan(Tools(BUILTIN)), TOOL)
    assert status["state"] == "ok" and status["devices"][0]["state"] == "Built into Linux"


def test_nothing_recommended_on_this_kind_of_pc():
    status = describe(scan(Tools("")), TOOL)
    assert status["title"] == "Your computer has the drivers it needs"


def test_secure_boot_and_a_driver_built_on_this_pc_goes_to_the_system_tool():
    report = scan(Tools(BROADCOM, secure_boot=True))
    assert report.devices[0].label == "Your Broadcom Wi-Fi card (BCM4352 802.11ac Wireless Network Adapter)"
    status = describe(report, TOOL)
    assert status["state"] == "secure_boot" and status["canInstall"] is False
    assert "Secure Boot password" in status["text"] and "Enroll MOK" in status["text"]
    assert TOOL in status["text"]


def test_secure_boot_with_a_ready_made_driver_can_still_install():
    """Ubuntu's NVIDIA drivers come signed: no Secure Boot password needed."""
    status = describe(scan(Tools(NVIDIA, secure_boot=True)), TOOL)
    assert status["state"] == "needed" and status["canInstall"] is True


def test_without_secure_boot_broadcom_can_install():
    assert describe(scan(Tools(BROADCOM)), TOOL)["canInstall"] is True


@pytest.mark.parametrize("distro, tool", [
    ("zorin", "Software & Updates → Additional Drivers"), ("ubuntu", "Software & Updates → Additional Drivers"),
    ("linuxmint", "Driver Manager"), ("pop", "the Pop!_Shop (search for “NVIDIA”)"),
])
def test_without_ubuntu_drivers_the_system_tool_is_named(distro, tool):
    service = DriversService(scan=lambda: scan(Tools(), which=lambda n: None), which=lambda n: None,
                             os_release=lambda: {"ID": distro}, pool=QThreadPool())
    assert service.toolName == tool
    status = describe(dr.DriverReport(tool=False), service.toolName)
    assert status["state"] == "no_tool" and tool in status["text"] and not status["canInstall"]


def test_the_system_drivers_tool_is_opened_with_fixed_words():
    assert drivers_tool(which_all) == ["/usr/bin/software-properties-gtk", "--open-tab=4"]
    assert drivers_tool(lambda n: "/usr/bin/mintdrivers" if n == "mintdrivers" else None) == ["/usr/bin/mintdrivers"]
    assert drivers_tool(lambda n: None) is None
    started = []
    service = DriversService(which=which_all, os_release=lambda: {"ID": "zorin"}, pool=QThreadPool(),
                             popen=lambda argv, **kw: started.append(argv))
    assert service.openDriversTool() == "Opening Software & Updates → Additional Drivers…"
    assert started == [["/usr/bin/software-properties-gtk", "--open-tab=4"]]
    none = DriversService(which=lambda n: None, os_release=lambda: {"ID": "pop"}, pool=QThreadPool())
    assert none.openDriversTool().startswith("Open the Pop!_Shop") and not none.canOpenTool


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_service_checks_in_the_background(app):
    service = DriversService(scan=lambda: scan(Tools(NVIDIA)), which=which_all,
                             os_release=lambda: {"ID": "ubuntu"}, pool=QThreadPool())
    assert service.check() and service.checking
    deadline = time.monotonic() + 5
    while service.checking and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert service.status["state"] == "needed"


def test_the_install_action_is_registered_and_safe():
    from horizon.actions.registry import get_action, card_info
    action = get_action("install_recommended_drivers")
    assert action.needs_admin and action.snapshot_first and action.uses_internet
    assert action.operation == "apt-get install -y"
    assert "This uses the internet." in card_info(action)["notes"]


def test_the_card_names_the_driver_in_use_now(tmp_path):
    device = tmp_path / "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0"
    (tmp_path / "sys/bus/pci/drivers/nouveau").mkdir(parents=True)
    device.mkdir(parents=True)
    (device / "driver").symlink_to(tmp_path / "sys/bus/pci/drivers/nouveau")
    report = dr.scan(run=Tools(NVIDIA).run, which=which_all, sys_root=str(tmp_path))
    status = describe(report, TOOL)
    assert status["devices"][0]["inUse"] == "Uses “nouveau” now"
    assert status["cardText"].startswith("Your NVIDIA graphics card (GeForce RTX 2060): uses “nouveau” now.")
    assert dr.driver_in_use("/etc/../root", str(tmp_path)) == ""


def test_an_unknown_version_says_so_and_offers_no_install():
    status = describe(scan(Tools(NVIDIA, versions={})), TOOL)
    assert status["state"] == "no_version" and status["canInstall"] is False
    assert "couldn't find which version of nvidia-driver-550 would be installed, so it won't install it" \
        in status["text"]
    assert status["planText"] == ""


def test_the_runner_sends_only_a_plain_list_for_drivers_only():
    from horizon.actions.runner import valid_admin_input
    assert valid_admin_input("install_recommended_drivers", "nvidia-driver-550=550.163.01-0ubuntu0.24.04.2\n")
    assert not valid_admin_input("remove_unused_packages", "nvidia-driver-550=1\n")
    for bad in ("", "nvidia-driver-550\n", "a=1; rm -rf /\n", "--force=1\n"):
        assert not valid_admin_input("install_recommended_drivers", bad), bad
