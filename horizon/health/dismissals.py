# SPDX-License-Identifier: GPL-3.0-or-later
"""Health items the person has decided on: "Don't remind me about this" (0.6.49).

A dismissed item leaves the count and moves to Health's "Dismissed" list, where
it can be brought back. It comes back by itself when its problem changes:
- it gets worse ("Needs a look" becomes "Problem"),
- its summary says something different (numbers aside, so a temperature or a
  few MB changing doesn't count, but a different problem does),
- what's behind the summary changed (the result's "facts"): a service, snap or
  app that wasn't there when it was dismissed ("items"); free space clearly
  lower than when dismissed (at least 1 GB and a tenth less: "free_bytes"),
- or it was fine in between (the next time it's a new problem).
A failing drive can never be dismissed, and neither can waiting security
updates ("security" above 0): they always show. Saved as a small JSON file next to
Health's other state; nothing leaves this PC.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

DISMISSABLE = {"attention", "problem"}
GB = 1000 ** 3
RANK = {"attention": 1, "problem": 2}
NEVER_PREFIX = "drive_health"       # a failing drive is never hidden


def fingerprint(summary: str) -> str:
    """The summary with numbers taken out, so small changes in a number don't count."""
    return re.sub(r"\d+(?:[.,]\d+)*", "#", str(summary or "")).strip()


def can_dismiss(entry: dict) -> bool:
    if entry.get("checking") and entry.get("status") == "checking":
        return False
    if str(entry.get("id", "")).startswith(NEVER_PREFIX):
        return False
    if (entry.get("facts") or {}).get("security"):
        return False                        # security updates always show
    return entry.get("status") in DISMISSABLE


def facts_still_match(saved: dict, now: dict) -> bool:
    """False when what's behind the item changed in a way that matters."""
    saved, now = saved or {}, now or {}
    if set(now.get("items") or ()) - set(saved.get("items") or ()):
        return False                        # something new failed or appeared
    if "free_bytes" in saved and "free_bytes" in now:
        if saved.get("drive") != now.get("drive"):
            return False
        drop = saved["free_bytes"] - now["free_bytes"]
        if drop >= max(GB, saved["free_bytes"] / 10):
            return False
    return True


class Dismissals:
    """{item id: {"status": ..., "fingerprint": ...}}, kept in ``path``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.items: dict[str, dict] = self._load()

    def _load(self) -> dict[str, dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        items = data.get("dismissed", {}) if isinstance(data, dict) else {}
        return {str(k): v for k, v in items.items() if isinstance(v, dict)}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text(json.dumps({"dismissed": self.items}, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            pass                            # kept for this run only

    def dismiss(self, entry: dict) -> bool:
        if not can_dismiss(entry):
            return False
        self.items[str(entry["id"])] = {"status": entry["status"], "fingerprint": fingerprint(entry.get("summary")),
                                        "facts": dict(entry.get("facts") or {})}
        self._save()
        return True

    def restore(self, item_id: str) -> bool:
        if self.items.pop(str(item_id), None) is None:
            return False
        self._save()
        return True

    def still_dismissed(self, entry: dict) -> bool:
        """True while this fresh result is the same (or a milder) problem."""
        saved = self.items.get(str(entry.get("id", "")))
        if saved is None or not can_dismiss(entry):
            return False
        if RANK.get(entry.get("status"), 0) > RANK.get(saved.get("status"), 0):
            return False
        if not facts_still_match(saved.get("facts") or {}, entry.get("facts") or {}):
            return False
        return fingerprint(entry.get("summary")) == saved.get("fingerprint")

    def forget_changed(self, entries: list[dict]) -> bool:
        """After new results: forget dismissals whose problem changed, got worse or
        went away. ``entries`` are fresh results only. True if anything was forgotten."""
        changed = False
        for entry in entries:
            item_id = str(entry.get("id", ""))
            if item_id in self.items and not self.still_dismissed(entry):
                del self.items[item_id]
                changed = True
        if changed:
            self._save()
        return changed

    def is_dismissed(self, entry: dict) -> bool:
        return str(entry.get("id", "")) in self.items and can_dismiss(entry)
