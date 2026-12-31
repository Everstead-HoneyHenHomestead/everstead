# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Home command bar's phrase matcher (Task C)."""

from __future__ import annotations

import json

import pytest

from horizon.actions.registry import ACTIONS
from horizon.application_launcher import ApplicationLauncher
from horizon.assistant.matcher import (
    CONFIDENCE_THRESHOLD,
    INTENTS_FILE,
    PAGES,
    IntentLibraryError,
    Matcher,
    load_intents,
    meaningful_words,
)
from horizon.health import checks


@pytest.fixture(scope="module")
def matcher():
    return Matcher()


INTENTS = load_intents()


def test_about_fifteen_starting_intents():
    ids = {intent.id for intent in INTENTS}
    assert {
        "pc_slow", "free_space", "check_problems", "restore_point", "updates", "too_hot",
        "no_sound", "wifi", "printer", "install_app", "find_files", "what_is_linux",
        "open_settings", "undo_update", "horizon_history",
    } <= ids
    assert 15 <= len(ids) <= 60          # grows a little with each feature (vault: 21, rescue: 26, firmware: 31, Windows switchers: 36, drives: 53)


# Every id in intents.json exists -----------------------------------------


@pytest.mark.parametrize("intent", INTENTS, ids=lambda i: i.id)
def test_every_check_and_action_exists(intent):
    for check_id in intent.checks:
        assert check_id in checks.TITLES, check_id
    for action_id in intent.actions:
        assert action_id in ACTIONS, action_id
    if intent.panel:
        assert intent.panel == "auto" or intent.panel in ApplicationLauncher.SETTINGS_PANELS
    if intent.page:
        assert intent.page in PAGES
    for app in intent.apps:
        assert app.endswith(".desktop")


@pytest.mark.parametrize("intent", INTENTS, ids=lambda i: i.id)
def test_every_intent_is_useful(intent):
    # Each answer leads somewhere: checks, fixes, steps, a page, settings or history.
    assert (intent.checks or intent.actions or intent.steps or intent.panel
            or intent.page or intent.show_history or intent.help_topic)
    assert intent.answer.strip()
    assert len(intent.phrases) >= 4


def test_help_topics_named_by_intents_exist():
    from horizon.assistant.assistant import load_guides, load_help_topics

    titles = {topic["title"] for topic in load_help_topics() + load_guides()}
    for intent in INTENTS:
        if intent.help_topic:
            assert intent.help_topic in titles, intent.help_topic


# Own phrases ----------------------------------------------------------------


@pytest.mark.parametrize(
    "intent, phrase",
    [(intent, phrase) for intent in INTENTS for phrase in intent.phrases],
    ids=lambda value: value if isinstance(value, str) else value.id,
)
def test_each_intent_matches_its_own_phrases(matcher, intent, phrase):
    match = matcher.match(phrase)
    assert match.intent is not None and match.intent.id == intent.id
    assert match.confident


# Realistic rewordings ---------------------------------------------------------

