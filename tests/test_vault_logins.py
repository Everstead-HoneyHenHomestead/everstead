# SPDX-License-Identifier: GPL-3.0-or-later
"""The password vault, step V2 (docs/design/VAULT.md): logins, the password
generator, copying with automatic clearing, and "Open in KeePassXC".

Everything runs in temporary folders with cheap Argon2id settings, a pretend
clipboard and a pretend KeePassXC: your real vault is never touched.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
from pathlib import Path

import pytest
from pykeepass import PyKeePass
from PySide6.QtCore import QMimeData

from horizon.system import keepassxc
from horizon.system.secret_clipboard import CLEAR_AFTER_MS, PASSWORD_HINT, SecretClipboard
from horizon.vault import generator, kdbx
from horizon.vault import service as vs
from tests.test_vault import CHEAP_KDF, EVERYDAY, home, make_vault, qt_app, set_up  # noqa: F401


class Board:
    """A pretend system clipboard, behaving like Qt's on Wayland: the app
    that copied owns it until someone else copies."""

    def __init__(self) -> None:
        self.data = None
        self.owned = False
        self.sets = 0

    def setMimeData(self, data) -> None:
        self.data, self.owned = data, True
        self.sets += 1

    def setText(self, text: str) -> None:
        data = QMimeData()
        data.setText(text)
        self.setMimeData(data)

    def ownsClipboard(self) -> bool:
        return self.owned

    def someone_else_copies(self, text: str) -> None:
        self.data, self.owned = QMimeData(), False
        self.data.setText(text)


class FakeKeePassXC:
    def __init__(self, kind="system", started=True) -> None:
        self.program = keepassxc.KeePassXC(kind, ("/usr/bin/keepassxc",)) if kind else None
        self.started = started
        self.calls = []

    def find(self):
        return self.program

    def open(self, program, vault, key, token=""):
        self.calls.append((program.kind, Path(vault), key, token))
        return self.started


@pytest.fixture
def board():
    return Board()


def ready(home, board, **extra):
    vault = make_vault(home, clipboard=SecretClipboard(board), **extra)
    key = set_up(vault, home)
    return vault, key


def on_disk(vault, key) -> PyKeePass:
    """The vault file as any KeePass app would open it."""
    return PyKeePass(io.BytesIO(vault.vault_path.read_bytes()), password=key)


def backups(home) -> list[str]:
    return sorted(os.listdir(home / "home" / "backups"))


def add(vault, title="Bank", username="alex", password="pw-bank", url="https://bank.example",
        notes="") -> str:
    saved = []
    vault.loginSaved.connect(saved.append)
    assert vault.saveLogin("", title, username, password, url, notes)
    assert vault.message == "" and saved, vault.message
    return saved[-1]


# ----------------------------------------------------------------------
# The password generator
# ----------------------------------------------------------------------

def test_generator_defaults_to_20_mixed_characters_without_look_alikes():
    for _ in range(50):
        password = generator.generate()
        assert len(password) == 20
        assert any(c in generator.LOWER for c in password)
        assert any(c in generator.UPPER for c in password)
        assert any(c in generator.DIGITS for c in password)
        assert any(c in generator.SYMBOLS for c in password)
        assert not set(password) & set("lI1O0")
    assert len({generator.generate() for _ in range(20)}) == 20


def test_generator_length_and_no_symbols():
    assert len(generator.generate(12)) == 12 and len(generator.generate(40)) == 40
    assert len(generator.generate(3)) == 12 and len(generator.generate(500)) == 40
    for _ in range(30):
        assert generator.generate(16, symbols=False).isalnum()


def test_generator_uses_secrets(monkeypatch):
    import secrets
    calls = []
    real = secrets.choice
    monkeypatch.setattr(secrets, "choice", lambda seq: calls.append(1) or real(seq))
    generator.generate()
    assert calls


# ----------------------------------------------------------------------
# Logins in the KDBX file
# ----------------------------------------------------------------------

def database():
    key = "maple-river-copper-tulip-amber-cello-dune-ferry"
    return kdbx.open_bytes(kdbx.new_vault_bytes(key, CHEAP_KDF), key)


def test_add_edit_delete_and_restore_in_the_file():
    db = database()
    login = kdbx.add_login(db, {"title": " Bank ", "username": "alex", "password": " p w ",
                                "url": "https://bank", "notes": "PIN hint"})
    assert kdbx.login_details(db, login) == {"id": login, "title": "Bank", "username": "alex",
                                             "url": "https://bank", "notes": "PIN hint"}
    assert kdbx.login_password(db, login) == " p w "          # passwords are kept exactly
    assert not kdbx.update_login(db, login, {"title": "Bank", "username": "alex",
                                             "password": " p w ", "url": "https://bank",
                                             "notes": "PIN hint"})
    assert kdbx.update_login(db, login, {"title": "Bank", "username": "alex", "password": "new",
                                         "url": "https://bank", "notes": "PIN hint"})
    entry = db.find_entries(title="Bank", first=True)
    assert [old.password for old in entry.history] == [" p w "]   # KeePass keeps the old one
    folder = kdbx.delete_login(db, login)
    assert kdbx.logins(db) == [] and db.recyclebin_group.entries[0].title == "Bank"
    with pytest.raises(kdbx.LoginMissing):
        kdbx.login_details(db, login)
    kdbx.restore_login(db, login, folder)
    assert [item["title"] for item in kdbx.logins(db)] == ["Bank"]
    db2 = kdbx.open_bytes(kdbx.checked_bytes(db), db.password)
    assert db2.find_entries(title="Bank", first=True).password == "new"


@pytest.mark.parametrize("login_id", ["", "nonsense", "0" * 32])
def test_unknown_logins(login_id):
    with pytest.raises(kdbx.LoginMissing):
        kdbx.login_details(database(), login_id)


def test_search_matches_every_word_but_never_passwords_or_notes():
    found = [{"title": "Bank", "username": "alex", "url": "https://bank.example", "folder": ""},
             {"title": "Fastmail", "username": "alex@example.org", "url": "", "folder": "Email"}]
    assert kdbx.search(found, "") == found
    assert [l["title"] for l in kdbx.search(found, "ALEX bank")] == ["Bank"]
    assert [l["title"] for l in kdbx.search(found, "email")] == ["Fastmail"]
    assert kdbx.search(found, "pw-1") == []


@pytest.mark.parametrize("url,name", [("https://www.Bank.com/login?x=1", "bank.com"),
                                      ("mail.example.org", "mail.example.org"),
                                      ("http://me@host:8080/", "host"), ("", "")])
def test_names_from_websites(url, name):
    assert vs._site_name(url) == name


# ----------------------------------------------------------------------
# The service: add, edit, search, delete with Undo
# ----------------------------------------------------------------------

def test_adding_a_login_saves_it_and_backs_it_up(home, qt_app, board):
    vault, key = ready(home, board)
    first = backups(home)
    login = add(vault, notes="security question: blue")
    assert vault.doneMessage == "“Bank” is saved."
    entry = on_disk(vault, key).find_entries(title="Bank", first=True)
    assert (entry.username, entry.password, entry.url, entry.notes) == (
        "alex", "pw-bank", "https://bank.example", "security question: blue")
    assert [l["title"] for l in vault.logins] == ["Bank"] and vault.loginTotal == 1
    assert "password" not in vault.logins[0] and "notes" not in vault.logins[0]
    assert len(backups(home)) == len(first) + 1
    assert vault.loginDetails(login)["notes"] == "security question: blue"
    assert vault.passwordFor(login) == "pw-bank"


def test_a_name_is_needed_or_taken_from_the_website(home, qt_app, board):
    vault, key = ready(home, board)
    assert not vault.saveLogin("", "  ", "alex", "pw", "", "")
    assert vault.message == vs.NEEDS_NAME and vault.loginTotal == 0
    add(vault, title="", url="https://www.example.com/login")
    assert [l["title"] for l in vault.logins] == ["example.com"]


def test_editing_a_login(home, qt_app, board):
    vault, key = ready(home, board)
    login = add(vault)
    count = len(backups(home))
    assert vault.saveLogin(login, "My bank", "alex", "new-pw", "https://bank.example", "")
    entry = on_disk(vault, key).find_entries(title="My bank", first=True)
    assert entry.password == "new-pw" and entry.history[0].password == "pw-bank"
    assert len(backups(home)) == count + 1
    # Saving with nothing changed writes nothing.
    before = vault.vault_path.read_bytes()
    assert vault.saveLogin(login, "My bank", "alex", "new-pw", "https://bank.example", "")
    assert vault.vault_path.read_bytes() == before and vault.doneMessage == ""


def test_search_filters_the_list(home, qt_app, board):
    vault, _key = ready(home, board)
    add(vault)
    add(vault, title="Fastmail", username="alex@example.org", url="")
    vault.setSearch("fast")
    assert [l["title"] for l in vault.logins] == ["Fastmail"] and vault.loginTotal == 2
    vault.setSearch("pw-bank")
    assert vault.logins == []
    vault.lock()
    assert vault.search == ""


def test_delete_goes_to_the_recycle_bin_with_undo(home, qt_app, board):
    vault, key = ready(home, board)
    login = add(vault)
    assert vault.deleteLogin(login)
    assert vault.logins == [] and vault.undoTitle == "Bank"
    assert on_disk(vault, key).recyclebin_group.entries[0].title == "Bank"
    assert vault.undoDelete()
    assert [l["title"] for l in vault.logins] == ["Bank"] and vault.undoTitle == ""
    assert vault.doneMessage == "“Bank” is back."
    assert [e.title for e in on_disk(vault, key).recyclebin_group.entries] == []
    # Undo is forgotten on lock; the login stays in the Recycle Bin.
    vault.deleteLogin(login)
    vault.lock()
    vault.unlock(EVERYDAY)
    assert vault.undoTitle == "" and not vault.undoDelete()


def test_nothing_works_while_locked_or_busy(home, qt_app, board):
    vault, _key = ready(home, board)
    login = add(vault)
    vault._busy = True
    assert vault.passwordFor(login) == "" and vault.loginDetails(login) == {}
    assert not vault.saveLogin("", "x", "", "", "", "") and not vault.deleteLogin(login)
    vault._busy = False
    vault.lock()
    assert vault.passwordFor(login) == "" and vault.logins == [] and vault.loginTotal == 0
    assert not vault.copyPassword(login) and board.data is None


def test_a_failed_save_changes_nothing(home, qt_app, board, monkeypatch):
    vault, key = ready(home, board)
    add(vault)
    monkeypatch.setattr(kdbx, "save", lambda path, data: (_ for _ in ()).throw(OSError("full")))
    assert vault.saveLogin("", "Steam", "mikeplays", "pw-3", "", "")
    assert vault.message == vs.DISK
    assert [l["title"] for l in vault.logins] == ["Bank"]          # back to what's on disk
    assert [e.title for e in on_disk(vault, key).entries] == ["Bank"]


# ----------------------------------------------------------------------
# Changes made in another app (KeePassXC)
# ----------------------------------------------------------------------

def test_changes_made_elsewhere_are_kept(home, qt_app, board):
    vault, key = ready(home, board)
    add(vault)
    other = on_disk(vault, key)
    other.add_entry(other.root_group, "Steam", "mikeplays", "pw-3")
    other.save(filename=str(vault.vault_path))
    add(vault, title="Library", username="card 123", url="")
    titles = sorted(e.title for e in on_disk(vault, key).entries)
    assert titles == ["Bank", "Library", "Steam"]
    assert [l["title"] for l in vault.logins] == ["Bank", "Library", "Steam"]


def test_a_login_deleted_elsewhere(home, qt_app, board):
    vault, key = ready(home, board)
    login = add(vault)
    other = on_disk(vault, key)
    other.delete_entry(other.find_entries(title="Bank", first=True))
    other.save(filename=str(vault.vault_path))
    assert vault.saveLogin(login, "Bank", "alex", "x", "", "")
    assert vault.message == vs.LOGIN_GONE and vault.logins == []


def test_a_change_made_elsewhere_is_backed_up_at_the_next_unlock(home, qt_app, board):
    vault, key = ready(home, board)
    vault.lock()
    count = len(backups(home))
    vault.unlock(EVERYDAY)                           # nothing changed: no new backup
    assert len(backups(home)) == count
    vault.lock()
    other = on_disk(vault, key)
    other.add_entry(other.root_group, "Steam", "mikeplays", "pw-3")
    other.save(filename=str(vault.vault_path))
    vault.unlock(EVERYDAY)
    assert len(backups(home)) == count + 1
    settings = json.loads((vault.folder / "settings.json").read_text())
    assert settings["vault_digest"] == kdbx.digest(vault.vault_path.read_bytes())


# ----------------------------------------------------------------------
# Copying, and clearing the clipboard
# ----------------------------------------------------------------------

class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def paste(board, kind="text/plain;charset=utf-8") -> str:
    """What an app pasting gets (Text Editor asks for UTF-8 text)."""
    value = board.data.retrieveData(kind, None) if board.owned else board.data.text()
    return value if isinstance(value, str) else bytes(value).decode()


def clipboard_with_clock(board):
    clock = Clock()
    return SecretClipboard(board, clock=clock), clock


def test_copy_marks_it_as_a_password_and_it_stops_pasting(home, qt_app, board):
    clip, clock = clipboard_with_clock(board)
    vault = make_vault(home, clipboard=clip)
    set_up(vault, home)
    login = add(vault)
    assert vault.copyPassword(login)
    clock.now += 2
    assert paste(board) == "pw-bank" and paste(board, "text/plain") == "pw-bank"
    assert paste(board, PASSWORD_HINT) == "secret"
    assert vault.doneMessage == vs.COPIED and "30 seconds" in vs.COPIED
    assert "clipboard history app" in vs.COPIED          # said plainly, not promised
    timer = clip._timer
    assert timer.isActive() and timer.interval() == CLEAR_AFTER_MS == 30_000
    sets = board.sets
    timer.timeout.emit()
    # No focus needed: Everstead stays the owner and hands out nothing.
    assert board.sets == sets and board.owned
    assert paste(board) == "" and paste(board, "text/plain") == ""
    assert vault.doneMessage == "The copied password no longer pastes."


def test_no_stored_copy_of_the_password(board, qt_app):
    """test step 6: Qt on Wayland kept a stored UTF-8 copy of copied text.
    The password data stores nothing; it's only handed out on request."""
    clip, clock = clipboard_with_clock(board)
    clip.copy_password("pw-SECRET")
    data = board.data
    assert set(data.formats()) == {"text/plain;charset=utf-8", "text/plain", PASSWORD_HINT}
    data.setData("text/plain;charset=utf-8", b"pw-SECRET")   # what Qt's Wayland code does
    clock.now += 2
    clip.clear()
    assert bytes(data.data("text/plain;charset=utf-8")) == b"" and data.text() == ""


