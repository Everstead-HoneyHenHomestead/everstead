# SPDX-License-Identifier: GPL-3.0-or-later
"""Horizon -> Everstead (0.6.0, Dec 19): nothing a person had is lost.

Everything here uses a pretend home folder in tmp_path, a pretend keyring and a
pretend helper system folder. Never the real home, keyring or /etc.
"""

import json
import os
from io import StringIO
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from horizon import brand, migration
from horizon.actions.history import ActionHistory
from horizon.system import autostart
from horizon.system import tracker_shield as shield
from horizon.system.key_store import MemoryStore
from tests.test_helper import load_helper
from tests.test_update_restore_points import Timeshift, point

NO_MOUNTS = ""


def gocryptfs_mount(source: Path) -> str:
    """A /proc/self/mountinfo line for a private folder unlocked from ``source``."""
    escaped = str(source).replace(" ", "\\040")
    return f"120 30 0:55 / /home/sam/Private\\040Folders/Taxes rw,nosuid shared:70 - fuse.gocryptfs {escaped} rw\n"


@pytest.fixture
def home(tmp_path):
    """A Horizon user's home: settings, vault, history, a private folder, records."""
    home = tmp_path / "home"
    config, data, state, cache = (home / ".config/horizon", home / ".local/share/horizon",
                                  home / ".local/state/horizon", home / ".cache/horizon")
    for folder in (config, data / "vault", data / "private/abc123", state, cache / "rescue"):
        folder.mkdir(parents=True)
    (config / "privacy.json").write_text(json.dumps({"fine": ["org.gimp.GIMP"]}))
    (config / "appearance.json").write_text(json.dumps({"theme": "dark"}))
    (data / "vault/vault.kdbx").write_bytes(b"\x03\xd9\xa2\x9a kdbx")
    (data / "vault/settings.json").write_text(json.dumps(
        {"backup": str(data / "vault/backups"), "kit": str(home / "Documents/kit.pdf")}))
    (data / "private/abc123/gocryptfs.conf").write_text("{}")
    (data / "private/abc123/big.bin").write_bytes(b"x" * 4096)
    (data / "restore-point-time.json").write_text(json.dumps({"seconds": 600}))
    (state / "tracker_shield.json").write_text(json.dumps({"provider": "quad9", "allowed": []}))
    (cache / "rescue/rescuezilla.iso").write_bytes(b"iso" * 1000)
    ActionHistory(data / "history.jsonl", clock=lambda: 1796331895.0).record(
        "turn_on_tracker_shield", "Turn on Tracker Shield", "done", "Tracker Shield is on.")
    settings = home / ".config/Project Horizon/Project Horizon.conf"
    settings.parent.mkdir(parents=True)
    settings.write_text(f"[vault]\nfolder={data}/vault\n[welcome]\ndone=true\n")
    return home


def run(home, **extra):
    # Made after the copy, like the app's: whichever data folder is in use then.
    options = dict(home=home, environ={},
                   history=lambda: ActionHistory(brand.app_dir("data", home, {}) / "history.jsonl"),
                   keys=MemoryStore(), mountinfo=NO_MOUNTS, shield_offer=lambda: False)
    options.update(extra)
    return migration.migrate(**options)


# ----------------------------------------------------------------------
# Folders
# ----------------------------------------------------------------------


def test_until_copied_the_horizon_folder_is_used(home, tmp_path):
    assert brand.app_dir("data", home, {}) == home / ".local/share/horizon"
    assert brand.pick(home / ".config") == home / ".config/horizon"
    fresh = tmp_path / "fresh"
    assert brand.app_dir("data", fresh, {}) == fresh / ".local/share/everstead"   # a new user
    assert brand.xdg_base("config", fresh, {"XDG_CONFIG_HOME": "/elsewhere"}) == fresh / ".config"


def test_everything_is_copied_and_the_horizon_folders_stay(home):
    result = run(home)
    assert sorted(result.copied) == ["cache", "config", "data", "state"] and result.waiting == []
    new = home / ".local/share/everstead"
    assert brand.app_dir("data", home, {}) == new
    assert (new / "vault/vault.kdbx").read_bytes() == b"\x03\xd9\xa2\x9a kdbx"
    assert json.loads((home / ".config/everstead/appearance.json").read_text()) == {"theme": "dark"}
    assert (home / ".local/state/everstead/tracker_shield.json").is_file()
    # The old folders are untouched until the person removes them.
    for kind in migration.KINDS:
        assert brand.old_dir(kind, home, {}).is_dir()
    assert (home / ".local/share/horizon/vault/vault.kdbx").is_file()
    # No hidden half-copied folder is left behind.
    assert not [p for p in (home / ".local/share").iterdir() if p.name.startswith(".everstead")]


