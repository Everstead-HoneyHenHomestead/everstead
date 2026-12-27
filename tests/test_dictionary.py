"""Dictionary questions in Home search (0.6.35): "define X", "what does X mean",
"how do you spell X". Spelling is checked offline; Wiktionary opens only on click."""

import subprocess
import time

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.assistant import dictionary_words as dw
from horizon.system import spelling


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_until(app, condition, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


# ---------------------------------------------------------------- finding the word

@pytest.mark.parametrize("question, kind, word", [
    ("define serendipity", dw.DEFINE, "serendipity"),
    ("Define Serendipity?", dw.DEFINE, "serendipity"),
    ("what does ubiquitous mean", dw.DEFINE, "ubiquitous"),
    ("What does “gregarious” mean?", dw.DEFINE, "gregarious"),
    ("what does the word ephemeral mean", dw.DEFINE, "ephemeral"),
    ("meaning of ephemeral", dw.DEFINE, "ephemeral"),
    ("what's the meaning of melancholy", dw.DEFINE, "melancholy"),
    ("what is the definition of irony", dw.DEFINE, "irony"),
    ("definition of photosynthesis", dw.DEFINE, "photosynthesis"),
    ("look up the word quixotic", dw.DEFINE, "quixotic"),
    ("synonym for happy", dw.DEFINE, "happy"),
    ("please define deja vu", dw.DEFINE, "deja vu"),
    ("how do you spell necessary", dw.SPELL, "necessary"),
    ("how do you spell necesary", dw.SPELL, "necesary"),
    ("How do I spell restaurant?", dw.SPELL, "restaurant"),
    ("how to spell recieve", dw.SPELL, "recieve"),
    ("spelling of rhythm", dw.SPELL, "rhythm"),
    ("is definately spelled right", dw.SPELL, "definately"),
    ("how's accomodate spelled", dw.SPELL, "accomodate"),
    ("correct spelling of embarass", dw.SPELL, "embarass"),
])
def test_dictionary_questions_find_the_word(question, kind, word):
    assert dw.parse(question) == dw.DictionaryRequest(kind, word)


@pytest.mark.parametrize("question", [
    "define", "define a word", "what does this error mean", "what does my battery icon mean",
    "what does that mean", "how is the weather", "how is my computer", "spell", "free up space",
    "open downloads", "what does it mean", "meaning of this",
])
def test_not_a_dictionary_question(question):
    assert dw.parse(question) is None


# ---------------------------------------------------------------- spelling, offline

def _runner(reply, returncode=0, seen=None):
    def run(argv, input, capture_output, text, timeout):
        if seen is not None:
            seen.append((list(argv), input, timeout))
        return subprocess.CompletedProcess(argv, returncode, reply, "")
    return run


HEADER = "@(#) International Ispell Version 3.1.20 (but really Enchant 2.3.3)\n"


def test_a_misspelling_suggests_the_close_word():
    seen = []
    reply = HEADER + "& necesary 10 1: necessary, necessity, necessarily, necessary's, unnecessary, nieces\n\n"
    result = spelling.check("necesary", env={"LANG": "en_GB.UTF-8"}, which=lambda t: "/usr/bin/" + t,
                            run=_runner(reply, seen=seen))
    assert result.available and not result.correct
    assert result.best == "necessary"
    assert "necessary's" not in result.suggestions and "nieces" not in result.suggestions
    # The word is data on standard input, never an argument; a fixed command line.
    assert seen == [(["/usr/bin/enchant-2", "-a", "-d", "en_GB"], "^necesary\n", spelling.TIMEOUT)]


def test_a_correct_word():
    result = spelling.check("necessary", env={}, which=lambda t: "/usr/bin/" + t, run=_runner(HEADER + "*\n\n"))
    assert (result.available, result.correct) == (True, True)


def test_gibberish_gets_no_far_fetched_suggestion():
    reply = HEADER + "& qwzxv 8 1: xxiv, xxvi, clxiv, clxvi\n\n"
    result = spelling.check("qwzxv", env={}, which=lambda t: "/usr/bin/" + t, run=_runner(reply))
    assert result.available and not result.correct and result.suggestions == []


def test_falls_back_to_the_default_dictionary_then_other_checkers():
    seen = []
    calls = iter([1, 0])

    def run(argv, input, capture_output, text, timeout):
        seen.append(argv)
        code = next(calls)
        return subprocess.CompletedProcess(argv, code, HEADER + "*\n" if code == 0 else "", "")
    tools = {"hunspell": "/usr/bin/hunspell"}
    result = spelling.check("colour", env={"LANG": "fr_FR.UTF-8"}, which=tools.get, run=run)
    assert result.correct
    assert seen == [["/usr/bin/hunspell", "-a", "-d", "fr_FR"], ["/usr/bin/hunspell", "-a"]]


def test_no_spell_checker_installed():
    assert spelling.check("necesary", which=lambda t: None).available is False


def test_a_checker_that_hangs_or_is_missing_is_handled():
    def run(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 5)
    assert spelling.check("necesary", which=lambda t: "/usr/bin/" + t, run=run).available is False


@pytest.mark.parametrize("word", ["", "rm -rf", "-d", "a;b", "x" * 60, "$HOME", "^x"])
def test_only_plain_words_are_ever_checked(word):
    def run(*a, **kw):
        raise AssertionError("must not run")
    assert spelling.check(word, which=lambda t: "/usr/bin/" + t, run=run).available is False


def test_the_real_spell_checker_when_installed():
    import shutil
    if not any(shutil.which(t) for t in spelling.TOOLS):
        pytest.skip("no spell checker here")
    result = spelling.check("necesary", env={"LANG": "en_US.UTF-8"})
    if not result.available:
        pytest.skip("no English dictionary here")
    assert result.best == "necessary"
    assert spelling.check("necessary", env={"LANG": "en_US.UTF-8"}).correct


# ---------------------------------------------------------------- Home search

class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


KNOWN = {"necessary", "serendipity", "receive", "ephemeral", "happy"}
FIXES = {"necesary": "necessary", "recieve": "receive"}


def fake_spell(word):
    if word in KNOWN:
        return spelling.Spelling(True, True)
    if word in FIXES:
        return spelling.Spelling(True, False, [FIXES[word]])
    return spelling.Spelling(True, False, [])


@pytest.fixture(scope="module")
def home(app):
    from PySide6.QtCore import QThreadPool
    from horizon.assistant import assistant as assistant_module
    from horizon.assistant.assistant import AssistantService
    patch = pytest.MonkeyPatch()
    patch.setattr(assistant_module, "make_closest", lambda service: None)
    opened = []
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=None, find_app=lambda n: None, spell=fake_spell)
    service._open_url = lambda url: opened.append(url) or True

    def ask(question):
        opened.clear()
        service.ask(question)
        wait_until(app, lambda: not service.busy)
        return service.property("answer")
    ask.service, ask.opened = service, opened
    yield ask
    pool.waitForDone()
    patch.undo()


