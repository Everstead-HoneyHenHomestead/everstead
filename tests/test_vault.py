# SPDX-License-Identifier: GPL-3.0-or-later
"""The password vault, step V1 (docs/design/VAULT.md).

Everything here runs in temporary folders: no vault is ever made in the real
home folder. Argon2id costs are turned right down so the tests are quick;
one test uses the real settings.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from horizon import file_operations
from horizon.system import screen_lock
from horizon.vault import backups, kdbx, kit, recovery_key, unlock_file
from horizon.vault import service as vs
from horizon.vault.service import VaultService

ROOT = Path(__file__).resolve().parent.parent
CHEAP_UNLOCK = unlock_file.Cost(time_cost=1, memory_kib=64, parallelism=1)
CHEAP_KDF = kdbx.KdfCost(iterations=1, memory_bytes=64 * 1024, parallelism=1)
EVERYDAY = "our dog sleeps on the green sofa"
NEW_EVERYDAY = "the kettle sings at seven"


@pytest.fixture(scope="module")
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class Trash:
    """A pretend Trash: records what would go, moves it aside."""

    def __init__(self, where: Path) -> None:
        self.where = where
        self.moved: list[str] = []

    def __call__(self, paths, roots):
        self.where.mkdir(exist_ok=True)
        done = []
        for path in paths:
            shutil.move(path, self.where / Path(path).name)
            self.moved.append(Path(path).name)
            done.append(Path(path))
        return done, []


class FakePrinters:
    """Pretend CUPS: a list of printers and what would be printed."""

    def __init__(self, printers=None, fail=None) -> None:
        from horizon.system.printers import Printer
        self.printers = printers if printers is not None else [
            Printer("Canon_D570_USB", "Canon D570 USB", True, True),
            Printer("Office", "Office", False, False)]
        self.fail = fail            # an exception to raise
        self.printed: list[tuple[str, bytes, int]] = []

    def list(self):
        if isinstance(self.fail, Exception) and not self.printers:
            raise self.fail
        return list(self.printers)

    def print_file(self, printer, path, title):
        if self.fail is not None:
            raise self.fail
        self.printed.append((printer, Path(path).read_bytes(), stat.S_IMODE(os.stat(path).st_mode)))


def fake_pdf(words, when):
    return b"%PDF-pretend " + " ".join(words).encode()


@pytest.fixture
def home(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "backups").mkdir()
    return tmp_path


def make_vault(home: Path, **extra) -> VaultService:
    options = dict(folder=home / "data" / "everstead" / "vault", background=False,
                   unlock_cost=CHEAP_UNLOCK, kdf_cost=CHEAP_KDF, monotonic=Clock(),
                   printers=FakePrinters(), kit_pdf=fake_pdf, trasher=Trash(home / "trash"),
                   roots=lambda: [(home / "home").resolve()])
    options.update(extra)
    return VaultService(**options)


def set_up(vault: VaultService, home: Path | None = None, password: str = EVERYDAY) -> str:
    """Create, confirm the kit, choose backups (or later). Returns the key."""
    assert vault.create(password, password)
    words = list(vault.kitWords)
    vault.continueToConfirm()
    a, b = vault.confirmPositions
    assert vault.confirmKit(words[a - 1], words[b - 1])
    if home is not None:
        vault.setBackupFolder(str(home / "home" / "backups"))
    else:
        vault.skipBackupFolder()
    assert vault.screen == "unlocked"
    return recovery_key.join(words)


# ----------------------------------------------------------------------
# The Recovery Key
# ----------------------------------------------------------------------


def test_word_list_is_the_eff_large_list():
    words = recovery_key.words()
    assert len(words) == 7776 == len(set(words))
    assert words[0] == "abacus" and words[-1] == "zoom"
    assert {"drop-down", "felt-tip", "t-shirt", "yo-yo"} <= set(words)


def test_changed_word_list_is_refused(tmp_path, monkeypatch):
    changed = tmp_path / "list.txt"
    changed.write_bytes(recovery_key.WORDLIST_PATH.read_bytes().replace(b"zoom", b"zoon"))
    monkeypatch.setattr(recovery_key, "WORDLIST_PATH", changed)
    recovery_key.words.cache_clear()
    try:
        with pytest.raises(recovery_key.WordListError):
            recovery_key.words()
    finally:
        monkeypatch.undo()
        recovery_key.words.cache_clear()


def test_keys_are_8_random_words_from_secrets(monkeypatch):
    calls = []
    real = recovery_key.secrets.choice
    monkeypatch.setattr(recovery_key.secrets, "choice", lambda pool: calls.append(len(pool)) or real(pool))
    words = recovery_key.generate()
    # The full list less the two look-alikes "yoyo" and "yo-yo" (Dec 14).
    assert len(words) == 8 and calls == [7774] * 8
    assert all(word in recovery_key.words() for word in words)
    keys = {recovery_key.join(recovery_key.generate()) for _ in range(50)}
    assert len(keys) == 50


@pytest.mark.parametrize("typed", [
    "acorn banjo copper abacus zoom t-shirt drop-down yo-yo",
    "ACORN-BANJO-COPPER-ABACUS-ZOOM-T-SHIRT-DROP-DOWN-YO-YO",
    "1. acorn 2. banjo 3. copper 4. abacus\n5. zoom 6. t shirt 7. drop down 8. yo yo",
    "  Acorn, Banjo, Copper, Abacus, Zoom, Tshirt, Dropdown, YoYo ",
])
def test_typed_keys_forgive_case_and_separators(typed):
    assert recovery_key.normalise(typed) == "acorn-banjo-copper-abacus-zoom-t-shirt-drop-down-yo-yo"


@pytest.mark.parametrize("typed", [
    "", "maple river copper", "acorn banjo copper abacus zoom down shirt drop",
    "acorn banjo copper abacus zoom down shirt notaword",
    "acorn banjo copper abacus zoom down shirt abacus abacus", "x" * 500,
])
def test_things_that_are_not_keys(typed):
    assert recovery_key.normalise(typed) is None


def test_down_and_shirt_are_words_of_their_own():
    assert recovery_key.parse("down shirt down shirt down shirt down shirt") == ["down", "shirt"] * 4


def test_confirmation_asks_for_two_different_words():
    seen = set()
    for _ in range(300):
        a, b = recovery_key.confirmation_positions()
        assert 1 <= a < b <= 8
        seen.update((a, b))
    assert seen == set(range(1, 9))


def test_typed_back_words():
    words = ["acorn", "t-shirt", "zoom"]
    assert recovery_key.word_matches(words, 1, " Acorn ")
    assert recovery_key.word_matches(words, 2, "T Shirt") and recovery_key.word_matches(words, 2, "tshirt")
    assert not recovery_key.word_matches(words, 1, "zoom")
    assert not recovery_key.word_matches(words, 4, "acorn")
    assert not recovery_key.word_matches(words, 1, "")


# ----------------------------------------------------------------------
# unlock.bin
# ----------------------------------------------------------------------


def test_unlock_file_round_trip_and_wrong_password():
    data = unlock_file.seal("maple-river", EVERYDAY, False, CHEAP_UNLOCK)
    assert unlock_file.open_sealed(data, EVERYDAY) == unlock_file.Sealed("maple-river", False)
    for wrong in ("", "our dog sleeps on the green sofa ", "Our dog sleeps on the green sofa"):
        with pytest.raises(unlock_file.WrongPassword):
            unlock_file.open_sealed(data, wrong)
    assert b"maple" not in data and EVERYDAY.encode() not in data


def test_unlock_file_uses_argon2id_and_aes_gcm():
    document = json.loads(unlock_file.seal("k", EVERYDAY, True, CHEAP_UNLOCK))
    assert document["kdf"] == "argon2id" and document["cipher"] == "aes-256-gcm"
    assert unlock_file.DEFAULT_COST == unlock_file.Cost(4, 262_144, 4)
    a = json.loads(unlock_file.seal("k", EVERYDAY, True, CHEAP_UNLOCK))
    assert a["salt"] != document["salt"] and a["nonce"] != document["nonce"]


@pytest.mark.parametrize("field, value", [
    ("kit_confirmed", True), ("time_cost", 2), ("salt", "AAAAAAAAAAAAAAAAAAAAAA=="),
])
def test_changing_the_unlock_file_makes_it_refuse(field, value):
    document = json.loads(unlock_file.seal("k", EVERYDAY, False, CHEAP_UNLOCK))
    document[field] = value
    with pytest.raises(unlock_file.WrongPassword):
        unlock_file.open_sealed(json.dumps(document).encode(), EVERYDAY)


@pytest.mark.parametrize("data", [
    b"", b"not json", b"[]", json.dumps({"format": "something else"}).encode(), b"x" * 20_000,
])
def test_damaged_unlock_files(data):
    with pytest.raises(unlock_file.UnlockFileError):
        unlock_file.open_sealed(data, EVERYDAY)


def test_unlock_file_refuses_silly_costs():
    document = json.loads(unlock_file.seal("k", EVERYDAY, False, CHEAP_UNLOCK))
    document["memory_kib"] = 2 ** 40
    with pytest.raises(unlock_file.UnlockFileError):
        unlock_file.open_sealed(json.dumps(document).encode(), EVERYDAY)


def test_wiped_wrapping_key_cannot_seal():
    wrapping = unlock_file.Wrapping.from_password(EVERYDAY, CHEAP_UNLOCK)
    wrapping.wipe()
    assert not any(wrapping.key)
    with pytest.raises(ValueError):
        wrapping.seal("k", True)


def test_private_files_and_folder(tmp_path):
    target = tmp_path / "vault" / "unlock.bin"
    unlock_file.write_private(target, b"one")
    unlock_file.write_private(target, b"two")
    assert target.read_bytes() == b"two"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert sorted(os.listdir(target.parent)) == ["unlock.bin"]       # no temporary files left


def test_unlock_file_is_not_read_through_a_link(tmp_path):
    real = tmp_path / "real"
    real.write_bytes(b"x")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(unlock_file.UnlockFileError):
        unlock_file.read(tmp_path / "link")


# ----------------------------------------------------------------------
# The KDBX file
# ----------------------------------------------------------------------


def test_new_vault_is_kdbx4_argon2id():
    key = recovery_key.join(recovery_key.generate())
    data = kdbx.new_vault_bytes(key, CHEAP_KDF)
    assert kdbx.looks_like_kdbx4(data)
    database = kdbx.open_bytes(data, key)
    assert database.version == (4, 0)
    assert database.kdf_algorithm == "argon2id"
    assert database.encryption_algorithm == "aes256"
    assert database.database_name == "Everstead vault"
    with pytest.raises(kdbx.WrongKey):
        kdbx.open_bytes(data, key + "x")
    assert kdbx.DEFAULT_KDF == kdbx.KdfCost(10, 64 * 1024 * 1024, 2)


def test_logins_list_has_no_passwords_and_skips_the_recycle_bin():
    key = "maple-river"
    database = kdbx.open_bytes(kdbx.new_vault_bytes(key, CHEAP_KDF), key)
    group = database.add_group(database.root_group, "Email")
    database.add_entry(group, "Mail", "me", "hunter2", url="https://mail.example")
    gone = database.add_entry(database.root_group, "Old", "x", "y")
    database.trash_entry(gone)
    stream = io.BytesIO()
    database.save(stream)
    found = kdbx.logins(kdbx.open_bytes(stream.getvalue(), key))
    assert found == [{"id": database.find_entries(title="Mail", first=True).uuid.hex,
                      "title": "Mail", "username": "me", "url": "https://mail.example",
                      "folder": "Email"}]
    assert "hunter2" not in json.dumps(found)


def test_damaged_vault_bytes():
    with pytest.raises(kdbx.VaultFileError):
        kdbx.open_bytes(b"not a vault", "k")
    data = bytearray(kdbx.new_vault_bytes("k", CHEAP_KDF))
    data[200] ^= 0xFF
    with pytest.raises((kdbx.VaultFileError, kdbx.WrongKey)):
        kdbx.open_bytes(bytes(data), "k")


# ----------------------------------------------------------------------
# The service: setup, confirmation, unlock, recovery
# ----------------------------------------------------------------------


def test_setup_creates_private_files_and_opens_in_plain_pykeepass(home, qt_app):
    vault = make_vault(home)
    assert vault.screen == "setup"
    key = set_up(vault)
    folder = home / "data" / "everstead" / "vault"
    assert sorted(os.listdir(folder)) == ["settings.json", "unlock.bin", "vault.kdbx"]
    for name in ("settings.json", "unlock.bin", "vault.kdbx"):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    # KeePassXC compatibility: plain pykeepass, the file, and nothing but the key.
    from pykeepass import PyKeePass
    database = PyKeePass(str(folder / "vault.kdbx"), password=key)
    assert database.kdf_algorithm == "argon2id" and database.version == (4, 0)


def test_weak_or_mismatched_passwords_are_refused(home, qt_app):
    vault = make_vault(home)
    assert not vault.create("short", "short") and "8 characters" in vault.message
    assert not vault.create("aaaaaaaaaa", "aaaaaaaaaa") and "too easy" in vault.message
    assert not vault.create(EVERYDAY, EVERYDAY + "x") and "aren't the same" in vault.message
    assert not os.path.exists(home / "data" / "everstead" / "vault" / "vault.kdbx")
    assert vs.password_problem(recovery_key.join(recovery_key.generate()), "x").startswith("Don't use")


def test_vault_is_unusable_until_the_kit_is_confirmed(home, qt_app):
    vault = make_vault(home)
    assert vault.create(EVERYDAY, EVERYDAY)
    words = list(vault.kitWords)
    assert vault.screen == "kit" and len(words) == 8 and vault.logins == []
    # Leaving and coming back: unlocking shows the same kit again, not the logins.
    vault.lock()
    assert vault.screen == "locked"
    vault.unlock(EVERYDAY)
    assert vault.screen == "kit" and list(vault.kitWords) == words and vault.logins == []
    vault.continueToConfirm()
    assert vault.kitWords == []                     # the words aren't shown while checking
    a, b = vault.confirmPositions
    assert not vault.confirmKit("wrong", words[b - 1])
    assert vault.message == f"That isn't word {a} on your kit. Check the paper and try again."
    assert not vault.confirmKit("wrong", "words")
    assert "Those aren't words" in vault.message
    vault.showKitAgain()
    assert list(vault.kitWords) == words
    vault.continueToConfirm()
    a, b = vault.confirmPositions
    assert vault.confirmKit(words[a - 1].upper(), f"  {words[b - 1]} ")
    assert vault.screen == "backupFolder"
    vault.skipBackupFolder()
    assert vault.screen == "unlocked"
    # From now on the everyday password goes straight to the list.
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"


def test_wrong_everyday_password(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    vault.lock()
    assert vault.unlock("not my password")
    assert vault.screen == "locked" and "isn't right" in vault.message
    assert vault.unlock(EVERYDAY) and vault.screen == "unlocked"


def test_use_my_recovery_key_sets_a_new_everyday_password(home, qt_app):
    vault = make_vault(home)
    key = set_up(vault)
    vault.lock()
    typed = "  ".join(word.upper() for word in recovery_key.split(key))
    assert vault.recover(typed, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "unlocked" and "new everyday password" in vault.doneMessage
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "locked"                  # the old everyday password stopped working
    vault.unlock(NEW_EVERYDAY)
    assert vault.screen == "unlocked"


# Dec 14: the word list has both "yoyo" and "yo-yo". A key with "yoyo" showed
# "yo-yo" on its kit, and typed back that way it didn't open the vault (about 1
# key in 1,000; seen as a "flaky" test_setup_… / test_real_settings_round_trip).

def test_new_keys_never_use_the_look_alike_words():
    assert recovery_key.ambiguous() == {"yoyo", "yo-yo"}
    assert not set(recovery_key._key_words()) & recovery_key.ambiguous()
    assert len(recovery_key._key_words()) == recovery_key.LIST_SIZE - 2


@pytest.mark.parametrize("words", [
    ["stopper", "yoyo", "everglade", "unspoiled", "candy", "baton", "amicably", "glance"],
    ["stopper", "yo-yo", "t-shirt", "unspoiled", "candy", "baton", "amicably", "drop-down"],
    ["yoyo", "yo-yo", "felt-tip", "tabby", "ashen", "greyhound", "guide", "chug"],
])
def test_a_key_reads_back_exactly_as_it_was_made(words):
    assert recovery_key.split(recovery_key.join(words)) == words
    assert recovery_key.join(words) in recovery_key.readings(" ".join(words))


@pytest.mark.parametrize("made, typed", [("yoyo", "yo-yo"), ("yo-yo", "yoyo"), ("yoyo", "YOYO")])
def test_recovery_opens_a_vault_whose_kit_shows_the_other_look_alike(home, qt_app, monkeypatch,
                                                                     made, typed):
    words = ["stopper", made, "everglade", "unspoiled", "candy", "baton", "amicably", "glance"]
    monkeypatch.setattr(recovery_key, "generate", lambda count=8: list(words))
    vault = make_vault(home)
    assert set_up(vault) == recovery_key.join(words)      # the kit shows the real word
    vault.lock()
    assert vault.recover(" ".join(words).replace(made, typed), NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "unlocked"


def test_recovery_with_a_wrong_or_mistyped_key(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    vault.lock()
    assert not vault.recover("maple river", NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.message == vs.NOT_A_KEY
    other = recovery_key.join(recovery_key.generate())
    vault.recover(other, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "locked" and vault.message == vs.WRONG_KEY
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"                 # nothing was changed


def test_recovery_when_the_unlock_file_is_missing(home, qt_app):
    vault = make_vault(home)
    key = set_up(vault)
    vault.lock()
    os.unlink(vault.unlock_path)
    vault.refresh()
    assert vault.screen == "locked" and not vault.canUseEverydayPassword
    vault.recover(key, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "unlocked" and vault.unlock_path.exists()


def test_missing_vault_file_and_starting_over(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    vault.lock()
    os.unlink(vault.vault_path)
    vault.refresh()
    assert vault.screen == "missing"
    assert vault.startOver() == ""
    assert vault.screen == "setup" and "unlock.bin" in vault._trasher.moved


def test_changing_the_everyday_password(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    assert vault.changePassword("wrong one", NEW_EVERYDAY, NEW_EVERYDAY)
    assert "isn't right" in vault.message
    assert not vault.changePassword(EVERYDAY, "short", "short")
    assert vault.changePassword(EVERYDAY, NEW_EVERYDAY, NEW_EVERYDAY)
    assert "changed" in vault.doneMessage
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "locked"
    vault.unlock(NEW_EVERYDAY)
    assert vault.screen == "unlocked"


# ----------------------------------------------------------------------
# Changing the Recovery Key
# ----------------------------------------------------------------------


def change_key(vault: VaultService, password: str = EVERYDAY) -> str:
    vault.startKeyChange()
    words = list(vault.kitWords)
    assert vault.screen == "kit" and vault.kitPurpose == "change"
    vault.continueToConfirm()
    a, b = vault.confirmPositions
    assert vault.confirmKit(words[a - 1], words[b - 1])
    assert vault.screen == "finishChange"
    vault.finishKeyChange(password)
    return recovery_key.join(words)


def test_new_recovery_key_old_one_stops_working(home, qt_app):
    vault = make_vault(home)
    old = set_up(vault)
    new = change_key(vault)
    assert vault.screen == "unlocked" and "old kit no longer opens" in vault.doneMessage
    data = vault.vault_path.read_bytes()
    with pytest.raises(kdbx.WrongKey):
        kdbx.open_bytes(data, old)
    kdbx.open_bytes(data, new)
    # The everyday password still works, and so does the new kit.
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"
    vault.lock()
    vault.recover(old, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.message == vs.WRONG_KEY
    vault.recover(new, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "unlocked"


def test_key_change_needs_the_everyday_password_and_can_be_cancelled(home, qt_app):
    vault = make_vault(home)
    old = set_up(vault)
    vault.startKeyChange()
    vault.continueToConfirm()
    a, b = vault.confirmPositions
    words = vault._kit_words
    vault.confirmKit(words[a - 1], words[b - 1])
    vault.finishKeyChange("wrong password")
    assert vault.screen == "finishChange" and "isn't right" in vault.message
    vault.cancelKeyChange()
    assert vault.screen == "unlocked" and "Nothing changed" in vault.doneMessage
    kdbx.open_bytes(vault.vault_path.read_bytes(), old)


def test_interrupted_key_change_is_finished_at_the_next_unlock(home, qt_app):
    """The PC stopped after the vault was re-keyed but before unlock.bin was replaced."""
    vault = make_vault(home)
    old = set_up(vault)
    vault.lock()
    new = recovery_key.join(recovery_key.generate())
    data = kdbx.rekey_bytes(vault.vault_path.read_bytes(), old, new)
    unlock_file.write_private(vault.pending_unlock_path, unlock_file.seal(new, EVERYDAY, True, CHEAP_UNLOCK))
    kdbx.save(vault.vault_path, data)
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"
    assert not vault.pending_unlock_path.exists()
    assert unlock_file.open_sealed(vault.unlock_path.read_bytes(), EVERYDAY).recovery_key == new


# ----------------------------------------------------------------------
# Lock and auto-lock
# ----------------------------------------------------------------------


def test_auto_lock_after_the_chosen_minutes(home, qt_app):
    clock = Clock()
    vault = make_vault(home, monotonic=clock)
    notes = []
    vault.notify.connect(lambda text, kind: notes.append(text))
    set_up(vault)
    assert vault.autoLockMinutes == 15
    clock.now += 14 * 60
    vault.checkIdle()
    assert vault.screen == "unlocked"
    vault.touch()                                  # using it restarts the countdown
    clock.now += 14 * 60
    vault.checkIdle()
    assert vault.screen == "unlocked"
    clock.now += 61
    vault.checkIdle()
    assert vault.screen == "locked" and vault.logins == []
    assert notes == ["Your password vault locked because you hadn't used it for 15 minutes."]
    assert vault._database is None and vault._key is None


@pytest.mark.parametrize("minutes", [5, 60])
def test_auto_lock_choices_are_remembered(home, qt_app, minutes):
    vault = make_vault(home)
    vault.setAutoLockMinutes(minutes)
    vault.setAutoLockMinutes(7)                       # not a choice: ignored
    assert vault.autoLockMinutes == minutes
    assert make_vault(home).autoLockMinutes == minutes


def test_setup_never_auto_locks(home, qt_app):
    """Dec 9: the vault locked while the tester was still on the kit."""
    clock = Clock()
    vault = make_vault(home, monotonic=clock)
    vault.setAutoLockMinutes(5)
    vault.create(EVERYDAY, EVERYDAY)
    words = list(vault.kitWords)
    for screen in ("kit", "confirm", "backupFolder"):
        assert vault.screen == screen
        clock.now += 3 * 3600                     # hours reading, printing, finding a pen
        vault.checkIdle()
        assert vault.screen == screen
        if screen == "kit":
            vault.choosePrinter()
            clock.now += 3600
            vault.checkIdle()
            vault.printKitOn("Canon_D570_USB")
            vault.continueToConfirm()
        elif screen == "confirm":
            a, b = vault.confirmPositions
            assert vault.confirmKit(words[a - 1], words[b - 1])
    vault.skipBackupFolder()
    vault.checkIdle()                              # the countdown starts now, not hours ago
    assert vault.screen == "unlocked"
    clock.now += 5 * 60
    vault.checkIdle()
    assert vault.screen == "locked"


def test_a_new_recovery_key_still_auto_locks(home, qt_app):
    """A key change happens with real passwords open: locking cancels it."""
    clock = Clock()
    vault = make_vault(home, monotonic=clock)
    set_up(vault)
    vault.startKeyChange()
    clock.now += 16 * 60
    vault.checkIdle()
    assert vault.screen == "locked" and vault.kitWords == [] and vault._wrapping is None
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"               # nothing changed


def test_screen_lock_during_setup_carries_on_where_it_stopped(home, qt_app):
    vault = make_vault(home)
    assert not vault.setupUnfinished
    vault.create(EVERYDAY, EVERYDAY)
    words = list(vault.kitWords)
    assert vault.setupUnfinished
    # Locked on the kit (screen lock), then Everstead restarted: the kit again.
    vault.lockWithReason("the screen locked")
    vault = make_vault(home)
    assert vault.screen == "locked" and vault.setupUnfinished
    vault.unlock(EVERYDAY)
    assert vault.screen == "kit" and list(vault.kitWords) == words
    # Locked while typing the 2 words: back to typing them.
    vault.continueToConfirm()
    vault.lockWithReason("the screen locked")
    vault.unlock(EVERYDAY)
    assert vault.screen == "confirm" and vault.kitWords == [] and vault.logins == []
    a, b = vault.confirmPositions
    assert vault.confirmKit(words[a - 1], words[b - 1])
    # Locked on the backup folder step: back there, not to the list.
    vault.lockWithReason("the screen locked")
    vault.unlock(EVERYDAY)
    assert vault.screen == "backupFolder" and vault.setupUnfinished
    vault.setBackupFolder(str(home / "home" / "backups"))
    assert vault.screen == "unlocked" and not vault.setupUnfinished
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"


def test_the_kit_is_only_confirmed_by_the_unlock_file(home, qt_app):
    """settings.json isn't secret, so editing it can't skip the kit."""
    vault = make_vault(home)
    vault.create(EVERYDAY, EVERYDAY)
    vault.lock()
    path = vault.folder / "settings.json"
    data = json.loads(path.read_text())
    data["setup_step"] = "backupFolder"
    path.write_text(json.dumps(data))
    vault = make_vault(home)
    vault.unlock(EVERYDAY)
    assert vault.screen == "kit" and vault.logins == []
    data["setup_step"] = "nonsense"
    path.write_text(json.dumps(data))
    assert make_vault(home)._settings["setup_step"] == ""


def test_recovery_key_during_setup_counts_as_the_kit(home, qt_app):
    vault = make_vault(home)
    vault.create(EVERYDAY, EVERYDAY)
    key = recovery_key.join(vault.kitWords)
    vault.lock()
    vault.recover(key, NEW_EVERYDAY, NEW_EVERYDAY)
    assert vault.screen == "backupFolder"
    assert vault.doneMessage.startswith("Your vault is open")
    vault.skipBackupFolder()
    assert vault.screen == "unlocked" and not vault.setupUnfinished


def test_screen_lock_signal_locks_the_vault(home, qt_app):
    vault = make_vault(home)
    watcher = screen_lock.ScreenLockWatcher()
    watcher.lockRequested.connect(vault.lockWithReason)
    notes = []
    vault.notify.connect(lambda text, kind: notes.append(text))
    set_up(vault)
    watcher.lockRequested.emit("the screen locked")
    assert vault.screen == "locked"
    assert notes == ["Your password vault locked because the screen locked."]
    watcher.lockRequested.emit("the screen locked")        # already locked: no second note
    assert len(notes) == 1


def test_a_job_finishing_after_lock_is_dropped(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    vault.lock()
    stale = vs._Opened(object(), "maple-river", None, True, 0.0)
    vault._busy = True
    vault._on_done(vault._generation - 1, vault._on_opened, stale)
    assert vault.screen == "locked" and vault._database is None and stale.key is None


# ----------------------------------------------------------------------
# Backups
# ----------------------------------------------------------------------


def test_first_backup_when_the_folder_is_chosen(home, qt_app):
    vault = make_vault(home)
    key = set_up(vault, home)
    found = backups.existing(home / "home" / "backups")
    assert len(found) == 1 and backups.stamp_of(found[0].name)
    data = found[0].read_bytes()
    assert data == vault.vault_path.read_bytes() and key.encode() not in data
    kdbx.open_bytes(data, key)                          # the kit opens the backup
    assert stat.S_IMODE(found[0].stat().st_mode) == 0o600
    assert vault.backupStatus.startswith("Last backup:") and not vault.backupPending
    assert sorted(os.listdir(home / "home" / "backups")) == [found[0].name]   # no temporary files


def test_last_10_are_kept_and_older_go_to_the_trash(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    trash = Trash(tmp_path / "trash")
    data = kdbx.new_vault_bytes("k", CHEAP_KDF)
    start = time.mktime((2026, 12, 5, 9, 0, 0, 0, 0, -1))
    for n in range(13):
        backups.write(folder, data, start + n * 60, trash=trash)
    kept = backups.existing(folder)
    assert len(kept) == 10
    assert kept[0].name == "Everstead vault 2026-12-05 09-03-00.kdbx"
    assert trash.moved == [f"Everstead vault 2026-12-05 09-0{n}-00.kdbx" for n in range(3)]


def test_two_backups_in_the_same_second(tmp_path):
    folder = tmp_path / "b"
    folder.mkdir()
    data = kdbx.new_vault_bytes("k", CHEAP_KDF)
    first = backups.write(folder, data, 1_000_000).path
    second = backups.write(folder, data, 1_000_000).path
    assert first != second and second.name.endswith(" (2).kdbx")


def test_backup_is_checked_after_writing(tmp_path, monkeypatch):
    folder = tmp_path / "b"
    folder.mkdir()
    data = kdbx.new_vault_bytes("k", CHEAP_KDF)
    monkeypatch.setattr(backups, "verify", lambda path, data: False)
    with pytest.raises(backups.BackupFailed):
        backups.write(folder, data, 1_000_000)
    assert os.listdir(folder) == []                     # the bad copy was removed
    monkeypatch.undo()
    written = backups.write(folder, data, 1_000_000).path
    written.write_bytes(data[:-1] + bytes([data[-1] ^ 0xFF]))
    assert not backups.verify(written, data)
    written.write_bytes(b"not a vault" + data[11:])
    assert not backups.verify(written, data)


def test_drive_not_connected_then_catching_up(home, qt_app):
    vault = make_vault(home)
    notes = []
    vault.notify.connect(lambda text, kind: notes.append(text))
    set_up(vault, home)
    stick = home / "home" / "backups"
    shutil.rmtree(stick)                                 # "unplugged"
    assert vault.backupNow()
    assert vault.backupPending and "isn't available" in vault.backupStatus
    assert notes and "isn't available" in notes[-1]
    stick.mkdir()
    vault.lock()
    vault.unlock(EVERYDAY)                               # catches up next time
    assert not vault.backupPending and len(backups.existing(stick)) == 1


def test_backup_folder_rules(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    outside = home / "elsewhere"
    outside.mkdir()
    assert "home folder" in vault.setBackupFolder(str(outside))
    inside_vault = home / "home" / "v"
    inside_vault.mkdir()
    vault2 = make_vault(home, folder=inside_vault)
    assert "outside Everstead's own vault folder" in vault2.setBackupFolder(str(inside_vault))
    assert vault.backupFolder == ""
    note = vault.setBackupFolder("file://" + str(home / "home" / "backups"))
    assert note.startswith("Backups will go there") and "same drive" in note and vault.backupSameDrive


def test_old_key_backups_can_go_to_the_trash(home, qt_app):
    clock = Clock()
    clock.now = time.mktime((2026, 12, 5, 9, 0, 0, 0, 0, -1))
    vault = make_vault(home, clock=clock)
    set_up(vault, home)
    clock.now += 60
    vault.backupNow()
    clock.now += 60
    change_key(vault)
    assert len(backups.existing(home / "home" / "backups")) == 3
    assert vault.oldBackupCount == 2
    assert vault.moveOldBackupsToTrash() == "2 old backups moved to the Trash."
    assert vault.oldBackupCount == 0 and len(backups.existing(home / "home" / "backups")) == 1


# ----------------------------------------------------------------------
# Secrets: never in logs, history, notifications or other files; never online
# ----------------------------------------------------------------------


@pytest.fixture
def offline(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the vault tried to use the network")
    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, no_network)


def test_secrets_never_leak(home, qt_app, caplog, capfd, offline, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    vault = make_vault(home, monotonic=clock)
    notes = []
    vault.notify.connect(lambda text, kind: notes.append(text))
    key = set_up(vault, home)
    vault.lock()
    vault.unlock("wrong password here")
    vault.unlock(EVERYDAY)
    vault.changePassword(EVERYDAY, NEW_EVERYDAY, NEW_EVERYDAY)
    new_key = change_key(vault, NEW_EVERYDAY)
    clock.now += 3600
    vault.checkIdle()
    secrets = [key, new_key, " ".join(recovery_key.split(key)), EVERYDAY, NEW_EVERYDAY]
    output = capfd.readouterr()
    said = caplog.text + output.out + output.err + "\n".join(notes) + vault.message + vault.doneMessage
    for secret in secrets:
        assert secret not in said
    # Every file anywhere under the test's folders: no secret in plain text.
    for folder, _dirs, files in os.walk(home):
        for name in files:
            data = (Path(folder) / name).read_bytes()
            for secret in secrets:
                assert secret.encode() not in data, name
    # Only the vault, unlock.bin and the non-secret settings are written.
    assert sorted(os.listdir(vault.folder)) == ["settings.json", "unlock.bin", "vault.kdbx"]
    assert set(json.loads((vault.folder / "settings.json").read_text())) == {
        "auto_lock_minutes", "backup_folder", "backup_pending", "key_changed", "last_backup",
        "setup_step", "vault_digest"}


def test_vault_code_has_no_logging_history_or_network():
    extra = ["screen_lock.py", "secret_clipboard.py", "keepassxc.py"]
    for path in (sorted((ROOT / "horizon" / "vault").glob("*.py"))
                 + [ROOT / "horizon" / "system" / name for name in extra]):
        source = path.read_text()
        words = ["import logging", "print(", "QSettings", "horizon.actions", "notification_manager",
                 "import socket", "urllib", "requests", "QNetwork", "webbrowser", "QClipboard"]
        # Passwords reach the clipboard only through secret_clipboard.py (step V2),
        # which marks them as passwords and clears them.
        if path.name not in ("service.py", "secret_clipboard.py"):
            words.append("clipboard")
        for word in words:
            assert word not in source, f"{path.name}: {word}"


def test_locking_forgets_what_was_open(home, qt_app):
    vault = make_vault(home)
    set_up(vault)
    vault.startKeyChange()
    vault.lock()
    assert (vault._database, vault._key, vault._wrapping, vault._kit_words) == (None, None, None, [])
    assert vault.kitWords == [] and vault.logins == [] and vault.kitTyped == ""


# ----------------------------------------------------------------------
# The real cost settings, once
# ----------------------------------------------------------------------


def test_real_settings_round_trip(home, qt_app):
    vault = VaultService(folder=home / "real", background=False, printers=FakePrinters(),
                         roots=lambda: [(home / "home").resolve()])
    key = set_up(vault)
    document = json.loads(vault.unlock_path.read_text())
    assert (document["time_cost"], document["memory_kib"], document["parallelism"]) == (4, 262_144, 4)
    database = kdbx.open_bytes(vault.vault_path.read_bytes(), key)
    params = database.kdbx.header.value.dynamic_header.kdf_parameters.data.dict
    assert (params["I"].value, params["M"].value, params["P"].value) == (10, 64 * 1024 * 1024, 2)
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.screen == "unlocked"


def test_default_folder_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert vs.default_folder() == tmp_path / "everstead" / "vault"
    monkeypatch.delenv("XDG_DATA_HOME")
    # Horizon's folder until it has been copied across (horizon/brand.py).
    from horizon import brand
    assert vs.default_folder() == brand.pick(Path.home() / ".local" / "share") / "vault"


# ----------------------------------------------------------------------
# The printable kit
# ----------------------------------------------------------------------

WORDS = ["acorn", "banjo", "copper", "abacus", "zoom", "t-shirt", "drop-down", "yo-yo"]


def test_kit_page_text():
    page = kit.kit_html(WORDS, time.mktime((2026, 12, 5, 12, 0, 0, 0, 0, -1)))
    for word in WORDS:
        assert word in page
    assert "acorn-banjo-copper-abacus-zoom-t-shirt-drop-down-yo-yo" in page
    assert "5 December 2026" in page
    assert "nobody can open the vault" in page and "KeePassXC" in page
    assert "not on your computer" in page
    assert "&lt;b&gt;" in kit.kit_html(["<b>"] * 8, 0)


def test_kit_pdf_is_one_page_and_private(tmp_path):
    script = (
        "import sys; from PySide6.QtGui import QGuiApplication; app = QGuiApplication([]);"
        "from horizon.vault import kit;"
        f"data = kit.pdf_bytes({WORDS!r}, 0); path = kit.save_pdf(sys.argv[1], data);"
        "print(path, data[:5], data.count(b'/Type /Page') - data.count(b'/Type /Pages'), sep='|')"
    )
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path / "Recovery Kit")], cwd=ROOT,
                            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    path, magic, pages = result.stdout.strip().split("|")
    assert path.endswith("Recovery Kit.pdf") and magic == "b'%PDF-'" and pages == "1"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


# ----------------------------------------------------------------------
# Printing the kit (Dec 9: the print dialog blocked the whole window)
# ----------------------------------------------------------------------

class Ran:
    """Pretend lpstat/lp: records each command, answers like CUPS does."""

    LPSTAT_L = ("printer Canon_D570_USB is idle.  enabled since Wed 09 Dec 2026\n"
                "\tForm mounted:\n\tDescription: Canon_D570_USB\n\tLocation: \n"
                "printer Office_Laser disabled since Tue 08 Dec 2026 -\n"
                "\treason unknown\n\tDescription: Office Laser (upstairs)\n")

    def __init__(self, lp_code=0, seen=None) -> None:
        self.calls: list[list[str]] = []
        self.kwargs: list[dict] = []
        self.lp_code = lp_code
        self.seen = seen if seen is not None else {}

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        self.kwargs.append(kwargs)
        tool, rest = os.path.basename(args[0]), args[1:]
        out = ""
        if tool == "lpstat" and rest == ["-e"]:
            out = "Office_Laser\nCanon_D570_USB\nCanon_D570_USB/draft\n"
        elif tool == "lpstat" and rest == ["-d"]:
            out = "system default destination: Canon_D570_USB\n"
        elif tool == "lpstat":
            out = self.LPSTAT_L
        elif tool == "lp":
            path = Path(args[-1])
            self.seen.update(path=path, data=path.read_bytes(),
                             mode=stat.S_IMODE(path.stat().st_mode),
                             folder_mode=stat.S_IMODE(path.parent.stat().st_mode))
            return subprocess.CompletedProcess(args, self.lp_code, "request id is X-1 (1 file(s))\n", "")
        return subprocess.CompletedProcess(args, 0, out, "")


def which_all(name):
    return f"/usr/bin/{name}"


def test_printer_list_from_cups():
    from horizon.system.printers import CupsPrinters
    ran = Ran()
    printers = CupsPrinters(run=ran, which=which_all).list()
    assert [(p.name, p.label, p.default, p.ready) for p in printers] == [
        ("Canon_D570_USB", "Canon D570 USB", True, True),
        ("Canon_D570_USB/draft", "Canon D570 USB (draft)", False, True),
        ("Office_Laser", "Office Laser (upstairs)", False, False)]
    for args, kwargs in zip(ran.calls, ran.kwargs):
        assert args[0] == "/usr/bin/lpstat" and "shell" not in kwargs
        assert kwargs["timeout"] and kwargs["env"]["LC_ALL"] == "C"


def test_no_cups_tools_means_printing_is_unavailable():
    from horizon.system.printers import CupsPrinters, Unavailable
    with pytest.raises(Unavailable):
        CupsPrinters(run=Ran(), which=lambda name: None).list()

    def hangs(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 10)
    with pytest.raises(Unavailable):
        CupsPrinters(run=hangs, which=which_all).list()


def test_kit_is_printed_from_a_private_file_that_is_then_removed(tmp_path, monkeypatch):
    from horizon.system.printers import CupsPrinters, PrintFailed
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    seen = {}
    ran = Ran(seen=seen)
    kit.print_pdf(CupsPrinters(run=ran, which=which_all), "Canon_D570_USB", b"%PDF-kit")
    assert ran.calls[-1][:5] == ["/usr/bin/lp", "-d", "Canon_D570_USB", "-t", "Everstead Recovery Kit"]
    assert ran.calls[-1][5] == "--"
    assert seen["data"] == b"%PDF-kit" and seen["mode"] == 0o600 and seen["folder_mode"] == 0o700
    assert seen["path"].is_relative_to(runtime)
    assert os.listdir(runtime) == []                    # gone as soon as CUPS has it
    # Refused by the printer: still removed, and said in plain words.
    with pytest.raises(PrintFailed):
        kit.print_pdf(CupsPrinters(run=Ran(lp_code=1), which=which_all), "Canon_D570_USB", b"%PDF-kit")
    assert os.listdir(runtime) == []


def test_print_only_while_the_kit_is_shown(home, qt_app):
    printers = FakePrinters()
    vault = make_vault(home, printers=printers)
    vault.choosePrinter()
    assert vault.printState == "" and vault.saveKitAsFile(str(home / "x.pdf")) == ""
    vault.create(EVERYDAY, EVERYDAY)
    words = list(vault.kitWords)
    vault.choosePrinter()
    assert vault.printState == "choose"
    assert vault.printers == [
        {"name": "Canon_D570_USB", "label": "Canon D570 USB", "isDefault": True, "ready": True},
        {"name": "Office", "label": "Office", "isDefault": False, "ready": False}]
    vault.printKitOn("Not a printer from the list")
    assert printers.printed == [] and vault.printState == "choose"
    vault.printKitOn("Canon_D570_USB")
    assert printers.printed == [("Canon_D570_USB", fake_pdf(words, 0), 0o600)]
    assert vault.printState == "" and vault.printers == []
    assert vault.kitNote.startswith("Sent to Canon D570 USB. Check the page printed clearly")
    # Moving on clears the note; the words are no longer printable.
    vault.continueToConfirm()
    assert vault.kitNote == ""
    vault.choosePrinter()
    vault.printKitOn("Canon_D570_USB")
    assert len(printers.printed) == 1


def test_printer_problems_come_back_to_the_page_in_plain_english(home, qt_app):
    from horizon.system.printers import PrintFailed, Unavailable
    vault = make_vault(home, printers=FakePrinters(printers=[]))
    vault.create(EVERYDAY, EVERYDAY)
    vault.choosePrinter()
    assert vault.printState == "" and vault.kitNote.startswith("No printer is set up on this PC")
    vault._printers = FakePrinters(printers=[], fail=Unavailable("lpstat"))
    vault.choosePrinter()
    assert vault.printState == "" and vault.kitNote.startswith("Printing isn't available on this PC")
    vault._printers = FakePrinters(fail=PrintFailed("x"))
    vault.choosePrinter()
    vault.printKitOn("Canon_D570_USB")
    assert vault.printState == "choose"                  # back to the list to try again
    assert vault.kitNote.startswith("The printer didn't take the page")
    vault._printers = FakePrinters(fail=RuntimeError("anything at all"))
    vault.printKitOn("Canon_D570_USB")
    assert vault.printState == "choose" and "anything" not in vault.kitNote
    vault.cancelPrint()
    assert vault.printState == "" and vault.kitNote == "" and vault.screen == "kit"


def test_printer_answers_after_lock_or_cancel_are_ignored(home, qt_app):
    vault = make_vault(home)
    vault.create(EVERYDAY, EVERYDAY)
    waiting = []

    def slow_cups(job, done):                    # the answer hasn't come back yet
        vault._print_token += 1
        waiting.append((vault._print_token, done))
    vault._start_print_job = slow_cups
    vault.choosePrinter()
    assert vault.printState == "looking"
    vault.cancelPrint()
    vault._on_print_done(*waiting[0], FakePrinters().list())
    assert vault.printState == "" and vault.printers == []
    vault.choosePrinter()
    vault.lockWithReason("the screen locked")
    vault._on_print_done(*waiting[1], FakePrinters().list())
    assert vault.printState == "" and vault.screen == "locked"


def test_saving_the_kit_says_where(home, qt_app):
    vault = make_vault(home)
    vault.create(EVERYDAY, EVERYDAY)
    note = vault.saveKitAsFile(str(home / "home" / "kit"))
    assert note.startswith("Saved as “kit.pdf”") and vault.kitNote == note
    assert stat.S_IMODE((home / "home" / "kit.pdf").stat().st_mode) == 0o600
    assert vault.saveKitAsFile(str(home / "no such folder" / "kit")).startswith("Everstead couldn't save")


def test_nothing_opens_a_blocking_dialog():
    """A dialog that blocks the window (QPrintDialog.exec() and friends) can
    open where nobody sees it on Wayland and leave Everstead ignoring every
    click. Dialogs are QML popups inside the window, or the desktop's own
    file chooser (which only blocks once it's on screen)."""
    banned = ("QPrintDialog", "QPrintPreviewDialog", "QFileDialog", "QMessageBox", "QInputDialog",
              "QColorDialog", "QFontDialog", "QDialog", "QProgressDialog", ".exec_(")
    sources = sorted((ROOT / "horizon").rglob("*.py")) + [ROOT / "main.py"]
    for path in sources:
        text = path.read_text()
        for word in banned:
            assert word not in text, f"{path.relative_to(ROOT)}: {word}"
        for line in text.splitlines():
            if ".exec(" in line and "app.exec(" not in line and "original_exec" not in line:
                raise AssertionError(f"{path.relative_to(ROOT)}: {line.strip()}")
    for path in sorted((ROOT / "qml").rglob("*.qml")):
        text = path.read_text()
        assert "ApplicationModal" not in text, path.name
        assert "QtQuick.Dialogs" not in text or path.name == "VaultPage.qml", path.name
        assert "MessageDialog" not in text and "ColorDialog" not in text, path.name