def test_requests_in_the_first_half_second_get_nothing(board, qt_app):
    """test step 7: GNOME keeps the copy it asks for straight after each
    copy and puts it back when Everstead quits. That copy must be empty."""
    clip, clock = clipboard_with_clock(board)
    clip.copy_password("pw-SECRET")
    assert paste(board, "text/plain") == ""              # mutter, ~40 ms after copying
    clock.now += 0.6
    assert paste(board) == "pw-SECRET"                   # a person pasting


def test_something_copied_since_is_left_alone(board, qt_app):
    clip, clock = clipboard_with_clock(board)
    clip.copy_password("secret-1")
    board.someone_else_copies("a recipe")
    clip.clear()
    assert board.data.text() == "a recipe" and not clip.holds_password


def test_copy_username_is_plain_and_not_cleared(home, qt_app, board):
    vault, _key = ready(home, board)
    login = add(vault)
    assert vault.copyUsername(login) and board.data.text() == "alex"
    assert not board.data.hasFormat(PASSWORD_HINT) and not vault._clipboard._timer.isActive()


def test_a_new_copy_replaces_the_old_one(board, qt_app):
    clip, clock = clipboard_with_clock(board)
    clip.copy_password("secret-1")
    first = board.data
    clip.copy_text("alex")
    clock.now += 2
    assert first.retrieveData("text/plain", None) == ""   # the old password expired too
    assert board.data.text() == "alex" and not clip._timer.isActive()


