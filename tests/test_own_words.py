"""A tester's own-words questions through the real Home search, with the real
plain-language model (0.6.27; tests/data/closest_eval.json "own_words"), and
Linux-word questions ("what does sudo mean"). Skipped if the model isn't here."""

import json
import time
from pathlib import Path

import pytest

from horizon.assistant import closest as cl
from horizon.assistant import linux_words
from horizon.assistant.matcher import load_intents
from horizon.task_apps import TASKS

EVAL = json.loads((Path(__file__).parent / "data" / "closest_eval.json").read_text())


class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant.assistant import AssistantService

    manifest = cl.load_manifest()
    if not all((cl.model_folder(manifest) / f["name"]).is_file() for f in manifest["files"].values()):
        pytest.skip("the plain-language model isn't on this PC (packaging/fetch-closest-model.sh)")
    app = QCoreApplication.instance() or QCoreApplication([])
    closest = cl.ClosestAnswers(lambda: cl.answer_phrases(load_intents(), TASKS),
                                cache_dir=tmp_path_factory.mktemp("cache"))
    assert closest.load(), closest.problem
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               find_app=lambda name: None, closest=closest,
                               not_understood_log=_NoLog())

    def run(question):
        service.ask(question)
        end = time.monotonic() + 10
        while service.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        return service.property("answer")
    yield run
    pool.waitForDone()


class _NoLog:
    def add(self, *a): pass
    def note_choice(self, *a): pass
    def text(self): return ""
    def clear(self): pass


@pytest.mark.parametrize("case", EVAL["own_words"], ids=lambda c: c["q"][:40])
def test_own_words_question(ask, case):
    answer = ask(case["q"])
    if "intent" in case:
        assert (answer["intentId"], answer["confident"]) == (case["intent"], True)
    elif "task" in case:
        assert (answer.get("taskApp") or {}).get("task") == case["task"]
    elif "closest_has" in case:
        assert answer["intentId"] == "closest_matches"
        assert case["closest_has"] in [c["label"] for c in answer["choices"]]
    else:
        assert answer["confident"] is False


def test_games_answer_offers_steam_discord_and_protondb(ask):
    answer = ask("Can I still run my Steam games and use Discord on Linux?")
    assert [a["name"] for a in answer["getApps"]] == ["Steam", "Discord"]
    assert answer["link"]["url"] == "https://www.protondb.com"
    assert "anti-cheat" in answer["answer"] and "Proton" in answer["answer"]


def test_no_terminal_answer_doesnt_offer_terminal(ask):
    for question in ("Do I actually have to use the terminal for everything, or can I just click around?",
                     "do i need the terminal"):
        answer = ask(question)
        assert answer["intentId"] == "no_terminal" and answer["taskApp"] is None
        assert answer["answer"].startswith("No.")
    assert (ask("open terminal").get("taskApp") or {}).get("task") == "terminal"   # still opens it


def test_sudo_answer_compares_with_windows(ask):
    answer = ask("what does sudo mean")
    assert answer["intentId"] == "sudo_password"
    assert "Do you want to allow this app to make changes" in answer["answer"]
    assert "approval cards" in answer["answer"]


@pytest.mark.parametrize("question, intent", [
    ("what is a distro", "what_is_linux"),
    ("what is linux", "what_is_linux"),
    ("what is the terminal", "no_terminal"),
    ("what is firmware", "firmware"),
    ("whats flatpak", "linux_word"),
    ("what does apt mean", "linux_word"),
    ("define kernel", "linux_word"),
    ("what is a repo", "linux_word"),
    ("what does root mean", "sudo_password"),
    ("what is proton", "games_discord"),
    ("what are drivers", "drivers"),
])
def test_what_does_linux_word_mean(ask, question, intent):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == (intent, True)
    assert answer["chips"] and answer["answer"]


def test_linux_words_rule():
    assert linux_words.word_in("What does sudo mean, and why does it ask?").intent == "sudo_password"
    for other in ("what is the weather", "what does this error mean", "what is my ip address", "what time is it"):
        assert linux_words.word_in(other) is None, other
    intents = {i.id for i in load_intents()}
    assert all(w.intent in intents for w in linux_words.WORDS if w.intent)
    assert all(w.define and (bool(w.intent) != bool(w.more)) for w in linux_words.WORDS)


