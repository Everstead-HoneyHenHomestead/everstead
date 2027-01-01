# SPDX-License-Identifier: GPL-3.0-or-later
"""Plain-language explanations for error messages (the Error explainer).

The explanations live in error_patterns.json next to this file: about 75
common messages, each with a title, an explanation, how serious it is,
what to do and, where Everstead can help, an action id, a page or a
Settings panel. Anything not on the list gets an honest "I don't
recognize this one" with safe general steps: never a guess.

Safety:
- Only analysed, never run or opened: nothing here executes, opens files
  or goes online.
- Bounded: text is cut to MAX_TEXT_CHARS / MAX_LINES / MAX_LINE_CHARS
  before matching, and every regex must use bounded repeats only
  ({m,n} or ?, never * or + or {n,}), checked when the file is loaded.
  That keeps matching fast whatever is pasted.

Words that differ between distros (the forum to ask on, the drivers tool)
come from DISTRO_WORDS, chosen by the os-release id (principle 6).
No Qt here.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

PATTERNS_FILE = Path(__file__).with_name("error_patterns.json")

MAX_TEXT_CHARS = 20_000
MAX_LINES = 400
MAX_LINE_CHARS = 1_000
MAX_REGEX_CHARS = 200
MAX_REPEAT = 200
MAX_THING_CHARS = 60

SERIOUSNESS = {
    "fine": "Nothing to worry about",
    # Only set by Recent problems (never in error_patterns.json): a one-off
    # drive hiccup, see horizon/system/drive_links.py.
    "info": "Worth knowing",
    "look": "Worth a look",
    "attention": "Needs attention",
    "unknown": "Not sure",
}
SERIOUSNESS_RANK = {"unknown": 0, "fine": 1, "info": 2, "look": 3, "attention": 4}

PAGES = {
    "health": "Open Health",
    "drives": "Open Drives",
    "devices": "Open Devices",
    "installApps": "Open Install apps",
    "settings": "Open Settings",
    "myFiles": "Open My Files",
}

# Where to ask, and the drivers tool, per distro (os-release ID).
DISTRO_WORDS: Mapping[str, Mapping[str, str]] = {
    "zorin": {"forum": "the Zorin Forum (forum.zorin.com)",
              "drivers_tool": "Software & Updates → Additional Drivers"},
    "ubuntu": {"forum": "Ask Ubuntu (askubuntu.com)",
               "drivers_tool": "Software & Updates → Additional Drivers"},
    "linuxmint": {"forum": "the Linux Mint Forums (forums.linuxmint.com)",
                  "drivers_tool": "Driver Manager"},
    "pop": {"forum": "the Pop!_OS community (chat.pop-os.org)",
            "drivers_tool": "the Pop!_Shop (search for “NVIDIA”)"},
}
DEFAULT_WORDS = {"forum": "your Linux system's help forum",
                 "drivers_tool": "your system's driver settings"}

UNKNOWN_TITLE = "I don't recognize this one"
UNKNOWN_EXPLANATION = (
    "Everstead has plain-language explanations for common messages, and this isn't one of "
    "them. It won't guess what it means."
)


UNKNOWN_STEPS = (
    "If an app showed this, close the app and open it again.",
    "Install all updates: they fix many problems.",
    "Restart your computer if it keeps happening.",
    "Use “Copy for a help forum” to ask on {forum}. Personal details are removed first.",
)
UNKNOWN_ACTION = "open_software_updater"

# Signs that pasted text is an error message (for the Home command bar).
_ERRORISH = re.compile(
    r"\b(error|warning|fatal|critical|exception|panic)\s{0,2}[:\]!]|^E: |\bfailed\b|\bfailure\b"
    r"|traceback|\berrno\b|segfault|core dumped|denied|not found|cannot |can't |unable to"
    r"|\[\s{0,6}\d{1,7}\.\d{3,7}\]|0x[0-9a-f]{4,16}|\bexit (code|status) [1-9]",
    re.IGNORECASE | re.MULTILINE,
)


_MACHINE_START = re.compile(r"^\s{0,4}(\[|[\w./()-]{1,30}( [\w./-]{1,20})?(\[\d{1,10}\])?:|E: |W: )")


class PatternError(ValueError):
    """A pattern in the data file isn't safe or complete."""


