# SPDX-License-Identifier: GPL-3.0-or-later
"""Install apps for QML: search, details, Flathub install and uninstall
(step I1), apt install and uninstall through PackageKit and "Install
missing tools" (step I2), all in the background so the window never freezes.

Nothing here touches the internet on its own:
- searching reads the catalogs already on the PC;
- `checkAccess` (an app's permissions), `prepareInstall`, `install` and
  `refreshCatalogs` do, and only when the user presses the button that
  says so.

QML only passes back app ids and desktop ids it was given, plus one-time
tokens for approved plans; anything else is refused.
"""

from __future__ import annotations

import secrets
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Signal, Slot

from horizon import apt_apps as apt
from horizon import install_apps as ia
from horizon.actions.history import ActionHistory
from horizon.actions.setup import (
    HELPER_READY, HELPER_TEXT, TIMESHIFT_READY, TIMESHIFT_TEXT, install_command, read_setup_state,
)
from horizon.system import debian_packages as dp
from horizon.system import missing_tools as mt
from horizon.system import packagekit as pk
from horizon.system import polkit
from horizon.system import software as sw


def make_restore_point(report: Callable[[str], None]) -> tuple[bool, bool, str]:
    """A Timeshift restore point through the root helper: (made, cancelled, message)."""
    from horizon.actions.runner import run_admin_via_helper
    outcome, _ = run_admin_via_helper("create_restore_point", report)
    return outcome.status == "done", outcome.status == "cancelled", outcome.message


def trash_folders(paths: list[str]) -> tuple[list[str], list[str]]:
    """Move the user's own settings folders to the Trash (inside the home folder only)."""
    from horizon import file_operations
    done, problems = file_operations.trash(paths, [Path.home()])
    return [str(p) for p in done], problems


CHECKING_TEXT = "Checking everything is still the same…"
PASSWORD_TEXT = "Waiting for your password…"
RESTORE_TEXT = "Making a restore point… This can take a minute."


class _Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self._work = work

    def run(self):
        self._work()


