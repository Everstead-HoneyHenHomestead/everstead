# SPDX-License-Identifier: GPL-3.0-or-later
"""Action history: a plain, human-readable record of what Everstead changed.

One JSON line per action in ~/.local/share/everstead/history.jsonl. Only
fixed fields are written (time, action, result, message), never file
contents, passwords or command output.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from horizon import brand

RESULTS = ("done", "failed", "cancelled")
MAX_MESSAGE_LENGTH = 300


def default_history_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return brand.pick(Path(base)) / "history.jsonl"


@dataclass(frozen=True)
class HistoryEntry:
    time: float            # seconds since the epoch
    action_id: str
    title: str
    result: str            # "done", "failed" or "cancelled"
    message: str
    restore_point: bool = False

    def to_dict(self) -> dict:
        return {
            "time": self.time,
            "actionId": self.action_id,
            "title": self.title,
            "result": self.result,
            "message": self.message,
            "restorePoint": self.restore_point,
        }


STATUS_WORDS = {"done": "Done", "failed": "Didn't work", "cancelled": "Cancelled"}
RECENT_CHANGES = 5


def recent_changes(entries, limit: int = RECENT_CHANGES) -> list[dict]:
    """The rows "what did Everstead change" shows: newest first, each with its
    plain-English message (for example "… No answer about whether it came back.")."""
    rows = []
    for entry in list(entries)[: max(limit, 0)]:
        rows.append({
            "title": entry.title,
            "status": STATUS_WORDS.get(entry.result, "Didn't work"),
            "message": entry.message,
            "time": entry.time,
            "actionId": entry.action_id,
        })
    return rows


class ActionHistory:
    """Appends to and reads the history file. Safe to use from worker threads."""

    def __init__(self, path: Path | None = None, clock=time.time) -> None:
        self.path = Path(path) if path else default_history_path()
        self._clock = clock
        self._lock = threading.Lock()

    def record(
        self,
        action_id: str,
        title: str,
        result: str,
        message: str,
        restore_point: bool = False,
    ) -> HistoryEntry | None:
        """Add one entry. Returns None (and changes nothing) if it can't be written."""
        if result not in RESULTS:
            result = "failed"
        entry = HistoryEntry(
            time=float(self._clock()),
            action_id=str(action_id),
            title=str(title),
            result=result,
            message=str(message)[:MAX_MESSAGE_LENGTH],
            restore_point=bool(restore_point),
        )
        line = json.dumps(
            {
                "time": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(entry.time)),
                "timestamp": entry.time,
                "action": entry.action_id,
                "title": entry.title,
                "result": entry.result,
                "message": entry.message,
                "restore_point": entry.restore_point,
            },
            ensure_ascii=False,
        )
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                return None
        return entry

    def update(self, entry: HistoryEntry, result: str, message: str) -> HistoryEntry | None:
        """Change the result and message of an entry recorded earlier (found by its
        time and action). Returns the new entry, or None if it wasn't found or the
        file couldn't be written. Other lines are kept exactly as they were."""
        if result not in RESULTS:
            result = "failed"
        message = str(message)[:MAX_MESSAGE_LENGTH]
        with self._lock:
            try:
                lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                return None
            changed = False
            for index, line in enumerate(lines):
                try:
                    data = json.loads(line)
                    same = (float(data["timestamp"]) == entry.time
                            and str(data["action"]) == entry.action_id)
                except (ValueError, KeyError, TypeError):
                    continue
                if same:
                    data["result"], data["message"] = result, message
                    lines[index] = json.dumps(data, ensure_ascii=False)
                    changed = True
                    break
            if not changed:
                return None
            temporary = self.path.with_name(self.path.name + ".tmp")
            try:
                temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
                os.replace(temporary, self.path)
            except OSError:
                return None
        return HistoryEntry(entry.time, entry.action_id, entry.title, result, message,
                            entry.restore_point)

    def entries(self, limit: int = 50) -> list[HistoryEntry]:
        """The most recent entries, newest first. Damaged lines are skipped."""
        with self._lock:
            try:
                lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                return []
        found: list[HistoryEntry] = []
        for line in lines:
            try:
                data = json.loads(line)
                entry = HistoryEntry(
                    time=float(data["timestamp"]),
                    action_id=str(data["action"]),
                    title=str(data.get("title") or data["action"]),
                    result=data["result"] if data.get("result") in RESULTS else "failed",
                    message=str(data.get("message", "")),
                    restore_point=bool(data.get("restore_point", False)),
                )
            except (ValueError, KeyError, TypeError):
                continue
            found.append(entry)
        # Newest first by the time recorded, even if lines are out of order
        # (for example after the computer's clock was changed).
        found.sort(key=lambda entry: entry.time, reverse=True)
        return found[: max(limit, 0)]
