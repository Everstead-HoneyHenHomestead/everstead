"""The opt-in list of questions Everstead didn't understand (0.6.26).

Off by default. When it's on, Home adds a question when it answers "not sure"
or shows "Closest matches", and notes which closest match was clicked. Personal
details are replaced first (the same cleaner as "Copy for a help forum"). The
list stays on this PC, in ~/.local/share/everstead/not-understood.json: at most
200 questions, none older than 30 days. Testers can choose to add it to their
results; nothing ever sends it anywhere.
"""

from __future__ import annotations

import datetime
import json
import os
import threading
from pathlib import Path
from typing import Callable, Optional

from horizon import brand

MAX_ENTRIES = 200
MAX_DAYS = 30
FILE_NAME = "not-understood.json"
SETTING = "privacy/keepNotUnderstood"
NOT_SURE, CLOSEST = "not sure", "closest matches"


def default_path() -> Path:
    return brand.xdg_base("data") / brand.DIR / FILE_NAME


def _default_clean(text: str) -> str:
    from horizon.system import forum_copy
    return forum_copy.clean(text, forum_copy.personal_details())


class NotUnderstoodLog:
    def __init__(self, path: Optional[Path] = None, clean: Callable[[str], str] = _default_clean,
                 now: Callable[[], datetime.datetime] = datetime.datetime.now) -> None:
        self.path = Path(path) if path is not None else default_path()
        self._clean = clean
        self._now = now
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        entries = data.get("questions", []) if isinstance(data, dict) else []
        return [e for e in entries if isinstance(e, dict) and isinstance(e.get("question"), str)]

    def _keep(self, entries: list[dict]) -> list[dict]:
        oldest = (self._now() - datetime.timedelta(days=MAX_DAYS)).isoformat(timespec="seconds")
        return [e for e in entries if str(e.get("when", "")) >= oldest][-MAX_ENTRIES:]

    def _write(self, entries: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"about": "Questions Everstead didn't understand. Stays on this PC.",
                                   "questions": entries}, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def add(self, question: str, outcome: str, choices: Optional[list[str]] = None) -> None:
        question = " ".join(str(question or "").split())[:300]
        if not question:
            return
        entry = {"when": self._now().isoformat(timespec="seconds"), "question": self._clean(question),
                 "outcome": outcome}
        if choices:
            entry["offered"] = [str(c)[:80] for c in choices[:3]]
        with self._lock:
            self._write(self._keep(self._read() + [entry]))

    def note_choice(self, label: str) -> None:
        """Which closest match the person clicked (on the newest entry)."""
        with self._lock:
            entries = self._keep(self._read())
            if entries and entries[-1].get("outcome") == CLOSEST and "clicked" not in entries[-1]:
                entries[-1]["clicked"] = str(label)[:80]
                self._write(entries)

    def entries(self) -> list[dict]:
        with self._lock:
            return self._keep(self._read())

    def text(self) -> str:
        """Plain text, newest last, for Settings' "Show" and the tester kit."""
        lines = []
        for e in self.entries():
            line = f"{e.get('when', '')[:16].replace('T', ' ')}  {e['question']}  ({e.get('outcome', '')}"
            if e.get("offered"):
                line += "; offered: " + ", ".join(e["offered"])
            if e.get("clicked"):
                line += "; clicked: " + e["clicked"]
            lines.append(line + ")")
        return "\n".join(lines)

    def clear(self) -> None:
        with self._lock:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
