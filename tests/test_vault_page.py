# SPDX-License-Identifier: GPL-3.0-or-later
"""The Passwords page in the real window (off-screen, tests/vault_driver.py).

Everything lives in temporary folders (XDG_DATA_HOME, settings and backups),
only CUPS's lpstat and lp are pretend, and no vault is made in the real home
folder.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    base = tmp_path_factory.mktemp("vault")
    for name in ("settings", "data", "backups"):
        (base / name).mkdir()
    (base / "runtime").mkdir(mode=0o700)
    env = page_env(tmp_path_factory, XDG_DATA_HOME=str(base / "data"),
               XDG_RUNTIME_DIR=str(base / "runtime"))
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "vault_driver.py"),
                             str(base / "settings"), str(base / "backups")],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    line = next((l for l in result.stdout.splitlines() if l.startswith("VAULT ")), None)
    assert line, result.stdout[-2000:] + result.stderr[-2000:]
    data = json.loads(line[len("VAULT "):])
    assert not data["errors"], data["errors"]
    assert "QML" not in result.stderr and "ReferenceError" not in result.stderr, result.stderr[-2000:]
    return data["steps"]


def test_setup_kit_and_confirmation(run):
    assert run["start screen"] == "setup" and run["setup card"]
    assert run["short password"].startswith("Use at least 8 characters")
    assert run["kit words"] == 8 and run["kit labels"] == 8 and run["fields cleared"]
    assert run["save warning"]
    assert run["kit hidden while confirming"]
    assert run["wrong word"].startswith("That isn't word")
    assert run["backup step"]


def test_printing_never_blocks_the_window(run):
    """Dec 9: Print… left the whole window ignoring clicks (an unseen
    print dialog). Now the printers are listed inside the page."""
    assert run["print returned at once"] and run["modal windows"] == []
    assert run["modal windows at end"] == []
    assert run["chooser shown"]
    assert run["printer choices"] == ["Canon D570 USB (your usual printer)", "Office (paused)"]
    assert run["chosen"] == "Canon_D570_USB"
    assert run["printed"] == [{"printer": "Canon_D570_USB", "pdf": "%PDF-", "mode": "0o600",
                               "has key": None}]
    assert run["print file removed"]
    assert run["print note"].startswith("Sent to Canon D570 USB.")


def test_setup_does_not_auto_lock(run):
    assert run["kit after hours"] == "kit"
    assert run["backup step after hours"] == "backupFolder"


def test_backup_then_logins(run):
    assert run["backup note"].startswith("Backups will go there")
    assert run["after setup"] == "unlocked"
    assert len(run["backups"]) == 1 and run["backup status"].startswith("Last backup:")
    assert run["kdf"] == "argon2id"
    assert sorted(run["logins"]) == ["Bank", "Fastmail", "Steam"]
    assert run["passwords not in QML"]


def test_screen_lock_wrong_password_and_recovery(run):
    assert run["after screen lock"] == "locked" and run["logins forgotten"]
    assert run["notification"] == ["Your password vault locked because the screen locked."]
    assert run["wrong password"].startswith("That password isn't right")
    assert run["recovered"] == {"screen": "unlocked",
                                "done": "Your vault is open, and your new everyday password is set."}


def test_new_kit_can_be_cancelled(run):
    assert run["new kit"] == {"screen": "kit", "purpose": "change", "different": True}
    assert run["cancelled"].startswith("Nothing changed")


def test_settings_and_assistant(run):
    assert run["settings section"] and run["auto lock"] == 5
    # Where the screen lock can't be heard, Settings says the timer is the guard.
    assert run["lock note when heard"] is False
    assert run["lock note when not heard"] is True
    assert "can't tell when your screen locks" in run["lock note text"]
    # Files from an older version (Horizon): only when there really are some.
    assert run["old files hidden when none"] is True
    assert run["old files shown when present"] is True
    assert run["old files button"] == "Remove files from an older version (Horizon)…"
    assert run["old files explanation"].startswith("Everstead used to be called Horizon.")
    assert run["changes while checking"] == ["Checking what Everstead changed just for you…", True]
    assert run["changes none"] == [
        "Everstead hasn't changed anything else just for you, so there's nothing to undo first.", False]
    assert run["changes autofill"] == [                  # each change named on the page (0.6.20)
        "This change Everstead made just for you stays unless you undo it first:\n"
        "• KeePassXC autofill is set up for your browser", True]
    assert run["band at rest"] is False and run["band scrolled"] is True
    assert run["assistant"] == {"intent": "password_vault", "page": "vault"}


def test_nothing_secret_on_disk(run):
    assert run["secrets on disk"] == []
    assert run["files"] == ["settings.json", "unlock.bin", "vault.kdbx"]


def test_logins_add_search_copy_edit_delete(run):
    """Step V2 in the real page: add with a generated password, search, copy
    (marked as a password), edit, delete and Undo, with no dialog."""
    assert run["keepassxc shown"] and run["editor shown"]
    assert run["generated length"] == 20
    assert sorted(run["after add"]) == ["Bank", "Fastmail", "Library", "Steam"]
    assert run["saved note"] == "“Library” is saved."
    assert run["search"] == ["Bank"]
    assert run["copied"].startswith("Password copied.") and run["clipboard marked"]
    assert run["edit fields"] == ["Bank", "alex"] and run["edit password filled"]
    assert sorted(run["after delete"]) == ["Fastmail", "Library", "Steam"] and run["editor fields cleared"]
    assert sorted(run["after undo"]) == ["Bank", "Fastmail", "Library", "Steam"]
    assert run["blocking after logins"] == []


def test_bringing_in_another_vault(run):
    assert run["import card"]
    assert run["import wrong"].startswith("That password doesn't open this vault.")
    assert run["import box emptied"]
    assert sorted(run["after import"]) == ["Bank", "Fastmail", "Library", "Netflix", "Steam"]
    assert run["import note"].startswith("Brought in 1 login from “Phone.kdbx”")
    assert run["import password cleared"]


def test_autofill_card_shows_with_the_vault(run):
    assert run["autofill card"] is True
    assert run["autofill state"]
    assert "KeePassXC must be open with your vault unlocked" in run["autofill connect note"]


def test_no_private_folders_card(run):
    assert run["private card"] is False