def check_regex(text: str) -> None:
    """Raise PatternError unless the regex is short and only uses bounded repeats."""
    if not isinstance(text, str) or not text or len(text) > MAX_REGEX_CHARS:
        raise PatternError(f"regex missing or longer than {MAX_REGEX_CHARS} characters")
    in_class = False
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\":
            if i + 1 < len(text) and text[i + 1].isdigit() and text[i + 1] != "0" and not in_class:
                raise PatternError(f"back-references aren't allowed: {text}")
            i += 2
            continue
        if in_class:
            if char == "]":
                in_class = False
        elif char == "[":
            in_class = True
            if text[i + 1:i + 2] == "]":       # "[]...]" starts with a literal ]
                i += 1
        elif char in "*+":
            raise PatternError(f"unbounded repeat ({char}) in: {text}")
        elif char == "{":
            found = re.match(r"\{(\d{1,3})(,(\d{1,3}))?\}", text[i:])
            if not found:
                raise PatternError(f"repeat must be {{m,n}} in: {text}")
            high = int(found.group(3) if found.group(2) else found.group(1))
            if high > MAX_REPEAT:
                raise PatternError(f"repeat larger than {MAX_REPEAT} in: {text}")
            i += len(found.group(0))
            continue
        elif char == "(" and text[i + 1:i + 3] in ("?=", "?!") or text[i:i + 4] in ("(?<=", "(?<!"):
            raise PatternError(f"look-arounds aren't allowed: {text}")
        i += 1
    try:
        re.compile(text)
    except re.error as error:
        raise PatternError(f"{error}: {text}") from error


@dataclass(frozen=True)
class Pattern:
    """One known kind of message."""

    id: str
    title: str
    explanation: str
    seriousness: str
    steps: tuple[str, ...]
    regexes: tuple[re.Pattern, ...]
    thing: str = ""
    action: str = ""
    page: str = ""
    panel: str = ""
    hide_in_recent: bool = False


@dataclass
class Found:
    """A pattern that matched a line, and what it captured."""

    pattern: Pattern
    line: str
    thing: str = ""


def _clean_thing(value: str | None) -> str:
    if not value:
        return ""
    text = "".join(ch for ch in str(value) if ch.isprintable()).strip(" '\"")
    return text[:MAX_THING_CHARS]


def parse_patterns(data: Mapping) -> list[Pattern]:
    """Patterns from the JSON data; raises PatternError for anything unsafe or incomplete."""
    patterns: list[Pattern] = []
    seen: set[str] = set()
    for entry in data.get("patterns", []):
        if not isinstance(entry, Mapping):
            raise PatternError("each pattern must be an object")
        pattern_id = str(entry.get("id", ""))
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", pattern_id) or pattern_id in seen:
            raise PatternError(f"bad or repeated id: {pattern_id!r}")
        seen.add(pattern_id)
        for key in ("title", "explanation"):
            if not str(entry.get(key, "")).strip():
                raise PatternError(f"{pattern_id}: {key} is missing")
        seriousness = entry.get("seriousness")
        if seriousness not in ("fine", "look", "attention"):
            raise PatternError(f"{pattern_id}: seriousness must be fine, look or attention")
        steps = entry.get("steps") or []
        if not steps or not all(isinstance(step, str) and step.strip() for step in steps):
            raise PatternError(f"{pattern_id}: needs at least one step")
        regexes = entry.get("match") or []
        if not regexes:
            raise PatternError(f"{pattern_id}: needs at least one regex")
        for regex in regexes:
            check_regex(regex)
        page = str(entry.get("page", ""))
        if page and page not in PAGES:
            raise PatternError(f"{pattern_id}: unknown page {page!r}")
        patterns.append(Pattern(
            id=pattern_id,
            title=str(entry["title"]),
            explanation=str(entry["explanation"]),
            seriousness=seriousness,
            steps=tuple(str(step) for step in steps),
            regexes=tuple(re.compile(regex, re.IGNORECASE) for regex in regexes),
            thing=str(entry.get("thing", "")),
            action=str(entry.get("action", "")),
            page=page,
            panel=str(entry.get("panel", "")),
            hide_in_recent=bool(entry.get("hide_in_recent", False)),
        ))
    return patterns


_cache: dict[Path, list[Pattern]] = {}


