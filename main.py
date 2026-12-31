# SPDX-License-Identifier: GPL-3.0-or-later
import os
import threading
import sys
from pathlib import Path

# Installed from the .deb, Everstead's own pinned libraries (PySide6 and the rest)
# sit in lib/ next to this file. They come first, so a different copy installed
# for the user or the system can't replace them. (Not there in the source folder.)
_bundled_libraries = Path(__file__).resolve().parent / "lib"
if _bundled_libraries.is_dir():
    sys.path.insert(0, str(_bundled_libraries))

# Use high-contrast Wayland window decorations for Everstead.
os.environ.setdefault("QT_WAYLAND_DECORATION", "bradient")

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtWidgets import QApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from horizon import brand, migration
from horizon.rename_service import RenameService
from horizon.system.key_store import SecretServiceStore
from horizon.games import load_applications
from horizon.app_actions import ApplicationActions
from horizon.application_groups import ApplicationGroups
from horizon.application_icons import ApplicationIconProvider
from horizon.application_launcher import ApplicationLauncher
from horizon.file_actions import FileActions
from horizon.file_manager import FileManager
from horizon.device_discovery import DeviceDiscovery
from horizon.drive_service import DriveService
from horizon.software_service import SoftwareService
from horizon.theme_manager import ThemeManager
from horizon.fonts import canvas_font_family, load_title_font
from horizon.greeting import Greeting
from horizon.desktop_wallpaper_service import DesktopWallpaper
from horizon.wallpaper_mode import WallpaperMode
from horizon.notification_manager import NotificationManager
from horizon.busy_alert_presenter import BusyAlertPresenter
from horizon.busy_watch_service import BusyWatchService
from horizon.temp_monitor import TempMonitor
from horizon.health.checks import HealthContext
from horizon.health.service import HealthService
from horizon.actions.runner import ActionRunner
from horizon.app_recovery import AppRecoveryService
from horizon.app_closer import AppCloseService
from horizon.ctrl_alt_del_service import CtrlAltDelService
from horizon.system import wayland_activation
from horizon.assistant.assistant import AssistantService
from horizon.error_explainer import ErrorExplainer
from horizon.windows_programs import WindowsPrograms
from horizon.vault.service import VaultService
from horizon.vault.autofill_service import AutofillService
from horizon.tracker_shield_service import TrackerShieldService
from horizon.privacy_service import PrivacyService
from horizon.welcome_service import WelcomeService
from horizon.system import restore_points
from horizon.actions.history import ActionHistory
from horizon.system.screen_lock import ScreenLockWatcher
from horizon.system import tray as tray_icons
from horizon.tray_service import TrayService
from horizon import single_instance
from horizon.tester_service import TesterService
from horizon.window_state import WindowState
from horizon.printer_service import PrinterService
from horizon.drivers_service import DriversService
from horizon.firmware_service import FirmwareService
from horizon.send_file_service import SendFileService


# QApplication (not only QGuiApplication) for the tray icon and its menu.
# The interface itself is all QML. Everstead never opens a widget dialog with
# exec(): on Wayland one can open unseen and block every click (Dec 9).
app = QApplication(sys.argv)
app.setApplicationName(brand.NAME)
app.setOrganizationName(brand.NAME)
# The sun-over-horizon icon for the window and taskbar (assets/icons/).
app.setWindowIcon(tray_icons.app_icon())
app.setDesktopFileName(tray_icons.DESKTOP_FILE_NAME)
# Started at login ("--tray"): wait in the tray instead of opening the window.
start_in_tray = "--tray" in sys.argv[1:]
# "everstead --tester": the Tester's guide beside the normal app (Dec 14).
tester_mode = "--tester" in sys.argv[1:]
# "everstead --close-app": Ctrl+Alt+Del's close-an-app list, when the person
# turned that on (0.6.38, horizon/system/ctrl_alt_del.py).
show_close_app = "--close-app" in sys.argv[1:]

