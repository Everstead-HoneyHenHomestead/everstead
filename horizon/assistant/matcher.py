# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns a typed question into the best matching intent from intents.json.

No AI and nothing executed: the question is only compared with a fixed
phrase library. Each intent is scored by
- phrase similarity: how many meaningful words it shares with the
  intent's example phrases (after lower-casing, simple stemming and a
  small synonym list), and
- keyword overlap: whether the question uses the intent's keywords.

Below CONFIDENCE_THRESHOLD the matcher says it isn't sure, and the
Assistant answers honestly instead of guessing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

INTENTS_FILE = Path(__file__).with_name("intents.json")

CONFIDENCE_THRESHOLD = 0.45
PHRASE_WEIGHT = 0.6
KEYWORD_WEIGHT = 0.4
MAX_QUESTION_LENGTH = 300

# Pages, settings panels and fields an intent may name (checked on load).
PAGES = ("health", "applications", "installApps", "myFiles", "devices", "settings", "help",
         "explainError", "recentProblems", "vault", "trackerShield",
         "privacy", "printerFix", "drivers", "sendFile")

CONTRACTIONS = {
    "isn't": "is not", "aren't": "are not", "won't": "will not", "can't": "can not",
    "cannot": "can not", "doesn't": "does not", "don't": "do not", "didn't": "did not",
    "wont": "will not", "cant": "can not", "doesnt": "does not", "dont": "do not",
    "isnt": "is not", "it's": "it is", "what's": "what is", "where's": "where is",
    "i'm": "i am", "there's": "there is", "how's": "how is",
}

# Small words that carry no meaning for matching.
STOP_WORDS = frozenset("""
a an the is are was were be been being am do does did doing have has had
i me my mine you your yours we our us it its this that these those there
what why how where when who which can could would should will shall may might
to of in on at for from with by about into over up down out off again
and or but so if then than too very just really please hey hi hello
some any all much many more most there here get got make made
help tell show let
""".split())

# Different words for the same thing all map to one word.
SYNONYMS = {
    "pc": "computer", "laptop": "computer", "machine": "computer", "desktop": "computer",
    "system": "computer", "zorin": "computer_name", "mint": "computer_name",
    "ubuntu": "computer_name", "pop": "computer_name",
    "laggy": "slow", "lag": "slow", "lagging": "slow", "sluggish": "slow", "crawl": "slow",
    "slowly": "slow", "slower": "slow", "freezing": "freeze", "frozen": "freeze",
    "hang": "freeze", "hanging": "freeze", "unresponsive": "freeze",
    "storage": "space", "room": "space", "disk": "space", "drive": "space",
    "gigabytes": "space", "full": "space",
    "delete": "clean", "cleanup": "clean", "tidy": "clean", "junk": "clean",
    "rubbish": "clean", "clear": "clean", "remove": "clean",
    "overheating": "hot", "overheat": "hot", "heat": "hot", "warm": "hot", "burning": "hot",
    "temperature": "hot", "temperatures": "hot", "temp": "hot",
    "noisy": "loud", "noise": "loud", "fans": "fan", "whirring": "loud",
    "audio": "sound", "speaker": "sound", "speakers": "sound", "volume": "sound",
    "headphones": "sound", "headphone": "sound", "mute": "sound", "muted": "sound",
    "silent": "sound", "hear": "sound",
    "wifi": "wifi", "wi": "wifi", "wireless": "wifi", "internet": "wifi",
    "online": "wifi", "network": "wifi", "router": "wifi", "connection": "wifi",
    "printer": "print", "printing": "print", "prints": "print", "printers": "print",
    "program": "app", "programs": "app", "application": "app", "applications": "app",
    "software": "app", "apps": "app",
    "download": "download", "downloaded": "download", "downloads": "download",
    "document": "file", "documents": "file", "folder": "file", "folders": "file",
    "photos": "file", "pictures": "file",
    "snapshot": "restore", "backup": "restore", "restore": "restore",
    "upgrade": "update", "upgrades": "update", "patch": "update", "patches": "update",
    "rollback": "undo", "revert": "undo", "reverse": "undo",
    "changed": "change", "changes": "change", "history": "change", "log": "change",
    "broken": "problem", "issue": "problem", "issues": "problem", "wrong": "problem",
    "error": "problem", "errors": "problem", "fault": "problem", "trouble": "problem",
    "healthy": "health", "ok": "health", "okay": "health", "fine": "health",
    "preferences": "setting", "options": "setting", "configure": "setting",
    "settings": "setting",
}

