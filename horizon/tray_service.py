# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead in the system tray (docs/design/TRAY_ICON.md), registered in QML
as ``horizonTray``.

- Closing the window keeps Everstead running in the tray. The first time, a
  note inside Everstead's own window says so, with an OK button, before the
  window hides. (A desktop notification alone can be missed, hidden by Do
  Not Disturb or never shown, and a beginner must always find out.) It only
  counts as seen once it has been closed.
- Tray menu: Open Everstead · Check my PC · Explain an error · Quit Everstead.
  Where the desktop passes left-clicks on to Everstead, a left-click opens
  Everstead (or Health while the attention dot is showing). Zorin's top bar
  (AppIndicator) opens the menu on left-click instead, which is why "Open
  Everstead" is first in the menu.
- The dot shows while Health has anything marked "Needs attention".
- "Start Everstead when I log in" (off by default) writes or removes the
  autostart entry (horizon/system/autostart.py).
- With no tray on this desktop, Everstead says so once and closing the window
  quits, as before.

Desktop details (icons, panel colours, the autostart file) live in
horizon/system/. Nothing here starts background work or uses the network.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Property, QSettings, Signal, Slot

from horizon.system import autostart, desktop_notify, tray
from horizon import brand

CLOSE_NOTE = "Everstead will keep running near the clock. Right-click its icon to quit."
NO_TRAY_NOTE = ("Your desktop doesn't show tray icons, so closing Everstead's window "
                "quits Everstead.")
# A new key: the old "tray/closeNoteShown" was set before anyone had seen the note.
# The button on Everstead's desktop notifications (clicking the body does the same).
NOTIFICATION_ACTION = "Open Health"
NOTE_KEY = "tray/closeNoteSeen"
NO_TRAY_KEY = "tray/noTrayNoteShown"


