# SPDX-License-Identifier: GPL-3.0-or-later
"""Words users see (0.6.54, Jan 1): "plain language", never "plain English",
and American spelling (color, maximized, license…). Checks the text people read:
sentences in Python, QML and JSON strings, and the guide, FAQ, README, package
files and tester's kit in full. Phrases people type on Home (intents' phrases and
keywords, the closest-answer examples) may keep any spelling, so "colour" and
"plain English" still find the right answer."""

import io
import json
import re
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

BRITISH = re.compile(
    r"\b(colours?|coloured|colourful|maximis(e|ed|ing)|minimis(e|ed|ing)|licences?|favourites?|"
    r"organis(e|ed|es|ing)|grey(ed)?|centred?|(un)?recognis(e|ed|es)|optimis(e|ed)|catalogue|"
    r"cancelled|cancelling|behaviour|personalis(e|ed))\b", re.IGNORECASE)
PLAIN_ENGLISH = re.compile(r"\bplain[- ]english\b", re.IGNORECASE)
# Where "English" means the language (the local AI is asked to answer in English), and
# what people may type: "control centre" opens Settings (horizon/task_apps.py).
ALLOWED = ("Plain English, no jargon", "control centre")
SKIP_JSON_KEYS = {"phrases", "keywords", "examples"}
SKIP_FILES = {"horizon/assistant/closest_examples.json", "horizon/assistant/closest_model.json"}
TEXT_FILES = ["docs/SETUP_GUIDE.md", "docs/FAQ.md", "README.md",
              "packaging/com.honeyhenhomestead.Everstead.desktop",
              "packaging/com.honeyhenhomestead.Everstead.metainfo.xml.in",
              "packaging/debian/control.in", "packaging/everstead.1"]


def _sentence(text: str) -> bool:
    return " " in text and len(re.findall(r"[A-Za-z]+", text)) >= 2


def _python_strings(path: Path):
    for token in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline):
        if token.type in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)):
            yield token.start[0], token.string


def _qml_strings(path: Path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip().startswith("//"):
            continue
        for match in re.finditer(r'"((?:[^"\\]|\\.)*)"', line):
            yield number, match.group(1)


def _json_strings(data, key=""):
    if key in SKIP_JSON_KEYS:
        return
    if isinstance(data, dict):
        for k, v in data.items():
            yield from _json_strings(v, k)
    elif isinstance(data, list):
        for v in data:
            yield from _json_strings(v, key)
    elif isinstance(data, str):
        yield 0, data


def _text_without_code(path: Path):
    text = re.sub(r"```.*?```|`[^`\n]*`", "", path.read_text(encoding="utf-8"), flags=re.S)
    for number, line in enumerate(text.splitlines(), 1):
        yield number, line


def shown_text():
    """(file, line, text) for every piece of text people may read."""
    files = sorted(ROOT.glob("qml/**/*.qml")) + sorted(ROOT.glob("horizon/**/*.py")) \
        + sorted(ROOT.glob("horizon/**/*.json")) + [ROOT / "main.py"]
    for path in files:
        rel = str(path.relative_to(ROOT))
        if rel in SKIP_FILES:
            continue
        if path.suffix == ".py":
            pieces = _python_strings(path)
        elif path.suffix == ".qml":
            pieces = _qml_strings(path)
        else:
            pieces = _json_strings(json.loads(path.read_text(encoding="utf-8")))
        for number, text in pieces:
            if _sentence(text):
                yield rel, number, text
    extra = [ROOT / name for name in TEXT_FILES] + sorted((ROOT / "tester").glob("*"))
    for path in extra:
        if path.is_file():
            for number, line in _text_without_code(path):
                yield str(path.relative_to(ROOT)), number, line


def _problems(pattern):
    return [f"{rel}:{number}: {pattern.search(text).group(0)}"
            for rel, number, text in shown_text()
            if pattern.search(text) and not any(allowed in text for allowed in ALLOWED)]


def test_plain_language_not_plain_english():
    assert _problems(PLAIN_ENGLISH) == []


def test_american_spelling():
    assert _problems(BRITISH) == []


def test_the_check_reads_what_people_see():
    seen = " ".join(text for _rel, _n, text in shown_text())
    assert "How your computer is doing, in plain language." in seen        # a QML string
    assert "Is Everstead available in other languages?" in seen             # the FAQ


@pytest.mark.parametrize("typed, intent", [
    ("plain english", "what_can_you_do"),
    ("plain language", "what_can_you_do"),
    ("explain in plain english", "explain_error"),
    ("is everstead in plain english", "what_can_you_do"),
])
def test_plain_english_still_works_on_home(typed, intent):
    from horizon.assistant.matcher import Matcher
    match = Matcher().match(typed)
    assert match.confident and match.intent.id == intent
