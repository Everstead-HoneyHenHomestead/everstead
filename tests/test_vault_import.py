# SPDX-License-Identifier: GPL-3.0-or-later
"""Bringing in logins from an existing KeePass vault (Password Vault item,
Dec 11: copy them into Everstead's vault; key files supported).

Test vaults only, in temporary folders. The other vault is only ever read:
every test checks its bytes are unchanged.
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import pytest
from pykeepass import PyKeePass

from horizon.vault import kdbx
from horizon.vault import service as vs
from tests.test_vault import CHEAP_KDF, home, make_vault, qt_app, set_up  # noqa: F401

PHONE_PASSWORD = "phone vault password"
KEY_FILE = (b'<?xml version="1.0" encoding="UTF-8"?>\n<KeyFile><Meta><Version>1.00</Version></Meta>'
            b'<Key><Data>' + __import__("base64").b64encode(b"k" * 32) + b'</Data></Key></KeyFile>')


def other_vault(path: Path, password: str | None = PHONE_PASSWORD, key_file: Path | None = None,
                ) -> Path:
    """An existing vault, as KeePassXC or a phone app would have made it."""
    database = kdbx.open_bytes(kdbx.new_vault_bytes("x-y", CHEAP_KDF), "x-y")
    database.password = password
    database.keyfile = str(key_file) if key_file else None
    email = database.add_group(database.root_group, "Email")
    mail = database.add_entry(email, "Fastmail", "alex@example.org", "pw-mail",
                              url="https://fastmail.com", otp="otpauth://totp/x?secret=ABC")
    mail.set_custom_property("Recovery code", "1234-5678", protect=True)
    mail.add_attachment(database.add_binary(b"scan"), "card.png")
    database.add_entry(database.root_group, "Bank", "alex", "pw-bank", notes="PIN hint")
    database.add_group(database.root_group, "Empty folder")
    old = database.add_entry(database.root_group, "Old", "x", "y")
    database.trash_entry(old)
    database.save(filename=str(path))
    return path


def fingerprint(path: Path) -> tuple:
    return hashlib.sha256(path.read_bytes()).hexdigest(), os.stat(path).st_mtime_ns


def ready(home):
    vault = make_vault(home)
    key = set_up(vault, home)
    return vault, key


def entries(vault, key):
    database = PyKeePass(io.BytesIO(vault.vault_path.read_bytes()), password=key)
    recycle = database.recyclebin_group
    return {e.title: e for e in database.entries
            if recycle is None or not kdbx._inside(e.group, recycle)}


def test_logins_are_copied_with_folders_and_the_old_file_is_untouched(home, qt_app):
    vault, key = ready(home)
    source = other_vault(home / "home" / "Passwords.kdbx")
    before = fingerprint(source)
    assert vault.importVault(source.as_uri(), PHONE_PASSWORD, "")
    assert vault.message == ""
    assert vault.doneMessage == ("Brought in 2 logins from “Passwords.kdbx”, in the folder "
                                 "“From Passwords”. Your old file is unchanged.")
    assert fingerprint(source) == before
    found = entries(vault, key)
    assert set(found) == {"Fastmail", "Bank"}                     # not the Recycle Bin's
    mail = found["Fastmail"]
    assert mail.group.path == ["From Passwords", "Email"] and mail.password == "pw-mail"
    assert mail.otp.startswith("otpauth://") and mail.custom_properties == {"Recovery code": "1234-5678"}
    assert [(a.filename, a.binary) for a in mail.attachments] == [("card.png", b"scan")]
    assert found["Bank"].notes == "PIN hint"
    assert [l["folder"] for l in vault.logins] == ["From Passwords", "From Passwords › Email"]
    assert vault.importUndoName == "From Passwords"


def test_bringing_the_same_file_in_twice_adds_nothing(home, qt_app):
    vault, key = ready(home)
    source = other_vault(home / "home" / "Passwords.kdbx")
    vault.importVault(source.as_uri(), PHONE_PASSWORD, "")
    saved = vault.vault_path.read_bytes()
    vault.importVault(source.as_uri(), PHONE_PASSWORD, "")
    assert vault.doneMessage.startswith("Every login in “Passwords.kdbx” is already in your vault")
    assert vault.vault_path.read_bytes() == saved and vault.loginTotal == 2


def test_undo_moves_them_to_the_recycle_bin(home, qt_app):
    vault, key = ready(home)
    vault.importVault(other_vault(home / "home" / "P.kdbx").as_uri(), PHONE_PASSWORD, "")
    assert vault.undoImport()
    assert vault.logins == [] and vault.importUndoName == ""
    assert entries(vault, key) == {}
    assert vault.doneMessage == "The logins in “From P” are in the vault's Recycle Bin."


def test_wrong_password_or_not_a_vault(home, qt_app):
    vault, key = ready(home)
    source = other_vault(home / "home" / "P.kdbx")
    before = fingerprint(source)
    assert vault.importVault(source.as_uri(), "wrong", "")
    assert vault.message == vs.IMPORT_WRONG_PASSWORD and vault.loginTotal == 0
    assert vault.message.startswith("That password doesn't open this vault.")
    (home / "home" / "notes.kdbx").write_text("shopping list")
    vault.importVault((home / "home" / "notes.kdbx").as_uri(), "x", "")
    assert vault.message == vs.IMPORT_NOT_KEEPASS
    assert fingerprint(source) == before


def test_vaults_with_a_key_file(home, qt_app):
    vault, key = ready(home)
    key_file = home / "home" / "vault.key"
    key_file.write_bytes(KEY_FILE)
    source = other_vault(home / "home" / "K.kdbx", key_file=key_file)
    vault.importVault(source.as_uri(), PHONE_PASSWORD, "")          # key file forgotten
    assert vault.message == vs.IMPORT_WRONG_PASSWORD
    vault.importVault(source.as_uri(), "wrong", key_file.as_uri())  # key file, wrong password
    assert vault.message == vs.IMPORT_WRONG_KEY
    assert vault.message.startswith("That password and key file don't open this vault.")
    assert vault.importVault(source.as_uri(), PHONE_PASSWORD, key_file.as_uri())
    assert vault.message == "" and vault.loginTotal == 2
    # Key file only, no password.
    only_key = other_vault(home / "home" / "Konly.kdbx", password=None, key_file=key_file)
    vault.importVault(only_key.as_uri(), "", key_file.as_uri())
    assert vault.message == "" and "already" in vault.doneMessage


def test_older_kdbx3_files_are_recognised():
    """KeePass 2 files older than KDBX 4 (3.1) are read by pykeepass too."""
    header = kdbx.SIGNATURE + (1).to_bytes(2, "little")
    assert kdbx.looks_like_kdbx(header + (3).to_bytes(2, "little"))
    assert kdbx.looks_like_kdbx(header + (4).to_bytes(2, "little"))
    assert not kdbx.looks_like_kdbx(header + (2).to_bytes(2, "little"))
    assert not kdbx.looks_like_kdbx(b"shopping list")


def test_only_files_in_home_or_on_plugged_in_drives(home, qt_app, tmp_path_factory):
    vault, key = ready(home)
    outside = other_vault(tmp_path_factory.mktemp("elsewhere") / "P.kdbx")
    assert not vault.importVault(outside.as_uri(), PHONE_PASSWORD, "")
    assert vault.message and vault.loginTotal == 0
    assert not vault.importVault((home / "home" / "backups").as_uri(), PHONE_PASSWORD, "")
    assert vault.message == "Choose a file, not a folder."


def test_import_is_backed_up_and_the_other_password_is_never_kept(home, qt_app):
    vault, key = ready(home)
    backups = sorted(os.listdir(home / "home" / "backups"))
    vault.importVault(other_vault(home / "home" / "P.kdbx").as_uri(), PHONE_PASSWORD, "")
    assert len(os.listdir(home / "home" / "backups")) == len(backups) + 1
    vault.lock()
    for folder, _dirs, files in os.walk(home):
        for name in files:
            assert PHONE_PASSWORD.encode() not in (Path(folder) / name).read_bytes(), name
    assert vault.importUndoName == ""


def test_needs_an_unlocked_vault(home, qt_app):
    vault, key = ready(home)
    vault.lock()
    assert not vault.importVault(other_vault(home / "home" / "P.kdbx").as_uri(), PHONE_PASSWORD, "")


def test_file_choosers_filter_by_name_not_file_type():
    """Dec 11: without KeePassXC the PC doesn't know the .kdbx file
    type, so the choosers match file names (capitals allowed), start in the
    home folder, and always offer All files; key files start on All files."""
    page = (Path(__file__).resolve().parent.parent / "qml" / "VaultPage.qml").read_text()
    vault_dialog = page[page.index("id: importFileDialog"):page.index("id: importKeyDialog")]
    key_dialog = page[page.index("id: importKeyDialog"):page.index("id: backupFolderDialog")]
    for dialog in (vault_dialog, key_dialog):
        assert "mimeTypeFilters" not in dialog and '"All files (*)"' in dialog
        assert "StandardPaths.HomeLocation" in dialog
    assert 'nameFilters: ["KeePass vaults (*.[kK][dD][bB][xX])", "All files (*)"]' in vault_dialog
    assert 'nameFilters: ["All files (*)",' in key_dialog
    import fnmatch
    for name in ("Phone.kdbx", "PHONE.KDBX", "Phone.Kdbx"):
        assert fnmatch.fnmatchcase(name, "*.[kK][dD][bB][xX]")


def test_wrong_then_right_password_on_the_same_card(home, qt_app):
    """Dec 11: the right password straight after a wrong one."""
    vault, key = ready(home)
    source = other_vault(home / "home" / "Phone.kdbx")
    assert vault.importVault(source.as_uri(), "horizon tset", "")
    assert vault.message == vs.IMPORT_WRONG_PASSWORD
    assert vault.importVault(source.as_uri(), PHONE_PASSWORD, "")
    assert vault.message == "" and vault.loginTotal == 2


def test_a_damaged_key_file_is_said_plainly(home, qt_app):
    vault, key = ready(home)
    bad = home / "home" / "bad.keyx"
    bad.write_bytes(b'<?xml version="1.0"?><KeyFile><Meta><Version>2.0</Version></Meta>'
                    b'<Key><Data Hash="00000000">' + b"AB" * 32 + b'</Data></Key></KeyFile>')
    vault.importVault(other_vault(home / "home" / "P.kdbx").as_uri(), PHONE_PASSWORD, bad.as_uri())
    assert vault.message == vs.IMPORT_BAD_KEY_FILE


def test_the_password_box_empties_after_each_try():
    page = (Path(__file__).resolve().parent.parent / "qml" / "VaultPage.qml").read_text()
    button = page[page.index('objectName: "importButton"'):page.index('objectName: "cancelImportButton"')]
    assert 'importPassword.text = ""' in button
