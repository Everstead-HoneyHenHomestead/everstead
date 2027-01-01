# SPDX-License-Identifier: GPL-3.0-or-later
"""ErrorExplainer: turns error messages into plain language (Phase 2).

- explain(text): a pasted message -> Everstead's reading (title, how serious,
  what it means, what to do, an action id / page / Settings panel where
  Everstead can help), or the honest "I don't recognize this one".
- refreshRecent(): "Recent problems" from the last 24 hours of the PC's
  own records (horizon/system/problem_logs.py), grouped and de-duplicated
  ("Battle.net crashed 3 times"), with known-harmless messages left out.
- forumPreview() / copyForForum(): the message with personal details
  removed (horizon/system/forum_copy.py), shown first, then copied.

Privacy: pasted text and log lines are only kept in memory while the page
shows them (clear() forgets them). Nothing is saved, nothing goes online,
and pasted text is never run or opened as a path. Reading the logs and
matching run off the GUI thread.
"""

from __future__ import annotations

import re
import time
from typing import Callable, Optional, Sequence

from PySide6.QtCore import Property, QObject, QRunnable, QThreadPool, Qt, Signal, Slot

from horizon.actions.registry import ACTIONS
from horizon.application_launcher import ApplicationLauncher
from horizon.system import error_patterns as ep
from horizon.system import forum_copy
from horizon.system import problem_logs
from horizon.system import drive_links

MAX_GROUPS = 40
MAX_LINES_PER_GROUP = 5
STALE_SECONDS = 5 * 60


def _normalise(message: str) -> str:
    """A message with numbers and ids blurred, so repeats group together."""
    text = re.sub(r"0x[0-9a-f]{1,16}|[0-9a-f]{8,}|\d{1,20}", "#", message.lower())
    return re.sub(r"\s{1,50}", " ", text).strip()[:120]


# Each of these is one event per message; other problems often write several lines at once.
EVENT_PATTERNS = ("app_crashed", "oom_killer", "kernel_crash")
# Drive connection trouble: judged by the rule Drive health uses too.
DRIVE_LINK_PATTERNS = ("sata_link", "nvme_trouble")
HICCUP_NOTE = ("It happened once and the drive reported no new connection errors, so there's "
               "nothing to do unless it happens again.")
HICCUP_STEPS = [
    "Nothing to do now.",
    "If it happens again, Health's drive card will say so. Then check the drive's data and "
    "power cables are firmly connected, or try another cable.",
]


def _drive_crc_state_new(now: float | None = None) -> bool:
    """New CRC errors on any drive, as Drive health last saw them (read-only)."""
    from horizon.health.checks import _default_state_path

    return drive_links.any_new_crc_errors(_default_state_path().with_name("drive_health.json"),
                                          time.time() if now is None else now)


def apply_drive_rule(group: dict, messages: Sequence[str], new_crc_errors: bool) -> None:
    """A one-off drive hiccup is "Worth knowing", not "Needs attention"
    (horizon/system/drive_links.py, shared with the Drive health cards)."""
    counts = drive_links.incidents_by_port(messages)
    incidents = max(counts.values(), default=0)
    if not drive_links.is_hiccup(incidents, new_crc_errors):
        return
    reading = dict(group["reading"])
    reading["seriousness"], reading["seriousnessText"] = "info", ep.SERIOUSNESS["info"]
    reading["explanation"] = f"{reading.get('explanation', '')} {HICCUP_NOTE}".strip()
    reading["steps"] = list(HICCUP_STEPS)
    group["reading"] = reading
    group["seriousness"], group["seriousnessText"] = "info", ep.SERIOUSNESS["info"]


def times_text(count: int, events: bool = True) -> str:
    """"3 times" for crashes; "12 messages" for everything else."""
    if not events:
        return "1 message" if count == 1 else f"{count:,} messages"
    return "once" if count == 1 else ("twice" if count == 2 else f"{count:,} times")


