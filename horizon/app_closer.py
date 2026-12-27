"""Close a frozen or stuck app from Home (0.6.29), like Windows' Task Manager
"End task".

1. An approval card names the app (and how many copies are running) and warns
   that unsaved work may be lost.
2. Approve: Everstead asks the app to close (SIGTERM), and waits about 5 s.
3. Still running? "Force close" is offered, which needs a second click (SIGKILL).
4. Everstead checks that it's gone, and says so.

Only the current user's processes for an app Everstead discovered are ever
touched (horizon/system/app_processes.py), never the desktop session, system
services, the root helper (it runs as root, so it's never the user's) or
Everstead itself. For those, the card explains instead. QML passes only a
desktop id from Everstead's own list, or the question to read; nothing typed is
run. All work runs off the GUI thread.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Property, QObject, QThreadPool, Qt, Signal, Slot

from horizon.actions.history import ActionHistory
from horizon.actions.registry import APP_CLOSE_ACTIONS, RISK_TEXT
from horizon.app_recovery import _Task, read_launcher
from horizon.assistant import close_words
from horizon.system import app_processes as ap


def _running_text(name: str) -> str:
    # No count (Dec 27, 0.6.30): processes aren't windows (Firefox with 3
    # windows showed "2 copies"), and Wayland doesn't let Everstead count windows.
    return f"{name} is running. Everstead will close all of {name}'s windows."


class AppCloseService(QObject):
    """The "Close an app" card's logic."""

    runningAppsChanged = Signal()
    cardChanged = Signal()
    historyChanged = Signal()

    _scanned = Signal(object)
    _cardUpdate = Signal(object)

    def __init__(
        self,
        applications=(),
        history: ActionHistory | None = None,
        scan: Callable[[], list] = ap.user_processes,
        ask: Callable[[list], list] = ap.ask_to_close,
        force: Callable[[list], list] = ap.force_close,
        still: Callable[[list], list] = ap.still_running,
        read_entry: Callable[[str], dict] = read_launcher,
        own_pid: int | None = None,
        notifier=None,
        pool: QThreadPool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = history or ActionHistory()
        self._scan, self._ask, self._force, self._still = scan, ask, force, still
        self._read_entry = read_entry
        self._own_pid = own_pid
        # Notification History gets every close and force close too (0.6.30).
        self._notifier = notifier
        self._pool = pool or QThreadPool.globalInstance()
        self._apps: dict[str, dict] = {}
        self._running: list[dict] = []
        self._card: dict = {}
        self._generation = 0
        self._left: list = []           # still running after "Close" (for Force close)
        self._scanned.connect(self._on_scanned, Qt.ConnectionType.QueuedConnection)
        self._cardUpdate.connect(self._on_card_update, Qt.ConnectionType.QueuedConnection)
        self.set_applications(applications)

    # ------------------------------------------------------------------
    # Apps
    # ------------------------------------------------------------------

    def set_applications(self, applications) -> None:
        """Use a new list of installed apps. Only these can be closed."""
        apps = {}
        for app in applications:
            installs = [i for i in app.get("installations", []) if i.get("source_file")]
            if not installs:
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

    def app_names(self) -> list[tuple[str, str]]:
        """(desktop id, name) of every installed app (Home's close rule reads this)."""
        return [(d, info["name"]) for d, info in list(self._apps.items())]

    def _identity(self, info: dict) -> ap.AppIdentity:
        entry = self._read_entry(info["sourceFile"])
        base = ap.identity_for(info["desktopId"], entry.get("exec", ""))
        return ap.AppIdentity(
            desktop_id=base.desktop_id, program=base.program, flatpak_id=base.flatpak_id,
            snap_name=base.snap_name, folder=base.folder, extra_ids=tuple(i for i in info["otherIds"] if i),
        )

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
        """Look (in the background) for installed apps running now, for the list."""
        apps = dict(self._apps)
        done = self._scanned

        def job() -> None:
            try:
                processes = self._scan()
                found = []
                for info in apps.values():
                    mine = ap.app_processes(self._identity(info), processes, self._own_pid)
                    if mine:
                        found.append({"desktopId": info["desktopId"], "name": info["name"],
                                      "iconUrl": info["iconUrl"]})
                found.sort(key=lambda item: item["name"].casefold())
            except Exception:
                found = []
            try:
                done.emit(found)
            except RuntimeError:
                pass

        self._pool.start(_Task(job))

    @Slot(str, result=bool)
    def openFromQuestion(self, question: str) -> bool:
        """Show the card for the app a question names ("close Firefox"). False when
        no app is named (Home then shows the list of running apps)."""
        request = close_words.parse(question)
        if request is None or request.vague:
            return False
        self._generation += 1
        self._left = []
        if request.protected:
            self._set_card(self._base({"name": request.name, "desktopId": "", "iconUrl": ""},
                                      state="protected", message=close_words.EXPLAIN[request.protected]))
            return True
        desktop_id = close_words.match_app(request.name, self.app_names(), exact=request.thing)
        if not desktop_id:
            shown = request.name[:40]
            self._set_card(self._base({"name": shown, "desktopId": "", "iconUrl": ""}, state="notRunning",
                                      message=f"Everstead couldn't find an app called “{shown}” running. "
                                              "Check the name, or choose from the apps running now."))
            return True
        if not self.open(desktop_id):
            self._set_card(self._base({"name": request.name[:40], "desktopId": "", "iconUrl": ""},
                                      state="notRunning",
                                      message=f"Everstead couldn't find an app called “{request.name[:40]}” running."))
        return True

    @Slot(str, result=bool)
    def open(self, desktop_id: str) -> bool:
        """Show the approval card for one installed app (it checks it's running first)."""
        info = self._apps.get(str(desktop_id))
        if info is None:
            return False
        self._generation += 1
        self._left = []
        generation = self._generation
        self._set_card(self._base(info, state="loading", message="Checking…"))
        update = self._cardUpdate.emit
        name = info["name"]

        def job() -> None:
            try:
                identity = self._identity(info)
                processes = self._scan()
                mine = ap.app_processes(identity, processes, self._own_pid)
                kept = ap.protected_matches(identity, processes, self._own_pid)
            except Exception:
                mine, kept = [], []
            if kept and not mine:
                update({"generation": generation, "state": "protected",
                        "message": f"Everstead won't close {name}: it's part of your desktop, or something "
                                   "important is running inside it. Restarting your computer will close it "
                                   "safely."})
            elif not mine:
                update({"generation": generation, "state": "notRunning",
                        "message": f"{name} isn't running, so there's nothing to close."})
            else:
                update({"generation": generation, "state": "confirm",
                        "message": _running_text(name),
                        "warning": f"Anything you haven't saved in {name} may be lost."})

        self._pool.start(_Task(job))
        return True

    @Slot()
    def approve(self) -> None:
        """Approve on the card: ask the app to close, then wait about 5 seconds."""
        info = self._current()
        if info is None or self._card.get("state") != "confirm":
            return
        generation = self._generation
        name = info["name"]
        self._update(state="closing", message=f"Asking {name} to close…")
        update = self._cardUpdate.emit

        def job() -> None:
            try:
                processes = self._scan()
                targets = ap.app_processes(self._identity(info), processes, self._own_pid)
                left = self._ask(targets) if targets else []
            except Exception:
                left = None
            if left is None:
                message = f"Something went wrong, so {name} may not have closed."
                self._record("close_app", "failed", message, name)
                update({"generation": generation, "state": "done", "ok": False, "message": message})
            elif left:
                update({"generation": generation, "state": "stillRunning", "left": left,
                        "message": f"{name} is still running. It may be frozen.",
                        "warning": f"Force close stops {name} straight away. Anything you haven't saved "
                                   "will be lost."})
            else:
                message = f"{name} is closed."
                self._record("close_app", "done", message, name)
                update({"generation": generation, "state": "done", "ok": True, "message": message})

        self._pool.start(_Task(job))

    @Slot()
    def forceClose(self) -> None:
        """The second, explicit click: force what's still running to close."""
        info = self._current()
        if info is None or self._card.get("state") != "stillRunning":
            return
        generation = self._generation
        name = info["name"]
        left = list(self._left)
        self._update(state="forcing", message=f"Forcing {name} to close…")
        update = self._cardUpdate.emit

        def job() -> None:
            try:
                # Only what was still running, and still protected-checked now.
                processes = self._scan()
                allowed = {p.pid for p in ap.app_processes(self._identity(info), processes, self._own_pid)}
                targets = [p for p in self._still(left) if p.pid in allowed]
                remaining = self._force(targets) if targets else []
            except Exception:
                remaining = None
            if remaining is None:
                message = f"Something went wrong, so {name} may still be running."
                ok = False
            elif remaining:
                message = f"Everstead couldn't close {name}. Restarting your computer will close it."
                ok = False
            else:
                message = f"{name} was forced to close."
                ok = True
            self._record("force_close_app", "done" if ok else "failed", message, name)
            update({"generation": generation, "state": "done", "ok": ok, "message": message})

        self._pool.start(_Task(job))

    @Slot()
    def close(self) -> None:
        """Cancel / close the card. Nothing is closed unless it was approved."""
        if self._card.get("state") in ("confirm", "stillRunning"):
            action = "close_app" if self._card.get("state") == "confirm" else "force_close_app"
            self._record(action, "cancelled", "You cancelled. Nothing was closed.", self._card.get("name", ""))
        self._generation += 1
        self._left = []
        self._set_card({})

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _base(self, info: dict, **extra) -> dict:
        close = APP_CLOSE_ACTIONS["close_app"]
        force = APP_CLOSE_ACTIONS["force_close_app"]
        card = {
            "desktopId": info["desktopId"], "name": info["name"], "iconUrl": info.get("iconUrl", ""),
            "state": "", "ok": False, "message": "", "warning": "",
            "closeTitle": f"Close {info['name']}", "closeText": close.what_it_does,
            "closeRisk": RISK_TEXT[close.risk], "closeOperation": close.operation,
            "forceTitle": f"Force close {info['name']}", "forceText": force.what_it_does,
            "forceRisk": RISK_TEXT[force.risk], "forceOperation": force.operation,
        }
        card.update(extra)
        return card

    def _current(self) -> dict | None:
        return self._apps.get(self._card.get("desktopId", "")) if self._card else None

    def _record(self, action_id: str, result: str, message: str, name: str = "") -> None:
        action = APP_CLOSE_ACTIONS[action_id]
        try:
            self._history.record(action_id, f"{action.title}: {name}" if name else action.title, result, message)
        except Exception:
            return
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
        if "left" in changes:
            self._left = list(changes.pop("left"))
        self._update(**changes)
        if changes.get("state") == "done" and self._notifier is not None:
            try:
                self._notifier.show(changes.get("message", ""), "success" if changes.get("ok") else "error")
            except Exception:
                pass