def test_locking_stops_a_copied_password_pasting(home, qt_app, board):
    clip, clock = clipboard_with_clock(board)
    vault = make_vault(home, clipboard=clip)
    set_up(vault, home)
    login = add(vault)
    vault.copyPassword(login)
    clock.now += 2
    vault.lock()
    assert paste(board) == "" and not clip.holds_password


def test_no_clipboard_says_so(home, qt_app):
    vault = make_vault(home, clipboard=SecretClipboard(None))   # no GUI clipboard in tests
    set_up(vault, home)
    login = add(vault)
    assert not vault.copyPassword(login)
    assert vault.message == "Everstead couldn't reach the clipboard."


# ----------------------------------------------------------------------
# Open in KeePassXC
# ----------------------------------------------------------------------

def test_open_in_keepassxc_hands_over_the_key_then_locks(home, qt_app, board):
    fake = FakeKeePassXC()
    vault, key = ready(home, board, find_keepassxc=fake.find, open_keepassxc=fake.open,
                       token_source=lambda: "token-1")
    assert vault.keepassxc == "system"
    assert vault.openInKeePassXC()
    assert fake.calls == [("system", vault.vault_path, key, "token-1")]
    assert vault.screen == "locked" and vault._key is None
    assert vault.doneMessage == vs.IN_KEEPASSXC and key not in vault.doneMessage