def load_patterns(path: Path = PATTERNS_FILE) -> list[Pattern]:
    """The pattern library (read once). Empty if the file is missing or broken."""
    path = Path(path)
    if path not in _cache:
        try:
            _cache[path] = parse_patterns(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            _cache[path] = []
    return _cache[path]


def bounded_lines(text: str) -> list[str]:
    """The text as at most MAX_LINES lines of at most MAX_LINE_CHARS each."""
    text = str(text or "")[:MAX_TEXT_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    lines = [line[:MAX_LINE_CHARS] for line in text.split("\n")]
    return [line for line in lines if line.strip()][:MAX_LINES]


def match_line(line: str, patterns: Sequence[Pattern]) -> Found | None:
    """The first pattern (in file order) matching this line, or None."""
    line = str(line or "")[:MAX_LINE_CHARS]
    for pattern in patterns:
        for regex in pattern.regexes:
            found = regex.search(line)
            if found:
                thing = _clean_thing(found.groupdict().get("thing"))
                return Found(pattern, line.strip(), thing)
    return None


def find_all(text: str, patterns: Sequence[Pattern]) -> list[Found]:
    """Every distinct pattern found in the text, best first (file order = most specific first)."""
    found: dict[str, Found] = {}
    for line in bounded_lines(text):
        hit = match_line(line, patterns)
        if hit and hit.pattern.id not in found:
            found[hit.pattern.id] = hit
    order = {pattern.id: index for index, pattern in enumerate(patterns)}
    return sorted(found.values(), key=lambda hit: order[hit.pattern.id])


def looks_like_error(text: str, patterns: Sequence[Pattern] | None = None) -> bool:
    """Long or multi-line text that looks like an error message (for the Home command bar)."""
    text = str(text or "").strip()
    if len(text) < 20:
        return False
    patterns = patterns if patterns is not None else load_patterns()
    sample = text[:MAX_TEXT_CHARS]
    if "\n" not in text and len(text) < 120:
        # A shorter single line counts only if it's a known message that reads like
        # machine output (a "program:" or "[" near the start), not a typed question.
        return (len(text) >= 50 and bool(_MACHINE_START.search(text[:40]))
                and bool(find_all(sample, patterns)))
    if _ERRORISH.search(sample):
        return True
    return bool(find_all(sample, patterns))


def words_for(distro_id: str) -> dict[str, str]:
    """Distro-specific words used in steps ({forum}, {drivers_tool})."""
    return dict(DISTRO_WORDS.get(str(distro_id or "").lower(), DEFAULT_WORDS))


def _fill(text: str, values: Mapping[str, str]) -> str:
    return re.sub(r"\{(\w{1,20})\}", lambda m: values.get(m.group(1), m.group(0)), text)


def _sentence_start(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def describe(found: Found, distro_id: str = "", distro_name: str = "Linux") -> dict:
    """A matched pattern as plain data for the page."""
    pattern = found.pattern
    values = words_for(distro_id)
    values["distro"] = distro_name or "Linux"
    values["thing"] = found.thing or pattern.thing or "it"
    title = _sentence_start(_fill(pattern.title, values))
    explanation = _fill(pattern.explanation, values)
    if explanation.startswith(values["thing"]):
        explanation = _sentence_start(explanation)
    return {
        "known": True,
        "id": pattern.id,
        "title": title,
        "explanation": explanation,
        "seriousness": pattern.seriousness,
        "seriousnessText": SERIOUSNESS[pattern.seriousness],
        "steps": [_fill(step, values) for step in pattern.steps],
        "actionId": pattern.action,
        "page": pattern.page,
        "pageTitle": PAGES.get(pattern.page, ""),
        "panel": pattern.panel,
        "line": found.line[:300],
        "also": [],
    }


def unknown(distro_id: str = "") -> dict:
    """The honest answer for a message Everstead doesn't know."""
    values = words_for(distro_id)
    return {
        "known": False,
        "id": "",
        "title": UNKNOWN_TITLE,
        "explanation": UNKNOWN_EXPLANATION,
        "seriousness": "unknown",
        "seriousnessText": SERIOUSNESS["unknown"],
        "steps": [_fill(step, values) for step in UNKNOWN_STEPS],
        "actionId": UNKNOWN_ACTION,
        "page": "",
        "pageTitle": "",
        "panel": "",
        "line": "",
        "also": [],
    }


def explain(text: str, patterns: Sequence[Pattern] | None = None,
            distro_id: str = "", distro_name: str = "Linux") -> dict:
    """Everstead's reading of a pasted message: the best match (plus up to 3 others),
    or the honest "I don't recognize this one"."""
    patterns = patterns if patterns is not None else load_patterns()
    hits = find_all(text, patterns)
    if not hits:
        return unknown(distro_id)
    result = describe(hits[0], distro_id, distro_name)
    result["also"] = [describe(hit, distro_id, distro_name)["title"] for hit in hits[1:4]]
    return result


def known_ids(patterns: Iterable[Pattern] | None = None) -> list[str]:
    return [pattern.id for pattern in (patterns if patterns is not None else load_patterns())]
