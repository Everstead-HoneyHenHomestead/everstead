# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser autofill through KeePassXC (horizon/system/browser_autofill.py).

Every test works in a private home folder: your KeePassXC settings and
browser profiles are never read or changed.
"""

import json
import threading

import pytest
from lxml import etree

from horizon.actions import local
from horizon.actions.registry import ACTIONS, AUTOFILL_ACTIONS, Risk, card_info, get_action
from horizon.system import browser_autofill as ba
from horizon.vault import kdbx
from horizon.vault.autofill_service import AutofillService, autofill_status
from tests.test_vault import CHEAP_KDF, qt_app  # noqa: F401


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    where = tmp_path / "home"
    where.mkdir()
    return where


@pytest.fixture
def proxy(tmp_path):
    program = tmp_path / "bin" / "keepassxc-proxy"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    return str(program)


def which_for(programs: dict):
    return lambda name: programs.get(name)


def flatpaks(tmp_path, *app_ids):
    folder = tmp_path / "flatpak" / "app"
    for app_id in app_ids:
        (folder / app_id / "current").mkdir(parents=True)
    return [folder]


def never():
    return False


# ----------------------------------------------------------------------
# Finding browsers (distro fixtures)
# ----------------------------------------------------------------------

def test_zorin_this_pc_brave_deb_and_flatpak_browsers(tmp_path):
    which = which_for({"brave-browser": "/usr/bin/brave-browser"})
    found = ba.find_browsers(which, flatpaks(tmp_path, "org.mozilla.firefox", "com.google.Chrome",
                                             "io.gitlab.librewolf-community"))
    assert [(b.info.id, b.kind) for b in found] == [
        ("brave", "system"), ("firefox", "flatpak"), ("chrome", "flatpak"), ("librewolf", "flatpak")]
    assert [b.can_set_up for b in found] == [True, False, False, False]
    assert found[1].label == "Firefox (Flatpak)"


def test_ubuntu_snap_firefox_is_not_set_up(tmp_path):
    found = ba.find_browsers(which_for({"firefox": "/snap/bin/firefox"}), flatpaks(tmp_path))
    assert [(b.info.id, b.kind, b.can_set_up) for b in found] == [("firefox", "snap", False)]
    assert found[0].label == "Firefox (Snap)"


@pytest.mark.parametrize("distro", ["mint-22", "pop-os"])
def test_mint_and_pop_deb_firefox_is_found_but_not_yet_supported(tmp_path, distro):
    found = ba.find_browsers(which_for({"firefox": "/usr/bin/firefox"}), flatpaks(tmp_path))
    assert [(b.info.id, b.kind, b.can_set_up) for b in found] == [("firefox", "system", False)]


def test_brave_as_a_snap_or_flatpak_is_not_set_up(tmp_path):
    found = ba.find_browsers(which_for({"brave": "/snap/bin/brave"}),
                             flatpaks(tmp_path, "com.brave.Browser"))
    assert [(b.kind, b.can_set_up) for b in found] == [("snap", False), ("flatpak", False)]


# ----------------------------------------------------------------------
# KeePassXC's settings file: one line, everything else kept
# ----------------------------------------------------------------------

KEEPASSXC_INI = ("[General]\nConfigVersion=2\n\n[Browser]\nEnabled=false\nSearchInAllDatabases=true\n\n"
                 "[GUI]\nMinimizeOnClose=true\n")


def test_only_the_enabled_line_changes():
    changed = ba.set_ini_value(KEEPASSXC_INI, "Browser", "Enabled", "true")
    assert changed == KEEPASSXC_INI.replace("Enabled=false", "Enabled=true")
    assert ba.ini_value(changed, "Browser", "Enabled") == "true"
    assert ba.ini_value(changed, "GUI", "Enabled") is None


def test_the_line_and_section_are_added_when_missing():
    added = ba.set_ini_value("[General]\nConfigVersion=2", "Browser", "Enabled", "true")
    assert added == "[General]\nConfigVersion=2\n\n[Browser]\nEnabled=true\n"
    inside = ba.set_ini_value("[Browser]\nA=1\n[GUI]\nB=2\n", "Browser", "Enabled", "true")
    assert inside == "[Browser]\nA=1\nEnabled=true\n[GUI]\nB=2\n"
    assert ba.set_ini_value(inside, "Browser", "Enabled", None) == "[Browser]\nA=1\n[GUI]\nB=2\n"


# ----------------------------------------------------------------------
# Setting up and turning off
# ----------------------------------------------------------------------

def brave(tmp_path):
    return ba.find_browsers(which_for({"brave-browser": "/usr/bin/brave-browser"}), flatpaks(tmp_path))


def test_a_copy_from_before_the_rename_still_counts(home, proxy, tmp_path):
    """A keepassxc.ini.before-horizon from before 0.6.12 is the person's original
    settings: no second copy, and it's never renamed (Dec 23)."""
    settings = ba.keepassxc_settings_file(home)
    settings.parent.mkdir(parents=True)
    settings.write_text(KEEPASSXC_INI)
    (settings.parent / "keepassxc.ini.before-horizon").write_text("the original")
    assert ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never).ok
    assert (settings.parent / "keepassxc.ini.before-horizon").read_text() == "the original"
    assert not (settings.parent / "keepassxc.ini.before-everstead").exists()