_WORD = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    """A tiny English stemmer: enough that "freezes", "freezing" and "freeze" meet."""
    for suffix, replacement in (
        ("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""), ("ly", ""),
    ):
        if suffix == "ed" and word.endswith("eed"):
            continue      # "speed", "need"
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)] + replacement
            break
    if word.endswith("e") and len(word) >= 4:
        word = word[:-1]
    return word


def normalise(text: str) -> str:
    text = str(text or "")[:MAX_QUESTION_LENGTH].lower()
    text = text.replace("’", "'").replace("wi-fi", "wifi").replace("wi fi", "wifi")
    for short, full in CONTRACTIONS.items():
        text = re.sub(r"\b" + re.escape(short) + r"\b", full, text)
    return text


def meaningful_words(text: str) -> list[str]:
    """The words that matter, synonym-mapped and stemmed, in order."""
    words = []
    for word in _WORD.findall(normalise(text).replace("'", "")):
        if word in STOP_WORDS:
            continue
        # Synonym, then stem, then synonym again, always in that order, so
        # "freezes", "freezing" and "frozen" all end up as the same word.
        word = SYNONYMS.get(word, word)
        word = stem(word)
        word = SYNONYMS.get(word, word)
        if word not in STOP_WORDS and word not in words:
            words.append(word)
    return words


@dataclass(frozen=True)
class Intent:
    id: str
    phrases: tuple[str, ...]
    keywords: tuple[str, ...]
    answer: str
    checks: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    panel: str = ""             # an approved Settings panel, or "auto"
    page: str = ""              # an Everstead page to offer
    apps: tuple[str, ...] = ()  # desktop ids to offer to open (first one installed)
    show_history: bool = False
    help_topic: str = ""
    # "Get <app>…" buttons: Install apps' details page, then its usual approval (0.6.27).
    get_apps: tuple[tuple[str, str], ...] = ()      # (catalog id, name)
    # One fixed https link the answer offers, opened only when clicked (0.6.27).
    link: tuple[str, str, str] = ()                 # (button text, https address, note)
    panel_title: str = ""                           # the Settings button's text, if not "Open <panel> settings"
    panel_if_no_app: bool = False                   # the Settings button only when none of apps is installed
    # A different answer on one distro: ((word in the distro's name, answer), ...) (0.6.28).
    answer_by_distro: tuple[tuple[str, str], ...] = ()
    # A different link on one distro: ((word in the distro's name, (text, url, note)), ...) (0.6.38).
    link_by_distro: tuple[tuple[str, tuple[str, str, str]], ...] = ()
    # A second fixed https link (0.6.39: "check a game's anti-cheat").
    extra_link: tuple[str, str, str] = ()
    phrase_words: tuple[frozenset, ...] = field(default=(), compare=False, repr=False)
    keyword_words: frozenset = field(default=frozenset(), compare=False, repr=False)


@dataclass(frozen=True)
class Match:
    intent: Intent | None
    score: float
    confident: bool
    runner_up: Intent | None = None


class IntentLibraryError(ValueError):
    """intents.json is broken (a test checks the real file never is)."""


