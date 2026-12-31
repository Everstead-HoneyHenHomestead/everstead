# SPDX-License-Identifier: GPL-3.0-or-later
"""Privacy dashboard (Dec 14). Everything is pretend: a fake Flatpak
folder, fake devices and a fake `flatpak` command. No real app is changed."""

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from horizon.actions.local import LOCAL_FUNCTIONS, ActionContext
from horizon.actions.registry import ACTIONS, PRIVACY_ACTIONS, Risk, get_action
from horizon.system import privacy

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def private_dirs(monkeypatch):
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)


class FakeFlatpaks:
    """A pretend /var/lib/flatpak and ~/.local/share/flatpak."""

    def __init__(self, base: Path):
        self.home = base / "home"
        self.system = base / "var-lib-flatpak"
        self.home.mkdir(parents=True, exist_ok=True)
        self.paths = privacy.FlatpakPaths(home=self.home, system=self.system)

    def app(self, app_id, name, categories="", filesystems="", devices="", sockets="", shared="network;ipc;"):
        folder = self.system / "app" / app_id / "current" / "active"
        folder.mkdir(parents=True)
        (folder / "metadata").write_text(
            f"[Application]\nname={app_id}\n\n[Context]\nshared={shared}\nsockets={sockets}\n"
            f"devices={devices}\nfilesystems={filesystems}\n")
        exports = self.system / "exports/share/applications"
        exports.mkdir(parents=True, exist_ok=True)
        (exports / f"{app_id}.desktop").write_text(
            f"[Desktop Entry]\nName={name}\nCategories={categories}\nExec=x\n")

    def user_override(self, app_id, text):
        path = self.paths.user_override(app_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path


def zorin_apps(fake: FakeFlatpaks) -> FakeFlatpaks:
    """A typical set of Flatpak apps."""
    fake.app("com.bitwarden.desktop", "Bitwarden", "Utility;", "xdg-download;", "dri;all;", "x11;wayland;")
    fake.app("com.valvesoftware.Steam", "Steam", "Network;FileTransfer;Game;", "home;xdg-music:ro;",
             "all;", "x11;pulseaudio;")
    fake.app("org.gimp.GIMP", "GIMP", "Graphics;2DGraphics;", "host;/tmp;", "all;", "x11;")
    fake.app("org.upscayl.Upscayl", "Upscayl", "Utility;", "home;", "dri;", "pulseaudio;")
    fake.app("io.freetubeapp.FreeTube", "FreeTube", "Network;AudioVideo;", "", "dri;", "pulseaudio;")
    return fake


@pytest.fixture
def fake(tmp_path):
    return zorin_apps(FakeFlatpaks(tmp_path))


def by_id(apps):
    return {a["id"]: a for a in apps}


# ----------------------------------------------------------------------
# Reading what apps can reach
# ----------------------------------------------------------------------


def test_only_file_and_device_access_is_flagged(fake):
    apps = by_id(privacy.scan_apps(fake.paths))
    assert [f["key"] for f in apps["com.bitwarden.desktop"]["flags"]] == ["devices"]
    assert [f["key"] for f in apps["org.gimp.GIMP"]["flags"]] == ["computer", "devices"]
    assert [f["key"] for f in apps["org.upscayl.Upscayl"]["flags"]] == ["home"]
    assert apps["io.freetubeapp.FreeTube"]["flags"] == []          # network and sound: normal


def test_normal_access_is_called_normal_not_alarming(fake):
    apps = by_id(privacy.scan_apps(fake.paths))
    steam = {f["key"]: f for f in apps["com.valvesoftware.Steam"]["flags"]}
    assert steam["devices"]["normal"] and steam["home"]["normal"]
    assert steam["devices"]["normalText"].startswith("Normal for games")
    assert apps["com.valvesoftware.Steam"]["suggestions"] == 0
    assert apps["com.bitwarden.desktop"]["suggestions"] == 1        # a password app with all devices
    assert apps["org.upscayl.Upscayl"]["suggestions"] == 1


def test_overrides_are_applied(fake):
    fake.user_override("org.upscayl.Upscayl", "[Context]\nfilesystems=!home;\n")
    fake.user_override("com.bitwarden.desktop", "[Context]\ndevices=!all;\n")
    apps = by_id(privacy.scan_apps(fake.paths))
    assert apps["org.upscayl.Upscayl"]["flags"] == []
    assert apps["com.bitwarden.desktop"]["flags"] == []


def test_mark_as_fine_hides_a_suggestion(fake, tmp_path):
    settings = privacy.settings_file(fake.home)
    privacy.save_fine(settings, ["org.upscayl.Upscayl/home"])
    apps = by_id(privacy.scan_apps(fake.paths, privacy.load_fine(settings)))
    assert apps["org.upscayl.Upscayl"]["flags"][0]["fine"] is True
    assert apps["org.upscayl.Upscayl"]["suggestions"] == 0


# ----------------------------------------------------------------------
# Camera and microphone
# ----------------------------------------------------------------------


def devices(tmp_path, camera=True):
    video = tmp_path / "video4linux"
    if camera:
        for i, index in ((0, "0"), (1, "1")):
            (video / f"video{i}").mkdir(parents=True)
            (video / f"video{i}" / "name").write_text("Logitech Webcam C920\n")
            (video / f"video{i}" / "index").write_text(index + "\n")
    sound = tmp_path / "asound"
    (sound / "card0" / "pcm3p").mkdir(parents=True)
    (sound / "card2" / "pcm0c").mkdir(parents=True)
    (sound / "cards").write_text(
        " 0 [HDMI           ]: HDA-Intel - HDA ATI HDMI\n                      x\n"
        " 2 [Generic_1      ]: HDA-Intel - HD-Audio Generic\n                      y\n")
    return privacy.DevicePaths(video=video, sound_cards=sound)


PW_DUMP = json.dumps([
    {"id": 44, "type": "PipeWire:Interface:Device", "info": {
        "props": {"device.description": "HD Audio Controller"},
        "params": {"EnumRoute": [{"direction": "Input", "name": "analog-input-front-mic",
                                  "description": "Front Microphone", "available": "no"}]}}},
    {"type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {
        "media.class": "Stream/Input/Audio", "application.name": "Discord"}}},
    {"type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {
        "media.class": "Stream/Output/Audio", "application.name": "Firefox"}}},     # playing, not recording
    {"type": "PipeWire:Interface:Node", "info": {"state": "suspended", "props": {
        "media.class": "Stream/Input/Video", "application.name": "Cheese"}}},       # not running now
    {"type": "PipeWire:Interface:Node", "info": {"state": "running", "props": {
        "media.class": "Audio/Source", "node.name": "alsa_input", "device.id": 44}}},  # empty jack
])


