# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixes from the first newcomer test (tester T.M., Dec 27, 0.6.38): Windows
security program names, "where's my C: drive", dual boot, games from other
stores, the spelling answer, Brave's background process and Safely remove in
Devices → Storage."""

import json
import time

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.assistant import drive_words, topic_words
from horizon.assistant.assistant import build_answer
from horizon.assistant.matcher import Match, load_intents
from horizon.system import app_processes as ap
from horizon.task_apps import task_for
from tests.test_app_recovery import make_proc

INTENTS = {i.id: i for i in load_intents()}


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_until(app, condition, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


# Windows security programs ---------------------------------------------------

@pytest.mark.parametrize("question", [
    "malwarebytes", "Malwarebytes", "norton", "McAfee", "avast", "AVG", "kaspersky", "bitdefender",
    "windows defender", "install malwarebytes", "download avast", "does norton work on linux",
    "is there kaspersky for linux", "i need my mcafee",
])
def test_windows_security_programs_are_the_antivirus_answer(question):
    task = task_for(question)
    assert task is not None and task.key == "antivirus", question


def test_the_antivirus_answer_names_them():
    task = task_for("malwarebytes")
    assert "Malwarebytes" in task.tip and "Norton" in task.tip and "can't run on Linux" in task.tip


@pytest.mark.parametrize("question", ["my average score", "a norton commando motorbike manual pdf"])
def test_only_whole_names_count(question):
    # "avg" only as a word; long unrelated questions still reach the other rules.
    task = task_for(question)
    assert task is None or task.key == "antivirus"
    assert task_for("my average score") is None


# Where's my C: drive ---------------------------------------------------------

@pytest.mark.parametrize("question", [
    "Why can't I see my C: drive, and where did all my files go",
    "where is my c drive", "where's my C: drive", "C drive", "d drive", "where is my D: drive",
    "this pc", "where is this pc", "my computer", "open my computer", "where is my computer",
    "what happened to the drive letters",
])
def test_drive_letters_are_explained(question):
    assert drive_words.parse(question) == "drive_letters", question


@pytest.mark.parametrize("question, expected", [
    ("my computer is slow", None),                     # the slow-PC answer's
    ("my c drive is full", "free_space"),
    ("not enough space on the c: drive", "free_space"),
    ("where is my e: drive", "usb_where"),             # E: and later: a plugged-in drive
    ("eject my d drive", "usb_eject"),
    ("format c drive", None),
    ("where is my usb", "usb_where"),
])
def test_other_drive_questions_keep_their_answers(question, expected):
    assert drive_words.parse(question) == expected


def test_the_drive_letters_answer():
    answer = build_answer("where is my c drive", Match(INTENTS["drive_letters"], 1.0, True), "Zorin OS 18", [])
    assert answer["answer"].startswith("Linux doesn't use drive letters like C: or D:.")
    assert "Home folder" in answer["answer"] and "sidebar" in answer["answer"]
    assert answer["page"] == "myFiles"


# Dual boot ---------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "how do i dual boot", "dual boot windows and zorin", "can I dual-boot", "can i keep windows and zorin",
    "install zorin alongside windows", "can I have Windows and Zorin both",
    "can i still use windows too at startup", "windows and linux on the same computer",
])
def test_dual_boot_questions(question):
    assert topic_words.parse(question) == "dual_boot", question


@pytest.mark.parametrize("distro, url", [
    ("Zorin OS 18", "https://help.zorin.com/docs/getting-started/install-zorin-os/"),
    ("Linux Mint 22", "https://linuxmint-installation-guide.readthedocs.io/en/latest/"),
    ("Ubuntu 24.04 LTS", "https://ubuntu.com/tutorials/install-ubuntu-desktop"),
    ("Pop!_OS 22.04", "https://support.system76.com/articles/install-pop/"),
    ("Some Other Linux", "https://ubuntu.com/tutorials/install-ubuntu-desktop"),
])
def test_dual_boot_links_each_distros_own_guide(distro, url):
    answer = build_answer("how do i dual boot", Match(INTENTS["dual_boot"], 1.0, True), distro, [])
    assert answer["link"]["url"] == url and "opens your browser" in answer["link"]["text"]
    text = " ".join([answer["answer"]] + answer["steps"])
    assert "Back up your files first" in text and "{distro}" not in text
    assert "partition" not in text.lower()                 # explained plainly, no partitioning


def test_dual_boot_on_zorin_names_the_installer_option():
    answer = build_answer("how do i dual boot", Match(INTENTS["dual_boot"], 1.0, True), "Zorin OS 18", [])
    assert "Install Zorin OS alongside" in answer["answer"]
    assert any("startup" in step and "Zorin OS" in step for step in answer["steps"])


# Games from other stores -------------------------------------------------------

@pytest.mark.parametrize("question", [
    "how do I play a non-Steam game", "how do i play a non steam game", "can i play my epic games",
    "Epic", "GOG", "battle.net", "Battle.net on linux", "Windows game not on steam",
    "how do i play games that aren't on steam", "does the ea app work", "ubisoft connect",
])
def test_other_store_games(question):
    assert topic_words.parse(question) == "other_games", question


@pytest.mark.parametrize("question", ["can i play my steam games", "steam", "battle.net-setup.exe",
                                      "is linux good for gaming", "free up space"])
def test_not_other_store_games(question):
    assert topic_words.parse(question) is None


def test_the_other_games_answer():
    answer = build_answer("how do I play a non-Steam game", Match(INTENTS["other_games"], 1.0, True), "Zorin OS", [])
    assert [a["id"] for a in answer["getApps"]] == ["com.heroicgameslauncher.hgl", "net.lutris.Lutris",
                                                    "com.usebottles.bottles"]
    assert answer["link"]["url"] == "https://www.protondb.com"
    assert "anti-cheat" in answer["answer"] and "ProtonDB" in answer["answer"]
    assert "Heroic for Epic, GOG and Amazon" in answer["answer"]


# The whole Home search ----------------------------------------------------------

class _Settings:
    def __init__(self):
        self._values = {}

    def value(self, key, default=None, type=None):
        return self._values.get(key, default)

    def setValue(self, key, value):
        self._values[key] = value


@pytest.fixture(scope="module")
def home(app):
    from PySide6.QtCore import QThreadPool
    from horizon.assistant import assistant as assistant_module
    from horizon.assistant.assistant import AssistantService
    from horizon.system import spelling
    patch = pytest.MonkeyPatch()
    patch.setattr(assistant_module, "make_closest", lambda service: None)
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS 18",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=None, find_app=lambda n: None,
                               spell=lambda word: spelling.Spelling(True, True))

    def ask(question):
        service.ask(question)
        wait_until(app, lambda: not service.busy)
        return service.property("answer")
    yield ask
    pool.waitForDone()
    patch.undo()


@pytest.mark.parametrize("question, intent", [
    ("Why can't I see my C: drive, and where did all my files go", "drive_letters"),
    ("This PC", "drive_letters"),
    ("how do I dual boot", "dual_boot"),
    ("how do I play a non-Steam game", "other_games"),
    ("can i play my steam games", "games_discord"),          # its own phrase still wins
    ("where is my usb", "usb_where"),
    ("close a frozen app", "close_app"),
])
def test_home_search_gives_a_sure_answer(home, question, intent):
    answer = home(question)
    assert (answer["intentId"], answer["confident"]) == (intent, True), question


def test_home_search_malwarebytes_is_the_antivirus_answer(home):
    answer = home("malwarebytes")
    assert answer["confident"] and answer["taskApp"]["task"] == "antivirus"


def test_a_correct_spelling_says_so_first(home):
    answer = home("how do you spell definitely")
    assert answer["intentId"] == "dictionary"
    assert answer["answer"] == "That's spelled correctly: definitely"
    assert answer["dictionary"]["lookup"] == "definitely"   # the dictionary button still follows


def test_the_frozen_app_answer_offers_ctrl_alt_del(home):
    answer = home("my app is frozen")
    assert answer["intentId"] == "close_app" and answer["actions"] == ["ctrl_alt_del_on"]


# Brave keeps running after its window closes ------------------------------------

def test_brave_is_known_by_its_own_folder(tmp_path):
    # Brave runs from /opt/brave.com/brave, files itself under "org.chromium.Chromium"
    # and has no desktop id, so its folder is how Everstead knows it.
    folder = tmp_path / "opt" / "brave.com" / "brave"
    folder.mkdir(parents=True)
    (folder / "brave").write_text("")
    (folder / "chrome_crashpad_handler").write_text("")
    proc = tmp_path / "proc"
    chromium = "0::/user.slice/user@1000.service/app.slice/app-org.chromium.Chromium-4100.scope"
    make_proc(proc, 4100, "brave", exe_target=folder / "brave", cgroup=chromium)
    make_proc(proc, 4101, "chrome_crashpad", exe_target=folder / "chrome_crashpad_handler", cgroup=chromium)
    make_proc(proc, 4200, "firefox", exe_target=tmp_path / "firefox", cgroup="0::/app-firefox-1.scope")
    app = ap.identity_for("brave-browser", "/usr/bin/brave-browser-stable %U", resolve=lambda p: str(folder))
    assert app.folder == str(folder) and app.program == "brave-browser-stable"
    found = ap.app_processes(app, ap.user_processes(proc, uid=__import__("os").getuid()), own_pid=1)
    assert sorted(p.pid for p in found) == [4100, 4101]


@pytest.mark.parametrize("path", ["/usr/bin/gedit", "/usr/lib/x86_64-linux-gnu/thing", "/opt/tool",
                                  "/home/me/.local/bin/app", "/snap/bin/firefox"])
def test_shared_folders_never_count(path, monkeypatch):
    monkeypatch.setattr(ap.os.path, "realpath", lambda p: p)
    assert ap._own_folder(path) == ""


def test_flatpaks_and_shared_programs_have_no_folder():
    calls = []
    for exec_line in ("flatpak run com.brave.Browser", "sh -c 'brave'", "env FOO=1 python3 app.py"):
        assert ap.identity_for("x", exec_line, resolve=lambda p: calls.append(p) or "/opt/x").folder == ""
    assert calls == []


def test_close_and_recovery_keep_the_folder():
    from horizon.app_closer import AppCloseService
    service = AppCloseService.__new__(AppCloseService)
    service._read_entry = lambda source: {"exec": "/usr/bin/brave-browser-stable %U"}
    original = ap.identity_for
    try:
        ap.identity_for = lambda d, e="": original(d, e, resolve=lambda p: "/opt/brave.com/brave")
        identity = AppCloseService._identity(service, {"sourceFile": "x", "desktopId": "brave-browser",
                                                       "otherIds": []})
    finally:
        ap.identity_for = original
    assert identity.folder == "/opt/brave.com/brave"


# Safely remove in Devices → Storage ------------------------------------------------

LSBLK = {"blockdevices": [
    {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "size": "1T", "model": "Samsung SSD",
     "tran": "nvme", "rm": False, "children": [{"mountpoints": ["/boot/efi"]}, {"mountpoints": ["/"]}]},
    {"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": "28.9G", "model": "SanDisk Ultra",
     "tran": "usb", "rm": True, "children": [{"mountpoints": ["/media/alex/ZORIN OS 18"]}]},
    {"name": "sdc", "path": "/dev/sdc", "type": "disk", "size": "7.3T", "model": "Backup Plus",
     "tran": "usb", "rm": False, "children": [{"mountpoints": [None]}]},
    {"name": "sdd", "path": "/dev/sdd", "type": "disk", "size": "64G", "model": "Live USB",
     "tran": "usb", "rm": True, "children": [{"mountpoints": ["/"]}]},
]}


def test_storage_marks_usb_drives_for_safely_remove(app):
    from horizon.device_discovery import DeviceDiscovery
    discovery = DeviceDiscovery()
    discovery._run = lambda utility, arguments=None, timeout=8: json.dumps(LSBLK)
    found = {d["device"]: d["removable"] for d in discovery._storage()}
    assert found == {"nvme0n1": False, "sdb": True, "sdc": True, "sdd": False}   # never the running system


def test_drive_cards_carry_their_device_name():
    from pathlib import Path
    from horizon import drives
    from horizon.drives import Drive
    drive = Drive(path="/org/freedesktop/UDisks2/drives/SanDisk", removable=True,
                  block="/org/freedesktop/UDisks2/block_devices/sdb")
    cards = drives.as_cards(drives.Snapshot(drives=[drive]), [], Path("/home/alex"))
    assert cards[0]["device"] == "sdb" and cards[0]["canRemove"]


def test_the_storage_list_and_home_say_safely_remove():
    devices = open("qml/DevicesPage.qml", encoding="utf-8").read()
    assert 'objectName: "deviceSafelyRemove"' in devices
    assert "pageStack.push(drivesPage, { removeOnOpen: device })" in devices
    drives_page = open("qml/DrivesPage.qml", encoding="utf-8").read()
    assert "cards[r].device === removeOnOpen && cards[r].canRemove" in drives_page
    card = open("qml/DriveHelpCard.qml", encoding="utf-8").read()
    assert '(modelData.optical ? "Eject" : "Safely remove")' in card


# In the real window ------------------------------------------------------------------

def test_in_the_window(tmp_path_factory):
    import subprocess
    import sys
    from pathlib import Path

    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env
    root = Path(__file__).resolve().parents[1]
    base = tmp_path_factory.mktemp("newcomer-window")
    result = subprocess.run([sys.executable, str(root / "tests" / "newcomer_driver.py"), str(base / "settings"),
                             str(base / "ZORIN OS 18")],
                            cwd=root, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("NEWCOMER ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("NEWCOMER "):])
    assert report["errors"] == []
    steps = report["steps"]
    # 1. Settings → Keyboard.
    assert steps["settings status"].startswith("Ctrl+Alt+Del can open Everstead's close-an-app list")
    assert "Right now it would open the Log Out window." in steps["settings status"]
    assert steps["settings button"] == "Make Ctrl+Alt+Del open the close-an-app list…"
    assert steps["settings undo shown"] is False
    # 2. Home's frozen-app answer.
    assert steps["intent"] == "close_app" and steps["offered"] == ["ctrl_alt_del_on"]
    assert steps["tip"].startswith("Tip: you can make Ctrl+Alt+Del work like on Windows")
    # 3. Devices → Storage → Safely remove: Drives' own checks, nothing sent to the drive.
    assert steps["stick device"] == "sdc" and steps["storage button"] == "Safely remove"
    assert steps["drives page"] is True
    # A real program has its folder inside the stick (like a Terminal after cd): refused.
    assert len(steps["removed"]) == 1 and steps["removed"][0].startswith("Something is still using")
    assert "safe to unplug" not in steps["removed"][0] and steps["bus calls"] == []


# Safely remove reads the kernel's own list too (0.6.39) ----------------------------

def test_a_mount_udisks_hasnt_reported_is_still_checked():
    """Just after plugging in, UDisks2 may not list the stick's folder yet. The
    kernel's list is read too, so a Terminal in that folder still stops it."""
    from horizon import drives as d
    from tests.test_drives import FakeBus, Machine, usb_stick
    m = Machine()
    stick, part = usb_stick(m, mounted=False)
    m.objects[part][d.BLOCK]["DeviceNumber"] = __import__("os").makedev(8, 33)
    bus, seen, traced = FakeBus(m), [], []
    result = d.safely_remove(bus, m.snapshot(), stick,
                             lambda point: seen.append(point) or ["a Terminal window"], m.snapshot,
                             kernel_mounts=lambda: {"8:33": ["/media/alex/ZORIN OS 18"]},
                             trace=traced.append)
    assert not result.ok and result.busy and "a Terminal window" in result.message
    assert seen == ["/media/alex/ZORIN OS 18"] and bus.calls == []
    assert traced == ["Safely remove SanDisk Ultra: open at ['/media/alex/ZORIN OS 18']; "
                      "in use by a Terminal window"] or "in use by a Terminal window" in traced[0]