project_dir = Path(__file__).resolve().parent

# One Everstead at a time: the same version brings its window forward, an older
# one (code changed on disk since it started) quits and this one starts fresh.
instance_server = None
if single_instance.enabled():
    code_version = single_instance.code_version(project_dir)
    answer = single_instance.ask_running(code_version, tester=tester_mode,
                                         show="closeApp" if show_close_app else "")
    if answer == "raised":
        sys.exit(0)
    if answer == "busy":
        print(single_instance.STILL_RUNNING, flush=True)
        sys.exit(1)
    if answer == "replaced":
        print(single_instance.REPLACED, flush=True)
    instance_server = single_instance.InstanceServer(code_version, tester=tester_mode)
    instance_server.listen()
qml_file = project_dir / "qml" / "Main.qml"

# Horizon is now Everstead (0.6.0): copy the person's Horizon files across before
# anything reads them. Here, after the check above, an old running Everstead has
# already made way, so nothing writes to its folders while they're copied.
migration_result = migration.migrate(
    history=ActionHistory,
    keys=None if os.environ.get("HORIZON_NO_KEYRING") == "1" else SecretServiceStore())
for reason in migration_result.waiting:
    print("Everstead: " + reason, flush=True)

rename_info = RenameService()

# First-run welcome: decided before anything else writes Everstead's settings.
welcome = WelcomeService(drive_check=restore_points.drive_check)

# Initialize the centralized appearance manager.
# The desktop's own wallpaper (read-only), for Settings -> Appearance -> Background.
# Tests set HORIZON_NO_DESKTOP_WALLPAPER: never this PC's real wallpaper.
desktop_wallpaper = None if os.environ.get("HORIZON_NO_DESKTOP_WALLPAPER") else DesktopWallpaper()
if desktop_wallpaper is not None:
    desktop_wallpaper.start()
    app.aboutToQuit.connect(desktop_wallpaper.stop)
# The "Everstead" title font (bundled Mulish, OFL; the system font if missing).
title_font_family = load_title_font()
horizon_theme = ThemeManager(app, wallpaper=desktop_wallpaper,
                             fresh_install=welcome.startState == "show")
# "Show off my wallpaper": Home's tiles fade after a quiet spell (off by default).
wallpaper_mode = WallpaperMode(app)

# Initialize application services.
# Desktop apps, Steam games (under Games) and notes on Windows programs' shortcuts.
applications = load_applications()
notification_manager = NotificationManager()
application_groups = ApplicationGroups(applications)
application_launcher = ApplicationLauncher(applications, notifier=notification_manager)
icon_provider = ApplicationIconProvider(applications)
# Windows programs (.exe, .msi) are never run when opened: they get a card
# with Linux alternatives and "Run it with Bottles" (step W1).
windows_programs = WindowsPrograms()
horizon_file_manager = FileManager(windows_programs=windows_programs)
# Right-click menus: file actions (home folder only, Trash only) and app actions.
file_actions = FileActions(applications, windows_programs=windows_programs)
application_actions = ApplicationActions(applications)
device_discovery = DeviceDiscovery()
# Health's background app watch (free; Dec 20): one shared BusyWatch,
# measured once a minute by its service and shown by the Health checks.
busy_watch_service = BusyWatchService(guard=application_launcher.guard)
health_service = HealthService(HealthContext(busy_watch=busy_watch_service.watch))
busy_watch_service.changed.connect(lambda: health_service.recheck(["busy_apps", "temperatures"]))
app.aboutToQuit.connect(busy_watch_service.stop)
# The only way Everstead changes anything: approved, registered actions.
action_runner = ActionRunner()
action_runner.loadHistory()
action_runner.checkSetup()
# After a fix, re-run the Health checks it affects so the cards update.
action_runner.actionFinished.connect(
    lambda result: health_service.recheck(result.get("relatedChecks", []))
)
# Application recovery: bring back an app whose window won't appear, or
# (only after a second click) force close and restart it.
def _activation_token():
    """A Wayland activation token from Everstead's window, made from the user's
    latest click, so the app being restored may come to the front ("" if none)."""
    windows = engine.rootObjects()
    return wayland_activation.token_for_window(windows[0] if windows else None)


