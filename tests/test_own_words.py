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
    assert all(bool(w.intent) != bool(w.explain) for w in linux_words.WORDS)
