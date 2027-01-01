# SPDX-License-Identifier: GPL-3.0-or-later
"""First-run welcome (Dec 14): a scan summary, how much detail Everstead
shows (the Home bar's Simple / Preview / Advanced), and a 5-step tour.

The welcome changes nothing on the system. Its summary only reads Health,
Privacy and the restore point drive check; any fix goes through the existing
pages and their approval cards. There is no "auto-fix": every change keeps
its card (Dec 14).
"""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import Property, QObject, QSettings, Signal, Slot
from horizon import brand

GROUP = "welcome"
SHOW, NOTE, NONE = "show", "note", "none"
NOTE_TEXT = ("New in Everstead: a short welcome and a quick tour. Open them any time from "
             "Settings → Welcome and tour.")

TOUR = (
    {"title": "Ask in plain words", "symbol": "⌕",
     "text": "Type what you want in the bar on Home: “free up space”, “why is my PC slow”, "
             "“open Downloads”. Everstead answers in plain language and offers what it can do."},
    {"title": "Your tiles", "symbol": "▦",
     "text": "Health, Applications, My Files, Devices, Passwords, Privacy, Settings and Help are "
             "always one click away on Home, even while an answer is open."},
    {"title": "Nothing changes without asking", "symbol": "✓",
     "text": "Before Everstead changes anything, a card says what it will do, how risky it is and "
             "how to undo it. Nothing happens until you press Approve. The one exception: if you "
             "turned Tracker Shield on and websites stop loading, it turns itself off so your "
             "internet keeps working, and tells you."},
    {"title": "See and undo changes", "symbol": "↺",
     "text": "Every change Everstead makes is listed under “What Everstead changed” on Health, with "
             "how to undo it where that's possible."},
    {"title": "Help is always here", "symbol": "?",
     "text": "Everstead Help explains things in plain language, and “Explain an error” turns a "
             "confusing message into what it means and what to do."},
)

MODES = (
    {"id": "simple", "title": "Explain and ask first",
     "text": "Plain-language answers and approval cards. Best for most people."},
    {"id": "preview", "title": "Explain, and show me the details",
     "text": "Also shows exactly what each change will run, before you approve it."},
    {"id": "advanced", "title": "I know Linux",
     "text": "Also offers “Open in Terminal” for experts. Changes still need approval."},
)


SAVED_AT_FIRST_START = frozenset({"appearance/backgroundSource"})


def start_state(settings: QSettings) -> str:
    """show (a fresh Everstead), note (Everstead was used before this welcome existed;
    a one-time note instead of taking over), or none."""
    if settings.value(f"{GROUP}/done", False, type=bool):
        return NONE
    # The Background choice is saved at the very first start (new installs get
    # the desktop wallpaper): it doesn't mean Everstead was used before.
    others = [key for key in settings.allKeys()
              if not key.startswith(GROUP + "/") and key not in SAVED_AT_FIRST_START]
    if not others:
        return SHOW
    return NONE if settings.value(f"{GROUP}/noteShown", False, type=bool) else NOTE


# Restore points and Privacy are choices, not a to-do list (0.6.49).
OPTIONAL_TEXT = "Optional: nothing here needs doing now."


def _short(state: str) -> str:
    return {"ok": "good", "attention": "suggest", "problem": "problem"}.get(state, "info")


