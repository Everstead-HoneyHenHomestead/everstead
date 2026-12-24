# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen through the password vault, for
tests/test_vault_page.py. Everything lives in temporary folders: the test
sets XDG_DATA_HOME to one, and this refuses to run otherwise.

1. Home → Passwords: set up (everyday password) → the kit → Print… (the
   real printing code; only CUPS's lpstat and lp are pretend) → type back
   2 words → backup folder. A watchdog records any window-blocking dialog
   (and closes it, so a regression fails instead of hanging). Setup
   doesn't auto-lock, even hours later.
2. Logins added outside Everstead (like KeePassXC would) show in the list.
3. The screen locks → the vault locks, with a notification.
4. A wrong password, then "Use my Recovery Key" with a new password.
5. Make a new Recovery Kit (dark theme), then cancel.
6. Settings has the auto-lock choice; "open my passwords" in the Home bar.

Prints one JSON line. Usage: python tests/vault_driver.py <settings> <backups> [screenshots]
"""

import gc
import json
import os
import runpy
import sys
import tempfile

sys.path.insert(0, os.getcwd())

DATA = os.environ.get("XDG_DATA_HOME", "")
if not DATA or not os.path.realpath(DATA).startswith(os.path.realpath(tempfile.gettempdir())):
    print("VAULT " + json.dumps({"errors": ["XDG_DATA_HOME must be a temporary folder"]}))
    sys.exit(2)

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SETTINGS = sys.argv[1]
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, SETTINGS)
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
BACKUPS = sys.argv[2]
SHOTS = sys.argv[3] if len(sys.argv) > 3 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "steps": {}}
EVERYDAY = "our dog sleeps on the green sofa"
NEW_EVERYDAY = "the kettle sings at seven"


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    ctx = engine.rootContext()
    vault = ctx.contextProperty("vault")
    theme = ctx.contextProperty("horizonTheme")
    import stat
    import subprocess

    from horizon.system.printers import CupsPrinters

    printed = []
    lpstat = {"-e": "Canon_D570_USB\nOffice\n", "-d": "system default destination: Canon_D570_USB\n",
              "-l": "printer Canon_D570_USB is idle.  enabled since today\n\tDescription: Canon_D570_USB\n"
                    "printer Office disabled since today -\n\tDescription: Office\n"}

    def fake_cups(args, **kwargs):
        if kwargs.get("shell") or not kwargs.get("timeout"):
            report["errors"].append("printing ran a command unsafely")
        if args[0].endswith("/lp"):
            path = args[-1]
            with open(path, "rb") as handle:
                data = handle.read()
            printed.append({"printer": args[2], "pdf": data[:5].decode(),
                            "mode": oct(stat.S_IMODE(os.stat(path).st_mode)), "path": path,
                            "has key": "-".join(state["words"]).encode() in data or None})
            return subprocess.CompletedProcess(args, 0, "request id is Canon_D570_USB-1\n", "")
        return subprocess.CompletedProcess(args, 0, lpstat[args[1]], "")

    vault._printers = CupsPrinters(run=fake_cups, which=lambda name: "/usr/bin/" + name)
    modal = []

    def watchdog():
        # Anything that blocks the window's input: record it, then close it.
        blocking = QGuiApplication.modalWindow() or QApplication.activeModalWidget()
        if blocking is not None:
            modal.append(type(blocking).__name__)
            widget = QApplication.activeModalWidget()
            if widget is not None:
                widget.reject() if hasattr(widget, "reject") else widget.close()
            else:
                blocking.close()

    guard = QTimer()
    guard.setInterval(100)
    guard.timeout.connect(watchdog)
    guard.start()
    # The roots a backup folder may be in: the temporary backups folder.
    from pathlib import Path
    vault._roots = lambda: [Path(BACKUPS).resolve()]
    state = {}

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def named(name):
        # Objects made by a Repeater only show up in the visual tree.
        found = [o for o in window.findChildren(QObject) if o.objectName() == name]
        todo = [window.contentItem()]
        while todo:
            item = todo.pop()
            if item.objectName() == name and item not in found:
                found.append(item)
            todo.extend(item.childItems())
        return found

    def visible(name):
        return [o for o in named(name) if o.property("visible")]

    def page():
        return named("vaultPage")[0]

    def set_text(name, text):
        ev(f"text = {json.dumps(text)}", named(name)[0])

    def click(name):
        found = visible(name)
        if not found:
            report["errors"].append(f"no visible {name}")
            return
        ev("clicked()", found[0])

    def shot(name):
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, name + ".png"))

    def wait_until(check, then, tries=100):
        def poll(left=tries):
            if check() or left <= 0:
                then()
            else:
                QTimer.singleShot(100, lambda: poll(left - 1))
        poll()

    steps = []

    def run_steps():
        if steps:
            steps.pop(0)()

    def step(fn):
        steps.append(fn)
        return fn

    def after(delay=600):
        QTimer.singleShot(delay, run_steps)

    @step
    def open_page():
        home = named("homePage")[0]
        ev('openTile({ name: "Passwords" })', home)
        after()

    @step
    def setup():
        report["steps"]["start screen"] = vault.property("screen")
        report["steps"]["setup card"] = bool(visible("setupCard"))
        shot("1-setup")
        set_text("createPassword", "short")
        set_text("createRepeat", "short")
        click("createVaultButton")
        report["steps"]["short password"] = vault.property("message")
        set_text("createPassword", EVERYDAY)
        set_text("createRepeat", EVERYDAY)
        click("createVaultButton")
        wait_until(lambda: vault.property("screen") == "kit", lambda: after(300))

    @step
    def kit_shown():
        words = vault.property("kitWords")
        state["words"] = list(words)
        report["steps"]["kit words"] = len(words)
        report["steps"]["kit labels"] = len(visible("kitWord"))
        report["steps"]["fields cleared"] = named("createPassword")[0].property("text") == ""
        shot("2-kit")
        # Hours on the kit page: setup never auto-locks.
        vault._monotonic = lambda: 10 ** 7
        vault.checkIdle()
        report["steps"]["kit after hours"] = vault.property("screen")
        click("printKitButton")
        report["steps"]["print returned at once"] = True       # no dialog loop
        wait_until(lambda: vault.property("printState") == "choose", lambda: after(200))

    @step
    def printer_chooser():
        report["steps"]["chooser shown"] = bool(visible("printerChooser"))
        report["steps"]["printer choices"] = [c.property("text") for c in sorted(visible("printerChoice"), key=lambda c: c.property("y"))]
        report["steps"]["chosen"] = page().property("chosenPrinter")
        shot("2b-printers")
        click("printKitNowButton")
        wait_until(lambda: vault.property("printState") == "", lambda: after(200))

    @step
    def printed_step():
        report["steps"]["printed"] = [{k: v for k, v in p.items() if k != "path"} for p in printed]
        report["steps"]["print file removed"] = all(not os.path.exists(p["path"]) for p in printed)
        report["steps"]["print note"] = named("kitNote")[0].property("text")
        report["steps"]["modal windows"] = modal[:]
        # The window still takes clicks: Save as a file… opens its warning.
        click("saveKitButton")
        report["steps"]["save warning"] = bool(named("saveKitWarning")[0].property("opened"))
        shot("3-save-warning")
        ev("close()", named("saveKitWarning")[0])
        click("kitDoneButton")
        after(300)

    @step
    def confirm():
        a, b = vault.property("confirmPositions")
        report["steps"]["kit hidden while confirming"] = vault.property("kitWords") == []
        words = state["words"]
        set_text("confirmFirst", "nonsense")
        set_text("confirmSecond", words[b - 1])
        click("confirmKitButton")
        report["steps"]["wrong word"] = vault.property("message")
        shot("4-confirm-wrong")
        set_text("confirmFirst", words[a - 1].upper())
        set_text("confirmSecond", " " + words[b - 1] + " ")
        click("confirmKitButton")
        wait_until(lambda: vault.property("screen") == "backupFolder", lambda: after(300))

    @step
    def backup_folder():
        report["steps"]["backup step"] = bool(visible("backupFolderCard"))
        vault.checkIdle()
        report["steps"]["backup step after hours"] = vault.property("screen")
        vault._monotonic = __import__("time").monotonic
        shot("5-backup-folder")
        report["steps"]["backup note"] = vault.setBackupFolder(BACKUPS)
        wait_until(lambda: not vault.property("busy") and os.listdir(BACKUPS), lambda: after(400))

    @step
    def unlocked_empty():
        report["steps"]["after setup"] = vault.property("screen")
        report["steps"]["backups"] = sorted(os.listdir(BACKUPS))
        report["steps"]["backup status"] = vault.property("backupStatus")
        shot("6-unlocked-empty")
        # Add logins the way another KeePass app would: straight into the file.
        from pykeepass import PyKeePass
        key = "-".join(state["words"])
        state["key"] = key
        path = os.path.join(DATA, "everstead", "vault", "vault.kdbx")
        vault.lock()
        database = PyKeePass(path, password=key)
        email = database.add_group(database.root_group, "Email")
        database.add_entry(email, "Fastmail", "alex@example.org", "pw-1", url="https://fastmail.com")
        database.add_entry(database.root_group, "Bank", "alex", "pw-2", url="https://bank.example")
        database.add_entry(database.root_group, "Steam", "mikeplays", "pw-3")
        database.save()
        report["steps"]["kdf"] = database.kdf_algorithm
        after(200)

    @step
    def unlock_list():
        set_text("unlockPassword", EVERYDAY)
        click("unlockButton")
        wait_until(lambda: vault.property("screen") == "unlocked", lambda: after(400))

    @step
    def listed():
        report["steps"]["logins"] = [t.property("text") for t in visible("loginTitle")]
        report["steps"]["passwords not in QML"] = all("password" not in login for login in vault.property("logins"))
        shot("7-logins")
        report["steps"]["keepassxc shown"] = bool(visible("openKeePassXCButton") or visible("getKeePassXCButton"))
        # V2: add a login through the editor, with a generated password.
        click("addLoginButton")
        after(300)

    @step
    def editor_open():
        report["steps"]["editor shown"] = bool(visible("loginEditor")) and not visible("loginsCard")
        set_text("editTitle", "Library")
        set_text("editUsername", "card 1234")
        click("generateButton")
        state["generated"] = named("editPassword")[0].property("text")
        shot("7a-editor")
        click("saveLoginButton")
        wait_until(lambda: not vault.property("busy") and not visible("loginEditor"), lambda: after(300))

    @step
    def added():
        report["steps"]["generated length"] = len(state["generated"])
        report["steps"]["after add"] = [t.property("text") for t in visible("loginTitle")]
        report["steps"]["saved note"] = vault.property("doneMessage")
        set_text("loginSearch", "bank")
        after(200)

    @step
    def searched():
        report["steps"]["search"] = [t.property("text") for t in visible("loginTitle")]
        set_text("loginSearch", "")
        after(200)

    @step
    def copy_and_edit():
        titles = [t.property("text") for t in visible("loginTitle")]
        bank = titles.index("Bank")
        ev("clicked()", visible("copyPasswordButton")[bank])
        report["steps"]["copied"] = vault.property("doneMessage")
        from PySide6.QtGui import QGuiApplication
        data = QGuiApplication.clipboard().mimeData()
        report["steps"]["clipboard marked"] = bool(data and data.hasFormat("x-kde-passwordManagerHint"))
        # Qt's offscreen clipboard crashes at exit if it still holds data set with
        # setMimeData (Wayland and X11 don't): leave plain text there instead.
        QGuiApplication.clipboard().setText("")
        ev("clicked()", visible("editLoginButton")[bank])
        after(300)

    @step
    def editing_bank():
        report["steps"]["edit fields"] = [named(n)[0].property("text") for n in ("editTitle", "editUsername")]
        report["steps"]["edit password filled"] = named("editPassword")[0].property("text") == "pw-2"
        click("deleteLoginButton")
        wait_until(lambda: not vault.property("busy") and vault.property("undoTitle"), lambda: after(300))

    @step
    def deleted():
        report["steps"]["after delete"] = [t.property("text") for t in visible("loginTitle")]
        report["steps"]["editor fields cleared"] = named("editPassword")[0].property("text") == ""
        shot("7b-undo")
        click("undoDeleteButton")
        wait_until(lambda: not vault.property("busy") and not vault.property("undoTitle"), lambda: after(300))

    @step
    def undone():
        report["steps"]["after undo"] = [t.property("text") for t in visible("loginTitle")]
        # Bring in another vault (the file dialog is skipped: the chosen file is set).
        from pykeepass import PyKeePass
        from horizon.vault import kdbx
        other = kdbx.open_bytes(kdbx.new_vault_bytes("a-b", kdbx.KdfCost(1, 65536, 1)), "a-b")
        other.password = "phone password"
        other.add_entry(other.root_group, "Netflix", "alex", "pw-tv")
        state["phone"] = os.path.join(BACKUPS, "Phone.kdbx")
        other.save(filename=state["phone"])
        report["steps"]["import card"] = bool(visible("importCard"))
        ev("showImport = true", page())
        ev("importFile = " + json.dumps("file://" + state["phone"]), page())
        # Dec 11: a wrong password first, then the right one typed key by key.
        set_text("importPassword", "phone pasword")
        click("importButton")
        wait_until(lambda: not vault.property("busy") and vault.property("message"),
                   lambda: after(200))

    @step
    def import_retry():
        report["steps"]["import wrong"] = vault.property("message")
        report["steps"]["import box emptied"] = named("importPassword")[0].property("text") == ""
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        named("importPassword")[0].forceActiveFocus()
        for char in "phone password":
            for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QGuiApplication.sendEvent(window, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, char))
        click("importButton")
        wait_until(lambda: not vault.property("busy") and vault.property("importUndoName"),
                   lambda: after(300))

    @step
    def imported():
        report["steps"]["after import"] = [t.property("text") for t in visible("loginTitle")]
        report["steps"]["import note"] = vault.property("doneMessage")
        report["steps"]["import password cleared"] = named("importPassword")[0].property("text") == ""
        shot("7c-imported")
        report["steps"]["autofill card"] = bool(named("autofillCard")) and named("autofillCard")[0].property("visible")
        report["steps"]["autofill connect note"] = named("autofillConnectNote")[0].property("text") if named("autofillConnectNote") else ""
        report["steps"]["private card"] = bool(named("privateFoldersCard"))
        report["steps"]["autofill state"] = named("autofillState")[0].property("text") if named("autofillState") else ""
        report["steps"]["blocking after logins"] = modal[:]
        screen_lock = next(o for o in gc.get_objects()
                           if type(o).__name__ == "ScreenLockWatcher")
        screen_lock.lockRequested.emit("the screen locked")
        after(500)

    @step
    def locked_by_screen():
        report["steps"]["after screen lock"] = vault.property("screen")
        report["steps"]["logins forgotten"] = vault.property("logins") == []
        notes = ctx.contextProperty("notificationManager")
        report["steps"]["notification"] = [n["message"] for n in notes.property("history")
                                           if "password vault" in n["message"]][:1]
        shot("8-locked")
        set_text("unlockPassword", "not my password")
        click("unlockButton")
        wait_until(lambda: not vault.property("busy") and vault.property("message"), lambda: after(200))

    @step
    def wrong_then_recover():
        report["steps"]["wrong password"] = vault.property("message")
        click("useRecoveryKeyButton")
        shot("9-recovery")
        words = state["words"]
        set_text("recoveryWords", "  ".join(w.upper() for w in words))
        set_text("recoveryPassword", NEW_EVERYDAY)
        set_text("recoveryRepeat", NEW_EVERYDAY)
        click("recoverButton")
        wait_until(lambda: vault.property("screen") == "unlocked", lambda: after(400))

    @step
    def recovered():
        report["steps"]["recovered"] = {"screen": vault.property("screen"),
                                        "done": vault.property("doneMessage")}
        theme.setTheme("Dark")
        click("newKeyButton")
        click("newKeyContinue")
        after(500)

    @step
    def new_kit_dark():
        report["steps"]["new kit"] = {"screen": vault.property("screen"),
                                      "purpose": vault.property("kitPurpose"),
                                      "different": list(vault.property("kitWords")) != state["words"]}
        shot("10-new-kit-dark")
        vault.cancelKeyChange()
        after(300)

    @step
    def cancelled():
        report["steps"]["cancelled"] = vault.property("doneMessage")
        theme.setTheme("Light")
        ev("stack.pop(null); stack.push(settingsComponent)", window)
        after(800)

    @step
    def settings():
        report["steps"]["settings section"] = bool(visible("vaultSettingsSection"))
        click("settingsAutoLock5")
        report["steps"]["auto lock"] = vault.property("autoLockMinutes")
        # Screen lock heard or not (e.g. XFCE without xfce4-screensaver).
        watcher = next(o for o in gc.get_objects() if type(o).__name__ == "ScreenLockWatcher")
        note = named("settingsScreenLockNote")[0]
        real = watcher._detected
        watcher._detected = True
        watcher.lockDetectedChanged.emit()
        report["steps"]["lock note when heard"] = note.property("visible")
        watcher._detected = False
        watcher.lockDetectedChanged.emit()
        report["steps"]["lock note when not heard"] = note.property("visible")
        report["steps"]["lock note text"] = note.property("text")
        shot("10b-settings-no-screen-lock")
        watcher._detected = real
        watcher.lockDetectedChanged.emit()
        # Files from an older version (Horizon): hidden with none, shown with one.
        rename = ctx.contextProperty("renameInfo")
        section = named("oldHorizonFilesSection")[0]
        report["steps"]["old files hidden when none"] = not section.property("visible")
        from pathlib import Path as _Path
        rename._found = [_Path(DATA) / "horizon"]
        rename.changed.emit()
        report["steps"]["old files shown when present"] = section.property("visible")
        report["steps"]["old files button"] = named("removeOldHorizonFiles")[0].property("text")
        report["steps"]["old files explanation"] = named("oldFilesExplanation")[0].property("text")
        rename._found = []
        rename.changed.emit()
        # Before you uninstall: names only the changes really made (Dec 23).
        autofill = ctx.contextProperty("autofill")
        changes_text, undo = named("uninstallChangesText")[0], named("undoMyChanges")[0]
        real = dict(autofill._status)
        autofill._status = {}
        autofill.statusChanged.emit()
        report["steps"]["changes while checking"] = [changes_text.property("text"), undo.property("visible")]
        autofill._status = {"setUpByHorizon": False}
        autofill.statusChanged.emit()
        report["steps"]["changes none"] = [changes_text.property("text"), undo.property("visible")]
        autofill._status = {"setUpByHorizon": True}
        autofill.statusChanged.emit()
        report["steps"]["changes autofill"] = [changes_text.property("text"), undo.property("visible")]
        autofill._status = real
        autofill.statusChanged.emit()
        # Scrolled: the band behind Notifications shows; at the top it doesn't.
        band = named("scrolledTopBand")[0]
        report["steps"]["band at rest"] = band.property("scrolled")
        ev("root.pageFlickable.contentY = 600", window)
        report["steps"]["band scrolled"] = band.property("scrolled")
        report["steps"]["band found"] = type(window.property("pageFlickable")).__name__ if window.property("pageFlickable") else ""
        ev("root.pageFlickable.contentY = 0", window)
        ev("stack.pop(null)", window)
        home = named("homePage")[0]
        ev('homeSearchField.text = "open my passwords"; askAssistant(homeSearchField.text)', home)
        after(1200)

    @step
    def assistant_answer():
        answer = ctx.contextProperty("assistant").property("answer")
        report["steps"]["assistant"] = {"intent": answer.get("intentId"), "page": answer.get("page")}
        shot("11-home-answer")
        ev('assistant.clear(); homeSearchField.text = ""', named("homePage")[0])
        after(500)

    @step
    def home_tiles():
        shot("12-home")
        vault.lock()
        # Look for the key and passwords anywhere Everstead writes.
        found = []
        secrets = [state["key"], " ".join(state["words"]), EVERYDAY, NEW_EVERYDAY, state["generated"]]
        for root in (DATA, SETTINGS):
            for folder, _dirs, files in os.walk(root):
                for name in files:
                    with open(os.path.join(folder, name), "rb") as handle:
                        data = handle.read()
                    for secret in secrets:
                        if secret.encode() in data:
                            found.append(name)
        report["steps"]["secrets on disk"] = found
        report["steps"]["modal windows at end"] = modal[:]
        guard.stop()
        report["steps"]["files"] = sorted(os.listdir(os.path.join(DATA, "everstead", "vault")))
        print("VAULT " + json.dumps(report, default=str), flush=True)
        app.quit()

    QTimer.singleShot(2500, run_steps)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