class SoftwareService(QObject):
    """Search, details, install and uninstall. See the module docstring."""

    resultsChanged = Signal()
    busyChanged = Signal()
    progressChanged = Signal()
    detailsReady = Signal("QVariant", arguments=["details"])
    accessReady = Signal("QVariant", arguments=["access"])
    installReady = Signal("QVariant", arguments=["card"])
    installFinished = Signal("QVariant", arguments=["result"])
    uninstallReady = Signal("QVariant", arguments=["card"])
    # The quick "can it be uninstalled?" answer for menus: {"desktopId", "ok", "reason"}.
    uninstallChecked = Signal("QVariant", arguments=["answer"])
    uninstallFinished = Signal("QVariant", arguments=["result"])
    refreshFinished = Signal("QVariant", arguments=["result"])
    # "Install missing tools": the card, then the result ({"package", "ok", "message"}).
    toolInstallReady = Signal("QVariant", arguments=["card"])
    toolInstallFinished = Signal("QVariant", arguments=["result"])
    # After an install or uninstall: the installed apps changed.
    appsChanged = Signal()

    # From worker threads; Qt delivers them on the GUI thread.
    _searched = Signal(int, "QVariant", str)
    _progress = Signal(int, str)
    _idle = Signal()
    _cancelable = Signal(bool)

    def __init__(self, tools: sw.Tools | None = None, applications=(),
                 history: ActionHistory | None = None, pool: QThreadPool | None = None,
                 popen: Callable[..., subprocess.Popen] = subprocess.Popen,
                 snapd_remove=sw.snapd_remove, kit: pk.PackageKit | None = None,
                 package_facts: Callable[..., dict] = dp.read_status,
                 protection: dp.Protection | None = None,
                 setup_state: Callable[[], Any] = read_setup_state,
                 restore_point: Callable[..., tuple[bool, bool, str]] = make_restore_point,
                 trash: Callable[[list[str]], tuple[list[str], list[str]]] = trash_folders,
                 home: Path | None = None, os_release: dict | None = None,
                 installed_debs: Callable[..., set] | None = None,
                 can_act: Callable[[str], str] = polkit.can_act, parent=None):
        super().__init__(parent)
        self._tools = tools or sw.Tools()
        self._pool = pool or QThreadPool.globalInstance()
        self._history = history or ActionHistory()
        self._popen = popen
        self._snapd_remove = snapd_remove
        self._kit = kit or pk.PackageKit()
        self._package_facts = package_facts
        self._os_release = os_release if os_release is not None else dp.read_os_release()
        self._protection = protection or dp.protection_for(self._os_release)
        self._setup_state = setup_state
        self._restore_point = restore_point
        self._trash = trash
        self._home = Path(home) if home else Path.home()
        self._installed_debs = installed_debs
        self._can_act = can_act
        self._uninstall_authorize: dict[str, str] = {}    # token -> polkit's answer (Flatpak)
        self._apt_plans: dict[str, tuple[apt.AptInstallPlan, dict]] = {}
        self._apt_remove_plans: dict[str, apt.AptRemovePlan] = {}
        self._can_cancel = False
        self._apt_running = False
        self._activity = ""                                # e.g. "Uninstalling Photoflare"
        self._uninstall_answers: dict[str, dict] = {}     # desktop id -> answer (until apps change)
        self._lock = threading.Lock()
        self._applications = list(applications)
        self._results: list[dict] = []
        self._message = ""
        self._searching = False
        self._working = False
        self._progress_value = -1
        self._progress_text = ""
        self._generation = 0
        self._apps: dict[str, ia.App] = {}          # from the last searches, by id
        self._catalog: dict[str, Any] | None = None   # remotes, Flathub's apps, installed
        self._access: dict[str, dict] = {}          # app id -> permissions read (this session)
        self._install_plans: dict[str, ia.InstallPlan] = {}
        self._uninstall_plans: dict[str, ia.UninstallPlan] = {}
        self._process: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self._searched.connect(self._on_searched)
        self._progress.connect(self._on_progress)
        self._idle.connect(self._on_idle)
        self._cancelable.connect(self._on_cancelable)

    # -- properties ---------------------------------------------------

    def _get_results(self):
        return self._results

    results = Property("QVariantList", _get_results, notify=resultsChanged)

    def _get_message(self):
        return self._message

    message = Property(str, _get_message, notify=resultsChanged)

    def _get_missing_package(self):
        for tool, package in sw.MISSING_PACKAGE.items():
            if self._message.startswith(sw.MISSING.get(tool, "\0")):
                return package
        return ""

    # When the message is "needs the free … package": that package ("Install it").
    missingPackage = Property(str, _get_missing_package, notify=resultsChanged)

    def _get_searching(self):
        return self._searching

    searching = Property(bool, _get_searching, notify=busyChanged)

    def _get_working(self):
        return self._working

    # True while installing, uninstalling or refreshing the catalogs.
    working = Property(bool, _get_working, notify=busyChanged)

    def _get_progress(self):
        return self._progress_value

    # 0..100 while installing; -1 when not known.
    progress = Property(int, _get_progress, notify=progressChanged)

    def _get_progress_text(self):
        return self._progress_text

    progressText = Property(str, _get_progress_text, notify=progressChanged)

    def _get_activity(self):
        return self._activity

    # What's being changed right now, for the progress banner on every page.
    activity = Property(str, _get_activity, notify=progressChanged)

    def _begin(self, title: str) -> None:
        """A software change starts (on the GUI thread, from a slot)."""
        self._activity = title
        self.progressChanged.emit()

    def _get_can_cancel(self):
        return self._can_cancel

    # While installing: can it still be stopped? (apt: only before the changes start.)
    canCancel = Property(bool, _get_can_cancel, notify=progressChanged)

    def _on_cancelable(self, value: bool) -> None:
        self._can_cancel = value
        self.progressChanged.emit()

    def _on_progress(self, value: int, text: str) -> None:
        self._progress_value = value
        self._progress_text = text
        self.progressChanged.emit()

    def _on_idle(self) -> None:
        self._working = False
        self._can_cancel = False
        self.busyChanged.emit()
        self.progressChanged.emit()

    def set_applications(self, applications) -> None:
        self._applications = list(applications)
        with self._lock:
            self._uninstall_answers.clear()

    def _start(self, work) -> None:
        self._pool.start(_Job(work))

    # -- what's on the PC ---------------------------------------------

    def _load_catalog(self, fresh: bool = False) -> dict[str, Any]:
        """Remotes, Flathub's apps and installed Flatpaks (all local, no internet)."""
        with self._lock:
            if self._catalog is not None and not fresh:
                return self._catalog
        remotes = sw.remotes(self._tools)
        flathub_ids: dict[str, str] = {}
        folders = []
        arch = sw.default_arch(self._tools) if remotes else "x86_64"
        for remote in remotes:
            if remote.flathub:
                for app_id, size in sw.remote_apps(self._tools, remote).items():
                    flathub_ids.setdefault(app_id, size)
                folders.append(sw.appstream_folder(remote, arch))
        catalog = {
            "remotes": remotes,
            "flathub": flathub_ids,
            "folders": folders,
            "installed": sw.installed_flatpaks(self._tools),
        }
        with self._lock:
            self._catalog = catalog
        return catalog

    def _desktop_ids(self) -> set[str]:
        return {installation.get("desktop_id", "")
                for app in self._applications for installation in app.get("installations", [])}

    # -- search (local only) ------------------------------------------

    @Slot(str)
    def search(self, text: str) -> None:
        """Search the catalogs on this PC. Nothing is sent anywhere."""
        with self._lock:
            self._generation += 1
            generation = self._generation
        self._searching = True
        self.busyChanged.emit()

        def work():
            try:
                apps, message = self._search(text)
            except Exception:
                apps, message = [], "Everstead couldn't search for apps."
            self._searched.emit(generation, apps, message)

        self._start(work)

    def _search(self, text: str) -> tuple[list[ia.App], str]:
        try:
            argv = sw.search_argv(self._tools, text)
        except sw.ToolError as error:
            return [], str(error)
        if argv is None:
            return [], ""
        try:
            entries = sw.parse_search(self._tools.output(argv, sw.QUICK, ok_codes=(0, 1, 4)))
        except sw.ToolError as error:
            return [], "Everstead couldn't search for apps. " + str(error)
        ids: list[str] = []
        for entry in entries:
            if entry.kind in ia.APP_KINDS and entry.id not in ids:
                ids.append(entry.id)
        components: dict[str, list[sw.Component]] = {}
        for app_id in ids[: ia.MAX_RESULTS]:
            components[app_id] = self._dump(app_id)
        apps = ia.rank(self._merge(entries, components), text)
        if not apps:
            return [], f"No apps found for “{text.strip()}”. Try other words, such as “photo editor”."
        return apps, ""

    def _dump(self, app_id: str) -> list[sw.Component]:
        """The catalogs' full entries for one app id ([] if none)."""
        try:
            return sw.parse_dump(self._tools.output(sw.dump_argv(self._tools, app_id), sw.QUICK))
        except sw.ToolError:
            return []

    def _merge(self, entries, components) -> list[ia.App]:
        catalog = self._load_catalog()
        packages = sw.installed_packages([e.package for e in entries if e.package], self._installed_debs)

        def icon_for(name: str, origin: str) -> str:
            return sw.icon_file(name, origin, catalog["folders"])

        return ia.merge(entries, components, catalog["flathub"], catalog["installed"],
                        packages, self._desktop_ids(), icon_for)

    def _remember(self, apps) -> None:
        for app in apps:
            for alias in {app.id, *app.aliases}:
                self._apps[alias] = app

    @Slot(str, str)
    def findInstalled(self, desktop_id: str, name: str) -> None:
        """Find an installed app (from Applications) in the catalogs on this
        computer, for its details page. No internet. Answers with
        detailsReady {"ok", "id"} or {"ok": False, "message"}."""
        base = ia.same_app_key(desktop_id or "")

        def work():
            found = None
            try:
                ids = [base, base + ".desktop"] if base else []
                components = {i: self._dump(i) for i in ids if sw.APP_ID.match(i)}
                entries = [sw.Entry(id=c.id, kind=c.kind, origin=c.origin, name=c.name, summary=c.summary,
                                    package=c.package, bundle=c.bundle, icon=c.icon, homepage=c.homepage,
                                    developer=c.developer)
                           for found_components in components.values() for c in found_components]
                apps = self._merge(entries, {c.id: [c] for cs in components.values() for c in cs})
                found = apps[0] if apps else None
            except Exception:
                found = None
            if found is None:
                self.detailsReady.emit({"ok": False, "desktopId": desktop_id, "message":
                    f"{name or 'This app'} isn't in the app catalog on your computer, so there's no more "
                    "to show. You can still open or uninstall it here."})
                return
            with self._lock:
                self._remember([found])
            self.detailsReady.emit({"ok": True, "desktopId": desktop_id, "id": found.id})

        self._start(work)

    def _on_searched(self, generation: int, apps, message: str) -> None:
        if generation != self._generation:
            return                              # an older search; a newer one is running
        self._searching = False
        self.busyChanged.emit()
        self._remember(apps)
        self._results = ia.as_results(apps)
        self._message = message
        self.resultsChanged.emit()

    # -- details ------------------------------------------------------

    @Slot(str, result=str)
    def resultIdFor(self, app_id: str) -> str:
        """The id of the app in the last search's results that is ``app_id``
        (or was known as it, e.g. the old "….desktop" form), or "" if the
        search didn't find it."""
        wanted = str(app_id or "").lower().removesuffix(".desktop")
        if not wanted:
            return ""
        for result in self._results:
            app = self._apps.get(result["id"])
            names = [result["id"]] + (list(app.aliases) if app is not None else [])
            if any(name.lower().removesuffix(".desktop") == wanted for name in names):
                return result["id"]
        return ""


    @Slot(str, result="QVariant")
    def details(self, app_id: str):
        """Everything known about an app from the last search (no internet)."""
        app = self._apps.get(app_id)
        if app is None:
            return {}
        result = ia.as_result(app)
        access = self._access.get(app_id)
        result["access"] = access or {}
        return result

    @Slot(str)
    def checkAccess(self, app_id: str) -> None:
        """What a Flatpak can access. Installed: read on the PC. Otherwise asks
        Flathub (USES THE INTERNET), only because the user pressed the button."""
        app = self._apps.get(app_id)
        if app is None:
            self.accessReady.emit({"id": app_id, "ok": False, "message": "That app isn't in the list any more."})
            return

        def work():
            self.accessReady.emit(self._read_access(app))

        self._start(work)

    def _read_access(self, app: ia.App) -> dict[str, Any]:
        meta = self._metadata(app)
        if meta is None:
            return {"id": app.id, "ok": False,
                    "message": "Everstead couldn't ask Flathub what this app can access. "
                               "Check your internet connection and try again."}
        items, warnings = ia.describe_permissions(meta)
        access = {"id": app.id, "ok": True, "items": items, "warnings": warnings, "message": ""}
        self._access[app.id] = access
        return access

    def _metadata(self, app: ia.App) -> dict[str, Any] | None:
        catalog = self._load_catalog()
        installation = catalog["installed"].get(app.id)
        try:
            if installation:
                text = self._tools.output(
                    sw.installed_permissions_argv(self._tools, app.id, installation), sw.QUICK)
                return sw.parse_metadata(text)
            source = app.source(ia.FLATHUB)
            remote = next((r for r in catalog["remotes"] if r.flathub), None)
            if source is None or remote is None:
                return None
            text = self._tools.output(sw.metadata_argv(self._tools, remote, source.ref), sw.NETWORK)
        except sw.ToolError:
            return None
        meta = sw.parse_metadata(text)
        return meta if meta else None

    # -- install (Flathub, for the user only) -------------------------

    @Slot(str, result=bool)
    def prepareInstall(self, app_id: str) -> bool:
        """Ask Flathub what the app can access (USES THE INTERNET), then
        installReady gives the approval card (or {"problem"})."""
        app = self._apps.get(app_id)
        if app is None or self._working:
            return False

        def work():
            # Always read again: the card must show exactly what this install grants.
            meta = self._metadata(app)
            catalog = self._load_catalog()
            plan, problem = ia.plan_install(app, catalog["remotes"], meta)
            if plan is None:
                self.installReady.emit({"problem": problem, "id": app.id})
                return
            card = ia.install_card(plan, self._tools)
            token = secrets.token_hex(16)
            with self._lock:
                self._install_plans.clear()
                self._install_plans[token] = plan
            card.update({"token": token, "problem": "", "id": app.id})
            self.installReady.emit(card)

        self._start(work)
        return True

    @Slot(str)
    def cancelInstallPlan(self, token: str) -> None:
        with self._lock:
            self._install_plans.pop(token, None)
            self._apt_plans.pop(token, None)

    @Slot(str, result=bool)
    def install(self, token: str) -> bool:
        """Install an approved plan. installFinished reports the result."""
        with self._lock:
            if token in self._apt_plans and not self._working:
                apt_plan, extra = self._apt_plans.pop(token)
                self._working = True
            else:
                apt_plan = None
        if apt_plan is not None:
            self._start_apt_install(apt_plan, extra)
            return True
        with self._lock:
            plan = self._install_plans.pop(token, None)
            if plan is None or self._working:
                return False
            self._working = True
        self._cancelled.clear()
        self._begin(f"Installing {plan.name}")
        self.busyChanged.emit()
        self._cancelable.emit(True)
        self._progress.emit(0, f"Getting {plan.name} ready…")

        def work():
            result = self._run_install(plan)
            self._record("app_install", "Install an app", result,
                         f"{plan.name} from Flathub, for you only." if result["ok"] else f"{plan.name}: {result['message']}")
            self._progress.emit(-1, "")
            self._idle.emit()
            self.installFinished.emit(result)
            if result["ok"]:
                self._after_change()

        self._start(work)
        return True

    @Slot()
    def cancelInstall(self) -> None:
        """Stop an install that is still downloading. apt: only while
        PackageKit allows it (never once the changes have started)."""
        if self._apt_running and not self._can_cancel:
            return
        self._cancelled.set()
        process = self._process
        if process is not None and process.poll() is None:
            if self._apt_running:
                process.send_signal(signal.SIGTERM)     # the client asks PackageKit to cancel
            else:
                process.terminate()

    def _run_install(self, plan: ia.InstallPlan) -> dict[str, Any]:
        try:
            if plan.add_remote:
                self._progress.emit(0, "Adding Flathub for you…")
                self._tools.output(sw.add_flathub_argv(self._tools), sw.NETWORK)
            argv = sw.install_argv(self._tools, plan.remote, plan.ref)
        except sw.ToolError as error:
            return {"ok": False, "message": f"Everstead couldn't install {plan.name}. {error}", "id": plan.app_id}
        if self._cancelled.is_set():
            return {"ok": False, "cancelled": True, "message": "Cancelled. Nothing was installed.", "id": plan.app_id}
        ok, output = self._stream(argv, sw.INSTALL, f"Downloading {plan.name}…")
        if self._cancelled.is_set():
            return {"ok": False, "cancelled": True,
                    "message": f"Cancelled. {plan.name} wasn't installed.", "id": plan.app_id}
        if not ok:
            return {"ok": False, "id": plan.app_id,
                    "message": f"{plan.name} couldn't be installed. The system said: {output or 'no reason given'}"}
        return {"ok": True, "id": plan.app_id,
                "message": f"{plan.name} is installed. You'll find it in Applications."}

    def _stream(self, argv: list[str], timeout: int, text: str) -> tuple[bool, str]:
        """Run a command, passing its progress percentage on. (ok, last line)."""
        try:
            process = self._popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, text=True, bufsize=1)
        except OSError:
            return False, "Everstead couldn't start Flatpak."
        self._process = process
        timer = threading.Timer(timeout, process.kill)
        timer.start()
        last = ""
        try:
            for line in iter(process.stdout.readline, ""):
                for part in line.replace("\r", "\n").splitlines():
                    part = part.strip()
                    if not part:
                        continue
                    last = part
                    value = sw.progress_of(part)
                    if value is not None:
                        self._progress.emit(value, text)
            process.wait()
        finally:
            timer.cancel()
            self._process = None
        return process.returncode == 0, sw._last_line(last)

    # -- uninstall (Flatpak and Snap apps in Applications) ------------

    @Slot(str, result="QVariant")
    def checkUninstall(self, desktop_id: str):
        """Can this app be uninstalled? Quick, for the right-click menu and the
        details page. Returns the answer at once if it's known; otherwise
        {"checking": True} and uninstallChecked brings it (never silent)."""
        with self._lock:
            known = self._uninstall_answers.get(desktop_id)
        if known is not None:
            return known
        app = self._app_for(desktop_id)
        if app is None:
            return {"desktopId": desktop_id, "ok": False,
                    "reason": "Everstead doesn't know that app any more. Open Applications again."}

        def work():
            reason = self._uninstall_reason(app)
            answer = {"desktopId": desktop_id, "ok": not reason, "reason": reason}
            with self._lock:
                self._uninstall_answers[desktop_id] = answer
            self.uninstallChecked.emit(answer)

        self._start(work)
        return {"desktopId": desktop_id, "checking": True}

    def _app_for(self, desktop_id: str):
        return next((a for a in self._applications
                     if any(i.get("desktop_id") == desktop_id for i in a.get("installations", []))), None)

    def _uninstall_reason(self, app: dict) -> str:
        """"" if it may be uninstalled, else the plain reason."""
        try:
            plan, problem = ia.uninstall_target(app, sw.default_browser(self._tools),
                                                applications=self._applications)
            if plan is None:
                return problem
            if plan.kind != "apt":
                return ""
            owner = self._kit.owner(plan.target, timeout=30)
            names = {owner.name} if owner else set()
            return apt.removal_refusal(plan.name, owner, self._protection, self._facts(names))
        except pk.PackageKitError as error:
            return str(error)
        except Exception:
            return "Everstead couldn't check this app. Try again in a moment."

    @Slot(str, result=bool)
    def prepareUninstall(self, desktop_id: str) -> bool:
        """uninstallReady gives the approval card, or {"problem"} with the reason."""
        app = self._app_for(desktop_id)
        if app is None:
            return False

        def work():
            plan, problem = ia.uninstall_target(app, sw.default_browser(self._tools),
                                                applications=self._applications)
            if plan is None:
                self.uninstallReady.emit({"problem": problem})
                return
            if plan.kind == "apt":
                self.uninstallReady.emit(self._apt_remove_card(plan))
                return
            authorize = (self._can_act(polkit.FLATPAK_UNINSTALL)
                         if plan.kind == "flatpak" and plan.needs_password else "unknown")
            try:
                card = ia.uninstall_card(plan, self._tools, authorize)
            except sw.ToolError as error:
                self.uninstallReady.emit({"problem": str(error)})
                return
            token = secrets.token_hex(16)
            with self._lock:
                self._uninstall_plans.clear()
                self._uninstall_plans[token] = plan
                self._uninstall_authorize = {token: authorize}
            card.update({"token": token, "problem": ""})
            self.uninstallReady.emit(card)

        self._start(work)
        return True

    @Slot(str)
    def cancelUninstallPlan(self, token: str) -> None:
        with self._lock:
            self._uninstall_plans.pop(token, None)
            self._apt_remove_plans.pop(token, None)

    @Slot(str, bool, result=bool)
    def uninstall(self, token: str, delete_data: bool) -> bool:
        with self._lock:
            apt_plan = None
            if token in self._apt_remove_plans and not self._working:
                apt_plan = self._apt_remove_plans.pop(token)
                self._working = True
        if apt_plan is not None:
            self._start_apt_remove(apt_plan, bool(delete_data))
            return True
        with self._lock:
            plan = self._uninstall_plans.pop(token, None)
            authorize = self._uninstall_authorize.pop(token, "unknown")
            if plan is None or self._working:
                return False
            self._working = True
        self._begin(f"Uninstalling {plan.name}")
        self.busyChanged.emit()
        # The system's password window may come first; say so, so it's never silent.
        self._progress.emit(-1, "Waiting for your password…" if plan.needs_password and authorize != "yes"
                            else f"Uninstalling {plan.name}…")

        def work():
            try:
                ia.run_uninstall(self._tools, plan, bool(delete_data), self._snapd_remove)
                result = {"ok": True, "message": f"{plan.name} was uninstalled."
                          + (" Its settings and data were removed too." if delete_data else "")}
            except sw.ToolError as error:
                text = str(error)
                if any(word in text.lower() for word in ("not authorized", "dismissed", "cancel")):
                    result = {"ok": False, "message": f"Cancelled. {plan.name} is still installed."}
                else:
                    result = {"ok": False, "message": f"{plan.name} couldn't be uninstalled. The system said: {text}"}
            self._record("app_uninstall", "Uninstall an app", result,
                         f"{plan.name}" + (", with its settings and data." if delete_data else ", keeping its settings and data.")
                         if result["ok"] else f"{plan.name}: {result['message']}")
            self._progress.emit(-1, "")
            self._idle.emit()
            self.uninstallFinished.emit(result)
            if result["ok"]:
                self._after_change()

        self._start(work)
        return True

    # -- apt, through PackageKit (step I2) -----------------------------

    @Slot(str, result=bool)
    def prepareAptInstall(self, app_id: str) -> bool:
        """installReady gives the card for installing this app from the
        system's software (or {"problem"}). Asks PackageKit; nothing changes."""
        app = self._apps.get(app_id)
        source = app.source(ia.APT) if app else None
        if source is None or not source.package or self._working:
            return False

        def work():
            card = self._apt_install_card(app.name, source.package, {"id": app.id})
            self.installReady.emit(card)

        self._start(work)
        return True

    @Slot(str, result=bool)
    def prepareToolInstall(self, package: str) -> bool:
        """"Install missing tools": toolInstallReady gives the card. Only
        packages in horizon/system/missing_tools.py are offered."""
        tool = mt.tool(package, self._os_release)
        if tool is None or self._working:
            return False

        def work():
            card = self._apt_install_card(tool.title, tool.package, {"package": package},
                                          tool=package, purpose=tool.purpose)
            self.toolInstallReady.emit(card)

        self._start(work)
        return True

    def _facts(self, names) -> dict[str, dp.PackageFacts]:
        try:
            return self._package_facts(set(names))
        except Exception:
            return {}

    def _restore_blockers(self) -> dict[str, Any]:
        """A medium-risk change needs a restore point first (Task B decision 2a):
        without one it doesn't run, and the card offers to set them up."""
        try:
            state = self._setup_state()
        except Exception:
            state = None
        found: dict[str, Any] = {}
        helper = getattr(state, "helper", "missing")
        timeshift = getattr(state, "timeshift", "not_set_up")
        if helper != HELPER_READY:
            found.update(needsSetup=True, setupText=HELPER_TEXT.get(helper, HELPER_TEXT["missing"]),
                         setupCommand=install_command())
        if timeshift != TIMESHIFT_READY:
            found.update(restoreBlocked=True,
                         restoreText=TIMESHIFT_TEXT.get(timeshift, TIMESHIFT_TEXT["not_set_up"])
                         .replace("This fix", "This change"),
                         alternativeId="open_restore_point_setup", alternativeLabel="Set up restore points")
        if found:
            found["canApprove"] = False
        return found

    def _apt_install_card(self, name: str, package: str, extra: dict, tool: str = "",
                          purpose: str = "") -> dict[str, Any]:
        try:
            resolved = self._kit.resolve([package])
            found = resolved.get(package)
            simulation = (self._kit.simulate_install([found.id])
                          if found is not None and found.info != "installed" else [])
            details = self._kit.details([p.id for p in simulation if p.info in apt.ADDS])
            authorize = self._kit.can_authorize(pk.INSTALL_PERMISSION)
        except pk.PackageKitError as error:
            return {"problem": str(error), **extra}
        facts = self._facts({p.name for p in simulation})
        plan, problem = apt.plan_install(name, package, resolved, simulation, details,
                                         self._protection, facts, authorize, tool, purpose)
        if plan is None:
            return {"problem": problem, **extra}
        card = apt.install_card(plan, self._kit)
        if plan.restore_point:
            card.update(self._restore_blockers())
        token = secrets.token_hex(16)
        with self._lock:
            self._apt_plans.clear()
            self._apt_plans[token] = (plan, dict(extra))
        card.update({"token": token, "problem": "", **extra})
        return card

    def _apt_remove_card(self, target: ia.UninstallPlan) -> dict[str, Any]:
        try:
            owner = self._kit.owner(target.target)
            simulation = (self._kit.simulate_remove([owner.id])
                          if owner is not None and owner.info == "installed" else [])
            authorize = self._kit.can_authorize(pk.REMOVE_PERMISSION)
        except pk.PackageKitError as error:
            return {"problem": str(error)}
        names = {p.name for p in simulation} | ({owner.name} if owner else set())
        facts = self._facts(names)
        folders = apt.settings_folders(self._home, owner.name, target.app_names) if owner else []
        plan, problem = apt.plan_remove(target.name, owner, simulation, self._protection, facts,
                                        folders, target.browser_note, authorize)
        if plan is None:
            return {"problem": problem}
        card = apt.remove_card(plan, self._kit, self._home)
        card.update(self._restore_blockers())
        token = secrets.token_hex(16)
        with self._lock:
            self._uninstall_plans.clear()
            self._apt_remove_plans.clear()
            self._apt_remove_plans[token] = plan
        card.update({"token": token, "problem": ""})
        return card

    def _make_restore_point(self, name: str) -> dict[str, Any] | None:
        """None when made; otherwise the result to report (nothing was changed)."""
        if self._restore_blockers():
            return {"ok": False, "message": "Restore points aren't set up, so nothing was changed."}
        # pkexec shows the password window straight away; the helper then
        # says "Making a restore point…" itself.
        self._progress.emit(-1, PASSWORD_TEXT)
        made, cancelled, message = self._restore_point(
            lambda text: self._progress.emit(-1, RESTORE_TEXT if text.startswith("Making a restore point") else text))
        if made:
            return None
        if cancelled:
            return {"ok": False, "cancelled": True, "message": f"Cancelled. {name} wasn't changed."}
        return {"ok": False, "message": "Couldn't make a restore point, so nothing was changed. " + message}

    def _still_the_same(self, plan) -> dict[str, Any] | None:
        """Before the restore point (and its password): is the change still
        exactly what the card showed? None if so; otherwise the result (nothing
        was changed, no password asked). The client checks again just before
        the change itself, so this never replaces that check."""
        self._progress.emit(-1, CHECKING_TEXT)
        try:
            if isinstance(plan, apt.AptRemovePlan):
                found = [p for p in self._kit.simulate_remove([plan.package_id]) if p.stage == "auto"]
            else:
                found = self._kit.simulate_install([plan.package_id])
        except pk.PackageKitError as error:
            return {"ok": False, "message": str(error)}
        if tuple(sorted({p.change for p in found})) != tuple(plan.changes):
            return {"ok": False, "message": pk.ERROR_TEXT["changed"]}
        return None

    def _run_packagekit(self, argv: list[str], verb: str, authorize: str = "unknown") -> dict[str, Any]:
        """Run the PackageKit client, passing progress on. {"ok", "cancelled", "message"}.

        The client says when it checks ("Checking everything is still the
        same…") and when it starts the change, which is when PackageKit asks
        for the password ("Waiting for your password…")."""
        try:
            process = self._popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, text=True, bufsize=1)
        except OSError:
            return {"ok": False, "message": pk.UNREACHABLE_TEXT}
        self._process = process
        self._apt_running = True
        lines: list[dict] = []
        try:
            for raw in iter(process.stdout.readline, ""):
                for line in pk.parse_lines(raw):
                    lines.append(line)
                    phase = line.get("phase")
                    if phase == "checking":
                        self._progress.emit(-1, CHECKING_TEXT)
                    elif phase == "changing":
                        self._progress.emit(-1, PASSWORD_TEXT if authorize != "yes" else verb + "…")
                    progress = pk.progress_of(line)
                    if progress is not None:
                        percent, status, can_cancel = progress
                        self._cancelable.emit(can_cancel)
                        self._progress.emit(percent, pk.STATUS_TEXT.get(status, verb) + "…")
            process.wait()
        finally:
            self._process = None
            self._apt_running = False
            self._cancelable.emit(False)
        finished = pk.finished_of(lines)
        code, text = pk.error_of(lines)
        if process.returncode == pk.DONE and finished == "success":
            return {"ok": True, "message": ""}
        if finished == "cancelled" or code in ("transaction-cancelled", "not-authorized"):
            return {"ok": False, "cancelled": True,
                    "message": "You didn't give your password, so nothing was changed."
                    if code == "not-authorized" else "Cancelled. Nothing was changed."}
        if process.returncode == pk.CHANGED:
            return {"ok": False, "message": pk.ERROR_TEXT["changed"]}
        return {"ok": False, "message": text or "Your system's software couldn't finish. Nothing may have changed."}

    def _start_apt_install(self, plan: apt.AptInstallPlan, extra: dict) -> None:
        self._cancelled.clear()
        self._begin(f"Installing {plan.name}")
        self.busyChanged.emit()
        self._progress.emit(-1, CHECKING_TEXT)

        def work():
            result = None
            if plan.restore_point:
                result = self._still_the_same(plan) or self._make_restore_point(plan.name)
            if result is None:
                result = self._run_packagekit(self._kit.install_argv([plan.package_id], plan.changes),
                                              "Installing", plan.authorize)
                result["restorePoint"] = plan.restore_point
                if result["ok"]:
                    result["message"] = (f"{plan.name} is installed." if plan.tool
                                         else f"{plan.name} is installed. You'll find it in Applications.")
                elif not result.get("cancelled"):
                    result["message"] = f"{plan.name} couldn't be installed. {result['message']}"
            result.update(extra)
            action = "tool_install" if plan.tool else "app_install"
            self._record(action, "Install a missing tool" if plan.tool else "Install an app", result,
                         f"{plan.name} ({plan.package}) from your system's software." if result["ok"]
                         else f"{plan.name}: {result['message']}")
            self._progress.emit(-1, "")
            self._idle.emit()
            (self.toolInstallFinished if plan.tool else self.installFinished).emit(result)
            if result["ok"]:
                self._after_change()

        self._start(work)

    def _start_apt_remove(self, plan: apt.AptRemovePlan, delete_data: bool) -> None:
        self._begin(f"Uninstalling {plan.name}")
        self.busyChanged.emit()
        self._progress.emit(-1, CHECKING_TEXT)

        def work():
            result = self._still_the_same(plan) or self._make_restore_point(plan.name)
            if result is None:
                result = self._run_packagekit(self._kit.remove_argv([plan.package_id], plan.changes),
                                              "Removing", plan.authorize)
                result["restorePoint"] = True
                if result["ok"]:
                    result["message"] = f"{plan.name} was uninstalled."
                    if delete_data and plan.folders:
                        moved, problems = self._trash(list(plan.folders))
                        if moved:
                            result["message"] += " Its settings folders are in the Trash."
                        if problems:
                            result["message"] += " " + " ".join(problems)
                elif not result.get("cancelled"):
                    result["message"] = f"{plan.name} couldn't be uninstalled. {result['message']}"
                elif "Cancelled" in result["message"]:
                    result["message"] = f"Cancelled. {plan.name} is still installed."
            self._record("app_uninstall", "Uninstall an app", result,
                         f"{plan.name} ({plan.package})"
                         + (", settings folders moved to the Trash." if delete_data and plan.folders
                            else ", keeping your settings.")
                         if result["ok"] else f"{plan.name}: {result['message']}")
            self._progress.emit(-1, "")
            self._idle.emit()
            self.uninstallFinished.emit(result)
            if result["ok"]:
                self._after_change()

        self._start(work)

    # -- catalogs (USES THE INTERNET, only when asked) ----------------

    @Slot(result=bool)
    def refreshCatalogs(self) -> bool:
        """Download Flathub's newest app list ("Check for new apps")."""
        with self._lock:
            if self._working:
                return False
            self._working = True
        self._begin("Checking for new apps")
        self.busyChanged.emit()
        self._progress.emit(-1, "Checking Flathub for new apps…")

        def work():
            catalog = self._load_catalog(fresh=True)
            flathubs = [r for r in catalog["remotes"] if r.flathub]
            if not flathubs:
                result = {"ok": False, "message": "This computer has no Flathub app list yet. "
                                                  "Installing a Flathub app adds it for you."}
            else:
                problems = []
                for remote in flathubs:
                    try:
                        self._tools.output(sw.refresh_catalog_argv(self._tools, remote), sw.NETWORK * 5)
                    except sw.ToolError as error:
                        problems.append(str(error))
                if len(problems) == len(flathubs):
                    result = {"ok": False, "message": "Everstead couldn't reach Flathub. Check your "
                                                      "internet connection and try again."}
                else:
                    self._load_catalog(fresh=True)
                    result = {"ok": True, "message": "The list of Flathub apps is up to date."}
            self._progress.emit(-1, "")
            self._idle.emit()
            self.refreshFinished.emit(result)

        self._start(work)
        return True

    # -- shared -------------------------------------------------------

    def _record(self, action_id: str, title: str, result: dict, message: str) -> None:
        made = bool(result.get("restorePoint"))
        if result.get("cancelled"):
            self._history.record(action_id, title, "cancelled", message, made)
        else:
            self._history.record(action_id, title, "done" if result["ok"] else "failed", message, made)

    def _after_change(self) -> None:
        with self._lock:
            self._uninstall_answers.clear()
        self._load_catalog(fresh=True)
        self.appsChanged.emit()