def test_camera_and_microphone_facts(fake, tmp_path):
    apps = privacy.scan_apps(fake.paths)
    grants = privacy.portal_grants("devices\tcamera\tcom.example.Zoom\tyes\t0x00\n"
                                   "devices\tcamera\torg.example.No\tno\t0x00\n")
    facts = privacy.camera_mic(apps, devices(tmp_path), grants, privacy.in_use(PW_DUMP),
                               privacy.microphones_from_pipewire(PW_DUMP))
    assert facts["cameras"] == ["Logitech Webcam C920"]               # one camera, two nodes
    assert facts["microphones"] == [] and facts["micsKnown"] is True   # only empty jacks
    assert "Bitwarden" in facts["cameraApps"] and "com.example.Zoom" in facts["cameraApps"]
    assert "org.example.No" not in facts["cameraApps"]
    assert "Steam" in facts["micApps"]
    assert facts["micInUse"] == ["Discord"] and facts["cameraInUse"] == []


def sound_card(routes, extra=()):
    """pw-dump for one sound card input with these (name, available) jacks."""
    return json.dumps([
        {"id": 44, "type": "PipeWire:Interface:Device", "info": {
            "props": {"device.description": "Family 17h/19h HD Audio Controller"},
            "params": {"EnumRoute": [{"direction": "Input", "name": n, "description": d, "available": a}
                                     for n, d, a in routes]}}},
        {"id": 50, "type": "PipeWire:Interface:Node", "info": {"props": {
            "media.class": "Audio/Source", "device.id": 44,
            "node.description": "Family 17h/19h HD Audio Controller Analog Stereo"}}},
        *extra,
    ])