# Note the serial of each press: Wayland only lets another app come forward
# with a token made from the press that started the click.
wayland_activation.start_tracking(app)
app_recovery = AppRecoveryService(applications, launch=application_launcher.launch,
                                  token_source=_activation_token)
app_recovery.historyChanged.connect(action_runner.loadHistory)
# Close a frozen or stuck app from Home ("close Firefox"; 0.6.29).
app_closer = AppCloseService(applications, notifier=notification_manager)
ctrl_alt_del_service = CtrlAltDelService()
action_runner.actionFinished.connect(ctrl_alt_del_service.actionFinished)
app_closer.historyChanged.connect(action_runner.loadHistory)

# The Home command bar's Assistant. It only matches questions against a
# fixed phrase library and offers registered actions; nothing typed is run.
assistant = AssistantService(health=health_service, close_apps=app_closer.app_names)
# Explain an error: pasted messages and the PC's recent problems in plain
# English. Read-only, never online, nothing pasted is saved.
error_explainer = ErrorExplainer()

# The password vault (KeePass KDBX 4). It locks after the chosen idle time,
# when the screen locks (where that can be heard: screenLock.lockDetected), the PC sleeps or shuts down, and when Everstead quits.
# "Open in KeePassXC" passes an activation token so KeePassXC can come to the front.
vault = VaultService(token_source=_activation_token)
vault.notify.connect(notification_manager.show)
screen_lock = ScreenLockWatcher()
screen_lock.lockRequested.connect(vault.lockWithReason)
screen_lock.start()
app.aboutToQuit.connect(vault.lock)
# Browser autofill: how far it is set up (read-only; changes are actions).
autofill = AutofillService()
app.aboutToQuit.connect(autofill.shutdown)

# Tracker Shield: status and the automatic fallback.
tracker_shield = TrackerShieldService(is_busy=lambda: action_runner.busy, history=ActionHistory())
tracker_shield.fellBack.connect(lambda message: notification_manager.show(message, "warning"))
tracker_shield.fellBack.connect(lambda message: action_runner.loadHistory())
tracker_shield.reminderDue.connect(lambda message: notification_manager.show(
    message + " Open Tracker Shield to update it.", "info"))
action_runner.actionFinished.connect(lambda result: tracker_shield.refresh())
app.aboutToQuit.connect(tracker_shield.shutdown)
tracker_shield.refresh()
tracker_shield.check()
privacy_service = PrivacyService(shield=tracker_shield, vault=vault)
action_runner.actionFinished.connect(lambda result: privacy_service.refresh())
app.aboutToQuit.connect(privacy_service.shutdown)
welcome.attach(health=health_service, privacy=privacy_service)

# The system tray: closing the window keeps Everstead there (if this desktop
# has a tray); the dot follows Health's "Needs attention".
# The processor's temperature: header thermometer and the tray icon's colour.
temp_monitor = TempMonitor()
app.aboutToQuit.connect(temp_monitor.stop)
horizon_tray = TrayService(health=health_service, busy=busy_watch_service, temperature=temp_monitor)
temp_monitor.start()
# One panel entry and one desktop notification per busy episode (Dec 31).
busy_alerts = BusyAlertPresenter(notification_manager, horizon_tray)
busy_watch_service.alertRaised.connect(busy_alerts.raised)
busy_watch_service.alertUpdated.connect(busy_alerts.updated)
busy_watch_service.alertEnded.connect(busy_alerts.ended)
busy_watch_service.start()
horizon_tray.notify.connect(notification_manager.show)
horizon_tray.refreshAutostart()
if horizon_tray.available:
    app.setQuitOnLastWindowClosed(False)