def _intent_from(data: dict) -> Intent:
    if not isinstance(data, dict):
        raise IntentLibraryError("Each intent must be an object.")
    try:
        intent_id = str(data["id"])
        phrases = tuple(str(p) for p in data["phrases"])
        answer = str(data["answer"])
    except (KeyError, TypeError) as error:
        raise IntentLibraryError(f"Intent is missing a field: {error}") from error
    if not phrases or not answer.strip():
        raise IntentLibraryError(f"Intent {intent_id} needs phrases and an answer.")
    keywords = tuple(str(k) for k in data.get("keywords", ()))
    try:
        get_apps = tuple((str(a["id"]), str(a["name"])) for a in data.get("get_apps", ()))
    except (KeyError, TypeError) as error:
        raise IntentLibraryError(f"Intent {intent_id}: each of get_apps needs an id and a name.") from error
    link_data = data.get("link")
    link: tuple = ()
    if link_data:
        if not isinstance(link_data, dict) or not str(link_data.get("url", "")).startswith("https://"):
            raise IntentLibraryError(f"Intent {intent_id}: link needs an https:// url.")
        link = (str(link_data.get("text", "Open the website")), str(link_data["url"]),
                str(link_data.get("note", "")))
    extra_data = data.get("extra_link")
    extra_link: tuple = ()
    if extra_data:
        if not isinstance(extra_data, dict) or not str(extra_data.get("url", "")).startswith("https://"):
            raise IntentLibraryError(f"Intent {intent_id}: extra_link needs an https:// url.")
        extra_link = (str(extra_data.get("text", "Open the website")), str(extra_data["url"]),
                      str(extra_data.get("note", "")))
    link_by_distro = []
    for word, item in dict(data.get("link_by_distro", {})).items():
        if not isinstance(item, dict) or not str(item.get("url", "")).startswith("https://"):
            raise IntentLibraryError(f"Intent {intent_id}: each link_by_distro needs an https:// url.")
        link_by_distro.append((str(word), (str(item.get("text", "Open the website")), str(item["url"]),
                                           str(item.get("note", "")))))
    keyword_words = frozenset(w for k in keywords for w in meaningful_words(k))
    return Intent(
        id=intent_id,
        phrases=phrases,
        keywords=keywords,
        answer=answer,
        checks=tuple(str(c) for c in data.get("checks", ())),
        actions=tuple(str(a) for a in data.get("actions", ())),
        steps=tuple(str(s) for s in data.get("steps", ())),
        panel=str(data.get("panel", "")),
        page=str(data.get("page", "")),
        apps=tuple(str(a) for a in data.get("apps", ())),
        show_history=bool(data.get("show_history", False)),
        help_topic=str(data.get("help_topic", "")),
        get_apps=get_apps,
        link=link,
        panel_title=str(data.get("panel_title", "")),
        panel_if_no_app=bool(data.get("panel_if_no_app", False)),
        answer_by_distro=tuple((str(k), str(v)) for k, v in dict(data.get("answer_by_distro", {})).items()),
        link_by_distro=tuple(link_by_distro),
        extra_link=extra_link,
        phrase_words=tuple(frozenset(meaningful_words(p)) for p in phrases),
        keyword_words=keyword_words,
    )


def load_intents(path: Path = INTENTS_FILE) -> list[Intent]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise IntentLibraryError(f"Couldn't read {path}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("intents"), list):
        raise IntentLibraryError("intents.json must hold {\"intents\": [...]}")
    intents = [_intent_from(item) for item in data["intents"]]
    ids = [intent.id for intent in intents]
    if len(ids) != len(set(ids)):
        raise IntentLibraryError("Intent ids must be unique.")
    return intents


def _dice(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return 2 * len(a & b) / (len(a) + len(b))


def score_intent(words: list[str], intent: Intent, text: str = "") -> float:
    """0 (no match) to 1 (one of its own phrases, word for word)."""
    normal = " ".join(_WORD.findall(normalise(text).replace("'", "")))
    for phrase in intent.phrases:
        if normal and normal == " ".join(_WORD.findall(normalise(phrase).replace("'", ""))):
            return 1.0
    if not words:
        return 0.0
    phrase = max((_dice(words, p) for p in intent.phrase_words), default=0.0)
    hits = len(intent.keyword_words & set(words))
    keyword = 1.0 if hits >= 2 else 0.7 if hits == 1 else 0.0
    return round(PHRASE_WEIGHT * phrase + KEYWORD_WEIGHT * keyword, 3)


class Matcher:
    """Finds the best intent for a question."""

    def __init__(self, intents: list[Intent] | None = None,
                 threshold: float = CONFIDENCE_THRESHOLD) -> None:
        self.intents = list(intents) if intents is not None else load_intents()
        self.threshold = threshold
        self._by_id = {intent.id: intent for intent in self.intents}

    def get(self, intent_id: str) -> Intent | None:
        return self._by_id.get(intent_id)

    def match(self, question: str) -> Match:
        words = meaningful_words(question)
        scored = sorted(
            ((score_intent(words, intent, question), index, intent)
             for index, intent in enumerate(self.intents)),
            key=lambda item: (-item[0], item[1]),
        )
        if not scored or scored[0][0] <= 0:
            return Match(None, 0.0, False)
        best_score, _, best = scored[0]
        runner_up = scored[1][2] if len(scored) > 1 and scored[1][0] > 0 else None
        return Match(best, best_score, best_score >= self.threshold, runner_up)
