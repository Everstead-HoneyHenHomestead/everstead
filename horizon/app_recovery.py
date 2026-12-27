# SPDX-License-Identifier: GPL-3.0-or-later
"""Application recovery: help when an app is running but its window won't appear.

The card offers "Restore existing window" first, then "Force close and
restart", which needs a second, explicit click because unsaved work may be
lost. Nothing is ever closed without that click. Only the current user's
processes for the chosen app are touched (see horizon/system/app_processes.py),
never the desktop session, Everstead or a Claude session.

Wayland note: apps can't see each other's windows there, so Everstead can't tell
whether a window came back. After trying, it asks the user instead.

QML passes only a desktop id that Everstead discovered itself; nothing typed is
ever run.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import (
    Property, QObject, QRunnable, QThreadPool, Qt, QTimer, Signal, Slot,
)

from horizon.actions.history import ActionHistory
from horizon.actions.registry import APP_RECOVERY_ACTIONS, RISK_TEXT
from horizon.system import app_processes as ap
from horizon.system.wayland_activation import TOKEN_PATTERN

RESTORE_WAIT_MS = 10_000
GDBUS_TIMEOUT = 5


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:
        self._job()


def read_launcher(source_file: str) -> dict:
    """Exec and DBusActivatable from a launcher's [Desktop Entry] (read, never run)."""
    found = {"exec": "", "dbus": False}
    try:
        lines = Path(source_file).read_text(errors="replace").splitlines()
    except OSError:
        return found
    in_entry = False
    for line in lines:
        line = line.strip()
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key == "Exec" and not found["exec"]:
            found["exec"] = value
        elif key == "DBusActivatable":
            found["dbus"] = value.lower() == "true"
    return found


def dbus_path(app_id: str) -> str:
    """org.gnome.TextEditor -> /org/gnome/TextEditor (the D-Bus Application rule)."""
    return "/" + app_id.replace(".", "/").replace("-", "_")


def clean_token(token: str) -> str:
    """An activation token as the compositor makes them, or "" (never anything else)."""
    token = str(token or "")
    return token if TOKEN_PATTERN.match(token) else ""


def platform_data(token: str) -> str:
    """The platform-data argument of org.freedesktop.Application.Activate (GVariant text)."""
    token = clean_token(token)
    if not token:
        return "{}"
    return f"{{'activation-token': <'{token}'>, 'desktop-startup-id': <'{token}'>}}"