app.aboutToQuit.connect(horizon_tray.hide)
if instance_server is not None:
    # Starting Everstead again while it runs: like a tray click (Health during an alert).
    instance_server.raiseRequested.connect(lambda: horizon_tray.leftClicked("started again"))
    instance_server.showRequested.connect(horizon_tray.openPage)
    instance_server.quitRequested.connect(horizon_tray.quitRequested.emit)
    app.aboutToQuit.connect(instance_server.close)

# Stop background file searches so quitting is never delayed by them.
app.aboutToQuit.connect(horizon_file_manager.cancel_all_searches)
# Likewise stop any running health checks.
app.aboutToQuit.connect(health_service.shutdown)
# Stop non-admin fixes; admin fixes are always allowed to finish.
app.aboutToQuit.connect(action_runner.shutdown)
# Stop a copy that is still running (its unfinished file is removed).
app.aboutToQuit.connect(file_actions.cancelPaste)
# Take Everstead's copied files off the clipboard before Python shuts down
# (otherwise Qt would free them too late and Everstead would crash on exit).
app.aboutToQuit.connect(file_actions.releaseClipboard)

# Drives: open, safely remove and rename, through UDisks2 (in the background).
drive_service = DriveService(applications=applications)
# Renames and formats go into the same history; show them under Health too.
drive_service.renameFinished.connect(lambda result: action_runner.loadHistory())
drive_service.formatFinished.connect(lambda result: action_runner.loadHistory())

# Install apps: local catalog search, Flathub installs for the user, apt
# installs and removals through PackageKit, Flatpak/Snap uninstall and
# "Install missing tools", through approval cards (in the background).
software_service = SoftwareService(applications=applications)
software_service.installFinished.connect(lambda result: action_runner.loadHistory())
software_service.uninstallFinished.connect(lambda result: action_runner.loadHistory())
software_service.toolInstallFinished.connect(lambda result: action_runner.loadHistory())

# Everstead's shared control style (qml/HorizonStyle): Fusion, with tick boxes,
# radio buttons and switches that are easy to see in both themes (Dec 14).
QQuickStyle.setStyle("HorizonStyle")

# Initialize the QML engine.
engine = QQmlApplicationEngine()
engine.addImportPath(str(qml_file.parent))
engine.addImageProvider("appicons", icon_provider)

# Expose application services to QML.
engine.rootContext().setContextProperty(
    "applications", applications
)
engine.rootContext().setContextProperty(
    "applicationLauncher", application_launcher
)
engine.rootContext().setContextProperty(
    "applicationGroups", application_groups
)
engine.rootContext().setContextProperty("renameInfo", rename_info)
engine.rootContext().setContextProperty("fileActions", file_actions)
engine.rootContext().setContextProperty("applicationActions", application_actions)
engine.rootContext().setContextProperty(
    "horizonTheme", horizon_theme
)
engine.rootContext().setContextProperty(
    "horizonFileManager", horizon_file_manager
)
engine.rootContext().setContextProperty(
    "deviceDiscovery", device_discovery
)
engine.rootContext().setContextProperty("driveService", drive_service)
engine.rootContext().setContextProperty("softwareService", software_service)
engine.rootContext().setContextProperty("windowsPrograms", windows_programs)
windows_programs.bottlesFinished.connect(lambda result: action_runner.loadHistory())


class _AppListReloader(QObject):
    """After an install or uninstall, look for installed apps again (in the
    background) and give every part of Everstead the new list."""

    _found = Signal(object)

    def __init__(self):
        super().__init__()
        self._found.connect(self._apply)

    def reload(self):
        def work():
            try:
                self._found.emit(load_applications())
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _apply(self, new_applications):
        global applications
        applications = new_applications
        icon_provider.set_applications(applications)          # sets each app's icon_url
        for holder in (application_groups, application_launcher, file_actions,
                       application_actions, software_service, app_recovery, app_closer):
            holder.set_applications(applications)
        engine.rootContext().setContextProperty("applications", applications)


