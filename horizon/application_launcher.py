# SPDX-License-Identifier: GPL-3.0-or-later
"""Safely launch discovered applications and approved system settings."""

import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot

from horizon import installed_apps
from horizon.system import launch_guard, steam
from horizon.system.settings_app import SETTINGS_PANELS, open_settings_panel


def _bare(desktop_id: str) -> str:
    """A desktop id without ".desktop", as the app list keeps it."""
    return desktop_id[: -len(".desktop")] if desktop_id.endswith(".desktop") else desktop_id


class _Task(QRunnable):
    def __init__(self, job):
        super().__init__()
        self._job = job

    def run(self):
        self._job()


class ApplicationLauncher(QObject):
    """Launch applications and approved settings without blocking Everstead."""

    SETTINGS_PANELS = SETTINGS_PANELS

    # A Settings panel couldn't be opened (reported from the background).
    _settingsFailed = Signal(str)

    def __init__(
        self,
        applications,
        notifier=None,
        open_panel=open_settings_panel,
        pool=None,
        popen=subprocess.Popen,
        which=shutil.which,
        home=None,
        guard=None,
    ):
        super().__init__()

        # Never a second copy of an app Everstead opened (Dec 26, 0.6.22).
        self.guard = guard if guard is not None else launch_guard.LaunchGuard()
        self._files = {}

        self._notifier = notifier
        self._open_panel = open_panel
        self._popen = popen
        self._which = which
        self._home = Path(home) if home else Path.home()
        self._pool = pool or QThreadPool.globalInstance()
        self._settingsFailed.connect(
            self._on_settings_failed, Qt.ConnectionType.QueuedConnection
        )

        self.applications = {}
        self.set_applications(applications)

    def set_applications(self, applications):
        """Use a new list of installed apps (after installing or uninstalling one)."""
        found = {}
        games = {}
        files = {}

        for application in applications:
            installations = application.get("installations", [])

            if not installations:
                continue

            # Every copy of the app counts (a deb and a Flatpak Firefox are one
            # entry): the system's default may be the second one (0.6.24 retest).
            for number, installation in enumerate(installations):
                desktop_id = _bare(installation.get("desktop_id") or "")
                if not desktop_id or desktop_id in found:
                    continue
                found[desktop_id] = application["name"]
                files[desktop_id] = installation.get("source_file", "")
                game = application.get("steam")
                if game and number == 0:
                    games[desktop_id] = (game.get("kind", ""), str(game.get("gameId", "")))

        self.applications = found
        self._files = files
        self._list = list(applications)          # in the same order as QML's "applications"
        # Steam games: desktop id -> (which Steam, game number). They start
        # only through Steam, never the game's own program.
        self.games = games

    def _start(self, argv):
        self._popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=steam.launch_environment(),
        )

    @Slot(str, str, result=int)
    def installedIndex(self, app_id, name):
        """Where an app is in the app list (-1 if not installed), however it was
        installed: deb, Flatpak or snap (0.6.31: Brave's deb wasn't found)."""
        try:
            return installed_apps.find_installed(getattr(self, "_list", []), app_id, name)
        except Exception:
            return -1

    @Slot(str, result=str)
    def launch(self, desktop_id):
        """Request an application launch without waiting for it."""

        # Home's task words name apps as "org.gnome.Nautilus.desktop"; the app
        # list has them without ".desktop" (0.6.24 retest).
        desktop_id = _bare(str(desktop_id or ""))
        if desktop_id not in self.applications:
            return "This application is not in the approved application list."

        application_name = self.applications[desktop_id]

        if desktop_id in self.games:
            kind, game_id = self.games[desktop_id]
            try:
                self._start(steam.play_argv(kind, game_id, self._which))
            except steam.SteamError as error:
                return "Could not open {} in Steam: {}".format(application_name, error)
            except OSError:
                return "Could not open {}: Steam couldn't be started.".format(application_name)
            return "Opening {} through Steam.".format(application_name)

        launcher = launch_guard.read_desktop_file(self._files.get(desktop_id, "")) if self._files.get(desktop_id) else {}
        exec_line = launcher.get("Exec", "")
        state = self.guard.check(desktop_id, exec_line, launcher.get("DBusActivatable", "").lower() == "true")
        if state:
            return launch_guard.message(state, application_name, self.guard.minutes_busy(desktop_id))

        try:
            self._popen(
                ["gtk-launch", desktop_id],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            self.guard.opened(desktop_id, application_name, exec_line)
            return "Opening {}.".format(application_name)

        except FileNotFoundError:
            return "Could not find the GTK application launcher."

        except OSError as error:
            return "Could not launch {}: {}".format(
                application_name, error
            )

    @Slot(str, result=str)
    def openSteam(self, kind):
        """Open Steam ("deb" or "flatpak"; "" for whichever is installed)."""
        installed = steam.installed_kinds(self._home, self._which)
        if not installed:
            return "Steam isn't installed. You can install it from Install apps."
        if kind not in installed:
            kind = installed[0]
        try:
            self._start(steam.steam_argv(kind, self._which))
        except (steam.SteamError, OSError):
            return "Could not open Steam."
        return "Opening Steam."

    @Slot(str, result=str)
    def openSettingsPanel(self, panel_id):
        """Open an approved native system settings panel.

        Returns at once with what to tell the user. The work happens in the
        background: if Settings is already running it is closed and started
        again, because on Wayland a running Settings can't bring its window
        to the front (see horizon/system/settings_app.py). A failure is
        reported later as a notification.
        """

        if panel_id not in self.SETTINGS_PANELS:
            return "This system settings panel is not approved."

        open_panel = self._open_panel
        failed = self._settingsFailed

        def job():
            try:
                result = open_panel(panel_id)
                ok, message = result.ok, result.message
            except Exception:
                ok, message = False, "Could not open the Settings app."
            if not ok:
                try:
                    failed.emit(message)
                except RuntimeError:
                    pass  # Everstead is closing.

        self._pool.start(_Task(job))
        return "Opening {} settings...".format(self.SETTINGS_PANELS[panel_id])

    @Slot(str)
    def _on_settings_failed(self, message):
        if self._notifier is not None:
            self._notifier.show(message, "error")