def summary_cards(results: Sequence[dict], overall: str, headline: str,
                  privacy_summary: Optional[dict], drive: Optional[tuple[str, str]]) -> list[dict]:
    """The four first-run cards, from checks Everstead already has. Read-only."""
    by_id = {r.get("id"): r for r in results or []}
    issues = [r for r in results or []
              if r.get("status") in ("attention", "problem")
              and r.get("id") not in ("updates", "restore_points")][:2]
    health_text = headline or "Checking your computer…"
    if issues:
        health_text += " " + " ".join(f"{r.get('title')}: {r.get('summary')}" for r in issues)
    cards = [{"id": "health", "title": "Health", "state": _short(overall), "text": health_text,
              "page": "health", "button": "Open Health"}]
    updates = by_id.get("updates")
    cards.append({"id": "updates", "title": "Updates",
                  "state": _short(updates.get("status", "")) if updates else "info",
                  "text": updates.get("summary", "") if updates else "Checking…",
                  "page": "health", "button": "Open Health"})
    restore = by_id.get("restore_points")
    text = restore.get("summary", "") if restore else "Checking…"
    state = _short(restore.get("status", "")) if restore else "info"
    if drive and drive[0] in ("busy", "missing"):
        text = (text + " " if text else "") + drive[1]
        state = "suggest"
    cards.append({"id": "restore", "title": "Restore points", "state": state, "text": text,
                  "optional": OPTIONAL_TEXT, "page": "health", "button": "Open Health"})
    privacy = privacy_summary or {}
    cards.append({"id": "privacy", "title": "Privacy",
                  "state": {"good": "good", "suggest": "suggest", "problem": "problem"}.get(
                      privacy.get("state", ""), "info"),
                  "text": privacy.get("text") or "Checking…", "optional": OPTIONAL_TEXT,
                  "page": "privacy", "button": "Open Privacy"})
    return cards


class WelcomeService(QObject):
    changed = Signal()

    def __init__(self, settings: Optional[QSettings] = None, health: Any = None,
                 privacy: Any = None, drive_check: Optional[Callable[[], tuple]] = None,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        self._settings = settings if settings is not None else QSettings(
            brand.SETTINGS_ORG, brand.SETTINGS_APP)
        # Decided once, at start, before anything else writes settings.
        self._start = start_state(self._settings)
        self._health, self._privacy = health, privacy
        self._drive_check = drive_check
        self._drive: Optional[tuple] = None
        for source, name in ((health, "resultsChanged"), (privacy, "changed")):
            signal = getattr(source, name, None)
            if signal is not None:
                signal.connect(self.changed)

    def attach(self, health: Any = None, privacy: Any = None) -> None:
        """Connect the services made after the welcome decided (main.py)."""
        for source, name in ((health, "resultsChanged"), (privacy, "changed")):
            signal = getattr(source, name, None)
            if signal is not None:
                signal.connect(self.changed)
        self._health = health or self._health
        self._privacy = privacy or self._privacy

    @Property(str, constant=True)
    def startState(self) -> str:
        return self._start

    @Property("QVariant", constant=True)
    def tour(self) -> list:
        return [dict(step) for step in TOUR]

    @Property("QVariant", constant=True)
    def modes(self) -> list:
        return [dict(mode) for mode in MODES]

    @Property(str, constant=True)
    def noteText(self) -> str:
        return NOTE_TEXT

    def _get_cards(self) -> list:
        def read(source, name, default):
            try:
                value = getattr(source, name) if source is not None else default
                return value() if callable(value) else value
            except Exception:
                return default

        privacy_status = read(self._privacy, "status", {}) or {}
        return summary_cards(read(self._health, "results", []) or [],
                             read(self._health, "overall", "unknown") or "unknown",
                             read(self._health, "headline", ""),
                             privacy_status.get("summary"), self._drive)

    cards = Property("QVariant", _get_cards, notify=changed)

    @Slot()
    def scan(self) -> None:
        """Ask the existing read-only checks to look (nothing is changed)."""
        for source, name in ((self._health, "refreshIfStale"), (self._privacy, "refresh")):
            method = getattr(source, name, None)
            if callable(method):
                method()
        if self._drive_check is not None:
            try:
                self._drive = tuple(self._drive_check())
            except Exception:
                self._drive = None
        self.changed.emit()

    @Slot()
    def finish(self) -> None:
        """Finished or skipped: don't show it by itself again."""
        self._settings.setValue(f"{GROUP}/done", True)
        self._settings.sync()

    @Slot()
    def noteShown(self) -> None:
        self._settings.setValue(f"{GROUP}/noteShown", True)
        self._settings.sync()