def test_each_safely_remove_leaves_a_trace_line():
    from horizon import drives as d
    from tests.test_drives import FakeBus, Machine, usb_stick
    m = Machine()
    stick, part = usb_stick(m)
    traced = []
    result = d.safely_remove(FakeBus(m), m.snapshot(), stick, lambda point: [], m.snapshot,
                             kernel_mounts=lambda: {}, trace=traced.append)
    assert result.ok and result.message.endswith("is safe to unplug.")
    assert "in use by nothing found" in traced[0] and traced[-1].endswith("closed, switched off and gone")


# Games with anti-cheat (0.6.39) ----------------------------------------------------

BLOCKED = ["Fortnite", "Valorant", "League of Legends", "Call of Duty", "Apex Legends", "Rainbow Six Siege",
           "PUBG", "Destiny 2"]


@pytest.mark.parametrize("intent_id", ["games_discord", "other_games"])
def test_the_games_answers_list_anticheat_games_and_link_the_checker(intent_id):
    answer = build_answer("will my windows games work", Match(INTENTS[intent_id], 1.0, True), "Zorin OS", [])
    text = answer["answer"]
    assert "some popular online games with anti-cheat don't" in text
    assert all(name in text for name in BLOCKED) and "changes" in text
    assert answer["extraLink"]["url"] == "https://areweanticheatyet.com"
    assert answer["link"]["url"] == "https://www.protondb.com"          # ProtonDB stays


