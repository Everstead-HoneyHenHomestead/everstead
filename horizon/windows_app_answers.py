# SPDX-License-Identifier: GPL-3.0-or-later
"""Home search answers for Windows app names (Dec 26, 0.6.14).

Someone types "Microsoft Word", "Photoshop" or "I need Outlook": Everstead
answers with what to use on Linux. Sources, in order:

1. Everstead's own list (horizon/system/windows_alternatives.json, GPL), on
   every system. Its names, its "match" words and its "search" words count.
2. Zorin OS's list, read in place on Zorin only (horizon/system/zorin_app_db.py),
   for names Everstead's list doesn't have.

A name only counts when it is the whole question, give or take a few
everyday words ("I need", "install", "for Linux"), so "word count" or "open a
Word document" never match. A website is only offered when there is no Linux
app, and the answer says that it opens a website. Nothing here runs or
installs anything: the buttons open Install apps, where every install goes
through its own approval card.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from horizon.system import zorin_app_db
from horizon.windows_programs import ALTERNATIVES_FILE, Known, _pattern_matches, _words, load_known

# Everyday words around an app's name in a question; nothing else may be left.
FILLER = frozenset("""
    i i'm im need want wanna use used using to where whereas is s how do does can could get got install
    installing download open run find there a an the my me for on in with of linux windows version
    alternative alternatives replacement replace instead app apps application program programs software
    what about please like work works zorin ubuntu mint pop os desktop pc computer free here
    which should equivalent similar
""".split())

HEADINGS = {
    "same": "{name} is made for Linux too",
    "steam": "{name} works best through Steam",
    "horizon": "Everstead can do this",
    "alternative": "On Linux, use another app instead of {name}",
    "web": "{name} works through its website",
}


def _matches_whole(key: str, question: str) -> int:
    """How many words of ``key`` matched if the question is just that name plus
    everyday words; 0 if not."""
    key_words = _words(key.rstrip("*"))
    if not key_words or not _pattern_matches(key, question):
        return 0
    asked = question.split()
    named = key_words.split()
    # Take the name out once (the last word may be longer with a trailing *).
    for start in range(len(asked) - len(named) + 1):
        window = asked[start:start + len(named)]
        if window[:-1] == named[:-1] and (window[-1] == named[-1] or
                                          (key.endswith("*") and window[-1].startswith(named[-1]))):
            rest = asked[:start] + asked[start + len(named):]
            if all(word in FILLER for word in rest):
                return len(named)
    return 0


def _everstead_keys(entry: Known) -> list[str]:
    return [entry.name, *entry.patterns, *entry.search]


def _from_everstead(entry: Known) -> dict:
    return {
        "source": "everstead",
        "sourceNote": "",
        "name": entry.name,
        "kind": entry.kind,
        "heading": HEADINGS.get(entry.kind, HEADINGS["alternative"]).format(name=entry.name),
        "reason": entry.reason,
        "alternatives": [dict(a) for a in entry.alternatives],
        "page": entry.page,
        "web": None,
    }


def _from_zorin(app: zorin_app_db.ZorinApp) -> dict:
    answer = {
        "source": "zorin",
        "sourceNote": "From Zorin OS's own list of Windows apps.",
        "name": app.name,
        "alternatives": [],
        "page": "",
        "web": None,
    }
    if app.has_linux_app:
        linux = app.linux_name or app.name
        kind = "alternative" if app.linux_name else "same"
        reason = (f"{app.name} is made for Linux too, so you don't need the Windows version." if kind == "same"
                  else f"On Linux, you can use {linux} instead.")
        answer.update(kind=kind, reason=reason,
                      alternatives=[{"id": app.app_id, "name": linux, "sameFiles": False}])
    else:
        host = urlsplit(app.web_href).hostname or ""
        answer.update(kind="web",
                      reason=app.web_message or f"{app.name} has no Linux app to install, but its website can help.",
                      web={"href": app.web_href, "host": host,
                           "note": f"Opens {host} in your web browser. This uses the internet."})
    answer["heading"] = HEADINGS[answer["kind"]].format(name=app.name)
    return answer


def find(question: str, known: list[Known], zorin: list[zorin_app_db.ZorinApp]) -> dict | None:
    """The answer for a question that is a Windows app's name, or None."""
    asked = _words(question)
    if not asked or len(asked.split()) > 10:
        return None
    best: tuple[int, Known] | None = None
    for entry in known:
        for key in _everstead_keys(entry):
            score = _matches_whole(key, asked)
            if score and (best is None or score > best[0]):
                best = (score, entry)
    if best is not None:
        return _from_everstead(best[1])
    found: tuple[int, int, zorin_app_db.ZorinApp] | None = None
    for app in zorin:
        score = _matches_whole(app.name, asked)
        # More words matched wins; then a Linux app over a website.
        if score and (found is None or (score, app.has_linux_app) > found[:2]):
            found = (score, int(app.has_linux_app), app)
    return _from_zorin(found[2]) if found else None


class WindowsAppAnswers:
    """Loads both lists once, on first use (off the GUI thread: Home search's job)."""

    def __init__(self, known_path: Path = ALTERNATIVES_FILE,
                 zorin_loader: Callable[[], list] = zorin_app_db.load) -> None:
        self._known_path = known_path
        self._zorin_loader = zorin_loader
        self._lists: tuple[list, list] | None = None
        self._lock = threading.Lock()

    def _get_lists(self) -> tuple[list, list]:
        with self._lock:
            if self._lists is None:
                try:
                    zorin = list(self._zorin_loader())
                except Exception:
                    zorin = []
                self._lists = (load_known(self._known_path), zorin)
            return self._lists

    def find(self, question: str) -> dict | None:
        known, zorin = self._get_lists()
        return find(question, known, zorin)