REWORDINGS = {
    "drive_health": [
        "is my hard disk dying",
        "is my hard drive going bad",
        "is my SSD failing",
    ],
    "app_not_opening": [
        "my app won't open",
        "nothing happens when I click on it",
    ],
    "recent_problems": [
        "What went wrong on my PC?",
        "show me what crashed",
        "any recent problems",
    ],
    "password_vault": [
        "where do I keep my passwords",
        "open the password vault",
        "I lost my vault password",
    ],
    "explain_error": [
        "can you explain an error for me",
        "what does this error message mean",
        "I got an error message, what does it mean",
    ],
    "keyboard_shortcuts": [
        "which keyboard shortcuts are there",
        "list the shortcuts",
        "Keyboard Shortcuts?",
    ],
    "copy_paste_files": [
        "how can i select more than one file",
        "copy and paste files",
        "select several files at once",
    ],
    "pc_slow": [
        "my pc is running really slowly today",
        "computer freezes all the time",
        "the laptop is so laggy",
        "Why is everything so SLOW?",
        "my machine keeps hanging",
    ],
    "free_space": [
        "i need more disk space",
        "my storage is almost full",
        "get rid of junk",
        "the drive is full, what can I delete",
    ],
    "check_problems": [
        "is everything ok with my pc",
        "anything broken?",
        "check my laptop for issues",
    ],
    "restore_point": [
        "backup my computer",
        "create a snapshot",
        "I want a restore point before I try something",
    ],
    "updates": [
        "any updates available?",
        "is my system up to date",
        "do I need to update anything",
    ],
    "too_hot": [
        "fan is really noisy",
        "laptop gets hot",
        "why is my computer overheating",
    ],
    "no_sound": [
        "my speakers stopped working",
        "i can't hear youtube",
        "there's no audio",
    ],
    "wifi": [
        "Wi-Fi keeps disconnecting",
        "can't connect to the internet",
        "the wireless isn't working",
    ],
    "printer": [
        "how do I add my new printer",
        "connect my new printer to this computer",
    ],
    "drivers": [
        "do I need to update my drivers",
        "my nvidia card needs a driver",
        "where do I get graphics drivers",
    ],
    "firmware": [
        "is there a bios update for my computer",
        "how do I update the firmware",
        "new firmware for my ssd",
    ],
    "send_file": [
        "how do I send a really big video",
        "this file is too large to email",
        "get files from my laptop to my phone",
    ],
    "printer_problem": [
        "my printer isn't printing",
        "the printer shows offline",
        "print jobs are stuck in the queue",
    ],
    "install_app": [
        "how to install zoom",
        "how can i get new programs",
        "where can I download software",
    ],
    "find_files": [
        "where is my downloads folder",
        "I lost a document",
        "show me my photos",
    ],
    "what_is_linux": [
        "what's zorin os",
        "is this linux",
        "what is this operating system",
    ],
    "open_settings": [
        "open the display settings",
        "bluetooth settings please",
        "I want to change the screen resolution",
    ],
    "undo_update": [
        "the update broke something",
        "can I undo the last update",
    ],
    "horizon_history": [
        "what changes did horizon make",
        "show me what horizon has changed",
    ],
    "what_can_you_do": [
        "what can i ask you",
        "how does horizon work",
    ],
    "tracker_shield": [
        "how do i block ads",
        "stop trackers on my computer",
        "turn the tracker shield on",
    ],
    "rescue_usb": [
        "how do i make a rescue stick",
        "what do i do if the computer won't boot",
        "create a recovery usb",
    ],
    "restore_point_drive": [
        "horizon says it cannot reach the restore point drive",
        "the restore point didn't work because timeshift is busy",
        "why did my restore point fail",
    ],
    "privacy": [
        "show me my privacy",
        "can any app use my webcam",
        "is something listening on my microphone",
    ],
    # Windows switchers' questions (0.6.27).
    "games_discord": [
        "can I play my steam games on linux",
        "does discord work on linux",
        "will my steam games still work",
    ],
    "no_terminal": [
        "do I have to use the terminal for everything",
        "can I just click instead of typing commands",
        "do I need the command line",
    ],
    "windows_like": [
        "which distro looks the most like windows 11",
        "can I make the desktop look like windows",
        "I want a windows style taskbar and start menu",
    ],
    "notifications": [
        "how do I stop all these notifications",
        "turn on do not disturb mode",
        "too many alerts popping up",
    ],
    "pause_updates": [
        "how can I pause updates",
        "turn off automatic updates please",
        "stop updates",
    ],
    "stop_sharing": [
        "how do I stop sharing my screen",
        "turn off screen sharing",
        "stop sharing",
    ],
    "sound_volume": [
        "how do I mute the sound",
        "turn the volume down",
        "the sound is too loud",
    ],
    "dictionary": [
        "look up a word",
        "check the spelling of a word",
        "where is the dictionary",
    ],
    "usb_where": [
        "where did my usb stick go",
        "find my flash drive",
        "where is my external drive",
    ],
    "usb_eject": [
        "how do I eject my usb",
        "safely remove the flash drive",
        "eject my usb",
    ],
    "usb_read_only": [
        "my usb is read only",
        "usb drive is write protected",
        "can't save to usb",
    ],
    "usb_not_showing": [
        "usb not showing",
        "my flash drive is not detected",
        "external drive not showing up",
    ],
    "usb_format": [
        "how do I format my usb",
        "format my flash drive",
        "wipe my usb drive",
    ],
    "disc_drive": [
        "how do I play a dvd",
        "eject the disc",
        "burn a cd",
    ],
    "close_app": [
        "Firefox is not responding",
        "my program is frozen and stuck",
        "the app is hung and unresponsive",
    ],
    # 0.6.38 (first newcomer test). Home's own rules pick these first
    # (drive_words.py, topic_words.py); the word matching is the fallback.
    "drive_letters": [
        "where's my c drive gone",
        "i can't see the c: drive",
        "what happened to the drive letters",
    ],
    "dual_boot": [
        "how do I dual boot with windows",
        "install linux alongside windows on my laptop",
        "can I keep windows and linux both",
    ],
    "other_games": [
        "how do I play non-steam games",
        "can I play epic or gog games here",
        "is there a game launcher for battle.net",
    ],
    "sudo_password": [
        "what does sudo mean",
        "why does it keep asking for my password when I install",
        "what is the sudo admin prompt",
    ],
    "getting_started": [
        "how do I get started with everstead",
        "is there a guide for beginners",
        "where's the user manual",
    ],
    "faq": [
        "show me the faq",
        "frequently asked questions please",
        "common questions people ask",
    ],
}


