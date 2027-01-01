# SPDX-License-Identifier: GPL-3.0-or-later
"""The password vault service for QML (registered as ``vault``).

Screens (the ``screen`` property), in the order someone meets them:

- ``setup``: no vault yet. The one rule, then choose an everyday password.
- ``kit``: the Recovery Kit (8 words, Print…, Save as a file…). Print…
  lists the PC's printers inside the page (no print dialog, see kit.py).
- ``confirm``: type back 2 of the 8 words. Until this is done the vault
  can't be used; leaving and coming back shows the kit again.
- ``backupFolder``: choose where encrypted backups go (or later).
- ``locked``: unlock with the everyday password, or "Use my Recovery Key".
- ``finishChange``: after a new kit is confirmed, the everyday password
  finishes changing the Recovery Key.
- ``unlocked``: the logins (V2): search, add, edit, delete with Undo, the
  password generator, copy (a copied password stops pasting after 30
  seconds, see horizon/system/secret_clipboard.py) and "Open in
  KeePassXC", which hands the Recovery Key to KeePassXC privately and then
  locks Everstead's copy so the two apps never edit the file at once.
- ``missing``: the unlock file is there but the vault file isn't.

Setup (kit, confirm, backup folder) never auto-locks: someone reading or
printing their kit must not lose it half-way. Only the screen locking, the
PC sleeping or Everstead quitting locks it then, and the next unlock carries
on at the same step (``setup_step`` in settings.json, which is not secret:
whether the kit is confirmed is only ever read from the encrypted unlock
file). The vault isn't ready, and the logins can't be reached, until the
kit is confirmed.

Secrets (the Recovery Key, passwords, the decrypted vault) are never logged,
written to history or notifications, or saved anywhere except the vault
and unlock.bin. Locking drops them from memory as far as Python allows.
Everything slow (Argon2id, files, backups) runs in the background.

Each change is saved on top of the vault file as it is on disk: if another
app (KeePassXC) changed it since Everstead opened it, Everstead starts from that
version, so nobody's changes are overwritten. A change made elsewhere is
noticed at the next unlock (by the encrypted file's fingerprint) and backed up.
"""

from __future__ import annotations

import gc
import json
import os
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import (QObject, Property, QRunnable, QThreadPool, QTimer, QUrl, Signal,
                            Slot)

from horizon import file_operations
from horizon.system import keepassxc as system_keepassxc
from horizon.system import printers as system_printers
from horizon.system.secret_clipboard import CLEAR_AFTER_MS, SecretClipboard

from . import backups, generator, kdbx, kit, recovery_key, unlock_file
from horizon import brand

VAULT_NAME = "vault.kdbx"
UNLOCK_NAME = "unlock.bin"
PENDING_UNLOCK_NAME = "unlock.bin.new"
SETTINGS_NAME = "settings.json"
AUTO_LOCK_CHOICES = (5, 15, 60)
DEFAULT_AUTO_LOCK = 15
MIN_PASSWORD = 8
IDLE_TICK_MS = 15_000
# Setup screens that never auto-lock (a key change still does: the vault is
# open with real passwords then, and locking simply cancels the change).
SETUP_STEPS = ("kit", "confirm", "backupFolder")

NO_PRINTING = ("Printing isn't available on this PC. Write the 8 words down carefully, "
               "or save the kit as a file.")
NO_PRINTERS = ("No printer is set up on this PC. Write the 8 words down carefully, "
               "or save the kit as a file.")

WRONG_PASSWORD = "That password isn't right. Check Caps Lock and try again."
NOT_A_KEY = ("Those don't look like the 8 words from your Recovery Kit. Check each word "
             "on the paper and try again.")
WRONG_KEY = "That Recovery Key doesn't open this vault. Is it the newest kit?"
DAMAGED = ("Everstead couldn't read your vault file. If you have a backup, it can be opened "
           "with your Recovery Kit.")
MISSING = "Everstead can't find your vault file any more."
DISK = "Everstead couldn't read or save the vault's files. Is the disk full? Nothing was changed."
UNEXPECTED = "Something went wrong, so nothing was changed. Please try again."
LOGIN_GONE = "That login isn't in your vault any more. It may have been deleted in another app."
NEEDS_NAME = "Give this login a name, such as the website it's for."
KEY_CHANGED_ELSEWHERE = ("Your vault's password was changed in another app, so Everstead can't save. "
                         "Lock the vault and open it with your Recovery Key.")
COPIED = (f"Password copied. It stops pasting after {CLEAR_AFTER_MS // 1000} seconds "
          f"(a clipboard history app could still keep a copy).")
# Only for a real wrong password or key file (Dec 11: the wording must
# match what was given). A vault that also needs a YubiKey fails the same way.
IMPORT_WRONG_PASSWORD = ("That password doesn't open this vault. Check Caps Lock. If the vault "
                         "also needs a key file, choose it below. (A vault that needs a YubiKey "
                         "only opens in KeePassXC.)")
IMPORT_WRONG_KEY = ("That password and key file don't open this vault. Check Caps Lock and the "
                    "key file. (A vault that needs a YubiKey only opens in KeePassXC.)")
IMPORT_BAD_KEY_FILE = "That file can't be used as a key file: it looks damaged. Choose the vault's key file."
IMPORT_NOT_KEEPASS = "That isn't a KeePass vault file (.kdbx), or it's damaged."
IMPORT_CANT_READ = "Everstead couldn't read that file."
IMPORT_KEY_FILE = "Everstead couldn't read that key file."
IN_KEEPASSXC = ("Your vault is open in KeePassXC. Everstead locked its own copy so the two apps "
                "don't overwrite each other's changes. If KeePassXC asks for a password, type the "
                "8 words from your Recovery Kit.")


def default_folder() -> Path:
    """~/.local/share/everstead/vault (or under $XDG_DATA_HOME)."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return brand.pick(Path(base)) / "vault"


def password_problem(password: str, repeat: str) -> str:
    """What's wrong with a new everyday password, in plain language ("" if fine)."""
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters. A short sentence is easy to remember."
    if len(set(password)) < 3:
        return "That's too easy to guess. Try a short sentence instead."
    if recovery_key.parse(password) is not None:
        return "Don't use your Recovery Key as your everyday password. Choose something else."
    if password != repeat:
        return "The two passwords aren't the same. Type them again."
    return ""


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:
        self._job()