def test_paths_inside_records_point_at_the_new_folders(home):
    run(home)
    settings = json.loads((home / ".local/share/everstead/vault/settings.json").read_text())
    assert settings["backup"] == str(home / ".local/share/everstead/vault/backups")
    assert settings["kit"] == str(home / "Documents/kit.pdf")          # outside: unchanged
    conf = (home / ".config/Everstead/Everstead.conf").read_text()
    assert f"folder={home}/.local/share/everstead/vault" in conf and "done=true" in conf
    # The Horizon copies keep their old paths (they're the untouched originals).
    assert "/horizon/vault/backups" in (home / ".local/share/horizon/vault/settings.json").read_text()


def test_big_encrypted_files_are_hard_links(home):
    run(home)
    old = home / ".local/share/horizon/private/abc123/big.bin"
    new = home / ".local/share/everstead/private/abc123/big.bin"
    assert os.stat(old).st_ino == os.stat(new).st_ino                  # no extra disk space
    iso_old, iso_new = home / ".cache/horizon/rescue/rescuezilla.iso", home / ".cache/everstead/rescue/rescuezilla.iso"
    assert os.stat(iso_old).st_ino == os.stat(iso_new).st_ino
    vault_old = home / ".local/share/horizon/vault/vault.kdbx"
    assert os.stat(vault_old).st_ino != os.stat(home / ".local/share/everstead/vault/vault.kdbx").st_ino


def test_an_open_private_folder_waits_for_the_next_start(home):
    busy = gocryptfs_mount(home / ".local/share/horizon/private/abc123")
    result = run(home, mountinfo=busy)
    assert "data" not in result.copied and sorted(result.copied) == ["cache", "config", "state"]
    assert "private folder is open" in result.waiting[0]
    assert brand.app_dir("data", home, {}) == home / ".local/share/horizon"   # still used where it is
    later = run(home)                                                # locked again
    assert later.copied == ["data"]
    assert (home / ".local/share/everstead/history.jsonl").is_file()