MIKES_PC = [("analog-input-front-mic", "Front Microphone", "no"),
            ("analog-input-rear-mic", "Rear Microphone", "no"),
            ("analog-input-linein", "Line In", "no")]


def test_no_microphone_plugged_in_is_no_microphone():
    """A real PC (Dec 14): a sound card with empty jacks is not a microphone."""
    assert privacy.microphones_from_pipewire(sound_card(MIKES_PC)) == []
    line_in_only = [("analog-input-linein", "Line In", "yes")]
    assert privacy.microphones_from_pipewire(sound_card(line_in_only)) == []


def test_plugged_in_and_usb_microphones_are_named():
    plugged = [("analog-input-front-mic", "Front Microphone", "yes")] + MIKES_PC[1:]
    assert privacy.microphones_from_pipewire(sound_card(plugged)) == [
        "Front Microphone (Family 17h/19h HD Audio Controller)"]
    usb = ({"id": 60, "type": "PipeWire:Interface:Device", "info": {
                "props": {"device.description": "Blue Yeti"}, "params": {}}},
           {"id": 61, "type": "PipeWire:Interface:Node", "info": {"props": {
                "media.class": "Audio/Source", "device.id": 60}}})
    assert privacy.microphones_from_pipewire(sound_card(MIKES_PC, usb)) == ["Blue Yeti"]
    assert privacy.microphones_from_pipewire("not json") is None


def test_no_camera_is_said_plainly(tmp_path):
    assert privacy.cameras(devices(tmp_path, camera=False)) == []
    assert privacy.in_use("not json") == {"camera": [], "microphone": []}


# ----------------------------------------------------------------------
# Possible password files: names only
# ----------------------------------------------------------------------


@pytest.mark.parametrize("name, flagged", [
    ("passwords.csv", True), ("Google Passwords.csv", True), ("Brave Passwords.csv", True),
    ("svn_password.docx", True), ("my-logins.txt", True), ("bitwarden_export_20261214.json", True),
    ("lastpass.csv", True), ("1PasswordExport.1pux", True), ("KeePass export.xml", True),
    ("passwd", True),
    ("bitwarden launch.docx", False),       # about Bitwarden, not an export
    ("vault.kdbx", False), ("passwords.kdbx", False), ("passwords.gpg", False),   # encrypted
    (".~lock.svn_password.docx#", False),   # LibreOffice's hidden lock file
    ("password-reset.png", False), ("chrome.deb", False), ("holiday.csv", False),
])
def test_password_file_names(name, flagged):
    assert privacy.looks_like_password_file(name) is flagged


def make_files(home: Path):
    (home / "Documents/old").mkdir(parents=True)
    (home / "Documents/old/deeper").mkdir()
    (home / "Downloads").mkdir()
    (home / "Desktop").mkdir()
    (home / "Documents/svn_password.docx").write_text("SECRET")
    (home / "Documents/old/Brave Passwords.csv").write_text("SECRET")
    (home / "Documents/old/deeper/passwords.csv").write_text("SECRET")      # too deep
    (home / "Downloads/bitwarden_export_2026.json").write_text("SECRET")
    (home / "Desktop/shopping.txt").write_text("milk")
    (home / "Pictures").mkdir()
    (home / "Pictures/passwords.txt").write_text("SECRET")                   # not a looked-at folder
    (home / "Desktop/passwords link.csv").symlink_to(home / "Documents/svn_password.docx")


def test_password_files_are_found_by_name_and_never_opened(tmp_path, monkeypatch):
    home = tmp_path / "home"
    make_files(home)
    opened = []
    real_open = open

    def watch_open(path, *args, **kwargs):
        if "SECRET" in str(path) or str(path).startswith(str(home)):
            opened.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", watch_open)
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: opened.append(str(self)) or "")
    found = privacy.password_files(home, [f"file:{home}/Downloads/bitwarden_export_2026.json"])
    assert [(f["folder"], f["name"], f["fine"]) for f in found] == [
        ("Documents", "svn_password.docx", False),
        ("Documents/old", "Brave Passwords.csv", False),
        ("Downloads", "bitwarden_export_2026.json", True),
    ]
    assert opened == []