@pytest.mark.parametrize("kind,started,screen", [("", True, "unlocked"),
                                                   ("snap", True, "unlocked"),
                                                   ("system", False, "unlocked")])
def test_keepassxc_missing_snap_or_failing(home, qt_app, board, kind, started, screen):
    fake = FakeKeePassXC(kind, started)
    vault, _key = ready(home, board, find_keepassxc=fake.find, open_keepassxc=fake.open)
    assert vault.keepassxc == kind
    assert vault.openInKeePassXC() == (kind == "system")
    assert vault.screen == screen and vault._key is not None
    if kind == "system":
        assert vault.message == "KeePassXC didn't start. Nothing was changed."
    else:
        assert fake.calls == []


def test_finding_keepassxc(tmp_path):
    def which_of(found):
        return lambda name: found.get(name)

    apt = keepassxc.find(which_of({"keepassxc": "/usr/bin/keepassxc"}), [tmp_path])
    assert apt == keepassxc.KeePassXC("system", ("/usr/bin/keepassxc",))
    assert keepassxc.find(which_of({"flatpak": "/usr/bin/flatpak"}), [tmp_path]) is None
    (tmp_path / keepassxc.FLATPAK_ID / "current").mkdir(parents=True)
    flat = keepassxc.find(which_of({"flatpak": "/usr/bin/flatpak"}), [tmp_path])
    assert flat == keepassxc.KeePassXC("flatpak", ("/usr/bin/flatpak", "run", keepassxc.FLATPAK_ID))
    # A snap is only used when nothing better is there, and then refused.
    both = keepassxc.find(which_of({"keepassxc": "/snap/bin/keepassxc",
                                    "flatpak": "/usr/bin/flatpak"}), [tmp_path])
    assert both.kind == "flatpak"
    snap = keepassxc.find(which_of({"keepassxc": "/snap/bin/keepassxc"}), [tmp_path / "none"])
    assert snap.kind == "snap"
    assert not keepassxc.open_vault(snap, Path("/x.kdbx"), "key")


