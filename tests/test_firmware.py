# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware updates (horizon/system/firmware.py, horizon/firmware_service.py;
Dec 26, 0.6.19). Pretend fwupd: nothing is checked online or installed."""

import json
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.actions.history import ActionHistory
from horizon.actions.runner import ActionOutcome
from horizon.actions.setup import SetupState
from horizon.firmware_service import CANT_UNDO, CARD_ID, KEEP_PLUGGED_IN, FirmwareService, describe
from horizon.system import firmware as fw

BIOS_ID = "027f53b9" + "a" * 32
DOCK_ID = "1234abcd" + "b" * 32
DEVICES = {"Devices": [
    {"Name": "System Firmware", "DeviceId": BIOS_ID, "Vendor": "ASUS", "Version": "2085", "Plugin": "uefi_capsule",
     "Flags": ["internal", "updatable", "require-ac", "needs-reboot"]},
    {"Name": "TEAM TM8FPW002T", "DeviceId": "04e17fcf" + "c" * 32, "Vendor": "Phison", "Version": "ERFM11.0",
     "Plugin": "nvme", "Flags": ["internal", "updatable", "require-ac", "needs-shutdown"]},
    {"Name": "TPM", "DeviceId": "1d8d50a4" + "d" * 32, "Vendor": "AMD", "Version": "6.32", "Plugin": "tpm",
     "Flags": ["internal"]},
]}
RELEASE = {"Version": "2203", "Summary": "Firmware for the ASUS PRIME board",
           "Description": "<p>This release:</p><ul><li>Fixes a security problem</li><li>Improves memory "
                          "support &amp; stability</li></ul>",
           "Flags": ["trusted-payload", "trusted-metadata", "is-upgrade"], "Size": 33554432}
UPDATES = {"Devices": [
    dict(DEVICES["Devices"][0], Releases=[RELEASE]),
    {"Name": "USB-C Dock", "DeviceId": DOCK_ID, "Vendor": "Dell Inc.", "Version": "1.0", "Plugin": "dell_dock",
     "Flags": ["updatable"], "Releases": [{"Version": "1.2", "Summary": "Dock firmware",
                                           "Flags": ["trusted-metadata", "is-upgrade"]}]},
]}


class Fwupd:
    def __init__(self, devices=DEVICES, updates=UPDATES, update_code=0, update_out="", refresh_code=0):
        self.devices, self.updates = devices, updates
        self.update_code, self.update_out, self.refresh_code = update_code, update_out, refresh_code
        self.calls = []

    def run(self, argv, timeout=60):
        self.calls.append(list(argv))
        verb = argv[1]
        if verb == "get-devices":
            return 0, json.dumps(self.devices)
        if verb == "get-updates":
            return 0, json.dumps(self.updates)
        if verb == "refresh":
            return self.refresh_code, ""
        if verb == "update":
            return self.update_code, self.update_out
        return 1, ""


def which(name):
    return f"/usr/bin/{name}"


# --- reading -------------------------------------------------------------

def test_devices_and_updates_in_plain_words():
    report = fw.scan(run=Fwupd().run, which=which)
    assert [d.label for d in report.devices] == ["Your computer's main firmware (BIOS)",
                                                 "Your drive (TEAM TM8FPW002T)"]       # TPM isn't updatable
    bios, dock = report.updates
    assert (bios.device.label, bios.device.version, bios.version) == ("Your computer's main firmware (BIOS)",
                                                                       "2085", "2203")
    assert bios.notes == "This release:\n• Fixes a security problem\n• Improves memory support & stability"
    assert bios.restart == "restart" and dock.restart == ""
    assert dock.device.label == "Your dock (USB-C Dock)"


def test_reading_never_goes_online_or_asks_for_a_password():
    tools = Fwupd()
    fw.scan(run=tools.run, which=which)
    for call in tools.calls:
        assert call[1] in ("get-devices", "get-updates")
        assert "--no-metadata-check" in call and "--no-authenticate" in call and "--json" in call


@pytest.mark.parametrize("flags", [
    ["trusted-payload", "is-downgrade"],               # never older firmware
    ["is-upgrade"],                                     # never untrusted or unsigned
    ["trusted-payload", "is-upgrade", "blocked-version"],
    ["trusted-payload", "is-upgrade", "blocked-approval"],
])
def test_only_safe_upgrades_are_offered(flags):
    updates = {"Devices": [dict(DEVICES["Devices"][0], Releases=[dict(RELEASE, Flags=flags)])]}
    assert fw.parse_updates(json.dumps(updates)) == []


def test_odd_device_ids_are_never_offered():
    updates = {"Devices": [dict(DEVICES["Devices"][0], DeviceId="--force; rm", Releases=[RELEASE])]}
    assert fw.parse_updates(json.dumps(updates)) == []
    assert fw.update_command("--allow-older", which) is None
    assert fw.update_command(BIOS_ID.upper(), which) is None
    assert fw.update_command(BIOS_ID, which) == [
        "/usr/bin/fwupdmgr", "update", BIOS_ID, "--no-reboot-check", "--json", "--no-unreported-check",
        "--no-remote-check", "--no-security-fix"]


def test_without_fwupd_the_page_says_so():
    status = describe(fw.scan(run=Fwupd().run, which=lambda n: None))
    assert status["state"] == "no_tool" and "maker may offer updates" in status["text"]


def test_up_to_date_lists_the_devices():
    status = describe(fw.scan(run=Fwupd(updates={"Devices": []}).run, which=which))
    assert status["state"] == "ok" and status["title"] == "Your firmware is up to date"
    assert status["devices"][0] == {"label": "Your computer's main firmware (BIOS)", "version": "2085"}


def test_on_battery(tmp_path):
    def supply(name, kind, **files):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "type").write_text(kind + "\n")
        for key, value in files.items():
            (folder / key).write_text(value + "\n")

    assert fw.on_battery(tmp_path) is False                    # a desktop
    supply("BAT0", "Battery")
    supply("AC", "Mains", online="0")
    assert fw.on_battery(tmp_path) is True
    (tmp_path / "AC" / "online").write_text("1\n")
    assert fw.on_battery(tmp_path) is False                    # charger plugged in
    other = tmp_path / "desk"
    other.mkdir()
    supply("desk/hidpp_battery_0", "Battery", scope="Device")  # a wireless mouse's battery
    assert fw.on_battery(other) is False


@pytest.mark.parametrize("output, words", [
    ("Error: Cannot install update when not on AC power", "plugged in"),
    ("Cannot install update when system battery is not at least 25%", "battery is too low"),
    ("Not authorized: Request dismissed", "cancelled"),
    ("Failed to download: Could not resolve host", "internet connection"),
    ("something odd", "didn't finish"),
])
def test_failures_in_plain_words(output, words):
    assert words in fw.explain_failure(output)


# --- the service and its card ---------------------------------------------

@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait(app, until):
    deadline = time.monotonic() + 5
    while not until() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


class Admin:
    def __init__(self, status="done", message="A restore point was made."):
        self.status, self.message, self.calls = status, message, []

    def __call__(self, action_id, report):
        self.calls.append(action_id)
        return ActionOutcome(self.status, self.message), self.status == "done"


def service(app, tmp_path, tools=None, admin=None, battery=False, timeshift="ready", helper="ready"):
    tools = tools or Fwupd()
    s = FirmwareService(scan=lambda: fw.scan(run=tools.run, which=which), run=tools.run, which=which,
                        admin=admin or Admin(), setup=lambda: SetupState(helper, timeshift),
                        battery=lambda: battery, history=ActionHistory(tmp_path / "history.jsonl"),
                        pool=QThreadPool())
    s.check()
    wait(app, lambda: not s.checking)
    return s, tools


def test_the_card_says_restore_point_plugged_in_cant_undo_and_internet(app, tmp_path):
    s, _tools = service(app, tmp_path)
    assert s.status["state"] == "updates" and s.status["title"] == "2 firmware updates are available"
    info = s.prepareUpdate(0)
    assert info["id"] == CARD_ID and info["canApprove"] is True
    assert info["title"] == "Make a restore point, then update your computer's main firmware (BIOS)"
    assert "version 2203" in info["whatItDoes"] and "version 2085" in info["whatItDoes"]
    assert "next time you restart" in info["whatItDoes"]
    assert KEEP_PLUGGED_IN in info["warnings"] and CANT_UNDO in info["warnings"]
    assert "This uses the internet." in info["notes"] and "A restore point is made first." in info["notes"]
    assert info["operation"] == "fwupdmgr update " + BIOS_ID
    assert info["details"] == ["Firmware for the ASUS PRIME board", "This release:", "Fixes a security problem",
                               "Improves memory support & stability"]


def test_nothing_installs_without_the_card(app, tmp_path):
    admin = Admin()
    s, tools = service(app, tmp_path, admin=admin)
    assert s.approveUpdate(CARD_ID) is False                     # no card shown
    s.prepareUpdate(0)
    s.cancelUpdate(CARD_ID)
    assert s.approveUpdate(CARD_ID) is False                     # cancelled
    s.prepareUpdate(0)
    assert s.approveUpdate("install_recommended_drivers") is False   # someone else's card
    assert s.approveUpdate(CARD_ID) is False                     # a card is used once
    assert admin.calls == [] and not any(c[1] == "update" for c in tools.calls)


def test_approving_makes_a_restore_point_then_updates_only_that_device(app, tmp_path):
    admin = Admin()
    s, tools = service(app, tmp_path, admin=admin)
    s.prepareUpdate(1)
    assert s.approveUpdate(CARD_ID) is True
    wait(app, lambda: not s.busy and not s.checking)
    assert admin.calls == ["create_update_restore_point"]
    updates = [c for c in tools.calls if c[1] == "update"]
    assert updates == [fw.update_command(DOCK_ID, which)]
    assert s.lastResult == {"ok": True, "message": "The firmware update for your dock (USB-C Dock) is installed."}
    entry = ActionHistory(tmp_path / "history.jsonl").entries()[-1]
    assert entry.action_id == CARD_ID and entry.result == "done" and entry.restore_point


def test_restart_firmware_says_restart(app, tmp_path):
    s, _tools = service(app, tmp_path)
    s.prepareUpdate(0)
    s.approveUpdate(CARD_ID)
    wait(app, lambda: not s.busy and not s.checking)
    assert s.lastResult["message"].startswith("The update for your computer's main firmware (BIOS) is ready."
                                              " Restart your computer")


def test_no_restore_point_means_no_firmware_change(app, tmp_path):
    admin = Admin("failed", "Couldn't make a restore point.")
    s, tools = service(app, tmp_path, admin=admin)
    s.prepareUpdate(0)
    s.approveUpdate(CARD_ID)
    wait(app, lambda: not s.busy and not s.checking)
    assert s.lastResult == {"ok": False, "message": "Couldn't make a restore point. The firmware wasn't changed."}
    assert not any(c[1] == "update" for c in tools.calls)


def test_failed_update_says_why(app, tmp_path):
    s, _tools = service(app, tmp_path, tools=Fwupd(update_code=1, update_out="not on AC power"))
    s.prepareUpdate(0)
    s.approveUpdate(CARD_ID)
    wait(app, lambda: not s.busy and not s.checking)
    assert s.lastResult["ok"] is False and "plugged in" in s.lastResult["message"]


@pytest.mark.parametrize("kwargs, words", [
    ({"battery": True}, "running on its battery"),
    ({"timeshift": "not_set_up"}, "Restore points aren't set up"),
    ({"helper": "missing"}, "admin helper isn't set up"),
])
def test_the_card_cant_be_approved_when_unsafe(app, tmp_path, kwargs, words):
    s, tools = service(app, tmp_path, **kwargs)
    info = s.prepareUpdate(0)
    assert info["canApprove"] is False and any(words in w for w in info["warnings"])
    assert s.approveUpdate(CARD_ID) is False
    assert not any(c[1] == "update" for c in tools.calls)


def test_check_online_refreshes_only_when_asked(app, tmp_path):
    s, tools = service(app, tmp_path)
    assert not any(c[1] == "refresh" for c in tools.calls)
    s.checkOnline()
    wait(app, lambda: not s.checking)
    assert [c for c in tools.calls if c[1] == "refresh"] == [fw.refresh_command(which)]


def test_check_online_failure_keeps_the_last_list(app, tmp_path):
    s, _tools = service(app, tmp_path, tools=Fwupd(refresh_code=1))
    s.checkOnline()
    wait(app, lambda: not s.checking)
    assert "check your internet connection" in s.lastResult["message"]
    assert s.status["state"] == "updates"