def test_password_files_count_in_the_summary(tmp_path):
    files = [{"path": "/x/a", "fine": False}, {"path": "/x/b", "fine": True}]
    good = privacy.shield_section(SHIELD_GOOD)
    result = privacy.summary(good, privacy.vault_section("locked"), [], files)
    assert result["state"] == "suggest" and result["count"] == 1


def test_moving_a_listed_file_to_the_trash(tmp_path):
    home = tmp_path / "home"
    make_files(home)
    target = home / "Documents/svn_password.docx"
    calls = []

    def fake_gio(argv, timeout, stop):
        calls.append(list(argv))
        assert argv[:3] == ["/usr/bin/gio", "trash", "--"]
        Path(argv[3]).rename(tmp_path / "trashed")
        return 0, ""

    ctx = ActionContext(home=home, run=fake_gio, which=lambda n: "/usr/bin/" + n)
    changes = privacy.ChangePaths(home=home)
    changes.folder.mkdir(parents=True, exist_ok=True)
    changes.trash_request.write_text(json.dumps({"path": str(target)}))
    outcome = run_action("trash_password_file", ctx)
    assert outcome.status == "done" and "Empty the Trash" in outcome.message
    assert calls == [["/usr/bin/gio", "trash", "--", str(target)]] and not target.exists()


@pytest.mark.parametrize("path", ["Desktop/shopping.txt", "Pictures/passwords.txt",
                                  "Documents/old/deeper/passwords.csv", "../outside.csv"])
def test_only_a_listed_file_can_be_trashed(tmp_path, path):
    home = tmp_path / "home"
    make_files(home)
    calls = []
    ctx = ActionContext(home=home, run=lambda *a: calls.append(a) or (0, ""),
                        which=lambda n: "/usr/bin/" + n)
    changes = privacy.ChangePaths(home=home)
    changes.folder.mkdir(parents=True, exist_ok=True)
    changes.trash_request.write_text(json.dumps({"path": str(home / path)}))
    assert run_action("trash_password_file", ctx).status == "failed" and calls == []


# ----------------------------------------------------------------------
# The other sections and a calm summary
# ----------------------------------------------------------------------

SHIELD_GOOD = {"installed": True, "ours": True, "on": True, "running": True, "provider": "Quad9",
               "vpnLinks": [], "fellBack": False}


def test_shield_and_encrypted_dns():
    assert privacy.shield_section(SHIELD_GOOD)["state"] == "good"
    assert privacy.shield_section(SHIELD_GOOD)["dns"] == "Encrypted, sent to Quad9."
    off = privacy.shield_section(dict(SHIELD_GOOD, on=False))
    assert off["state"] == "suggest" and "not encrypted" in off["dns"]
    broken = privacy.shield_section(dict(SHIELD_GOOD, running=False))
    assert broken["state"] == "problem" and "internet still works" in broken["text"]
    assert privacy.shield_section(dict(SHIELD_GOOD, foreign=True))["state"] == "info"
    vpn = privacy.shield_section(dict(SHIELD_GOOD, vpnLinks=["wg0"]))
    assert "VPN" in vpn["dns"]
    # Dec 31: while a VPN answers lookups too, it doesn't claim ads "are blocked".
    assert "blocked" not in vpn["text"] and "may get through" in vpn["text"]
    assert "every" not in off["text"]


def test_vault_section():
    assert privacy.vault_section("locked")["text"] == "Set up and locked."
    assert privacy.vault_section("setup")["state"] == "info"             # optional, not a problem
    assert privacy.vault_section("missing")["state"] == "problem"


def test_summary_is_calm(fake):
    apps = privacy.scan_apps(fake.paths)
    good = privacy.shield_section(SHIELD_GOOD)
    vault = privacy.vault_section("setup")
    result = privacy.summary(good, vault, apps)
    assert result["state"] == "suggest" and result["count"] == 2
    assert result["text"].startswith("Looking fine. 2 things worth a look")
    only_normal = [a for a in apps if a["suggestions"] == 0]
    assert privacy.summary(good, vault, only_normal)["state"] == "good"
    broken = privacy.shield_section(dict(SHIELD_GOOD, running=False))
    assert privacy.summary(broken, vault, only_normal)["state"] == "problem"


def ctx_for(fake):
    return ActionContext(home=fake.home, run=lambda argv, timeout, stop: (0, ""),
                         which=lambda name: None)