class Process:
    def __init__(self, argv, **kwargs) -> None:
        self.argv, self.kwargs = argv, kwargs
        self.stdin = io.BytesIO()
        self.stdin.close = lambda: setattr(self, "closed_with", self.stdin.getvalue())

    def wait(self):
        return 0


def test_the_key_goes_only_to_keepassxc_standard_input():
    started = []

    def popen(argv, **kwargs):
        started.append(Process(argv, **kwargs))
        return started[-1]

    program = keepassxc.KeePassXC("flatpak", ("/usr/bin/flatpak", "run", keepassxc.FLATPAK_ID))
    key = "maple-river-copper-tulip-amber-cello-dune-ferry"
    assert keepassxc.open_vault(program, Path("/home/m/vault.kdbx"), key, "tok", popen=popen)
    process = started[0]
    assert process.argv == ["/usr/bin/flatpak", "run", keepassxc.FLATPAK_ID, "--pw-stdin",
                            "/home/m/vault.kdbx"]
    assert process.closed_with == (key + "\n").encode()
    kwargs = process.kwargs
    assert kwargs["stdin"] == subprocess.PIPE and kwargs["start_new_session"]
    assert "shell" not in kwargs
    assert kwargs["env"]["XDG_ACTIVATION_TOKEN"] == "tok"
    assert key not in json.dumps(kwargs["env"]) and key not in " ".join(process.argv)

    def broken(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    assert not keepassxc.open_vault(program, Path("/v.kdbx"), key, popen=broken)


# ----------------------------------------------------------------------
# Secrets stay secret
# ----------------------------------------------------------------------

def test_login_passwords_never_leave_the_vault(home, qt_app, board):
    vault, key = ready(home, board)
    notes_said = []
    vault.notify.connect(lambda text, kind: notes_said.append(text))
    login = add(vault, password="hunter2-very-secret", notes="note-very-secret")
    vault.copyPassword(login)
    vault.saveLogin(login, "Bank", "alex", "second-very-secret", "", "note-very-secret")
    said = "\n".join(notes_said) + vault.message + vault.doneMessage + json.dumps(vault.logins)
    for secret in ("hunter2-very-secret", "second-very-secret", "note-very-secret"):
        assert secret not in said
        for folder, _dirs, files in os.walk(home):
            for name in files:
                assert secret.encode() not in (Path(folder) / name).read_bytes(), name


# ----------------------------------------------------------------------
# "Get KeePassXC…" (test step 9: the Software page only knows apps from a search)
# ----------------------------------------------------------------------

def test_keepassxc_is_found_in_software_search_results(qt_app):
    from horizon import install_apps as ia
    from horizon.software_service import SoftwareService
    service = SoftwareService.__new__(SoftwareService)
    apps = [ia.App(id="org.keepassxc.KeePassXC.desktop", name="KeePassXC"),
            ia.App(id="org.kde.keepsecret", name="KeepSecret",
                   aliases=["org.kde.keepsecret.desktop"])]
    service._apps = {app.id: app for app in apps}
    service._results = [{"id": app.id} for app in apps]
    assert service.resultIdFor("org.keepassxc.KeePassXC") == "org.keepassxc.KeePassXC.desktop"
    assert service.resultIdFor("org.kde.KeepSecret.desktop") == "org.kde.keepsecret"
    assert service.resultIdFor("org.example.Missing") == "" and service.resultIdFor("") == ""


def test_get_keepassxc_searches_software_first():
    main = (Path(__file__).resolve().parent.parent / "qml" / "Main.qml").read_text()
    page = (Path(__file__).resolve().parent.parent / "qml" / "VaultPage.qml").read_text()
    assert 'softwareRequested("KeePassXC", "org.keepassxc.KeePassXC",' in page
    # Brave autofill (0.6.49): its button asks for the system's (apt) version, and says why.
    assert '"apt", vaultPage.keepassxcAptNote)' in page
    assert ("stack.push(installAppsComponent, { initialSearch: search, openAppId: appId,\n"
            '                                                   openSource: source || "", openNote: note || "" })') in main