def test_set_up_then_turn_off_puts_everything_back(home, proxy, tmp_path):
    settings = ba.keepassxc_settings_file(home)
    settings.parent.mkdir(parents=True)
    settings.write_text(KEEPASSXC_INI)
    result = ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never)
    assert result.ok
    assert ba.integration_on(home) and ba.connection_ok(home)
    assert settings.read_text() == KEEPASSXC_INI.replace("Enabled=false", "Enabled=true")
    assert (settings.parent / "keepassxc.ini.before-everstead").read_text() == KEEPASSXC_INI
    assert not (settings.parent / "keepassxc.ini.before-horizon").exists()
    data = json.loads(ba.connection_file(home).read_text())
    assert data["path"] == proxy and data["name"] == "org.keepassxc.keepassxc_browser"
    assert "chrome-extension://oboonakemofpalcgghocfoadofidjkkk/" in data["allowed_origins"]
    assert ba.connection_file(home).parent == home / ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts"
    assert ba.was_set_up_by_horizon()

    # Setting up again changes nothing and keeps the first record.
    assert ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never).ok
    assert json.loads(ba.record_file().read_text())["enabled_before"] == "false"

    result = ba.turn_off(home, never)
    assert result.ok
    assert settings.read_text() == KEEPASSXC_INI
    assert not ba.connection_file(home).exists() and not ba.was_set_up_by_horizon()


def test_turn_off_removes_a_settings_file_horizon_made(home, proxy, tmp_path):
    assert ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never).ok
    assert ba.keepassxc_settings_file(home).read_text() == "[Browser]\nEnabled=true\n"
    assert ba.turn_off(home, never).ok
    assert not ba.keepassxc_settings_file(home).exists()


def test_a_connection_file_keepassxc_made_is_left_alone(home, proxy, tmp_path):
    target = ba.connection_file(home)
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(ba.connection_contents(proxy)))
    before = target.read_text()
    assert ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never).ok
    assert target.read_text() == before
    assert ba.turn_off(home, never).ok
    assert target.read_text() == before


@pytest.mark.parametrize("kind, browsers, programs, running, message", [
    ("flatpak", True, True, False, ba.FLATPAK_KEEPASSXC),
    ("", True, True, False, ba.NOT_INSTALLED),
    ("snap", True, True, False, ba.NOT_INSTALLED),
    ("system", False, True, False, ba.NO_BRAVE),
    ("system", True, False, False, ba.NO_PROXY),
    ("system", True, True, True, ba.CLOSE_KEEPASSXC),
])
def test_refusals_change_nothing(home, proxy, tmp_path, kind, browsers, programs, running, message):
    result = ba.set_up(home, kind, brave(tmp_path) if browsers else [],
                       which_for({"keepassxc-proxy": proxy} if programs else {}),
                       lambda: running)
    assert (result.ok, result.message) == (False, message)
    assert "Nothing was changed." in message
    assert not (home / ".config").exists() and not ba.record_file().exists()


def test_turn_off_needs_keepassxc_closed_and_a_setup(home, proxy, tmp_path):
    assert not ba.turn_off(home, never).ok
    assert ba.set_up(home, "system", brave(tmp_path), which_for({"keepassxc-proxy": proxy}), never).ok
    result = ba.turn_off(home, lambda: True)
    assert (result.ok, result.message) == (False, ba.CLOSE_KEEPASSXC)
    assert ba.integration_on(home)


# ----------------------------------------------------------------------
# Status checks (read only)
# ----------------------------------------------------------------------

def test_connection_file_must_point_at_a_real_program(home, proxy):
    target = ba.connection_file(home)
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(ba.connection_contents("/nowhere/keepassxc-proxy")))
    assert not ba.connection_ok(home)
    target.write_text(json.dumps(ba.connection_contents(proxy)))
    assert ba.connection_ok(home)
    target.write_text("not json")
    assert not ba.connection_ok(home)


def test_extension_found_in_any_profile(home):
    base = home / ".config/BraveSoftware/Brave-Browser"
    assert not ba.extension_added(home)
    (base / "Profile 2" / "Extensions" / "someotherextension").mkdir(parents=True)
    assert not ba.extension_added(home)
    (base / "Profile 2" / "Extensions" / ba.EXTENSION_ID).mkdir()
    assert ba.extension_added(home)