def group_problems(entries: Sequence[problem_logs.LogEntry], patterns: Sequence[ep.Pattern],
                   distro_id: str = "", distro_name: str = "Linux",
                   new_crc_errors: Callable[[], bool] = _drive_crc_state_new) -> tuple[list[dict], int]:
    """Entries -> (groups, how many harmless messages were left out).

    One group per kind of problem (and per program, for crashes): its
    title, how serious, how many times, the latest time, and a few of its
    lines. Most serious first, then most frequent."""
    groups: dict[tuple, dict] = {}
    drive_messages: dict[tuple, list[str]] = {}
    hidden = 0
    crash_pattern = next((p for p in patterns if p.id == "app_crashed"), None)
    for entry in entries:
        if entry.source == "crash" and crash_pattern is not None:
            hit = ep.Found(crash_pattern, entry.message, entry.program)
        else:
            hit = ep.match_line(entry.message, patterns)
        if hit is not None and hit.pattern.hide_in_recent:
            hidden += 1
            continue
        if hit is not None:
            key = (hit.pattern.id, hit.thing.lower())
        else:
            key = ("", entry.program.lower(), _normalise(entry.message))
        group = groups.get(key)
        if group is None:
            if hit is not None:
                reading = ep.describe(hit, distro_id, distro_name)
            else:
                reading = ep.unknown(distro_id)
                reading["title"] = f"{entry.program or 'Something'} reported a problem"
            group = groups[key] = {
                "key": "|".join(key), "title": reading["title"], "reading": reading,
                "seriousness": reading["seriousness"], "seriousnessText": reading["seriousnessText"],
                "program": entry.program, "count": 0, "last": 0.0, "lines": [],
            }
        group["count"] += 1
        group["last"] = max(group["last"], entry.time)
        if hit is not None and hit.pattern.id in DRIVE_LINK_PATTERNS:
            drive_messages.setdefault(key, []).append(entry.message)
        line = f"{entry.program}: {entry.message}" if entry.source == "journal" else entry.message
        if len(group["lines"]) < MAX_LINES_PER_GROUP and line not in group["lines"]:
            group["lines"].append(line[:500])
    if drive_messages:
        try:
            crc = bool(new_crc_errors())
        except Exception:
            crc = False
        for key, messages in drive_messages.items():
            apply_drive_rule(groups[key], messages, crc)
    ordered = sorted(groups.values(), key=lambda g: (-ep.SERIOUSNESS_RANK[g["seriousness"]],
                                                       -g["count"], -g["last"]))[:MAX_GROUPS]
    for group in ordered:
        group["timesText"] = times_text(group["count"], group["reading"]["id"] in EVENT_PATTERNS)
    return ordered, hidden


def _system_words() -> dict:
    """Distro id, name and desktop for the explanations and the forum header."""
    try:
        from horizon.system import system_info

        snapshot = system_info().snapshot()
        return {"id": snapshot.distro.id, "name": snapshot.distro.name,
                "distro": snapshot.distro.pretty_name, "desktop": snapshot.desktop,
                "session": snapshot.session_type}
    except Exception:
        return {"id": "", "name": "Linux", "distro": "Linux", "desktop": "", "session": ""}


def _clipboard_setter() -> Callable[[str], bool]:
    def copy(text: str) -> bool:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if not isinstance(app, QGuiApplication):
            return False
        app.clipboard().setText(text)
        return True
    return copy


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:
        self._job()


