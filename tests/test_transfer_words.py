"""Home search: "send video to my phone" and "move file" (0.6.24)."""

import pytest

from horizon.assistant.assistant import TRANSFER_QUESTION, transfer_answer, transfer_choices
from horizon.assistant.matcher import Matcher
from horizon.assistant.transfer_words import ASK, SEND, transfer_kind
from horizon.task_apps import TaskApps

SEND_PHRASES = [
    "send file", "send video", "transfer file", "transfer video", "transfer photos",
    "send to my phone", "share a file", "share video", "file to another computer",
    "copy to phone", "move video to phone", "get photos off my phone",
    "send a file to my friend", "transfer files between computers", "How do I send a video?",
    "send photos to my iPhone", "copy pictures to my other laptop",
]
ASK_PHRASES = ["move file", "move video", "transfer", "download", "upload", "copy file",
               "Move a file", "copy video", "download a video", "move files"]
# Left to the phrase library as before.
OTHER_PHRASES = [
    "where are my downloads", "open downloads", "find my documents", "where are my photos",
    "free up space", "move files to free up space", "download firefox", "install vlc",
    "how do I install apps", "get my phone working", "connect my phone", "my phone is slow",
    "share my screen with a friend", "send email to a friend", "download app on my phone",
    "send feedback", "photos", "video", "",
]


# Combinations: leading words x verbs x sizes x things (0.6.24: a broad set).
LEADS = ["", "how do I ", "how to ", "I want to ", "can I ", "how can I ", "I need to "]
SIZES = ["", "big ", "large ", "huge ", "giant ", "massive ", "heavy ", "oversized ", "4GB ", "2 GB "]
THINGS = ["file", "files", "video", "videos", "photos", "pictures"]
SEND_COMBOS = [f"{lead}{verb} a {size}{thing}"
               for lead in LEADS for verb in ("send", "transfer", "share")
               for size in SIZES for thing in THINGS]
TARGETS = ["to my phone", "to another computer", "to my friend", "off my phone", "to my iPhone"]
TARGET_COMBOS = [f"{lead}{verb} {size}{thing} {target}"
                 for lead in LEADS for verb in ("send", "copy", "move", "get", "transfer")
                 for size in ("", "large ", "4GB ") for thing in ("files", "video", "photos")
                 for target in TARGETS]
EMAIL_COMBOS = [f"{thing} too {size}for {mail}" for thing in ("file", "video", "photos")
                for size in ("big ", "large ", "huge ", "massive ") for mail in ("email", "gmail")]
EMAIL_COMBOS += [f"{size}{thing} won't attach to email" for size in ("big ", "4GB ")
                 for thing in ("file", "videos")]
VAGUE_COMBOS = [f"{lead}{verb} {article}{thing}" for lead in LEADS
                for verb in ("move", "copy", "download", "upload")
                for article in ("", "a ", "my ") for thing in ("file", "files", "video", "videos")]
VAGUE_COMBOS += [f"{lead}{verb}" for lead in LEADS for verb in ("transfer", "download", "upload")]
VAGUE_COMBOS += [f"copy a {size}file" for size in ("huge ", "large ", "4GB ")]
# Size words with other jobs stay with the phrase library (Free up space and friends).
OTHER_COMBOS = [f"{verb} {size}files" for verb in ("find", "delete", "show me", "where are my")
                for size in ("big ", "large ", "huge ")]
OTHER_COMBOS += ["move large files to free up space", "what is using so much space",
                 "download firefox", "how do I download vlc", "download chrome"]


@pytest.mark.parametrize("phrase", SEND_COMBOS + TARGET_COMBOS + EMAIL_COMBOS)
def test_combinations_send(phrase):
    assert transfer_kind(phrase) == SEND


@pytest.mark.parametrize("phrase", VAGUE_COMBOS)
def test_combinations_ask(phrase):
    assert transfer_kind(phrase) == ASK


@pytest.mark.parametrize("phrase", OTHER_COMBOS)
def test_combinations_left_alone(phrase):
    assert transfer_kind(phrase) == ""


@pytest.mark.parametrize("phrase", SEND_PHRASES)
def test_clear_phrases_send(phrase):
    assert transfer_kind(phrase) == SEND