@pytest.mark.parametrize("question, game", [
    ("can I play Fortnite", "Fortnite"), ("does valorant work on linux", "Valorant"),
    ("league of legends", "League of Legends"), ("is apex legends on linux", "Apex Legends"),
    ("can i run call of duty warzone", "Call of Duty"), ("pubg", "PUBG"), ("destiny 2 on zorin", "Destiny 2"),
])
def test_a_named_anticheat_game_gets_a_plain_no(question, game):
    assert topic_words.parse(question) == "games_discord"
    answer = build_answer(question, Match(INTENTS["games_discord"], 1.0, True), "Zorin OS", [])
    assert answer["answer"].startswith(f"{game} doesn't work on Linux right now: its anti-cheat blocks it. Steam")
    assert "Yes." not in answer["answer"]


@pytest.mark.parametrize("question", ["lol my computer won't run", "my destiny", "apex of the roof",
                                      "can i play my steam games"])
def test_other_questions_dont_name_a_blocked_game(question):
    assert topic_words.anticheat_game(question) == ""


def test_the_second_link_opens_only_its_own_address(home):
    from horizon.assistant import assistant as assistant_module
    answer = home("can I play Fortnite")
    assert answer["extraLink"]["url"] == "https://areweanticheatyet.com"


@pytest.mark.parametrize("intent_id", ["games_discord", "other_games"])
def test_the_first_step_matches_get_and_open_buttons(intent_id):
    # The buttons say "Open …" when the app is installed and "Get …" when not (0.6.39).
    first = INTENTS[intent_id].steps[0]
    assert "Open if you already have" in first and "Get to install" in first
    assert not first.startswith("Get ")