def _gdbus(gdbus: str, args: list[str], run) -> subprocess.CompletedProcess | None:
    try:
        return run([gdbus, "call", "--session", *args],
                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                   timeout=GDBUS_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def dbus_activate(app_id: str, token: str = "", activatable: bool = False,
                  which=shutil.which, run=subprocess.run) -> bool:
    """Ask the app to show its window through org.freedesktop.Application.Activate.

    Used when the launcher says DBusActivatable, or when the running app already
    owns its own name on the session bus (GNOME apps usually do, even when their
    launcher doesn't say so). The token lets the compositor raise the window.
    False if it can't, so the caller falls back to the launcher.
    """
    gdbus = which("gdbus")
    if not gdbus or not re.match(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*)+$", app_id):
        return False
    if not activatable:
        owner = _gdbus(gdbus, ["--dest", "org.freedesktop.DBus", "--object-path",
                               "/org/freedesktop/DBus", "--method",
                               "org.freedesktop.DBus.NameHasOwner", app_id], run)
        if owner is None or owner.returncode != 0 or "true" not in owner.stdout:
            return False
    result = _gdbus(gdbus, ["--dest", app_id, "--object-path", dbus_path(app_id), "--method",
                            "org.freedesktop.Application.Activate", platform_data(token)], run)
    return result is not None and result.returncode == 0


def launch_with_token(source_file: str, token: str, which=shutil.which,
                      popen=subprocess.Popen) -> bool:
    """Start the app from its own launcher file, handing it the activation token.

    `gio launch` is used rather than gtk-launch: gtk-launch makes its own token,
    which has no click behind it, so GNOME would only say "… is ready" instead
    of raising the window. False if it couldn't start.
    """
    gio = which("gio")
    token = clean_token(token)
    if not gio or not token or not source_file:
        return False
    env = dict(os.environ, XDG_ACTIVATION_TOKEN=token, DESKTOP_STARTUP_ID=token)
    try:
        popen([gio, "launch", source_file], stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              start_new_session=True, env=env)
    except OSError:
        return False
    return True


class AppRecoveryService(QObject):
    """The Application recovery card's logic. Work runs off the GUI thread."""

    runningAppsChanged = Signal()
    cardChanged = Signal()
    # An entry was added to the action history (so the History list can reload).
    historyChanged = Signal()

    _scanned = Signal(object)
    _cardUpdate = Signal(object)

    def __init__(
        self,
        applications=(),
        launch: Callable[[str], str] | None = None,
        history: ActionHistory | None = None,
        scan: Callable[[], list] = ap.user_processes,
        stop: Callable[[list], tuple] = ap.stop_processes,
        activate: Callable[[str, str, bool], bool] = dbus_activate,
        launch_token: Callable[[str, str], bool] = launch_with_token,
        token_source: Callable[[], str] = lambda: "",
        read_entry: Callable[[str], dict] = read_launcher,
        running_for: Callable[[object], float] = ap.running_seconds,
        pool: QThreadPool | None = None,
        restore_wait_ms: int = RESTORE_WAIT_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._launch = launch or (lambda desktop_id: "")
        self._history = history or ActionHistory()
        self._scan = scan
        self._stop = stop
        self._activate = activate
        self._launch_token = launch_token
        self._token_source = token_source
        # (card generation, history entry, message start) waiting for the user's answer.
        self._pending = None
        self._read_entry = read_entry
        self._running_for = running_for
        self._pool = pool or QThreadPool.globalInstance()
        self._running: list[dict] = []
        self._card: dict = {}
        self._generation = 0
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(restore_wait_ms)
        self._wait.timeout.connect(self._restore_wait_over)
        self._scanned.connect(self._on_scanned, Qt.ConnectionType.QueuedConnection)
        self._cardUpdate.connect(self._on_card_update, Qt.ConnectionType.QueuedConnection)
        self.set_applications(applications)

    # ------------------------------------------------------------------
    # Apps
    # ------------------------------------------------------------------

    def set_applications(self, applications) -> None:
        """Use a new list of installed apps. Only these can be recovered."""
        apps = {}
        for app in applications:
            installs = [i for i in app.get("installations", []) if i.get("source_file")]
            if not installs or app.get("steam"):
                continue
            desktop_id = installs[0].get("desktop_id", "")
            if desktop_id:
                apps[desktop_id] = {
                    "desktopId": desktop_id,
                    "name": app.get("name", desktop_id),
                    "iconUrl": app.get("icon_url", "") or "",
                    "sourceFile": installs[0]["source_file"],
                    "otherIds": tuple(i.get("desktop_id", "") for i in installs[1:]),
                }
        self._apps = apps

    def _identity(self, info: dict) -> tuple[ap.AppIdentity, dict]:
        entry = self._read_entry(info["sourceFile"])
        base = ap.identity_for(info["desktopId"], entry.get("exec", ""))
        identity = ap.AppIdentity(
            desktop_id=base.desktop_id, program=base.program, flatpak_id=base.flatpak_id,
            snap_name=base.snap_name, folder=base.folder, extra_ids=tuple(i for i in info["otherIds"] if i),
        )
        return identity, entry

    @Slot(str, result=str)
    def findInQuestion(self, question: str) -> str:
        """The desktop id of an installed app the question names, or ""."""
        words = " " + " ".join("".join(c if c.isalnum() else " " for c in question.lower()).split()) + " "
        best = ""
        for desktop_id, info in self._apps.items():
            name = " ".join("".join(c if c.isalnum() else " " for c in info["name"].lower()).split())
            if len(name) >= 3 and f" {name} " in words and len(name) > len(best and self._apps[best]["name"]):
                best = desktop_id
        return best

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def _get_running(self) -> list:
        return self._running

    runningApps = Property("QVariant", _get_running, notify=runningAppsChanged)

    def _get_card(self) -> dict:
        return self._card

    card = Property("QVariant", _get_card, notify=cardChanged)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def refreshRunning(self) -> None:
        """Look (in the background) for installed apps that are running now."""
        apps = dict(self._apps)
        scan, done = self._scan, self._scanned

        def job() -> None:
            try:
                processes = scan()
                found = []
                for info in apps.values():
                    identity, _entry = self._identity(info)
                    if ap.app_processes(identity, processes) or ap.protected_matches(identity, processes):
                        found.append({k: info[k] for k in ("desktopId", "name", "iconUrl")})
                found.sort(key=lambda item: item["name"].casefold())
            except Exception:
                found = []
            try:
                done.emit(found)
            except RuntimeError:
                pass

        self._pool.start(_Task(job))

    @Slot(str, result=bool)
    def open(self, desktop_id: str) -> bool:
        """Show the card for one installed app. False if Everstead doesn't know it."""
        info = self._apps.get(str(desktop_id))
        if info is None:
            return False
        self._wait.stop()
        self._generation += 1
        self._set_card(self._base_card(info, state="loading", message="Checking…"))
        self._look(info, self._generation)
        return True

    @Slot()
    def close(self) -> None:
        """Close the card. If force close was waiting for permission, nothing was closed."""
        # Only a Force close the user asked for counts as cancelled. The warning
        # offered after "No, still nothing" was never asked for.
        if self._card.get("state") == "confirmForce" and self._card.get("forceAsked"):
            self._record("force_restart_app", "cancelled", "You cancelled. Nothing was closed.")
        # Leaving the card is not an answer: a Restore waiting for one stays "No answer".
        self._pending = None
        self._wait.stop()
        self._generation += 1
        self._set_card({})

    @Slot()
    def restore(self) -> None:
        """Try to bring the app's existing window back. Never closes anything."""
        info = self._current_info()
        if info is None or self._card.get("state") not in ("choose",):
            return
        generation = self._generation
        running = self._card.get("running", False)
        name = info["name"]
        # Right after the click: only then will the compositor let the app come forward.
        token = self._get_token()
        self._update(state="restoring", message=f"Trying to bring {name} back…")
        update = self._cardUpdate.emit

        def job() -> None:
            try:
                how, problem = self._bring_forward(info, token, running)
            except Exception:
                how, problem = "", ""
            if not how:
                message = f"Everstead couldn't open {name}. {problem}".strip()
                self._record("restore_app_window", "failed", message, name)
                update({"generation": generation, "state": "done", "ok": False,
                        "message": message})
                return
            # Recorded straight away; the user's answer updates it later.
            base = f"Asked {name} to show its window."
            entry = self._record("restore_app_window", "done",
                                 f"{base} No answer about whether it came back.", name)
            self._pending = (generation, entry, base)
            update({"generation": generation, "state": "waiting", "how": how,
                    "hint": self._ready_hint(name),
                    "message": f"Look for {name}'s window. It can take a few seconds."})

        self._pool.start(_Task(job))

    @Slot(bool)
    def answerWindowBack(self, back: bool) -> None:
        """The user says whether the window appeared (Wayland can't tell Everstead)."""
        info = self._current_info()
        if info is None or self._card.get("state") not in ("waiting", "check"):
            return
        self._wait.stop()
        name = info["name"]
        pending, self._pending = self._pending, None
        if pending and pending[0] == self._generation and pending[1] is not None:
            _generation, entry, base = pending
            if back:
                self._history.update(entry, "done", f"{base} You said it came back.")
            else:
                self._history.update(entry, "failed", f"{base} You said nothing appeared.")
            self._history_changed()
        if back:
            self._update(state="done", ok=True, message=f"Good, {name} is back.")
            return
        if self._card.get("running") or self._card.get("restarted"):
            self._update(state="confirmForce", lead=f"{name}'s window didn't come back.",
                         message=self._force_warning(name))
        else:
            self._update(state="done", ok=False,
                         message=f"{name} didn't open. Try restarting your computer, then open it again.")

    @Slot()
    def askForceClose(self) -> None:
        """First click on "Force close and restart": show the warning. Nothing closes yet."""
        info = self._current_info()
        if info is None or not self._card.get("running") or self._card.get("state") != "choose":
            return
        self._update(state="confirmForce", lead="", forceAsked=True,
                     message=self._force_warning(info["name"]))

    @Slot()
    def forceClose(self) -> None:
        """Second, explicit click: close the app (politely first) and start it again."""
        info = self._current_info()
        if info is None or self._card.get("state") != "confirmForce":
            return
        generation = self._generation
        name = info["name"]
        token = self._get_token()
        self._update(state="forcing", message=f"Closing {name}…")
        update = self._cardUpdate.emit

        def job() -> None:
            try:
                identity, _entry = self._identity(info)
                processes = self._scan()
                if ap.protected_matches(identity, processes):
                    message = (f"Everstead won't close {name}: it's part of your desktop, or "
                               "something important is running inside it. Restarting your "
                               "computer will close it safely.")
                    self._record("force_restart_app", "failed", message, name)
                    update({"generation": generation, "state": "done", "ok": False,
                            "message": message})
                    return
                targets = ap.app_processes(identity, processes)
                polite, forced, left = self._stop(targets) if targets else (0, 0, 0)
                if left:
                    message = (f"Everstead couldn't close {name}. Restarting your computer "
                               "will close it.")
                    self._record("force_restart_app", "failed", message, name)
                    update({"generation": generation, "state": "done", "ok": False,
                            "message": message})
                    return
                update({"generation": generation, "state": "forcing",
                        "message": f"Starting {name} again…"})
                closed = (f"{name} was closed" if not forced
                          else f"{name} had to be forced to close")
                if not targets:
                    closed = f"{name} had already closed"
                how, _problem = self._bring_forward(info, token, running=False)
                if not how:
                    message = f"{closed}, but Everstead couldn't start it again. Open it from Applications."
                    self._record("force_restart_app", "failed", message, name)
                    update({"generation": generation, "state": "done", "ok": False,
                            "message": message})
                    return
                base = f"{closed} and was started again."
                entry = self._record("force_restart_app", "done",
                                     f"{base} No answer about whether its window appeared.", name)
                self._pending = (generation, entry, base)
                update({"generation": generation, "state": "waiting", "restarted": True,
                        "running": True, "lead": f"{closed} and is starting again.",
                        "how": how, "hint": self._ready_hint(name),
                        "message": f"Look for {name}'s window. It can take a few seconds."})
            except Exception:
                update({"generation": generation, "state": "done", "ok": False,
                        "message": f"Something went wrong, so {name} may not have closed."})

        self._pool.start(_Task(job))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    # What "Show details" says about how Everstead asked the app (for experts and
    # for working out why a window didn't come forward).
    HOW_TEXT = {
        "dbus": "Asked over D-Bus (Activate), with a click token",
        "dbus-no-token": "Asked over D-Bus (Activate), without a click token",
        "launch-token": "Started its launcher (gio launch) with a click token",
        "launch": "Started its launcher (gtk-launch) without a click token",
    }

    @staticmethod
    def _ready_hint(name: str) -> str:
        return (f"If a notice says “{name} is ready” at the top of the screen, "
                "click it to bring the window forward.")

    @staticmethod
    def _force_warning(name: str) -> str:
        return (f"Anything you haven't saved in {name} may be lost. Everstead asks {name} "
                "to close first, and only forces it if it doesn't close within 5 seconds. "
                "Then it starts again.")

    def _base_card(self, info: dict, **extra) -> dict:
        restore = APP_RECOVERY_ACTIONS["restore_app_window"]
        force = APP_RECOVERY_ACTIONS["force_restart_app"]
        card = {
            "desktopId": info["desktopId"], "name": info["name"], "iconUrl": info["iconUrl"],
            "state": "", "running": False, "restarted": False, "ok": False,
            "lead": "", "message": "", "hint": "", "details": [], "forceAsked": False,
            "restoreTitle": restore.title, "restoreText": restore.what_it_does,
            "restoreOperation": restore.operation,
            "forceTitle": force.title, "forceText": force.what_it_does,
            "forceOperation": force.operation, "forceRisk": RISK_TEXT[force.risk],
        }
        card.update(extra)
        return card

    def _current_info(self) -> dict | None:
        return self._apps.get(self._card.get("desktopId", "")) if self._card else None

    def _look(self, info: dict, generation: int) -> None:
        update = self._cardUpdate.emit
        name = info["name"]

        def job() -> None:
            try:
                identity, _entry = self._identity(info)
                processes = self._scan()
                mine = ap.app_processes(identity, processes)
                kept = ap.protected_matches(identity, processes)
                details = [
                    f"Process {p.pid} ({p.name}), running for "
                    f"{ap.describe_duration(self._running_for(p))}"
                    for p in (mine + kept)[:12]
                ]
            except Exception:
                mine, kept, details = [], [], []
            running = bool(mine or kept)
            if running:
                message = f"{name} appears to be running, but its existing window isn't responding."
            else:
                message = f"{name} isn't running at the moment. Everstead can open it for you."
            update({"generation": generation, "state": "choose", "running": running,
                    "message": message, "details": details})

        self._pool.start(_Task(job))

    def _get_token(self) -> str:
        try:
            return clean_token(self._token_source())
        except Exception:
            return ""

    def _bring_forward(self, info: dict, token: str, running: bool) -> tuple[str, str]:
        """Ask the app to show its window. Returns (how, problem): how is "" if it failed.

        1. A running app that answers on D-Bus: Activate, with the token.
        2. With a token: its own launcher through `gio launch`, token in the environment.
        3. Otherwise the usual launch (gtk-launch), as before.
        """
        identity, entry = self._identity(info)
        if running and self._activate(identity.desktop_id, token, bool(entry.get("dbus"))):
            return ("dbus" if token else "dbus-no-token"), ""
        if token and self._launch_token(info["sourceFile"], token):
            return "launch-token", ""
        message = self._launch(info["desktopId"]) or ""
        if not message or message.startswith("Opening "):
            return "launch", ""
        return "", message

    def _record(self, action_id: str, result: str, message: str, name: str = ""):
        action = APP_RECOVERY_ACTIONS[action_id]
        name = name or self._card.get("name", "")
        entry = self._history.record(action_id, f"{action.title}: {name}" if name else action.title,
                                     result, message)
        self._history_changed()
        return entry

    def _history_changed(self) -> None:
        try:
            self.historyChanged.emit()
        except RuntimeError:
            pass

    def _set_card(self, card: dict) -> None:
        self._card = card
        self.cardChanged.emit()

    def _update(self, **changes) -> None:
        card = dict(self._card)
        card.update(changes)
        self._set_card(card)

    @Slot(object)
    def _on_scanned(self, found: list) -> None:
        self._running = list(found)
        self.runningAppsChanged.emit()

    @Slot(object)
    def _on_card_update(self, changes: dict) -> None:
        changes = dict(changes)
        if changes.pop("generation", None) != self._generation or not self._card:
            return            # the card was closed or another app chosen meanwhile
        how = self.HOW_TEXT.get(changes.get("how", ""))
        if how:
            details = [d for d in self._card.get("details", []) if not d.startswith(("Asked over", "Started its"))]
            changes["details"] = details + [how]
        self._update(**changes)
        if changes.get("state") == "waiting":
            self._wait.start()

    @Slot()
    def _restore_wait_over(self) -> None:
        if self._card.get("state") == "waiting":
            name = self._card.get("name", "the app")
            self._update(state="check", message=f"Did {name}'s window appear?")