class ErrorExplainer(QObject):
    """The Error explainer for QML (Home, Health, Help and the Explain an error page)."""

    resultChanged = Signal()
    busyChanged = Signal()
    recentChanged = Signal()

    _explained = Signal(int, object)
    _recentRead = Signal(int, object)

    def __init__(self, pool: Optional[QThreadPool] = None,
                 read_logs: Callable[[], problem_logs.ProblemLog] = problem_logs.read_recent,
                 system: Optional[Callable[[], dict]] = None,
                 details: Optional[Callable[[], forum_copy.PersonalDetails]] = None,
                 copy: Optional[Callable[[str], bool]] = None,
                 patterns: Optional[Sequence[ep.Pattern]] = None,
                 clock: Callable[[], float] = time.time,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._pool = pool or QThreadPool.globalInstance()
        self._read_logs = read_logs
        self._system = system or _system_words
        self._details = details or forum_copy.personal_details
        self._copy = copy or _clipboard_setter()
        self._patterns = list(patterns) if patterns is not None else ep.load_patterns()
        self._clock = clock
        self._words: Optional[dict] = None

        self._generation = 0
        self._busy = False
        self._text = ""            # what's being explained (memory only)
        self._result: dict = {}
        self._recent: list[dict] = []
        self._recent_note = ""
        self._recent_hidden = 0
        self._recent_loading = False
        self._recent_at = 0.0
        self._recent_generation = 0

        self._explained.connect(self._on_explained, Qt.ConnectionType.QueuedConnection)
        self._recentRead.connect(self._on_recent, Qt.ConnectionType.QueuedConnection)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def _system_words(self) -> dict:
        if self._words is None:
            self._words = dict(self._system())
        return self._words

    @Property("QVariant", notify=resultChanged)
    def result(self):
        return dict(self._result)

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property("QVariant", notify=recentChanged)
    def recent(self):
        return [{k: v for k, v in group.items() if k != "reading"} for group in self._recent]

    @Property(str, notify=recentChanged)
    def recentNote(self):
        return self._recent_note

    @Property(int, notify=recentChanged)
    def recentHidden(self):
        return self._recent_hidden

    @Property(bool, notify=recentChanged)
    def recentLoading(self):
        return self._recent_loading

    @Property(bool, notify=recentChanged)
    def recentLoaded(self):
        return self._recent_at > 0

    @Property(int, notify=recentChanged)
    def recentNeedsAttention(self):
        return sum(1 for group in self._recent if group["seriousness"] == "attention")

    @Property(int, notify=recentChanged)
    def patternCount(self):
        return len(self._patterns)

    # ------------------------------------------------------------------
    # Pasted text
    # ------------------------------------------------------------------

    @Slot(str, result=bool)
    def looksLikeError(self, text: str) -> bool:
        """Long or multi-line text that looks like an error (the Home bar's "explain this")."""
        return ep.looks_like_error(str(text or "")[:4000], self._patterns)

    @Slot(str, result=bool)
    def explain(self, text: str) -> bool:
        """Explain pasted text (in the background). It is only matched, never run or opened."""
        text = str(text or "")[:ep.MAX_TEXT_CHARS]
        if not text.strip():
            return False
        self._generation += 1
        generation = self._generation
        self._text = text
        self._set_busy(True)
        words = self._system_words()
        patterns = self._patterns

        def job() -> None:
            try:
                result = ep.explain(text, patterns, words.get("id", ""), words.get("name", "Linux"))
            except Exception:
                result = ep.unknown(words.get("id", ""))
            try:
                self._explained.emit(generation, result)
            except RuntimeError:
                pass        # Everstead is closing

        self._pool.start(_Task(job))
        return True

    @Slot(str, result=bool)
    def explainProblem(self, key: str) -> bool:
        """Show the reading of one Recent problem (by its key)."""
        group = next((g for g in self._recent if g["key"] == key), None)
        if group is None:
            return False
        self._generation += 1
        self._text = "\n".join(group["lines"])
        result = dict(group["reading"])
        result["title"] = group["title"]
        result["line"] = group["lines"][0] if group["lines"] else ""
        result["fromRecent"] = True
        result["timesText"] = group["timesText"]
        self._result = self._finish(result)
        self._set_busy(False)
        self.resultChanged.emit()
        return True

    @Slot()
    def clear(self) -> None:
        """Forget the pasted text and the reading."""
        self._generation += 1
        self._text = ""
        self._result = {}
        self._set_busy(False)
        self.resultChanged.emit()

    @Slot(result=str)
    def forumPreview(self) -> str:
        """Exactly what "Copy for a help forum" will copy (personal details removed)."""
        if not self._text.strip():
            return ""
        words = self._system_words()
        return forum_copy.forum_text(self._text, self._result, words, self._details())

    @Slot(result=str)
    def copyForForum(self) -> str:
        text = self.forumPreview()
        if not text:
            return "There's nothing to copy yet."
        try:
            copied = self._copy(text)
        except Exception:
            copied = False
        if not copied:
            return "Everstead couldn't copy to the clipboard."
        return "Copied, with personal details removed. Paste it into your forum post."

    # ------------------------------------------------------------------
    # Recent problems
    # ------------------------------------------------------------------

    @Slot()
    def refreshRecent(self) -> None:
        """Read the last 24 hours of the PC's records again (in the background)."""
        if self._recent_loading:
            return
        self._recent_generation += 1
        generation = self._recent_generation
        self._recent_loading = True
        self.recentChanged.emit()
        read_logs = self._read_logs
        words = self._system_words()
        patterns = self._patterns

        def job() -> None:
            try:
                log = read_logs()
                groups, hidden = group_problems(log.entries, patterns,
                                                words.get("id", ""), words.get("name", "Linux"))
                payload = (groups, hidden, problem_logs.journal_note(log))
            except Exception:
                payload = ([], 0, "Everstead couldn't read the system's records this time.")
            try:
                self._recentRead.emit(generation, payload)
            except RuntimeError:
                pass

        self._pool.start(_Task(job))

    @Slot()
    def refreshRecentIfStale(self) -> None:
        if self._recent_at <= 0 or self._clock() - self._recent_at > STALE_SECONDS:
            self.refreshRecent()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busyChanged.emit()

    def _finish(self, result: dict) -> dict:
        """Only registered actions and approved Settings panels are offered."""
        result = dict(result)
        if result.get("actionId") not in ACTIONS:
            result["actionId"] = ""
        panel = result.get("panel", "")
        if panel in ApplicationLauncher.SETTINGS_PANELS:
            result["panelTitle"] = f"Open {ApplicationLauncher.SETTINGS_PANELS[panel]} settings"
        else:
            result["panel"] = ""
            result["panelTitle"] = ""
        result.setdefault("fromRecent", False)
        result.setdefault("timesText", "")
        return result

    @Slot(int, object)
    def _on_explained(self, generation: int, result: dict) -> None:
        if generation != self._generation:
            return
        self._result = self._finish(result)
        self._set_busy(False)
        self.resultChanged.emit()

    @Slot(int, object)
    def _on_recent(self, generation: int, payload) -> None:
        if generation != self._recent_generation:
            return
        groups, hidden, note = payload
        self._recent = groups
        self._recent_hidden = hidden
        self._recent_note = note
        self._recent_loading = False
        self._recent_at = self._clock()
        self.recentChanged.emit()