@pytest.mark.parametrize("phrase", ASK_PHRASES)
def test_vague_phrases_ask(phrase):
    assert transfer_kind(phrase) == ASK


@pytest.mark.parametrize("phrase", OTHER_PHRASES)
def test_other_phrases_are_left_alone(phrase):
    assert transfer_kind(phrase) == ""


@pytest.fixture(scope="module")
def matcher():
    return Matcher()


@pytest.mark.parametrize("phrase,intent", [
    ("where are my downloads", "find_files"), ("find my documents", "find_files"),
    ("free up space", "free_space"),
])
def test_existing_answers_still_match(matcher, phrase, intent):
    assert matcher.match(phrase).intent.id == intent


def test_send_file_intent_exists(matcher):
    assert matcher.get("send_file").page == "sendFile"


def test_three_choices_with_apps():
    files = {"open": {"id": "org.gnome.Nautilus.desktop", "name": "Files"}}
    browser = {"open": {"id": "firefox.desktop", "name": "Firefox"}}
    choices = transfer_choices(files, browser)
    assert [c["label"] for c in choices] == [
        "Send it to another device or person", "Move it to another folder on this PC",
        "Download something from the internet"]
    assert choices[0]["page"] == "sendFile"
    assert choices[1] == {"key": "folder", "label": "Move it to another folder on this PC",
                          "page": "", "app": "org.gnome.Nautilus.desktop"}
    assert choices[2]["app"] == "firefox.desktop"


def test_no_file_manager_uses_my_files_and_no_browser_drops_it():
    choices = transfer_choices({"open": None}, {"open": None})
    assert [c["key"] for c in choices] == ["send", "folder"]
    assert choices[1]["page"] == "myFiles" and choices[1]["app"] == ""


def test_answer_asks_and_offers_nothing_else():
    answer = transfer_answer(transfer_choices(None, None))
    assert answer["answer"] == TRANSFER_QUESTION == "What would you like to do?"
    assert answer["intentId"] == "transfer_which" and answer["confident"]
    assert answer["page"] == "" and answer["actions"] == [] and len(answer["choices"]) == 2


def test_task_apps_by_key():
    apps = TaskApps(default_for=lambda mime: "", installed=lambda ids: (ids[0], "Files"),
                    is_browser=lambda i: False)
    assert apps.by_key("files")["open"]["name"] == "Files"
    assert apps.by_key("nonsense") is None


class _Apps:
    def find(self, question):
        return None             # "transfer photos" must not open the picture viewer

    def by_key(self, key):
        return {"open": {"id": key + ".desktop", "name": key}}


def _ask(question):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant.assistant import AssistantService
    import time
    app = QCoreApplication.instance() or QCoreApplication([])

    class Settings:
        def value(self, key, default=None):
            return default

        def setValue(self, key, value):
            pass

    pool = QThreadPool()
    service = AssistantService(settings=Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               task_apps=_Apps(), windows_apps=None, find_app=lambda name: None)
    service.ask(question)
    end = time.monotonic() + 5
    while service.busy and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    pool.waitForDone()
    return service.answer


HOME_SEND = SEND_PHRASES + ["send large file", "send huge video", "transfer a 4GB file",
                            "file too large for email", "how do I send big videos",
                            "can I share massive photos", "I want to transfer 2 GB files"]


@pytest.mark.parametrize("phrase", HOME_SEND)
def test_home_sends(phrase):
    answer = _ask(phrase)
    assert answer["intentId"] == "send_file" and answer["page"] == "sendFile"


@pytest.mark.parametrize("phrase", ASK_PHRASES)
def test_home_asks(phrase):
    answer = _ask(phrase)
    assert answer["intentId"] == "transfer_which"
    assert [c["key"] for c in answer["choices"]] == ["send", "folder", "internet"]


@pytest.mark.parametrize("phrase,intent", [
    ("where are my downloads", "find_files"), ("free up space", "free_space"),
    ("find big files", None),
])
def test_home_keeps_other_answers(phrase, intent):
    answer = _ask(phrase)
    assert answer["choices"] == [] and answer["intentId"] != "send_file"
    if intent:
        assert answer["intentId"] == intent