def run_action(action_id, ctx):
    return LOCAL_FUNCTIONS[action_id](ctx, lambda text: None, threading.Event())


def test_actions_are_registered_with_cards():
    assert set(PRIVACY_ACTIONS) == {"trash_password_file"}
    action = get_action("trash_password_file")
    assert action is PRIVACY_ACTIONS["trash_password_file"] and "trash_password_file" not in ACTIONS
    assert action.risk is Risk.LOW and action.needs_card and not action.needs_admin
    assert action.local_function == "trash_password_file"


# ----------------------------------------------------------------------
# The service the page uses
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def test_service_reads_and_marks_fine(app, fake, tmp_path):
    from horizon.privacy_service import PrivacyService
    from tests.test_actions import wait_until

    reads = []

    def read_only(argv, timeout):
        reads.append(argv[0])
        return (0, PW_DUMP) if argv[0] == "pw-dump" else (0, "")

    service = PrivacyService(home=fake.home, flatpaks=fake.paths, devices=devices(tmp_path),
                             run=read_only)
    service.refresh()
    assert wait_until(app, lambda: service.status["loaded"]
                      and service.status["cameraMic"]["micInUse"] == ["Discord"])
    assert set(reads) <= {"flatpak", "pw-dump"}
    assert service.status["summary"]["count"] == 2
    assert service.status["cameraMic"]["microphones"] == [] and service.status["cameraMic"]["micsKnown"]
    assert service.prepareTrash("/etc/passwd") == ""                         # not listed
    assert not hasattr(service, "prepareChange")                             # read-only
    service.markFine("org.upscayl.Upscayl", "home", True)
    assert service.status["summary"]["count"] == 1
    service.markFine("org.upscayl.Upscayl", "home", False)
    assert service.status["summary"]["count"] == 2
    service.shutdown()


# ----------------------------------------------------------------------
# The real window (tests/privacy_driver.py)
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def page_run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env

    base = tmp_path_factory.mktemp("privacy-page")
    (base / "settings").mkdir()
    env = page_env(tmp_path_factory)
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "privacy_driver.py"),
                             str(base / "settings"), str(base / "pc")],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("PRIVACY ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    return json.loads(lines[-1][len("PRIVACY "):])


def test_privacy_page(page_run):
    steps = page_run["steps"]
    assert page_run["errors"] == []
    assert steps["tiles"] == 8 and "Privacy" in steps["tile names"]
    assert steps["intent page"] == "privacy"
    assert steps["devices"].startswith("Camera: Logitech Webcam C920")
    assert steps["in use"] == "Microphone in use by Discord."
    assert steps["devices"].endswith("No microphone is connected.")
    assert steps["files"] == ["privacyFile_svn_password.docx"]
    assert steps["trash card"].startswith("Move “svn_password.docx” (in Documents) to the Trash")
    assert steps["summary"].startswith("Looking fine. 3 things")
    assert "privacyFlag_org.upscayl.Upscayl_home" in steps["flags"]
    assert steps["turn off buttons"] == 0                          # read-only: no access changes
    assert steps["card"]["id"] == "trash_password_file"
    assert steps["card"]["what"].startswith("Move “svn_password.docx”")
    assert steps["file after cancel"] is True                      # the card alone changes nothing
    assert steps["modal windows"] == []


# ----------------------------------------------------------------------
# Settings → Before you uninstall (Dec 14)
# ----------------------------------------------------------------------


def test_before_uninstalling_the_autofill_setup_is_put_back(fake, tmp_path, monkeypatch):
    from horizon.system import browser_autofill

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(browser_autofill, "keepassxc_running", lambda: False)
    settings = browser_autofill.keepassxc_settings_file(fake.home)
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text("[Browser]\nEnabled=true\n\n[General]\nLanguage=en\n")
    record = browser_autofill.record_file()
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"set_up": True, "enabled_before": "false", "settings_existed": True}))
    outcome = run_action("undo_my_horizon_changes", ctx_for(fake))
    assert outcome.status == "done" and "autofill setup" in outcome.message
    assert "Enabled=false" in settings.read_text() and "Language=en" in settings.read_text()
    assert not browser_autofill.was_set_up_by_horizon()