class VaultService(QObject):
    changed = Signal()
    loginsChanged = Signal()
    settingsChanged = Signal()
    # A finished background job: (generation, callback, result).
    _done = Signal(int, object, object)
    # Something to tell the person (plain language, never a secret).
    notify = Signal(str, str)
    printChanged = Signal()
    # A finished printer job: (token, callback, result).
    _print_done = Signal(int, object, object)
    # A login was saved (its id): the editor can close.
    loginSaved = Signal(str)
    # Locked for safety (Lock now, screen lock, sleep, logout, quitting). Not on
    # the inactivity auto-lock, and not when handed to KeePassXC (Dec 11).
    securityLocked = Signal()

    def __init__(self, folder: Optional[Path] = None, pool: Optional[QThreadPool] = None,
                 background: bool = True,
                 unlock_cost: unlock_file.Cost = unlock_file.DEFAULT_COST,
                 kdf_cost: kdbx.KdfCost = kdbx.DEFAULT_KDF,
                 clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic,
                 printers: Optional[object] = None,
                 kit_pdf: Callable[[list, float], bytes] = kit.pdf_bytes,
                 trasher: Optional[backups.Trasher] = None,
                 roots: Optional[Callable[[], list]] = None,
                 clipboard: Optional[SecretClipboard] = None,
                 find_keepassxc: Callable[[], object] = system_keepassxc.find,
                 open_keepassxc: Callable[..., bool] = system_keepassxc.open_vault,
                 token_source: Optional[Callable[[], str]] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.folder = Path(folder) if folder else default_folder()
        self._background = background
        self._pool = pool
        if background and pool is None:
            self._pool = QThreadPool(self)
            self._pool.setMaxThreadCount(1)     # one vault job at a time
        self._unlock_cost = unlock_cost
        self._kdf_cost = kdf_cost
        self._clock = clock
        self._monotonic = monotonic
        self._printers = printers or system_printers.CupsPrinters()
        self._kit_pdf = kit_pdf
        self._print_pool = None
        if background:
            self._print_pool = QThreadPool(self)
            self._print_pool.setMaxThreadCount(1)
        self._print_done.connect(self._on_print_done)
        self._trasher = trasher or backups._trash
        self._roots = roots or file_operations.allowed_roots
        self._done.connect(self._on_done)
        self._clipboard = clipboard or SecretClipboard(parent=self)
        self._clipboard.cleared.connect(self._on_clipboard_cleared)
        self._find_keepassxc = find_keepassxc
        self._open_keepassxc = open_keepassxc
        self._token_source = token_source or (lambda: "")
        self._keepassxc = None           # how to start KeePassXC, looked up on opening
        self._search = ""
        self._digest = ""                # fingerprint of the vault file Everstead has open
        self._undo: Optional[tuple[str, str, str]] = None   # (login id, folder id, name)
        self._import_undo: Optional[tuple[str, str]] = None  # (folder id, folder name)

        self._generation = 0
        self._busy = False
        self._message = ""
        self._screen = ""
        # Secrets, only while open:
        self._database = None            # the opened PyKeePass
        self._key: Optional[str] = None  # the Recovery Key in use
        self._wrapping: Optional[unlock_file.Wrapping] = None
        self._kit_words: list[str] = []  # the kit being shown/confirmed
        self._kit_when = 0.0
        self._kit_purpose = ""           # "setup" or "change"
        self._confirm_positions: tuple[int, int] = (0, 0)
        self._logins: list[dict] = []
        self._last_used = self._monotonic()
        self._done_message = ""
        # Printing the kit: "" | "looking" | "choose" | "printing".
        self._print_state = ""
        self._print_token = 0
        self._printer_list: list[system_printers.Printer] = []
        self._kit_note = ""

        self._settings = self._load_settings()
        self._idle = QTimer(self)
        self._idle.setInterval(IDLE_TICK_MS)
        self._idle.timeout.connect(self.checkIdle)
        self._idle.start()
        self._screen = self._resting_screen()

    # ------------------------------------------------------------------
    # Files
    # ------------------------------------------------------------------

    @property
    def vault_path(self) -> Path:
        return self.folder / VAULT_NAME

    @property
    def unlock_path(self) -> Path:
        return self.folder / UNLOCK_NAME

    @property
    def pending_unlock_path(self) -> Path:
        return self.folder / PENDING_UNLOCK_NAME

    def _load_settings(self) -> dict:
        try:
            data = json.loads((self.folder / SETTINGS_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        minutes = data.get("auto_lock_minutes")
        return {
            "auto_lock_minutes": minutes if minutes in AUTO_LOCK_CHOICES else DEFAULT_AUTO_LOCK,
            "backup_folder": data.get("backup_folder") if isinstance(data.get("backup_folder"), str) else "",
            "backup_pending": bool(data.get("backup_pending")),
            "key_changed": data.get("key_changed") if isinstance(data.get("key_changed"), str) else "",
            "last_backup": data.get("last_backup") if isinstance(data.get("last_backup"), str) else "",
            "setup_step": data.get("setup_step") if data.get("setup_step") in SETUP_STEPS else "",
            # The encrypted file's fingerprint when Everstead last saw it (not secret).
            "vault_digest": data.get("vault_digest") if isinstance(data.get("vault_digest"), str) else "",
        }

    def _save_settings(self) -> None:
        """Only non-secret settings (auto-lock, backup folder and status)."""
        try:
            unlock_file.write_private(self.folder / SETTINGS_NAME,
                                      json.dumps(self._settings, indent=1).encode("utf-8"))
        except OSError:
            pass
        self.settingsChanged.emit()

    def _resting_screen(self) -> str:
        has_vault = self.vault_path.is_file()
        has_unlock = self.unlock_path.is_file() or self.pending_unlock_path.is_file()
        if has_vault:
            return "locked"
        if has_unlock:
            return "missing"
        return "setup"

    # ------------------------------------------------------------------
    # Properties for QML
    # ------------------------------------------------------------------

    @Property(str, notify=changed)
    def screen(self) -> str:
        return self._screen

    @Property(bool, notify=changed)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=changed)
    def message(self) -> str:
        return self._message

    @Property(str, notify=changed)
    def doneMessage(self) -> str:
        return self._done_message

    @Property(bool, notify=changed)
    def isUnlocked(self) -> bool:
        return self._screen == "unlocked"

    @Property(bool, notify=settingsChanged)
    def setupUnfinished(self) -> bool:
        """Setup stopped part-way (the kit isn't confirmed yet, or the backup
        folder step is still to come)."""
        return bool(self._settings["setup_step"]) and self.vault_path.is_file()

    @Property(str, notify=printChanged)
    def printState(self) -> str:
        return self._print_state

    @Property("QVariantList", notify=printChanged)
    def printers(self) -> list:
        return [p.as_dict() for p in self._printer_list] if self._print_state else []

    @Property(str, notify=printChanged)
    def kitNote(self) -> str:
        return self._kit_note

    @Property(bool, notify=changed)
    def canUseEverydayPassword(self) -> bool:
        return self.unlock_path.is_file() or self.pending_unlock_path.is_file()

    @Property("QVariantList", notify=changed)
    def kitWords(self) -> list:
        return list(self._kit_words) if self._screen == "kit" else []

    @Property(str, notify=changed)
    def kitTyped(self) -> str:
        return recovery_key.join(self._kit_words) if self._screen == "kit" else ""

    @Property(str, notify=changed)
    def kitDate(self) -> str:
        if not self._kit_when:
            return ""
        return time.strftime("%d %B %Y", time.localtime(self._kit_when)).lstrip("0")

    @Property(str, notify=changed)
    def kitPurpose(self) -> str:
        return self._kit_purpose

    @Property("QVariantList", notify=changed)
    def confirmPositions(self) -> list:
        return list(self._confirm_positions) if self._screen == "confirm" else []

    @Property("QVariantList", notify=loginsChanged)
    def logins(self) -> list:
        """The logins matching the search (all of them with no search)."""
        return kdbx.search(self._logins, self._search) if self._screen == "unlocked" else []

    @Property(int, notify=loginsChanged)
    def loginTotal(self) -> int:
        return len(self._logins) if self._screen == "unlocked" else 0

    @Property(str, notify=loginsChanged)
    def search(self) -> str:
        return self._search

    @Property(str, notify=loginsChanged)
    def undoTitle(self) -> str:
        """The name of the login Undo would bring back ("" if none)."""
        return self._undo[2] if self._undo and self._screen == "unlocked" else ""

    @Property(str, notify=loginsChanged)
    def importUndoName(self) -> str:
        """The folder of logins just brought in, which Undo would remove ("" if none)."""
        return self._import_undo[1] if self._import_undo and self._screen == "unlocked" else ""

    @Property(str, notify=loginsChanged)
    def keepassxc(self) -> str:
        """"system", "flatpak", "snap" (can't open the vault) or "" (not installed)."""
        return self._keepassxc.kind if self._keepassxc is not None else ""

    @Property(int, constant=True)
    def generatorDefault(self) -> int:
        return generator.DEFAULT_LENGTH

    @Property(int, notify=settingsChanged)
    def autoLockMinutes(self) -> int:
        return self._settings["auto_lock_minutes"]

    @Property(str, notify=settingsChanged)
    def backupFolder(self) -> str:
        return self._settings["backup_folder"]

    @Property(bool, notify=settingsChanged)
    def backupPending(self) -> bool:
        return self._settings["backup_pending"]

    @Property(bool, notify=settingsChanged)
    def backupSameDrive(self) -> bool:
        folder = self._settings["backup_folder"]
        return bool(folder) and backups.same_drive(Path(folder), self.folder)

    @Property(str, notify=settingsChanged)
    def backupStatus(self) -> str:
        """One plain line about backups."""
        folder = self._settings["backup_folder"]
        if not folder:
            return "Backups are off. Choose a folder, ideally on a USB stick or another drive."
        if self._settings["backup_pending"]:
            return ("The backup folder isn't available (is the drive connected?). Everstead will "
                    "make the backup next time it can.")
        last = self._settings["last_backup"]
        return f"Last backup: {last}." if last else "No backup made yet."

    @Property(int, notify=settingsChanged)
    def oldBackupCount(self) -> int:
        """Backups made with a Recovery Key that has since been replaced."""
        folder, stamp = self._settings["backup_folder"], self._settings["key_changed"]
        if not folder or not stamp:
            return 0
        return len(backups.older_than(Path(folder), stamp))

    # ------------------------------------------------------------------
    # Background jobs
    # ------------------------------------------------------------------

    def _start(self, job: Callable[[], object], done: Callable[[object], None]) -> bool:
        if self._busy:
            return False
        self._busy = True
        self._message = ""
        self.changed.emit()
        generation = self._generation

        def work() -> None:
            try:
                result = job()
            # Never show or keep exception text: it could hold data.
            except kdbx.VaultFileError:
                result = _Failure(DAMAGED)
            except unlock_file.UnlockFileError:
                result = _Failure("This PC's unlock file is damaged. Use your Recovery Key instead.")
            except FileNotFoundError:
                result = _Failure(MISSING)
            except OSError:
                result = _Failure(DISK)
            except Exception:
                result = _Failure(UNEXPECTED)
            self._done.emit(generation, done, result)

        if self._background:
            self._pool.start(_Task(work))
        else:
            work()
        return True

    def _on_done(self, generation: int, done: Callable[[object], None], result: object) -> None:
        self._busy = False
        if generation != self._generation:
            # Locked while it ran: drop whatever it opened.
            _drop(result)
            if not self._holds_secrets():
                self._screen = self._resting_screen()
            self.changed.emit()
            return
        if isinstance(result, _Failure):
            self._message = result.message
        else:
            done(result)
        self.changed.emit()

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    @Slot(str, str, result=str)
    def passwordProblem(self, password: str, repeat: str) -> str:
        return password_problem(password, repeat)

    @Slot(str, str, result=bool)
    def create(self, password: str, repeat: str) -> bool:
        """Make the vault, its Recovery Key and the unlock file. The vault
        can't be used until the kit is confirmed."""
        if self._screen != "setup":
            return False
        problem = password_problem(password, repeat)
        if problem:
            self._message = problem
            self.changed.emit()
            return False
        folder, vault_path, unlock_path = self.folder, self.vault_path, self.unlock_path
        kdf_cost, unlock_cost, when = self._kdf_cost, self._unlock_cost, self._clock()

        def job():
            if vault_path.exists() or unlock_path.exists():
                return _Failure("There's already a vault here. Close and reopen Passwords.")
            words = recovery_key.generate()
            key = recovery_key.join(words)
            data = kdbx.new_vault_bytes(key, kdf_cost)
            wrapping = unlock_file.Wrapping.from_password(password, unlock_cost)
            try:
                unlock_file.make_private_folder(folder)
                unlock_file.write_private(unlock_path, wrapping.seal(key, kit_confirmed=False))
                kdbx.save(vault_path, data)
            except BaseException:
                wrapping.wipe()
                _remove(unlock_path)       # half a vault is no use to anyone
                _remove(vault_path)
                raise
            return _Opened(kdbx.open_bytes(data, key), key, wrapping, kit_confirmed=False,
                           when=when, digest=kdbx.digest(data))

        return self._start(job, self._on_opened)

    # ------------------------------------------------------------------
    # Unlock
    # ------------------------------------------------------------------

    @Slot(str, result=bool)
    def unlock(self, password: str) -> bool:
        if self._screen != "locked" or not password:
            return False
        vault_path, unlock_path, pending = self.vault_path, self.unlock_path, self.pending_unlock_path
        when = self._clock()

        def job():
            candidates = [p for p in (unlock_path, pending) if p.is_file()]
            if not candidates:
                return _Failure("This PC's unlock file is missing. Use your Recovery Key instead.")
            data = kdbx.read(vault_path)
            wrong = True
            for path in candidates:
                try:
                    sealed, wrapping = unlock_file.open_sealed(unlock_file.read(path), password,
                                                               keep_wrapping=True)
                except unlock_file.WrongPassword:
                    continue
                wrong = False
                try:
                    database = kdbx.open_bytes(data, sealed.recovery_key)
                except kdbx.WrongKey:
                    wrapping.wipe()
                    continue           # an unlock file left over from a key change
                if path == pending:    # finish an interrupted key change
                    os.replace(pending, unlock_path)
                elif pending.exists():
                    _remove(pending)
                return _Opened(database, sealed.recovery_key, wrapping, sealed.kit_confirmed, when,
                               digest=kdbx.digest(data))
            if wrong:
                return _Failure(WRONG_PASSWORD)
            return _Failure("Your everyday password no longer matches this vault. "
                            "Use your Recovery Key instead.")

        return self._start(job, self._on_opened)

    @Slot(str, str, str, result=bool)
    def recover(self, typed_key: str, password: str, repeat: str) -> bool:
        """"Use my Recovery Key": open the vault and set a new everyday password."""
        if self._screen != "locked":
            return False
        keys = recovery_key.readings(typed_key)
        key = keys[0] if keys else None
        if key is None:
            self._message = NOT_A_KEY
            self.changed.emit()
            return False
        problem = password_problem(password, repeat)
        if problem:
            self._message = problem
            self.changed.emit()
            return False
        vault_path, unlock_path, pending = self.vault_path, self.unlock_path, self.pending_unlock_path
        unlock_cost = self._unlock_cost

        def job():
            data = kdbx.read(vault_path)
            database = None
            for key in keys:             # "yoyo"/"yo-yo": the kit may show either
                try:
                    database = kdbx.open_bytes(data, key)
                    break
                except kdbx.WrongKey:
                    continue
            if database is None:
                return _Failure(WRONG_KEY)
            # Typing the key proves the kit exists, so it counts as confirmed.
            unlock_file.write_private(unlock_path, unlock_file.seal(key, password, True, unlock_cost))
            _remove(pending)
            return _Opened(database, key, None, True, 0.0,
                           done="Your vault is open, and your new everyday password is set.",
                           digest=kdbx.digest(data))

        return self._start(job, self._on_opened)

    def _on_opened(self, opened: "_Opened") -> None:
        self._database, self._key = opened.database, opened.key
        self._touch()
        # A vault changed in another app since Everstead last saw it gets backed up.
        self._note_vault(opened.digest, check=opened.kit_confirmed)
        if opened.kit_confirmed:
            if opened.wrapping:
                opened.wrapping.wipe()
            if self._settings["setup_step"]:
                # Setup stopped after the kit (or the kit was proved by
                # typing the Recovery Key): carry on with the backup folder.
                self._set_setup_step("backupFolder")
                self._done_message = opened.done
                self._set_screen("backupFolder")
                return
            self._open_list(opened.done)
            self._catch_up_backup()
            return
        # Setup not finished: carry on where it stopped. The kit isn't
        # confirmed, so the logins stay out of reach.
        self._wrapping = opened.wrapping
        self._kit_words = recovery_key.split(opened.key)
        self._kit_when = opened.when or self._clock()
        self._kit_purpose = "setup"
        if self._settings["setup_step"] == "confirm":
            self._confirm_positions = recovery_key.confirmation_positions(len(self._kit_words))
            self._set_screen("confirm")
        else:
            self._set_setup_step("kit")
            self._set_screen("kit")

    def _set_setup_step(self, step: str) -> None:
        if self._settings["setup_step"] != step:
            self._settings["setup_step"] = step
            self._save_settings()

    def _note_vault(self, digest: str, check: bool) -> None:
        """Remember the vault file's fingerprint; with ``check``, a file changed
        elsewhere (e.g. in KeePassXC) since Everstead last saw it is backed up."""
        if not digest:
            return
        self._digest = digest
        known = self._settings["vault_digest"]
        if digest == known:
            return
        if check and known:
            self._settings["backup_pending"] = True
        self._settings["vault_digest"] = digest
        self._save_settings()

    def _open_list(self, done: str = "") -> None:
        # Coming out of setup (which never auto-locks): start counting now.
        self._touch()
        self._keepassxc = self._find_keepassxc()
        self._logins = kdbx.logins(self._database) if self._database is not None else []
        self._done_message = done
        self._set_screen("unlocked")
        self.loginsChanged.emit()

    # ------------------------------------------------------------------
    # The Recovery Kit
    # ------------------------------------------------------------------

    @Slot()
    def choosePrinter(self) -> None:
        """Print…: look for the PC's printers (in the background) and offer
        them inside the page. No dialog, so nothing can block the window."""
        if self._screen != "kit" or self._print_state in ("looking", "printing"):
            return
        self._touch()
        self._kit_note = ""
        self._print_state = "looking"
        self.printChanged.emit()
        printers = self._printers
        self._start_print_job(printers.list, self._on_printers)

    def _on_printers(self, result: object) -> None:
        if isinstance(result, list) and result:
            self._printer_list = result
            self._print_state = "choose"
        else:
            self._printer_list = []
            self._print_state = ""
            self._kit_note = NO_PRINTERS if isinstance(result, list) else NO_PRINTING

    @Slot(str)
    def printKitOn(self, name: str) -> None:
        """Print the kit on one of the printers just listed."""
        if self._screen != "kit" or self._print_state != "choose":
            return
        printer = next((p for p in self._printer_list if p.name == name), None)
        if printer is None:
            return
        self._touch()
        try:
            data = self._kit_pdf(list(self._kit_words), self._kit_when)
        except Exception:
            self._kit_note = "Everstead couldn't make the page to print. Write the 8 words down instead."
            self.printChanged.emit()
            return
        self._kit_note = ""
        self._print_state = "printing"
        self.printChanged.emit()
        printers = self._printers

        def job():
            kit.print_pdf(printers, printer.name, data)
            return printer

        self._start_print_job(job, self._on_printed)

    def _on_printed(self, result: object) -> None:
        if isinstance(result, system_printers.Printer):
            self._print_state = ""
            self._printer_list = []
            self._kit_note = (f"Sent to {result.label}. Check the page printed clearly before you "
                              "go on. If nothing comes out, write the 8 words down instead.")
        elif isinstance(result, system_printers.Unavailable):
            self._print_state = ""
            self._kit_note = NO_PRINTING
        else:
            self._print_state = "choose"          # back to the list, to try again
            self._kit_note = ("The printer didn't take the page. Check it's switched on and has "
                              "paper, then try again, or write the 8 words down instead.")

    @Slot()
    def cancelPrint(self) -> None:
        """Back to the kit. (A page already sent can't be called back.)"""
        if self._print_state in ("looking", "choose"):
            self._clear_printing()

    def _clear_printing(self) -> None:
        self._print_token += 1                   # results still on their way are ignored
        changed = bool(self._print_state or self._printer_list or self._kit_note)
        self._print_state = ""
        self._printer_list = []
        self._kit_note = ""
        if changed:
            self.printChanged.emit()

    def _start_print_job(self, job: Callable[[], object], done: Callable[[object], None]) -> None:
        token = self._print_token = self._print_token + 1

        def work() -> None:
            try:
                result = job()
            # Kept as the exception object only to tell the kind apart; the
            # text is never shown or kept.
            except (system_printers.Unavailable, system_printers.PrintFailed) as problem:
                result = problem
            except Exception:
                result = system_printers.PrintFailed("")
            self._print_done.emit(token, done, result)

        if self._print_pool is not None:
            self._print_pool.start(_Task(work))
        else:
            work()

    def _on_print_done(self, token: int, done: Callable[[object], None], result: object) -> None:
        if token != self._print_token or self._screen != "kit":
            return                               # cancelled, locked or moved on
        done(result)
        self.printChanged.emit()

    @Slot(str, result=str)
    def saveKitAsFile(self, url: str) -> str:
        """Save the kit as a PDF (only when asked, after the warning)."""
        if self._screen != "kit":
            return ""
        self._touch()
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return ""
        try:
            saved = kit.save_pdf(path, self._kit_pdf(list(self._kit_words), self._kit_when))
        except OSError:
            note = "Everstead couldn't save the file there. Try another place."
        else:
            note = f"Saved as “{saved.name}”. Keep it somewhere only you can reach, off this computer."
        self._kit_note = note
        self.printChanged.emit()
        return note

    @Slot()
    def continueToConfirm(self) -> None:
        if self._screen == "kit":
            self._confirm_positions = recovery_key.confirmation_positions(len(self._kit_words))
            self._message = ""
            self._touch()
            if self._kit_purpose == "setup":
                self._set_setup_step("confirm")
            self._set_screen("confirm")

    @Slot()
    def showKitAgain(self) -> None:
        if self._screen == "confirm":
            self._message = ""
            self._touch()
            if self._kit_purpose == "setup":
                self._set_setup_step("kit")
            self._set_screen("kit")

    @Slot(str, str, result=bool)
    def confirmKit(self, first: str, second: str) -> bool:
        """Check the two typed words. Both right moves on."""
        if self._screen != "confirm":
            return False
        self._touch()
        a, b = self._confirm_positions
        ok_a = recovery_key.word_matches(self._kit_words, a, first)
        ok_b = recovery_key.word_matches(self._kit_words, b, second)
        if not (ok_a and ok_b):
            wrong = [str(n) for n, ok in ((a, ok_a), (b, ok_b)) if not ok]
            self._message = (f"That isn't word {wrong[0]} on your kit." if len(wrong) == 1
                             else f"Those aren't words {a} and {b} on your kit.") \
                + " Check the paper and try again."
            self.changed.emit()
            return False
        self._message = ""
        if self._kit_purpose == "change":
            self._set_screen("finishChange")
            return True
        # Setup: remember that the kit is done (in the unlock file itself).
        wrapping, key, unlock_path = self._wrapping, self._key, self.unlock_path

        def job():
            unlock_file.write_private(unlock_path, wrapping.seal(key, kit_confirmed=True))
            return True

        def done(_result):
            self._forget_kit()
            self._set_setup_step("backupFolder")
            self._set_screen("backupFolder")

        return self._start(job, done)

    def _forget_kit(self) -> None:
        if self._wrapping is not None:
            self._wrapping.wipe()
        self._wrapping = None
        self._kit_words = []
        self._kit_when = 0.0
        self._kit_purpose = ""
        self._confirm_positions = (0, 0)

    # ------------------------------------------------------------------
    # Backups
    # ------------------------------------------------------------------

    @Slot(str, result=str)
    def setBackupFolder(self, url: str) -> str:
        """Choose the backup folder; a first backup is made straight away."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        try:
            folder = backups.check_folder(path, self.folder, self._roots())
        except file_operations.Refused as refusal:
            return str(refusal)
        self._settings["backup_folder"] = str(folder)
        self._settings["backup_pending"] = True
        if self._screen == "backupFolder":
            self._settings["setup_step"] = ""
        self._save_settings()
        if self._screen == "backupFolder":
            self._open_list("Your vault is ready.")
        self._catch_up_backup()
        if backups.same_drive(folder, self.folder):
            return ("Backups will go there. It's on the same drive as Everstead, so a USB stick "
                    "or another drive would be safer.")
        return "Backups will go there."

    @Slot()
    def skipBackupFolder(self) -> None:
        if self._screen == "backupFolder":
            self._set_setup_step("")
            self._open_list("Your vault is ready. You can choose a backup folder any time.")

    @Slot(result=bool)
    def backupNow(self) -> bool:
        if self._screen != "unlocked" or not self._settings["backup_folder"]:
            return False
        self._settings["backup_pending"] = True
        return self._catch_up_backup()

    def _catch_up_backup(self) -> bool:
        if not self._settings["backup_folder"] or not self._settings["backup_pending"]:
            return False
        folder, vault_path, when, trasher = (Path(self._settings["backup_folder"]),
                                             self.vault_path, self._clock(), self._trasher)

        def job():
            try:
                return backups.write(folder, kdbx.read(vault_path), when, trash=trasher)
            except backups.FolderMissing:
                return "missing"
            except backups.BackupFailed as failure:
                return _Failure(str(failure))

        def done(result):
            if result == "missing":
                self._settings["backup_pending"] = True
                self.notify.emit("Your vault's backup folder isn't available. Everstead will "
                                 "back up next time it can.", "info")
            else:
                self._settings["backup_pending"] = False
                self._settings["last_backup"] = time.strftime(
                    "%d %B %Y at %H:%M", time.localtime(when)).lstrip("0")
                if result.problems:
                    self.notify.emit("The backup is saved, but older backups couldn't be "
                                     "moved to the Trash.", "info")
            self._save_settings()

        if self._busy:
            QTimer.singleShot(300, self._catch_up_backup)
            return True
        started = self._start(job, done)
        return started

    @Slot(result=str)
    def moveOldBackupsToTrash(self) -> str:
        """Backups made with a replaced Recovery Key go to the Trash."""
        folder, stamp = self._settings["backup_folder"], self._settings["key_changed"]
        if not folder or not stamp:
            return ""
        old = backups.older_than(Path(folder), stamp)
        moved, problems = self._trasher([str(p) for p in old], [Path(folder).resolve()])
        self.settingsChanged.emit()
        if problems:
            return "Some old backups couldn't be moved to the Trash."
        return f"{len(moved)} old backup{'s' if len(moved) != 1 else ''} moved to the Trash."

    # ------------------------------------------------------------------
    # Change the everyday password, change the Recovery Key
    # ------------------------------------------------------------------

    @Slot(str, str, str, result=bool)
    def changePassword(self, current: str, password: str, repeat: str) -> bool:
        if self._screen != "unlocked":
            return False
        problem = password_problem(password, repeat)
        if problem:
            self._message = problem
            self.changed.emit()
            return False
        unlock_path, key, cost = self.unlock_path, self._key, self._unlock_cost

        def job():
            try:
                sealed = unlock_file.open_sealed(unlock_file.read(unlock_path), current)
            except (unlock_file.WrongPassword, FileNotFoundError):
                return _Failure("Your current everyday password isn't right.")
            if sealed.recovery_key != key:
                return _Failure("Your current everyday password isn't right.")
            unlock_file.write_private(unlock_path, unlock_file.seal(key, password, True, cost))
            return True

        def done(_result):
            self._done_message = "Your everyday password is changed. Use the new one next time."
            self._touch()

        return self._start(job, done)

    @Slot()
    def startKeyChange(self) -> None:
        """Make a new Recovery Key; its kit comes first."""
        if self._screen != "unlocked":
            return
        self._kit_words = recovery_key.generate()
        self._kit_when = self._clock()
        self._kit_purpose = "change"
        self._message = ""
        self._done_message = ""
        self._touch()
        self._set_screen("kit")

    @Slot()
    def cancelKeyChange(self) -> None:
        if self._kit_purpose == "change" and self._screen in ("kit", "confirm", "finishChange"):
            self._forget_kit()
            self._message = ""
            self._open_list("Nothing changed. Your Recovery Key is the same as before.")

    @Slot(str, result=bool)
    def finishKeyChange(self, password: str) -> bool:
        """Re-lock the vault with the new key and seal it with the everyday password."""
        if self._screen != "finishChange" or self._kit_purpose != "change":
            return False
        old_key, new_key = self._key, recovery_key.join(self._kit_words)
        vault_path, unlock_path, pending = self.vault_path, self.unlock_path, self.pending_unlock_path
        cost, when = self._unlock_cost, self._clock()

        def job():
            try:
                sealed = unlock_file.open_sealed(unlock_file.read(unlock_path), password)
            except (unlock_file.WrongPassword, FileNotFoundError):
                return _Failure(WRONG_PASSWORD)
            if sealed.recovery_key != old_key:
                return _Failure(WRONG_PASSWORD)
            new_data = kdbx.rekey_bytes(kdbx.read(vault_path), old_key, new_key)
            # Order matters if the PC stops half-way: the new unlock file is
            # written first, then the vault, then the new unlock file takes over.
            unlock_file.write_private(pending, unlock_file.seal(new_key, password, True, cost))
            kdbx.save(vault_path, new_data)
            os.replace(pending, unlock_path)
            return _Opened(kdbx.open_bytes(new_data, new_key), new_key, None, True, when,
                           digest=kdbx.digest(new_data))

        def done(opened):
            _drop(_Opened(self._database, None, None, True, 0.0))
            self._database, self._key = opened.database, opened.key
            self._forget_kit()
            self._note_vault(opened.digest, check=False)
            self._settings["key_changed"] = time.strftime("%Y-%m-%d %H-%M-%S",
                                                          time.localtime(opened.when))
            self._settings["backup_pending"] = True
            self._save_settings()
            self._open_list("Your new Recovery Key is set. The old kit no longer opens your vault, "
                            "so you can shred it. Backups made before this still open with the old "
                            "kit; you can move them to the Trash under Backups.")
            self._catch_up_backup()

        return self._start(job, done)

    # ------------------------------------------------------------------
    # Logins (step V2): search, add, edit, delete, copy, generate
    # ------------------------------------------------------------------

    def _ready(self) -> bool:
        return self._screen == "unlocked" and self._database is not None and not self._busy

    @Slot(str)
    def setSearch(self, text: str) -> None:
        text = str(text or "")[:200]
        if text != self._search:
            self._search = text
            self.loginsChanged.emit()
        self._touch()

    @Slot(str, result="QVariantMap")
    def loginDetails(self, login_id: str) -> dict:
        """A login's name, username, website and notes, for the editor."""
        if not self._ready():
            return {}
        try:
            return kdbx.login_details(self._database, login_id)
        except kdbx.LoginMissing:
            return {}

    @Slot(str, result=str)
    def passwordFor(self, login_id: str) -> str:
        """A login's password, for the editor's hidden password box only."""
        if not self._ready():
            return ""
        self._touch()
        try:
            return kdbx.login_password(self._database, login_id)
        except kdbx.LoginMissing:
            return ""

    @Slot(str, result=bool)
    def copyPassword(self, login_id: str) -> bool:
        password = self.passwordFor(login_id)
        if not password:
            self._message = "This login has no password to copy." if self._ready() else ""
            self.changed.emit()
            return False
        copied = self._clipboard.copy_password(password)
        self._message = "" if copied else "Everstead couldn't reach the clipboard."
        self._done_message = COPIED if copied else ""
        self.changed.emit()
        return copied

    @Slot(str, result=bool)
    def copyUsername(self, login_id: str) -> bool:
        details = self.loginDetails(login_id)
        if not details.get("username"):
            return False
        copied = self._clipboard.copy_text(details["username"])
        self._done_message = "Username copied." if copied else ""
        self._touch()
        self.changed.emit()
        return copied

    def _on_clipboard_cleared(self) -> None:
        if self._done_message == COPIED:
            self._done_message = "The copied password no longer pastes."
            self.changed.emit()

    @Slot(int, bool, result=str)
    def generatePassword(self, length: int, symbols: bool) -> str:
        """A new strong password for the editor (nothing is saved until Save)."""
        self._touch()
        return generator.generate(length, symbols)

    @Slot(str, str, str, str, str, str, result=bool)
    def saveLogin(self, login_id: str, title: str, username: str, password: str,
                  url: str, notes: str) -> bool:
        """Add a login (no id) or change one. Saved in the background, then
        backed up; ``loginSaved`` says when it's done."""
        if not self._ready():
            return False
        title = (title or "").strip() or _site_name(url)
        if not title:
            self._message = NEEDS_NAME
            self.changed.emit()
            return False
        fields = {"title": title, "username": username, "password": password, "url": url,
                  "notes": notes}

        def change(database):
            if login_id:
                return login_id if kdbx.update_login(database, login_id, fields) else _UNCHANGED
            return kdbx.add_login(database, fields)

        def done(saved_id):
            self._undo = None
            self._done_message = f"“{title}” is saved." if saved_id is not _UNCHANGED else ""
            self.loginSaved.emit(login_id or saved_id)

        return self._change(change, done)

    @Slot(str, result=bool)
    def deleteLogin(self, login_id: str) -> bool:
        """Move a login to the vault's Recycle Bin, with Undo."""
        if not self._ready():
            return False
        try:
            title = kdbx.login_details(self._database, login_id)["title"] or "(no name)"
        except kdbx.LoginMissing:
            self._message = LOGIN_GONE
            self.changed.emit()
            return False

        def done(folder_id):
            self._undo = (login_id, folder_id, title)
            self._done_message = ""
            self.loginsChanged.emit()

        return self._change(lambda database: kdbx.delete_login(database, login_id), done)

    @Slot(result=bool)
    def undoDelete(self) -> bool:
        if not self._ready() or not self._undo:
            return False
        login_id, folder_id, title = self._undo

        def done(_result):
            self._undo = None
            self._done_message = f"“{title}” is back."
            self.loginsChanged.emit()

        return self._change(lambda database: kdbx.restore_login(database, login_id, folder_id),
                            done)

    def _change(self, change: Callable[[object], object], done: Callable[[object], None],
                failed: Optional[Callable[[str], None]] = None) -> bool:
        """Change the vault in the background: on top of the file as it is on
        disk, saved checked, then backed up."""
        self._touch()
        database, key, vault_path, expected = (self._database, self._key, self.vault_path,
                                               self._digest)

        def job():
            current = kdbx.read(vault_path)
            working = database
            if kdbx.digest(current) != expected:
                # Changed in another app since Everstead opened it: start from there.
                try:
                    working = kdbx.open_bytes(current, key)
                except kdbx.WrongKey:
                    return _Failure(KEY_CHANGED_ELSEWHERE)
            try:
                outcome = change(working)
            except kdbx.LoginMissing:
                return _Saved(working, None, kdbx.digest(current), saved=False, problem=LOGIN_GONE)
            except _Refused as refusal:
                return _Saved(working, None, kdbx.digest(current), saved=False,
                              problem=refusal.message)
            except Exception:
                # A change that failed half-way: go back to what's on disk.
                return _Saved(kdbx.open_bytes(current, key), None, kdbx.digest(current),
                              saved=False, problem=UNEXPECTED)
            if outcome is _UNCHANGED or getattr(outcome, "unchanged", False):
                return _Saved(working, outcome, kdbx.digest(current), saved=False)
            try:
                data = kdbx.checked_bytes(working)
                kdbx.save(vault_path, data)
            except Exception:
                # Nothing was saved: go back to what's on disk.
                try:
                    fresh = kdbx.open_bytes(kdbx.read(vault_path), key)
                except Exception:
                    fresh = None
                return _Saved(fresh, None, "", saved=False, problem=DISK)
            return _Saved(working, outcome, kdbx.digest(data), saved=True)

        def finished(result):
            if result.database is None:
                self.lockWithReason("")
                self._message = DISK
                if failed:
                    failed(DISK)
                return
            if result.database is not self._database:
                _drop(_Opened(self._database, None, None, True, 0.0))
                self._database = result.database
            self._logins = kdbx.logins(self._database)
            self._note_vault(result.digest, check=False)
            if result.problem:
                self._message = result.problem
                self.loginsChanged.emit()
                if failed:
                    failed(result.problem)
                return
            done(result.outcome)
            if result.saved and not getattr(result.outcome, "keeps_import_undo", False):
                self._import_undo = None
            self.loginsChanged.emit()
            if result.saved:
                self._settings["backup_pending"] = True
                self._save_settings()
                self._catch_up_backup()

        return self._start(job, finished)

    # ------------------------------------------------------------------
    # Bring in logins from another KeePass vault (Dec 11)
    # ------------------------------------------------------------------

    @Slot(str, str, str, result=bool)
    def importVault(self, file_url: str, password: str, key_file_url: str) -> bool:
        """Copy the logins of an existing KeePass vault (from KeePassXC or a
        phone) into this vault, which the Recovery Kit protects. Their file
        is only read, never changed. ``key_file_url`` may be ""."""
        if not self._ready():
            return False
        try:
            source_path = self._chosen_file(file_url)
            key_path = self._chosen_file(key_file_url) if key_file_url else None
        except file_operations.Refused as refusal:
            self._message = str(refusal)
            self.changed.emit()
            return False
        if source_path == self.vault_path.resolve():
            self._message = "That's this vault already."
            self.changed.emit()
            return False
        name = source_path.name
        folder_name = "From " + (source_path.stem or "another vault")

        def change(database):
            data = _read_limited(source_path, kdbx.MAX_VAULT_BYTES, IMPORT_CANT_READ)
            key_data = (_read_limited(key_path, kdbx.MAX_KEY_FILE_BYTES, IMPORT_KEY_FILE)
                        if key_path is not None else None)
            try:
                other = kdbx.open_other(data, password, key_data)
            except kdbx.WrongKey:
                raise _Refused(IMPORT_WRONG_KEY if key_data is not None else IMPORT_WRONG_PASSWORD)
            except kdbx.BadKeyFile:
                raise _Refused(IMPORT_BAD_KEY_FILE)
            except kdbx.VaultFileError:
                raise _Refused(IMPORT_NOT_KEEPASS)
            copied, skipped, folder_id = kdbx.copy_logins(other, database, folder_name)
            return _Imported(copied, skipped, folder_id, database)

        def done(result):
            self._undo = None
            if result.copied == 0:
                self._done_message = (f"Every login in “{name}” is already in your vault, so "
                                      "nothing was added." if result.skipped else
                                      f"“{name}” has no logins to bring in.")
                return
            folder = result.folder_name
            self._import_undo = (result.folder_id, folder)
            plural = "login" if result.copied == 1 else "logins"
            already = (f" {result.skipped} {'was' if result.skipped == 1 else 'were'} already here."
                       if result.skipped else "")
            self._done_message = (f"Brought in {result.copied} {plural} from “{name}”, in the "
                                  f"folder “{folder}”.{already} Your old file is unchanged.")

        return self._change(change, done)

    @Slot(result=bool)
    def undoImport(self) -> bool:
        """Move the logins just brought in to the vault's Recycle Bin."""
        if not self._ready() or not self._import_undo:
            return False
        folder_id, folder = self._import_undo

        def done(_result):
            self._import_undo = None
            self._done_message = f"The logins in “{folder}” are in the vault's Recycle Bin."

        return self._change(lambda database: kdbx.remove_folder(database, folder_id), done)

    def _chosen_file(self, url: str) -> Path:
        path = QUrl(url).toLocalFile() if str(url).startswith("file:") else str(url)
        real = file_operations.safe_existing(path, self._roots())
        if not real.is_file():
            raise file_operations.Refused("Choose a file, not a folder.")
        return real

    def is_unlocked(self) -> bool:
        return self._screen == "unlocked" and self._database is not None

    @Slot(result=int)
    def browserConnectionCount(self) -> int:
        """How many browsers KeePassXC connected to this vault, or -1 when the
        vault is locked (Everstead can't look). Reads only the open vault."""
        if self._screen != "unlocked" or self._database is None:
            return -1
        try:
            return len(kdbx.browser_connections(self._database))
        except Exception:
            return -1

    # ------------------------------------------------------------------
    # Open in KeePassXC
    # ------------------------------------------------------------------

    @Slot(result=bool)
    def openInKeePassXC(self) -> bool:
        """Hand the Recovery Key to KeePassXC privately, then lock Everstead's
        copy so the two apps never edit the vault at the same time."""
        if not self._ready():
            return False
        self._keepassxc = self._find_keepassxc()
        program = self._keepassxc
        if program is None or program.kind == "snap":
            self.loginsChanged.emit()
            return False
        opener, vault_path, key, token = (self._open_keepassxc, self.vault_path, self._key,
                                          self._token_source() or "")

        def job():
            return bool(opener(program, vault_path, key, token))

        def done(started):
            if not started:
                self._message = "KeePassXC didn't start. Nothing was changed."
                return
            self.lockWithReason("")
            self._done_message = IN_KEEPASSXC

        return self._start(job, done)

    # ------------------------------------------------------------------
    # Lock and auto-lock
    # ------------------------------------------------------------------

    @Slot()
    def touch(self) -> None:
        """The person is using the vault: restart the auto-lock countdown."""
        self._touch()

    def _touch(self) -> None:
        self._last_used = self._monotonic()

    @Slot(int)
    def setAutoLockMinutes(self, minutes: int) -> None:
        if minutes in AUTO_LOCK_CHOICES and minutes != self._settings["auto_lock_minutes"]:
            self._settings["auto_lock_minutes"] = minutes
            self._save_settings()

    @Slot()
    def checkIdle(self) -> None:
        if not self._holds_secrets() or self._in_setup():
            return
        minutes = self._settings["auto_lock_minutes"]
        if self._monotonic() - self._last_used >= minutes * 60:
            self._lock(f"you hadn't used it for {minutes} minutes", tell_folders=False)

    def _in_setup(self) -> bool:
        """First-time setup, which auto-lock leaves alone."""
        return self._screen in SETUP_STEPS and self._kit_purpose != "change"

    def _holds_secrets(self) -> bool:
        return (self._database is not None or self._key is not None or bool(self._kit_words)
                or self._wrapping is not None)

    @Slot()
    def lock(self) -> None:
        """Lock now (the Lock now button, and when Everstead quits)."""
        self.lockWithReason("")
        self.securityLocked.emit()

    @Slot(str)
    def lockWithReason(self, reason: str) -> None:
        """Lock now: forget the open vault, the key and any kit in progress.
        With a reason (screen lock, sleep, logout), securityLocked is emitted too."""
        self._lock(reason, tell_folders=bool(reason))

    def _lock(self, reason: str, tell_folders: bool) -> None:
        was_open = self._holds_secrets()
        self._generation += 1                # results still on their way are dropped
        _drop(_Opened(self._database, None, None, True, 0.0))
        self._database = None
        self._key = None
        self._forget_kit()
        self._logins = []
        self._search = ""
        self._undo = None
        self._import_undo = None
        self._digest = ""
        self._message = ""
        self._done_message = ""
        self._busy = False
        if self._clipboard.holds_password:
            self._clipboard.clear()
        gc.collect()
        self.loginsChanged.emit()
        self._set_screen(self._resting_screen())
        if was_open and reason:
            self.notify.emit(f"Your password vault locked because {reason}.", "info")
        if tell_folders:
            self.securityLocked.emit()

    @Slot(result=str)
    def startOver(self) -> str:
        """The vault file is gone: move this PC's unlock file to the Trash so a
        new vault can be made. (It can be taken back out of the Trash.)"""
        if self._screen != "missing":
            return ""
        stray = [str(p) for p in (self.unlock_path, self.pending_unlock_path) if p.exists()]
        _moved, problems = self._trasher(stray, [self.folder.resolve()])
        self._set_setup_step("")
        self._set_screen(self._resting_screen())
        if problems:
            return "Everstead couldn't tidy up the old unlock file, so a new vault can't be made yet."
        return ""

    @Slot()
    def refresh(self) -> None:
        """Look at the files again (when the Passwords page opens)."""
        if not self._holds_secrets() and not self._busy:
            self._set_screen(self._resting_screen())

    @Slot()
    def clearMessage(self) -> None:
        if self._message or self._done_message:
            self._message = ""
            self._done_message = ""
            self.changed.emit()

    def _set_screen(self, screen: str) -> None:
        if screen != self._screen:
            self._clear_printing()                  # printing belongs to the kit screen
        self._screen = screen
        self.changed.emit()


class _Opened:
    def __init__(self, database, key, wrapping, kit_confirmed: bool, when: float,
                 done: str = "", digest: str = "") -> None:
        self.digest = digest
        self.database = database
        self.key = key
        self.wrapping = wrapping
        self.kit_confirmed = kit_confirmed
        self.when = when
        self.done = done


class _Saved:
    """A finished change: the vault now open, what the change returned, the
    saved file's fingerprint, and a plain-language problem if there was one."""

    def __init__(self, database, outcome, digest: str, saved: bool, problem: str = "") -> None:
        self.database = database
        self.outcome = outcome
        self.digest = digest
        self.saved = saved
        self.problem = problem


_UNCHANGED = object()


class _Refused(Exception):
    """A change that can't go ahead, with a plain-language reason."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class _Imported:
    def __init__(self, copied: int, skipped: int, folder_id: str, database) -> None:
        self.copied, self.skipped, self.folder_id = copied, skipped, folder_id
        self.unchanged = copied == 0
        self.keeps_import_undo = True
        self.folder_name = ""
        if folder_id:
            group = database.find_groups(uuid=uuid.UUID(hex=folder_id), first=True)
            self.folder_name = group.name if group is not None else ""


def _read_limited(path: Path, limit: int, problem: str) -> bytes:
    """A chosen file's bytes (only read), refused if it's too big or unreadable."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise _Refused(problem)
    if len(data) > limit:
        raise _Refused(problem)
    return data


def _site_name(url: str) -> str:
    """A name for a login from its website ("https://www.bank.com/x" → "bank.com")."""
    text = (url or "").strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].split("?", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0]
    if text.startswith("www."):
        text = text[4:]
    return text.lower()


class _Failure:
    def __init__(self, message: str) -> None:
        self.message = message


def _drop(result: object) -> None:
    """Forget an opened vault (as far as Python allows)."""
    if isinstance(result, _Opened):
        if result.wrapping is not None:
            result.wrapping.wipe()
        result.database = None
        result.key = None
    elif isinstance(result, _Saved):
        result.database = None


def _remove(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