# Every Linux word's answer starts with its one-sentence definition (0.6.28).

@pytest.mark.parametrize("word", linux_words.WORDS, ids=lambda w: w.words[0])
def test_each_word_answer_starts_with_its_definition(ask, word):
    defined = word.define
    assert defined.endswith(".") and defined.count(". ") <= 1, defined   # one sentence (distro: two short)
    for name in word.words[:2]:
        answer = ask(f"what does {name} mean")
        assert answer["confident"], name
        assert answer["answer"].startswith(defined), (name, answer["answer"][:120])
        rest = answer["answer"][len(defined):]
        assert defined not in rest, name                        # never said twice
        assert not rest.lstrip().startswith(("Yes.", "No.")), name


def test_distro_definition_then_the_zorin_explanation(ask):
    answer = ask("what is a distro")
    assert answer["answer"].startswith("A distro (short for distribution) is one complete version of Linux")
    assert "Your computer runs Zorin OS, a free operating system built on Linux." in answer["answer"]


def test_word_answers_keep_their_buttons(ask):
    assert [a["name"] for a in ask("what is proton")["getApps"]] == ["Steam", "Discord"]
    assert ask("what are drivers")["intentId"] == "drivers"


def test_windows_11_look_answer(ask):
    answer = ask("Which Linux distro looks and feels the most like Windows 11?")
    assert answer["intentId"] == "windows_like"
    assert answer["answer"].startswith("You're already using one. Zorin OS is designed to feel familiar")
    assert "Zorin Appearance" in answer["answer"] and "Linux Mint" in answer["answer"]
    assert answer["apps"] == ["zorin-appearance.desktop"]
    assert (answer["panel"], answer["panelTitle"], answer["panelIfNoApp"]) == (
        "background", "Open Appearance settings", True)
    assert ask("make it look like windows")["intentId"] == "windows_like"


def test_windows_11_look_on_other_distros():
    from horizon.assistant.assistant import build_answer
    from horizon.assistant.matcher import Match
    intent = next(i for i in load_intents() if i.id == "windows_like")
    for distro in ("Ubuntu", "Linux Mint", "Pop!_OS"):
        text = build_answer("make it look like windows", Match(intent, 1.0, True), distro, [])["answer"]
        assert "You're already using one" not in text and f"how {distro} looks" in text
    zorin = build_answer("make it look like windows", Match(intent, 1.0, True), "Zorin OS", [])["answer"]
    assert zorin.startswith("You're already using one.")


def test_windows_media_player_still_gets_the_windows_app_answer_without_the_model():
    from horizon.assistant.assistant import windows_app_for
    from horizon.assistant.matcher import Matcher
    from horizon.system.zorin_app_db import ZorinApp
    from horizon.windows_app_answers import WindowsAppAnswers
    answers = WindowsAppAnswers(zorin_loader=lambda: [ZorinApp(name="Windows Media Player",
                                                               web_href="https://example.org")])
    for question in ("Windows Media Player", "windows explorer looks"):
        match = Matcher().match(question)
        if match.confident and match.intent.id == "windows_like":
            assert windows_app_for(question, match, answers) is not None or question != "Windows Media Player"
    assert windows_app_for("Windows Media Player", Matcher().match("Windows Media Player"), answers) is not None



@pytest.mark.parametrize("question, not_intent", [
    ("stop updates", "close_app"), ("stop notifications", "close_app"), ("stop sharing", "close_app"),
    ("stop the noise", "close_app"), ("stop automatic updates", "close_app"), ("stop sharing my screen", "close_app"),
])
def test_stop_a_thing_is_never_the_close_card_with_the_model(ask, question, not_intent):
    assert ask(question)["intentId"] != not_intent


def test_stop_updates_gives_the_updates_answer_with_the_model(ask):
    answer = ask("stop updates")
    assert (answer["intentId"], answer["confident"]) == ("pause_updates", True)       # 0.6.31