@pytest.mark.parametrize(
    "intent_id, question",
    [(intent_id, q) for intent_id, questions in REWORDINGS.items() for q in questions],
)
def test_realistic_rewordings(matcher, intent_id, question):
    match = matcher.match(question)
    assert match.intent is not None, question
    assert match.intent.id == intent_id, (question, match.intent.id, match.score)
    assert match.confident, (question, match.score)


def test_every_intent_has_rewording_tests():
    assert set(REWORDINGS) == {intent.id for intent in INTENTS}


# Unrelated questions fall below the threshold -----------------------------------

UNRELATED = [
    "what's the weather tomorrow",
    "order a pizza",
    "who won the football",
    "tell me a joke",
    "how do i bake bread",
    "my cat walked on the keyboard",
    "write an email to my boss",
    "translate this into french",
    "rm -rf /",
    "firefox",
    "asdfghjkl",
    "",
    "   ",
    "?!?",
]


@pytest.mark.parametrize("question", UNRELATED)
def test_unrelated_questions_are_not_confident(matcher, question):
    match = matcher.match(question)
    assert not match.confident, (question, match.intent and match.intent.id, match.score)
    assert match.score < CONFIDENCE_THRESHOLD


# The matcher itself ------------------------------------------------------------


def test_normalising():
    assert meaningful_words("Why is my PC so slow?!") == meaningful_words("why is my computer slow")
    assert meaningful_words("Wi-Fi isn't working") == meaningful_words("wifi is not working")
    assert meaningful_words("freezes") == meaningful_words("freezing") == meaningful_words("frozen")


def test_very_long_text_is_cut_short(matcher):
    match = matcher.match("slow " * 10_000)
    assert match.intent.id == "pc_slow"


def test_broken_library_is_refused(tmp_path):
    path = tmp_path / "intents.json"
    path.write_text("{not json")
    with pytest.raises(IntentLibraryError):
        load_intents(path)
    path.write_text(json.dumps({"intents": [{"id": "x", "phrases": [], "answer": "a"}]}))
    with pytest.raises(IntentLibraryError):
        load_intents(path)
    path.write_text(json.dumps({"intents": [
        {"id": "x", "phrases": ["a b"], "answer": "a"},
        {"id": "x", "phrases": ["c d"], "answer": "b"},
    ]}))
    with pytest.raises(IntentLibraryError):
        load_intents(path)


def test_the_real_library_is_valid_json():
    data = json.loads(INTENTS_FILE.read_text())
    assert isinstance(data["intents"], list)
