# SPDX-License-Identifier: GPL-3.0-or-later
"""The tester's guide only names what exists (Dec 28, 0.6.47, beta).

Every button, switch and page a step tells you to click ("quoted" in what to
do) is a real label in Everstead; every "Type: …" question gets the answer the
guide expects; and nothing a tester reads says "Horizon".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.system import tester_kit as kit

ROOT = Path(__file__).resolve().parent.parent
PLAN = kit.load_plan()

# Labels from other apps or the desktop, not Everstead's own.
NOT_OURS = set()


def _sources() -> str:
    parts = [p.read_text() for p in sorted((ROOT / "qml").glob("*.qml"))]
    parts += [p.read_text() for p in sorted((ROOT / "horizon").rglob("*.py"))]
    parts += [p.read_text() for p in sorted((ROOT / "horizon").rglob("*.json")) if p.name != "tester_plan.json"]
    return "\n".join(parts)


SOURCES = _sources()


def _quoted(text: str) -> list[str]:
    return [q for q in re.findall(r'"([^"]+)"', text)]


def _exists(label: str) -> bool:
    # "Look up … in the dictionary" is built around the word; check its pieces.
    return all(piece.strip() in SOURCES for piece in label.split("…") if piece.strip())


CLICKED = [(step.id, label) for _group, step in PLAN.steps() for label in _quoted(step.do)
           if label not in NOT_OURS]


def test_the_guide_quotes_labels():
    assert len(CLICKED) >= 15


@pytest.mark.parametrize("step_id, label", CLICKED)
def test_every_quoted_label_exists(step_id, label):
    assert _exists(label), f"{step_id}: {label!r} isn't a label in Everstead"


@pytest.mark.parametrize("step_id, label", [
    ("4.1", "Look up … in the dictionary"), ("6.6", "You cancelled the password prompt, so nothing was changed."),
    ("6.6", "Remove downloaded update files"), ("7.2", "What Everstead changed"),
    ("9.5", "Make Ctrl+Alt+Del open the close-an-app list…"), ("11.1", "Safely remove"),
    ("16.3", "Start Everstead when I log in"), ("3.8", "Include the questions Everstead didn't understand"),
])
def test_quoted_results_exist(step_id, label):
    step = {s.id: s for _g, s in PLAN.steps()}[step_id]
    assert label in step.do + step.expect and _exists(label)


# What each "Type: …" question in the guide must open (the closest-answer model
# off, so this is the plain matching every PC has).
EXPECTED = {
    "free up space": "free_space", "why is my pc slow": "pc_slow", "open Downloads": "find_files",
    "my computer is soooo slow": "pc_slow", "check my computer": "check_problems",
    "define serendipity": "dictionary", "how do you spell necesary": "dictionary",
    "what does sudo mean": "sudo_password", "where's my C: drive": "drive_letters",
    "dual boot with Windows": "dual_boot", "can I still run my Steam games and use Discord": "games_discord",
    "can I play Fortnite": "games_discord", "how do I play a non-Steam game": "other_games",
    "make it look like Windows 11": "windows_like", "download firefox": "windows_app",
    "what did Everstead change": "horizon_history", "close Text Editor": "close_app",
    "app frozen": "close_app", "close Everstead": "close_app", "ctrl alt delete": "close_app",
    "where's my usb": "usb_where", "safely remove": "usb_eject", "format usb": "usb_format",
    "tracker shield": "tracker_shield", "app won't open": "app_not_opening",
}


def _typed() -> list[str]:
    found = []
    for _group, step in PLAN.steps():
        for match in re.finditer(r"[Tt]ype: ([^.\n]+?)(?:\. |\.$|$| on Home)", step.do):
            found.append(match.group(1).strip())
    return found


def test_every_typed_question_is_checked():
    typed = _typed()
    assert typed and set(typed) <= set(EXPECTED), set(typed) - set(EXPECTED)


@pytest.fixture(scope="module")
def home():
    from horizon.assistant import assistant as assistant_module
    from horizon.assistant.assistant import AssistantService
    from tests.test_app_closer import NAMES, _Settings, wait_until
    app = QCoreApplication.instance() or QCoreApplication([])
    patch = pytest.MonkeyPatch()
    patch.setattr(assistant_module, "make_closest", lambda service: None)
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=None, find_app=lambda n: None,
                               close_apps=lambda: NAMES + [("gnome-text-editor", "Text Editor")])

    def ask(question):
        service.ask(question)
        wait_until(app, lambda: not service.busy, 30)
        return service.property("answer")
    yield ask
    pool.waitForDone()
    patch.undo()


@pytest.mark.parametrize("question", sorted(set(_typed())))
def test_typed_questions_get_the_guide_s_answer(home, question):
    answer = home(question)
    assert (answer["intentId"], answer["confident"]) == (EXPECTED[question], True), question


def _visible_text() -> list[tuple[str, str]]:
    texts = [("plan title", PLAN.title)]
    for group in PLAN.groups:
        texts += [(group.id, group.title), (group.id, group.intro), (group.id, group.needs)]
        for step in group.steps:
            texts += [(step.id, step.do), (step.id, step.expect), (step.id, step.terminal),
                      (step.id, step.terminal_expect)]
    guide = (ROOT / "tester" / "START HERE.html").read_text()
    texts.append(("START HERE.html", re.sub(r"<!--.*?-->", "", guide, flags=re.S)))
    panel = (ROOT / "qml" / "TesterPanel.qml").read_text()
    texts += [("TesterPanel.qml", t) for t in re.findall(r'"([^"\n]*)"', panel)]
    return texts


@pytest.mark.parametrize("where, text", [t for t in _visible_text() if t[1]])
def test_no_horizon_wording(where, text):
    assert not re.search(r"horizon", text, re.I) or "horizonTheme" in text or "HorizonStyle" in text, where


# Asking how to close Everstead itself, any capitalisation or wording (0.6.48 retest):
# Home's close-an-app answer, and the card says how to quit instead of listing apps.
CLOSE_SELF = ["close Everstead", "Close Everstead", "close everstead", "quit everstead", "exit Everstead",
              "shut down everstead", "how do I close everstead", "How do I close Everstead?", "QUIT EVERSTEAD"]


@pytest.mark.parametrize("question", CLOSE_SELF)
def test_close_everstead_says_how_to_quit(home, question, tmp_path):
    from horizon.actions.history import ActionHistory
    from horizon.app_closer import AppCloseService
    answer = home(question)
    assert (answer["intentId"], answer["confident"]) == ("close_app", True), question
    closer = AppCloseService(applications=[], history=ActionHistory(tmp_path / "history.jsonl"), scan=lambda: [],
                       pool=QThreadPool())
    assert closer.openFromQuestion(question) is True, question
    card = closer.property("card")
    assert card["state"] == "protected", question
    assert card["message"] == ("Everstead can't close itself from here. To quit it, choose Quit Everstead "
                               "in Settings or in its tray icon's menu.")


@pytest.mark.parametrize("question", ["shut down", "shut down my computer", "turn off wifi", "turn off bluetooth"])
def test_shut_down_alone_is_not_about_everstead(home, question):
    assert home(question)["intentId"] != "close_app", question