app_list_reloader = _AppListReloader()
software_service.appsChanged.connect(app_list_reloader.reload)
# A program added to Steam shows up under Games.
windows_programs.steamFinished.connect(lambda result: action_runner.loadHistory())
windows_programs.steamFinished.connect(
    lambda result: app_list_reloader.reload() if result.get("added") else None)
engine.rootContext().setContextProperty(
    "notificationManager", notification_manager
)
engine.rootContext().setContextProperty(
    "healthService", health_service
)
engine.rootContext().setContextProperty("busyWatch", busy_watch_service)
engine.rootContext().setContextProperty("tempMonitor", temp_monitor)
engine.rootContext().setContextProperty("wallpaperMode", wallpaper_mode)
# How the window opens: maximised the first time, then as it was left (0.6.16).
window_state = WindowState()
engine.rootContext().setContextProperty("windowState", window_state)
# Fix my printer (0.6.17): the check runs only when its page is opened.
printer_service = PrinterService()
engine.rootContext().setContextProperty("printerService", printer_service)
# Drivers (0.6.18): checked only when its page is opened.
drivers_service = DriversService()
engine.rootContext().setContextProperty("driversService", drivers_service)
# Firmware (0.6.19): read from the list the system already has, only when the page opens.
firmware_service = FirmwareService()
engine.rootContext().setContextProperty("firmwareService", firmware_service)
# Send a big file (0.6.20): which sharing apps are installed (read from the app list).
send_file_service = SendFileService(lambda: list(application_launcher.applications),
                                    guard=application_launcher.guard)
engine.rootContext().setContextProperty("sendFileService", send_file_service)
engine.rootContext().setContextProperty("titleFontFamily", title_font_family)
# The installed family for Canvas text (title tagline, greeting): see horizon/fonts.py.
engine.rootContext().setContextProperty("canvasFontFamily", canvas_font_family())
# Home's "Good evening, Alex" (the account's own full name, read locally).
greeting = Greeting()
engine.rootContext().setContextProperty("greeting", greeting)
engine.rootContext().setContextProperty(
    "actionRunner", action_runner
)
engine.rootContext().setContextProperty(
    "assistant", assistant
)
engine.rootContext().setContextProperty("errorExplainer", error_explainer)
engine.rootContext().setContextProperty("vault", vault)
# Whether a screen lock can be heard here (Settings says so when it can't).
engine.rootContext().setContextProperty("screenLock", screen_lock)
engine.rootContext().setContextProperty("autofill", autofill)
engine.rootContext().setContextProperty("trackerShield", tracker_shield)
engine.rootContext().setContextProperty("privacy", privacy_service)
engine.rootContext().setContextProperty("welcome", welcome)
engine.rootContext().setContextProperty("appRecovery", app_recovery)
engine.rootContext().setContextProperty("appCloser", app_closer)
engine.rootContext().setContextProperty("ctrlAltDel", ctrl_alt_del_service)
engine.rootContext().setContextProperty("horizonTray", horizon_tray)
engine.rootContext().setContextProperty("startInTray", start_in_tray and horizon_tray.available
                                        and not tester_mode)
tester = TesterService(tester_mode)
engine.rootContext().setContextProperty("tester", tester)

engine.load(QUrl.fromLocalFile(str(qml_file)))

if not engine.rootObjects():
    print("Everstead: Could not load the main interface.")
    sys.exit(1)

horizon_tray.startupCheck()
tester.set_window(engine.rootObjects()[0])
app.aboutToQuit.connect(tester.shutdown)
if show_close_app:
    # Started by Ctrl+Alt+Del: open the close-an-app list once the window is up.
    QTimer.singleShot(0, lambda: horizon_tray.openPage("closeApp"))

exit_code = app.exec()

# Destroy the QML engine before the Python services it uses, so QML
# bindings never run against already-deleted context properties.
del engine

sys.exit(exit_code)