def test_keepassxc_running_looks_at_process_names(tmp_path):
    proc = tmp_path / "proc"
    (proc / "12").mkdir(parents=True)
    (proc / "12" / "comm").write_text("bash\n")
    (proc / "self").mkdir()
    assert not ba.keepassxc_running(proc)
    (proc / "40").mkdir()
    (proc / "40" / "comm").write_text("keepassxc\n")
    assert ba.keepassxc_running(proc)


def test_status_lists_each_step(home, proxy, tmp_path, monkeypatch):
    folders = flatpaks(tmp_path, "org.mozilla.firefox")
    which = which_for({"brave-browser": "/usr/bin/brave-browser", "keepassxc": "/usr/bin/keepassxc",
                       "keepassxc-proxy": proxy})
    from horizon.system.keepassxc import KeePassXC
    status = autofill_status(home, which, lambda: KeePassXC("system", ("/usr/bin/keepassxc",)), never,
                            flatpak_folders=folders)
    assert status == {"keepassxc": "system", "brave": True, "keepassxcReady": False,
                      "extensionAdded": False, "keepassxcOpen": False, "setUpByHorizon": False,
                      "notYet": ["Firefox (Flatpak)"]}
    ba.set_up(home, "system", brave(tmp_path), which, never)
    (home / ".config/BraveSoftware/Brave-Browser/Default/Extensions" / ba.EXTENSION_ID).mkdir(parents=True)
    status = autofill_status(home, which, lambda: KeePassXC("system", ()), lambda: True,
                            flatpak_folders=folders)
    assert status["keepassxcReady"] and status["extensionAdded"] and status["keepassxcOpen"]
    assert status["setUpByHorizon"]


def test_the_service_publishes_in_the_background(qt_app):
    from PySide6.QtCore import QCoreApplication, QElapsedTimer
    service = AutofillService(status=lambda: {"brave": True, "notYet": []})
    service.refresh()
    timer = QElapsedTimer()
    timer.start()
    while not service.status and timer.elapsed() < 5000:
        QCoreApplication.processEvents()
    assert service.status["brave"] is True
    service.shutdown()


# ----------------------------------------------------------------------
# Actions: approval card, history, and the store page
# ----------------------------------------------------------------------

def test_autofill_actions_are_on_their_own_and_need_a_card():
    assert not set(AUTOFILL_ACTIONS) & set(ACTIONS)
    assert get_action("set_up_browser_autofill") is AUTOFILL_ACTIONS["set_up_browser_autofill"]
    for action_id in ("set_up_browser_autofill", "turn_off_browser_autofill"):
        action = AUTOFILL_ACTIONS[action_id]
        assert action.risk is Risk.LOW and action.needs_card and not action.needs_admin
    page = AUTOFILL_ACTIONS["open_autofill_extension_page"]
    assert page.uses_internet and "This uses the internet." in card_info(page)["notes"]
    assert ba.STORE_URL in page.operation


def test_local_actions_use_the_private_home(home, proxy, tmp_path, monkeypatch):
    monkeypatch.setattr(ba, "keepassxc_running", never)
    monkeypatch.setattr(ba.find_browsers, "__defaults__", (ba.shutil.which, tuple(flatpaks(tmp_path))))
    from horizon.system import keepassxc
    monkeypatch.setattr(keepassxc.find, "__defaults__", (keepassxc.shutil.which, tuple(flatpaks(tmp_path))))
    launched = []
    ctx = local.ActionContext(
        home=home,
        which=which_for({"brave-browser": "/usr/bin/brave-browser", "keepassxc": "/usr/bin/keepassxc",
                         "keepassxc-proxy": proxy}),
        launch=lambda argv: launched.append(list(argv)) or True)
    stop = threading.Event()
    outcome = local.set_up_browser_autofill(ctx, lambda text: None, stop)
    assert outcome.status == "done" and ba.integration_on(home)
    outcome = local.open_autofill_extension_page(ctx, lambda text: None, stop)
    assert outcome.status == "done"
    assert launched == [["/usr/bin/brave-browser", ba.STORE_URL]]
    outcome = local.turn_off_browser_autofill(ctx, lambda text: None, stop)
    assert outcome.status == "done" and not ba.integration_on(home)


# ----------------------------------------------------------------------
# Connections KeePassXC saves in the vault after "Connect"
# ----------------------------------------------------------------------

def test_browser_connections_in_the_vault():
    database = kdbx.open_bytes(kdbx.new_vault_bytes("key", CHEAP_KDF), "key")
    assert kdbx.browser_connections(database) == []
    meta = database.tree.find("Meta")
    custom = meta.find("CustomData")
    if custom is None:
        custom = etree.SubElement(meta, "CustomData")
    for key in ("KPXC_BROWSER_Brave", "KPXC_DECRYPTION_KEYS", "KPXC_BROWSER_Laptop"):
        item = etree.SubElement(custom, "Item")
        etree.SubElement(item, "Key").text = key
        etree.SubElement(item, "Value").text = "secret"
    assert kdbx.browser_connections(database) == ["Brave", "Laptop"]