def test_a_failed_copy_changes_nothing(home, monkeypatch):
    def broken(src, dst, *args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(migration.shutil, "copy2", broken)
    result = run(home)
    # Folders of hard links only (the rescue download) still move; the rest waits.
    assert sorted(result.copied) == ["cache"] and "disk full" in result.waiting[0]
    assert not (home / ".config/everstead").exists()
    assert not (home / ".local/share/everstead").exists()
    assert not [p for p in (home / ".local/share").iterdir() if p.name.startswith(".everstead")]
    assert brand.app_dir("data", home, {}) == home / ".local/share/horizon"


def test_it_happens_once_and_history_says_so(home):
    first = run(home)
    assert first.anything
    second = run(home)
    assert second.copied == [] and not second.settings and not second.anything
    entries = ActionHistory(home / ".local/share/everstead/history.jsonl").entries()
    assert (home / ".config/everstead" / migration.MARKER_NAME).is_file()
    notes = [e for e in entries if e.action_id == "rename_to_everstead"]
    assert len(notes) == 1 and notes[0].title == "Horizon is now called Everstead"
    assert "kept until you remove them in Settings" in notes[0].message
    assert entries[-1].action_id == "turn_on_tracker_shield"            # the old history came too


def test_the_note_lands_in_the_new_folder_when_given_the_class(home, monkeypatch):
    """main.py passes ActionHistory itself: made after the copy (package test, Dec 19)."""
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    run(home, history=ActionHistory)
    entries = ActionHistory(home / ".local/share/everstead/history.jsonl").entries()
    assert [e.action_id for e in entries][0] == "rename_to_everstead"
    assert "rename_to_everstead" not in (home / ".local/share/horizon/history.jsonl").read_text()


def test_a_new_user_gets_no_history_note(tmp_path):
    home = tmp_path / "new"
    home.mkdir()
    result = run(home)
    assert not result.anything
    assert not (home / ".local/share/everstead/history.jsonl").exists()


def test_existing_everstead_settings_are_never_overwritten(home):
    new = home / ".config/Everstead/Everstead.conf"
    new.parent.mkdir(parents=True)
    new.write_text("[welcome]\ndone=false\n")
    run(home)
    assert new.read_text() == "[welcome]\ndone=false\n"


# ----------------------------------------------------------------------
# Start-up entry, keyring, Tracker Shield
# ----------------------------------------------------------------------


def test_the_start_up_entry_moves_only_if_horizon_wrote_it(home, tmp_path):
    environ = {"XDG_CONFIG_HOME": str(home / ".config")}
    folder = home / ".config/autostart"
    folder.mkdir()
    (folder / "horizon.desktop").write_text("[Desktop Entry]\nName=Horizon\nX-Horizon-Autostart=true\n")
    assert migration.move_autostart(environ, icon=Path("/icons/everstead.svg"))
    assert not (folder / "horizon.desktop").exists()
    assert autostart.is_enabled(environ)
    assert "Name=Everstead" in (folder / "everstead.desktop").read_text()
    # Someone else's file called horizon.desktop is left alone.
    (folder / "everstead.desktop").unlink()
    (folder / "horizon.desktop").write_text("[Desktop Entry]\nName=Horizon Remote Desktop\n")
    assert not migration.move_autostart(environ, icon=Path("/icons/everstead.svg"))
    assert (folder / "horizon.desktop").is_file() and not (folder / "everstead.desktop").exists()


def test_a_switched_off_entry_is_removed_not_switched_on(home):
    environ = {"XDG_CONFIG_HOME": str(home / ".config")}
    folder = home / ".config/autostart"
    folder.mkdir()
    (folder / "horizon.desktop").write_text("[Desktop Entry]\nHidden=true\nX-Horizon-Autostart=true\n")
    assert migration.move_autostart(environ, icon=Path("/icons/everstead.svg"))
    assert not (folder / "everstead.desktop").exists() and not (folder / "horizon.desktop").exists()


def test_keyring_keys_are_copied_and_a_locked_keyring_waits(home):
    keys = MemoryStore(available=False)
    keys.old_keys = {"anthropic": "sk-test-not-real"}
    first = run(home, keys=keys)
    assert first.keys == "later" and keys.keys == {}
    keys.available = True
    second = run(home, keys=keys)
    assert second.keys == "copied" and keys.keys == {"anthropic": "sk-test-not-real"}
    assert keys.old_keys                                                # kept until removed
    third = run(home, keys=keys)
    assert third.keys == ""                                             # done: not tried again



class CountingKeys(MemoryStore):
    """Counts every look in the keyring."""
    def __init__(self):
        super().__init__()
        self.looks = 0

    def copy_old_keys(self):
        self.looks += 1
        return super().copy_old_keys()


def test_a_new_pc_never_looks_in_the_keyring(tmp_path):
    # 0.6.49: no Horizon files, so the keyring is never touched at start (no prompt).
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    keys = CountingKeys()
    for _ in range(3):
        run(fresh, keys=keys)
    assert keys.looks == 0


def test_no_old_keys_is_remembered(home):
    keys = CountingKeys()
    assert run(home, keys=keys).keys == ""
    run(home, keys=keys)
    run(home, keys=keys)
    assert keys.looks == 1                                              # looked once, then never again


class FakeSecretStorage:
    """secretstorage on an account with no keyring at all."""
    def __init__(self):
        from secretstorage.exceptions import ItemNotFoundException
        self.created = []
        self.ItemNotFoundException = ItemNotFoundException

    def dbus_init(self):
        return object()

    def Collection(self, connection):
        raise self.ItemNotFoundException("no default collection")

    def get_default_collection(self, connection):
        self.created.append("default")
        raise AssertionError("must not create a keyring")

    def create_collection(self, *args, **kwargs):
        self.created.append("created")
        raise AssertionError("must not create a keyring")


def test_an_account_with_no_keyring_gets_no_new_keyring(monkeypatch):
    import sys
    from horizon.system.key_store import SecretServiceStore
    fake = FakeSecretStorage()
    monkeypatch.setitem(sys.modules, "secretstorage", fake)
    store = SecretServiceStore()
    assert store.copy_old_keys() == ""
    store.remove_old_keys()
    assert fake.created == []


def shield_paths(tmp_path, on=False, old_on=False):
    root = tmp_path / "pc"
    root.mkdir(exist_ok=True)
    paths = shield.ShieldPaths(resolved_dropin=root / "90-everstead-shield.conf",
                               old_resolved_dropin=root / "90-horizon-shield.conf",
                               config=root / "config.toml", marker=root / "marker",
                               lists_dir=root / "lists", program=root / "dnscrypt-proxy",
                               state=tmp_path / "state" / "tracker_shield.json")
    if on:
        paths.resolved_dropin.write_text(shield.HEADER + "\n")
    if old_on:
        paths.old_resolved_dropin.write_text(shield.OLD_HEADER + "\n")
    return paths


def history_with(path, *actions):
    history = ActionHistory(path, clock=iter(range(1796000000, 1796000100)).__next__)
    for action in actions:
        history.record(action, action, "done", "")
    return path


def test_shield_offer_when_it_was_on_before_the_upgrade(tmp_path):
    history = history_with(tmp_path / "h.jsonl", "turn_off_tracker_shield", "turn_on_tracker_shield")
    paths = shield_paths(tmp_path)
    assert migration.offer_shield(paths, history)
    state = shield.load_state(paths)
    assert state.fell_back == "renamed"
    status = shield.read_status(paths, run=lambda argv, timeout: (0, ""))
    assert status["on"] is False and "replaced by Everstead" in status["fellBackText"]


@pytest.mark.parametrize("actions, on, old_on", [
    (("turn_on_tracker_shield", "turn_off_tracker_shield"), False, False),   # it was off
    (("turn_on_tracker_shield",), True, False),                              # on again already
    (("turn_on_tracker_shield",), False, True),                              # Horizon's still on
    ((), False, False),                                                      # never used
])
def test_no_shield_offer_otherwise(tmp_path, actions, on, old_on):
    history = history_with(tmp_path / "h.jsonl", *actions)
    paths = shield_paths(tmp_path, on=on, old_on=old_on)
    assert not migration.offer_shield(paths, history)
    assert shield.load_state(paths).fell_back == ""


def test_shield_counts_as_on_with_horizons_leftover_file(tmp_path):
    paths = shield_paths(tmp_path, old_on=True)
    assert shield.shield_files_present(paths)


def test_shield_offer_is_made_once(home):
    offers = []
    run(home, shield_offer=lambda: offers.append(1) or True)
    run(home, shield_offer=lambda: offers.append(1) or True)
    assert offers == [1]


# ----------------------------------------------------------------------
# "Remove old Horizon files"
# ----------------------------------------------------------------------


def test_old_files_are_offered_only_once_copied(home):
    busy = gocryptfs_mount(home / ".local/share/horizon/private/abc123")
    run(home, mountinfo=busy)                                         # data waits
    offered = migration.old_files(home, {})
    assert home / ".local/share/horizon" not in offered               # still in use
    assert home / ".config/horizon" in offered
    assert home / ".config/Project Horizon/Project Horizon.conf" in offered


def test_removing_old_files_keeps_everything_in_everstead(home):
    keys = MemoryStore()
    keys.old_keys = {"openai": "sk-test-not-real"}
    run(home, keys=keys)
    done, message = migration.remove_old_files(home, {}, keys=keys, mountinfo=NO_MOUNTS)
    assert done and "Files from the older version removed" in message
    for kind in migration.KINDS:
        assert not brand.old_dir(kind, home, {}).exists()
        assert brand.new_dir(kind, home, {}).is_dir()
    assert not (home / ".config/Project Horizon").exists()
    assert keys.old_keys == {} and keys.keys == {"openai": "sk-test-not-real"}
    # The hard-linked encrypted files are still there in Everstead's copy.
    assert (home / ".local/share/everstead/private/abc123/big.bin").read_bytes() == b"x" * 4096
    assert (home / ".local/share/everstead/vault/vault.kdbx").is_file()
    assert migration.old_files(home, {}) == []


def test_removing_waits_while_a_private_folder_is_open(home):
    run(home)
    busy = gocryptfs_mount(home / ".local/share/horizon/private/abc123")
    done, message = migration.remove_old_files(home, {}, mountinfo=busy)
    assert not done and "Lock it first" in message
    assert (home / ".local/share/horizon").is_dir()


def test_the_settings_card_action(home):
    from horizon.actions import local, registry

    run(home)
    action = registry.UNINSTALL_ACTIONS["remove_old_horizon_files"]
    assert action.risk.value == "low" and not action.needs_admin and action.title == "Remove files from an older version (Horizon)"
    import threading
    outcome = local.remove_old_horizon_files(local.ActionContext(home=home), lambda *a: None, threading.Event())
    assert outcome.status == "done" and not (home / ".config/horizon").exists()


def test_the_settings_section_knows_when_to_show(home, qt_app):
    from horizon.rename_service import RenameService

    service = RenameService(find=lambda: migration.old_files_to_show(home, {}))
    assert not service.present                                        # nothing copied yet
    run(home)
    service.refresh()
    assert service.present and service.summary.startswith("Everstead used to be called Horizon.")
    assert "\n" not in service.summary and service.summary.count(". ") <= 1     # one line
    assert "~/.config/horizon" in service.paths or str(home) in service.paths


def test_empty_old_folders_alone_dont_show_the_section(tmp_path, qt_app):
    from horizon.rename_service import RenameService

    home = tmp_path / "empty-home"
    settings = (home / "old.conf", home / "new.conf")      # neither exists
    for kind in migration.KINDS:                       # both names present, old ones empty
        brand.old_dir(kind, home, {}).mkdir(parents=True, exist_ok=True)
        brand.new_dir(kind, home, {}).mkdir(parents=True, exist_ok=True)
    (brand.old_dir("data", home, {}) / "vault").mkdir()              # an empty sub-folder too
    assert migration.old_files(home, {}, settings)                    # removal would tidy them
    assert migration.old_files_to_show(home, {}, settings) == []
    service = RenameService(find=lambda: migration.old_files_to_show(home, {}, settings))
    assert not service.present
    (brand.old_dir("state", home, {}) / "drive_health.json").write_text("{}")
    service.refresh()
    assert service.present


def test_the_card_names_the_old_settings_file_not_everstead_s():
    from horizon.actions import registry

    operation = registry.UNINSTALL_ACTIONS["remove_old_horizon_files"].operation
    assert "Project Horizon/Project Horizon.conf" in operation
    assert "Everstead.conf" not in operation


@pytest.fixture
def qt_app():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


# ----------------------------------------------------------------------
# The helper (a pretend /etc and /var/lib in tmp_path)
# ----------------------------------------------------------------------


@pytest.fixture
def system(tmp_path, monkeypatch):
    helper = load_helper()
    root = tmp_path / "sys"
    for table in (helper.SHIELD, helper.OLD_SHIELD):
        for key, value in list(table.items()):
            table[key] = str(root / value.lstrip("/").replace("nonexistent-everstead-test/", ""))
    helper.OLD_SYSTEM_FOLDERS = tuple(str(root / p.lstrip("/").replace("nonexistent-everstead-test/", ""))
                                      for p in helper.OLD_SYSTEM_FOLDERS)
    for key in ("record", "old_record"):
        helper.UPDATE_POINTS[key] = str(root / helper.UPDATE_POINTS[key].lstrip("/")
                                        .replace("nonexistent-everstead-test/", ""))
    monkeypatch.setattr(helper, "DNSCRYPT", str(root / "usr/sbin/dnscrypt-proxy"))
    calls = []
    monkeypatch.setattr(helper, "run", lambda argv, timeout: calls.append(list(argv)) or (0, ""))
    return helper, root, calls


def call(helper, action_id):
    out = StringIO()
    with redirect_stdout(out):
        code = helper.main(["everstead-helper", action_id], euid=0)
    return code, json.loads(out.getvalue().strip().splitlines()[-1])


def test_package_migrate_moves_horizons_records(system, monkeypatch):
    helper, root, _calls = system
    (root / "usr/sbin").mkdir(parents=True)
    Path(helper.DNSCRYPT).write_text("binary")
    old_marker = Path(helper.OLD_SHIELD["marker"])
    old_marker.parent.mkdir(parents=True)
    old_marker.write_text("dnscrypt-proxy\n")
    old_record = Path(helper.UPDATE_POINTS["old_record"])
    old_record.parent.mkdir(parents=True)
    old_record.write_text(json.dumps({"points": ["2026-12-01_10-00-00", "2026-12-08_10-00-00"]}))
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    code, summary = call(helper, "package_migrate")
    assert code == 0 and summary["ok"]
    assert Path(helper.SHIELD["marker"]).read_text() == "dnscrypt-proxy\n"
    assert not old_marker.exists() and not old_record.exists()
    assert json.loads(Path(helper.UPDATE_POINTS["record"]).read_text())["points"] == [
        "2026-12-01_10-00-00", "2026-12-08_10-00-00"]
    assert not (root / "etc/horizon").exists() and not (root / "var/lib/horizon").exists()


def test_package_migrate_is_never_available_through_pkexec(system, monkeypatch):
    helper, _root, _calls = system
    monkeypatch.setenv("PKEXEC_UID", "1000")
    code, summary = call(helper, "package_migrate")
    assert code == helper.REFUSED and not summary["ok"]


def test_off_also_removes_horizons_leftover_shield(system, monkeypatch, tmp_path):
    helper, root, calls = system
    monkeypatch.setenv("PKEXEC_UID", str(os.getuid()))
    old = helper.OLD_SHIELD
    for key in ("resolved_dropin", "service_dropin", "config"):
        Path(old[key]).parent.mkdir(parents=True, exist_ok=True)
        Path(old[key]).write_text(helper.OLD_SHIELD_HEADER + "\n")
    Path(old["lists_dir"]).mkdir(parents=True)
    Path(old["lists_dir"], "blocked-names.txt").write_text("ads.example\n")
    # Horizon's browser policy (unchanged) and one somebody changed since.
    ours, changed = tmp_path / "chrome/horizon-shield.json", tmp_path / "brave/horizon-shield.json"
    for path in (ours, changed):
        path.parent.mkdir(parents=True)
    ours.write_text(helper.CHROMIUM_POLICY_TEXT)
    changed.write_text('{"DnsOverHttpsMode": "secure"}\n')
    helper.OLD_SHIELD_BROWSERS[:] = [("Chrome", (), str(ours), helper.CHROMIUM_POLICY_TEXT),
                                     ("Brave", (), str(changed), helper.CHROMIUM_POLICY_TEXT)]
    Path(old["browser_record"]).write_text(json.dumps({"files": [str(ours), str(changed)], "dirs": []}))
    # Someone else's file with the same name is never removed.
    Path(old["resolved_dropin"]).with_name("90-other.conf").write_text("[Resolve]\n")
    assert helper.shield_on()
    code, summary = call(helper, "turn_off_tracker_shield")
    assert code == 0 and summary["ok"], summary
    for key in ("resolved_dropin", "service_dropin", "config", "browser_record"):
        assert not Path(old[key]).exists(), key
    assert not ours.exists() and changed.exists()
    assert Path(old["resolved_dropin"]).with_name("90-other.conf").exists()
    assert ["/usr/bin/systemctl", "restart", "systemd-resolved.service"] in calls
    assert not helper.shield_on()


def test_a_horizon_file_someone_edited_is_left_alone(system):
    helper, root, _calls = system
    path = Path(helper.OLD_SHIELD["resolved_dropin"])
    path.parent.mkdir(parents=True)
    path.write_text("[Resolve]\nDNS=1.1.1.1\n")                      # not Horizon's header
    assert helper.remove_old_shield_files() is False
    assert path.exists()


def test_horizons_before_updates_points_still_count(tmp_path, monkeypatch):
    helper = load_helper()
    monkeypatch.setitem(helper.UPDATE_POINTS, "old_record", str(tmp_path / "old-record.json"))
    horizons = [point(d, text="Horizon: before updates") for d in (1, 2, 3)]
    (tmp_path / "old-record.json").write_text(json.dumps({"points": [p["name"] for p in horizons]}))
    ts = Timeshift(tmp_path, monkeypatch, helper, existing=horizons)
    from tests.test_update_restore_points import TAG
    assert TAG == "Everstead: before updates"
    code, summary, _ = ts.run()
    assert code == 0 and summary["removed"] == [horizons[0]["name"]]     # keep the last 3, both names
    assert ts.recorded() == [horizons[1]["name"], horizons[2]["name"], "2026-12-11_10-00-00"]
    assert not (tmp_path / "old-record.json").exists()                  # merged into Everstead's