def test_define_offers_the_dictionary_and_sends_nothing(home):
    answer = home("define serendipity")
    assert (answer["intentId"], answer["confident"]) == ("dictionary", True)
    assert answer["dictionary"]["lookup"] == "serendipity"
    assert "serendipity" in answer["answer"] and "Wiktionary" in answer["answer"]
    assert home.opened == []          # nothing until the button is clicked
    assert home.service.lookUpWord().startswith("Looking up “serendipity”")
    assert home.opened == ["https://en.wiktionary.org/wiki/serendipity"]


def test_the_internet_note():
    from horizon.assistant.assistant import DICTIONARY_NOTE
    assert "uses the internet" in DICTIONARY_NOTE and "wiktionary.org" in DICTIONARY_NOTE


def test_a_misspelling_says_did_you_mean_and_looks_up_the_right_word(home):
    answer = home("how do you spell necesary")
    assert answer["intentId"] == "dictionary"
    assert answer["answer"].startswith("Did you mean “necessary”?")
    assert answer["dictionary"]["lookup"] == "necessary"
    assert home.opened == []
    home.service.lookUpWord()
    assert home.opened == ["https://en.wiktionary.org/wiki/necessary"]


def test_a_correct_spelling(home):
    answer = home("how do you spell necessary")
    assert answer["answer"] == "That's spelled correctly: necessary"


def test_an_unknown_word_with_no_suggestion(home):
    answer = home("how do you spell qwzxv")
    assert "no close match" in answer["answer"] and answer["dictionary"]["lookup"] == "qwzxv"


def test_two_words_are_looked_up_together(home):
    home("define deja vu")
    home.service.lookUpWord()
    assert home.opened == ["https://en.wiktionary.org/wiki/deja_vu"]


def test_no_spell_checker_still_offers_the_dictionary(app):
    from horizon.assistant.assistant import dictionary_answer, dictionary_info
    info = dictionary_info(dw.DictionaryRequest(dw.SPELL, "necesary"), lambda w: spelling.Spelling(False))
    assert info["lookup"] == "necesary" and not info["checked"]
    assert "no spell checker" in dictionary_answer(info)["answer"]


@pytest.mark.parametrize("question, intent", [
    ("what does sudo mean", None),          # a Linux word: its own answer
    ("what does wifi mean", "wifi"),         # one of Everstead's answers, by its own name
    ("what does password vault mean", "password_vault"),
])
def test_linux_words_and_everstead_answers_come_first(home, question, intent):
    answer = home(question)
    assert answer["intentId"] != "dictionary", question
    assert "dictionary" not in answer
    if intent:
        assert answer["intentId"] == intent


@pytest.mark.parametrize("question", ["what does window mean", "define drive", "meaning of happy"])
def test_ordinary_words_go_to_the_dictionary(home, question):
    assert home(question)["intentId"] == "dictionary", question


def test_vague_dictionary_questions_get_the_how_to(home):
    answer = home("define a word")
    assert answer["intentId"] == "dictionary" and "dictionary" not in answer
    assert "for example" in answer["answer"]


def test_look_up_with_no_dictionary_answer_does_nothing(home):
    home("free up space")
    assert home.service.lookUpWord() == "There's no word to look up."
    assert home.opened == []


# ---------------------------------------------------------------- the real window

def test_the_dictionary_button_in_the_window(tmp_path_factory):
    import json
    import sys
    from pathlib import Path

    pytest.importorskip("PySide6.QtQuick")
    from tests.page_env import page_env
    root = Path(__file__).resolve().parents[1]
    base = tmp_path_factory.mktemp("dictionary-window")
    result = subprocess.run([sys.executable, str(root / "tests" / "dictionary_driver.py"), str(base / "settings")],
                            cwd=root, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    define, spell, other = (report["steps"][k] for k in ("define", "spell", "other"))
    assert define["button"] == "Look up “serendipity” in the dictionary"
    assert "This uses the internet." in define["note"] and define["web_search"]   # beside Search the web
    assert define["opened_before_click"] == []
    assert define["opened_after_click"] == ["https://en.wiktionary.org/wiki/serendipity"]
    assert spell["answer"].startswith("Did you mean “necessary”?")
    assert spell["button"] == "Look up “necessary” in the dictionary"
    assert spell["opened_before_click"] == [] and spell["opened_after_click"] == ["https://en.wiktionary.org/wiki/necessary"]
    assert other["button"] == "" and other["web_search"]