class TrayService(QObject):
    # QML opens a page: "" = Everstead as it was, "health", "explainError".
    openRequested = Signal(str)
    quitRequested = Signal()
    changed = Signal()
    # A message for Everstead's own notifications: (text, kind).
    notify = Signal(str, str)
    # A desktop notification was clicked (sent from the notifier's thread).
    _notificationClicked = Signal()

    def __init__(self, health=None, available: Optional[bool] = None, busy=None, temperature=None,
                 tray_factory: Optional[Callable[[], object]] = None,
                 notifier_factory: Optional[Callable[..., object]] = None,
                 settings: Optional[QSettings] = None,
                 environ=None, scheme: Optional[Callable[[], str]] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._health = health
        self._busy = busy            # the background app watch (BusyWatchService)
        self._temperature = temperature  # TempMonitor: the icon's colour follows it
        self._environ = os.environ if environ is None else environ
        self._available = tray.tray_available() if available is None else available
        self._settings = settings or QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
        self._scheme = scheme or _qt_scheme
        self._panel = tray.panel_for(self._environ)
        self._attention = False
        self._icon = None
        self._menu = None
        self._notifier = None
        self._notificationClicked.connect(self.notificationClicked)
        if self._available or notifier_factory is not None:
            # Qt's own tray notifications can't report a click on GNOME.
            self._notifier = (notifier_factory or desktop_notify.make_notifier)(
                brand.NAME, brand.APP_ID, lambda _id: self._notificationClicked.emit())
        if self._available:
            self._icon = (tray_factory or _make_tray)()
            self._build_menu()
            self._icon.activated.connect(self._on_activated)
            if hasattr(self._icon, "messageClicked"):
                self._icon.messageClicked.connect(self.notificationClicked)
            self._update_icon()
            self._icon.show()
        if health is not None:
            health.resultsChanged.connect(self.updateAttention)
        if busy is not None:
            busy.changed.connect(self.updateAttention)
        if temperature is not None:
            temperature.changed.connect(self._update_icon)
        self._watch_scheme()

    # ------------------------------------------------------------------
    # The tray icon and menu
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        menu = QMenu()
        # On Zorin a single left-click opens this menu (a double-click is the
        # "click"), so "Open Everstead" does what a click does: Health while
        # the dot shows (Dec 20).
        for text, handler in (("Open Everstead", lambda: self.leftClicked("menu")),
                              ("Check my PC", lambda: self.openRequested.emit("health")),
                              ("Explain an error", lambda: self.openRequested.emit("explainError")),
                              (None, None),
                              ("Quit Everstead", self.quitRequested.emit)):
            if text is None:
                menu.addSeparator()
            else:
                menu.addAction(text).triggered.connect(handler)
        self._menu = menu
        self._icon.setContextMenu(menu)

    def menuTexts(self) -> list[str]:
        """The menu's entries (for tests)."""
        if self._menu is None:
            return []
        return [action.text() for action in self._menu.actions() if not action.isSeparator()]

    def triggerMenu(self, text: str) -> None:
        """Choose a menu entry by its text (for tests)."""
        for action in self._menu.actions() if self._menu else []:
            if action.text() == text:
                action.trigger()

    def _on_activated(self, reason) -> None:
        """Any click on the icon except the right-click menu (left, double,
        middle, or a desktop that doesn't say which) counts as a click."""
        from PySide6.QtWidgets import QSystemTrayIcon

        name = getattr(reason, "name", str(reason))
        if reason == QSystemTrayIcon.ActivationReason.Context:
            log(f"right-click ({name}): menu")
            return
        self.leftClicked(f"click ({name})")

    @Slot()
    @Slot(str)
    def leftClicked(self, source: str = "tray click") -> None:
        """Left-click, "Open Everstead" in the menu, or starting Everstead
        again: Health while something needs attention, else Everstead."""
        self.updateAttention()   # decide on what is true now, not when the dot was drawn
        page = "health" if self._attention else ""
        log(f"{source}, alert {'on' if self._attention else 'off'}: {page or 'window'}")
        self.openRequested.emit(page)

    @Slot(str)
    def openPage(self, page: str) -> None:
        """A fixed page a new launch asked for ("closeApp": Ctrl+Alt+Del, 0.6.38)."""
        if page == "closeApp":
            log("Ctrl+Alt+Del: close-an-app list")
            self.openRequested.emit(page)

    def _update_icon(self) -> None:
        if self._icon is None:
            return
        colour, tip = self.icon_colour_and_tip()
        self._icon.setIcon(tray.tray_icon(colour, dot=self._attention))
        self._icon.setToolTip(tip)

    def icon_colour_and_tip(self) -> tuple[str, str]:
        """The icon's colour and its tooltip. The panel's own colour while the
        processor is normal; yellow or red only when it's warm or hot (Dec
        20: green stays on the thermometer inside Everstead)."""
        colour = tray.tray_colour(self._panel, self._scheme())
        tip = "Everstead: something needs your attention" if self._attention else "Everstead"
        temperature = self._temperature
        if temperature is not None and temperature.property("available"):
            if temperature.property("level") in ("warm", "hot"):
                colour = temperature.property("colour") or colour
            tip += "\n" + temperature.property("tooltip")
        return colour, tip

    def _watch_scheme(self) -> None:
        try:
            from PySide6.QtGui import QGuiApplication
            hints = QGuiApplication.styleHints()
            hints.colorSchemeChanged.connect(lambda _scheme: self._update_icon())
        except (ImportError, AttributeError, RuntimeError):
            pass

    # ------------------------------------------------------------------
    # The attention dot
    # ------------------------------------------------------------------

    @Slot()
    def updateAttention(self) -> None:
        """Show the dot while Health has anything marked "Needs attention"."""
        overall = self._health.property("overall") if self._health is not None else ""
        busy = bool(self._busy.property("alerting")) if self._busy is not None else False
        attention = overall == "problem" or busy
        if attention != self._attention:
            self._attention = attention
            self._update_icon()
            self.changed.emit()

    @Slot(str, str)
    def desktopMessage(self, title: str, message: str, key: str = "") -> bool:
        """A desktop notification from the tray icon, only while no Everstead
        window has focus (otherwise Everstead's own notification is enough).
        Clicking it opens Health. With a key (one alert episode), it replaces
        that key's earlier notification. Returns True if it was shown."""
        notifier = self._notifier
        has_own = notifier is not None and notifier.available
        if not has_own and (self._icon is None or not hasattr(self._icon, "showMessage")):
            return False
        try:
            from PySide6.QtGui import QGuiApplication

            if QGuiApplication.focusWindow() is not None:
                return False
        except (ImportError, RuntimeError):
            pass
        if has_own and notifier.notify(title, message, NOTIFICATION_ACTION, key=key):
            return True
        if self._icon is None or not hasattr(self._icon, "showMessage"):
            return False
        from PySide6.QtWidgets import QSystemTrayIcon

        self._icon.showMessage(title, message, QSystemTrayIcon.MessageIcon.Warning, 15000)
        return True

    def desktopUpdate(self, key: str, title: str, message: str) -> bool:
        """Newer text for the key's notification, in place and silently. Skipped
        on desktops that would pop it up again, and after it was dismissed."""
        notifier = self._notifier
        if notifier is None or not notifier.available:
            return False
        return notifier.update(key, title, message, NOTIFICATION_ACTION)

    def desktopClose(self, key: str) -> None:
        """Take the key's notification down (the episode has ended)."""
        notifier = self._notifier
        if notifier is not None and notifier.available:
            notifier.close(key)

    @Slot()
    def notificationClicked(self) -> None:
        """A desktop notification was clicked: always open Health, even if the
        dot has cleared since."""
        log("notification click: health")
        self.openRequested.emit("health")

    @Property(bool, notify=changed)
    def attention(self) -> bool:
        return self._attention

    # ------------------------------------------------------------------
    # Closing the window, quitting
    # ------------------------------------------------------------------

    @Property(bool, constant=True)
    def available(self) -> bool:
        """True if closing the window keeps Everstead in the tray."""
        return self._available

    @Property(str, constant=True)
    def closeNote(self) -> str:
        return CLOSE_NOTE

    @Slot(result=bool)
    def needsCloseNote(self) -> bool:
        """True until the "still running" note has been seen once."""
        return self._available and not self._settings.value(NOTE_KEY, False, type=bool)

    @Slot()
    def closeNoteSeen(self) -> None:
        """The person closed the note (OK or Escape): don't show it again."""
        self._settings.setValue(NOTE_KEY, True)
        self._settings.sync()

    @Slot()
    def startupCheck(self) -> None:
        """With no tray, say so once (closing the window then quits)."""
        if self._available or self._settings.value(NO_TRAY_KEY, False, type=bool):
            return
        self._settings.setValue(NO_TRAY_KEY, True)
        self._settings.sync()
        self.notify.emit(NO_TRAY_NOTE, "info")

    @Slot()
    def quit(self) -> None:
        """'Quit Everstead' from inside the window (Settings)."""
        self.quitRequested.emit()

    def hide(self) -> None:
        """Take the icon off the tray (when Everstead quits)."""
        if self._icon is not None:
            self._icon.hide()

    # ------------------------------------------------------------------
    # Start when I log in
    # ------------------------------------------------------------------

    @Property(bool, notify=changed)
    def startAtLogin(self) -> bool:
        return autostart.is_enabled(self._environ)

    @Slot(bool, result=str)
    def setStartAtLogin(self, on: bool) -> str:
        """Switch the autostart entry on or off. Returns "" or a plain problem."""
        problem = (autostart.enable(tray.APP_ICON, environ=self._environ) if on
                   else autostart.disable(self._environ))
        self.changed.emit()
        return problem

    def refreshAutostart(self) -> None:
        """Keep the entry pointing at this copy of Everstead."""
        autostart.refresh(tray.APP_ICON, environ=self._environ)


# At most this many tray lines per hour, so the log can't fill (Dec 20).
LOG_LIMIT_PER_HOUR = 30
_log_times: list[float] = []


def log(message: str, clock: Callable[[], float] = time.monotonic) -> bool:
    """One short line in the system journal (Everstead's output goes there),
    only when someone uses the tray, so a misbehaving click on a real desktop
    can be traced. Never personal details. Returns False when over the limit."""
    now = clock()
    _log_times[:] = [t for t in _log_times if now - t < 3600]
    if len(_log_times) >= LOG_LIMIT_PER_HOUR:
        return False
    _log_times.append(now)
    print(f"Everstead tray: {message}", file=sys.stderr, flush=True)
    return True


def _make_tray():
    from PySide6.QtWidgets import QSystemTrayIcon

    return QSystemTrayIcon()


def _qt_scheme() -> str:
    try:
        from PySide6.QtGui import QGuiApplication
        return tray.scheme_name(QGuiApplication.styleHints().colorScheme())
    except (ImportError, AttributeError, RuntimeError):
        return "unknown"
