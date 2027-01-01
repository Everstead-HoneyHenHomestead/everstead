# SPDX-License-Identifier: GPL-3.0-or-later
"""AssistantService: the Home command bar's answers.

A question goes to the provider (the phrase library) in the background.
The answer is plain data for QML:
- what Everstead says, and any steps to follow,
- the Health checks to run (through HealthService) and a plain-language
  summary of their results,
- registered actions to offer. Each still opens an approval card through
  the ActionRunner; nothing here runs them,
- links to an approved Settings panel, an Everstead page, an app or a help topic.

Nothing typed is ever executed. The only thing the Assistant starts itself
is the user's own terminal, in Advanced mode, with no command in it.
"""

from __future__ import annotations

import json
import os
import re
from urllib.parse import quote
import shutil
import subprocess
from pathlib import Path
import dataclasses
from typing import Callable, Optional, Sequence

from PySide6.QtCore import (
    Property,
    QObject,
    QRunnable,
    QSettings,
    QStandardPaths,
    QThreadPool,
    Qt,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices

from horizon.actions.registry import ACTIONS
from horizon.application_launcher import ApplicationLauncher
from horizon.assistant.matcher import MAX_QUESTION_LENGTH, STOP_WORDS, Intent, Match, normalise
from horizon import web_search
from horizon.system import spelling
from horizon.task_apps import TASKS, TaskApps
from horizon.assistant import closest as closest_module, install_words, transfer_words
from horizon.assistant import close_words, dictionary_words, drive_words, topic_words
from horizon.assistant import linux_words, not_understood
from horizon.windows_app_answers import WindowsAppAnswers
from horizon.assistant.provider import AssistantProvider, PhraseLibraryProvider
from horizon import brand

HELP_TOPICS_FILE = Path(__file__).with_name("help_topics.json")
# The setup guide and the FAQ (Dec 30): one text each, in docs/, read by Help here
# and shown as-is on Codeberg. The .deb puts them in /opt/everstead/docs.
GUIDES_DIR = Path(__file__).resolve().parents[2] / "docs"
GUIDE_FILES = {"SETUP_GUIDE.md": "guide setup install first start manual",
               "FAQ.md": "faq frequently asked questions"}
GUIDE_CATEGORY = "Guides"

MODES = ("simple", "preview", "advanced")
DEFAULT_MODE = "simple"
MODE_SETTING = "assistant/mode"

NOT_SURE = "I'm not sure what you mean yet. Try one of these:"
DID_YOU_MEAN_SCORE = 0.25

CHIPS = (
    {"label": "Why is my PC slow?", "question": "Why is my PC slow?"},
    {"label": "Free up space", "question": "Free up space"},
    {"label": "Check for problems", "question": "Check for problems"},
    {"label": "Make a restore point", "question": "Make a restore point"},
    # Opens the page straight away on Home (the question also works when typed).
    {"label": "Explain an error", "question": "Explain an error", "page": "explainError"},
)

PAGE_TITLES = {
    "health": "Open Health",
    "applications": "Open Applications",
    "installApps": "Open Install apps",
    "myFiles": "Open My Files",
    "devices": "Open Devices",
    "settings": "Open Settings",
    "help": "Open Help",
    "explainError": "Open Explain an error",
    "recentProblems": "Show recent problems",
    "vault": "Open Passwords",
    "trackerShield": "Open Tracker Shield",
    "privacy": "Open Privacy",
    "printerFix": "Fix my printer",
    "drivers": "Open Drivers & firmware",
    "sendFile": "Open Send a big file",
}

# "open settings for X": which approved panel the question is about.
PANEL_WORDS = {
    "sound": ("sound", "audio", "volume", "speaker", "speakers", "microphone", "headphones"),
    "display": ("display", "screen", "monitor", "resolution", "brightness"),
    "network": ("network", "wifi", "internet", "ethernet", "wireless"),
    "bluetooth": ("bluetooth",),
    "power": ("power", "battery", "sleep", "suspend"),
    "printers": ("printer", "printers", "printing"),
    "background": ("background", "wallpaper"),
}

# "where are my downloads": which of the user's own folders to open.
FOLDER_WORDS = {
    QStandardPaths.StandardLocation.DownloadLocation: ("download", "downloads"),
    QStandardPaths.StandardLocation.DocumentsLocation: ("document", "documents"),
    QStandardPaths.StandardLocation.PicturesLocation: ("picture", "pictures", "photo", "photos"),
    QStandardPaths.StandardLocation.MusicLocation: ("music", "songs"),
    QStandardPaths.StandardLocation.MoviesLocation: ("video", "videos", "movies"),
    QStandardPaths.StandardLocation.DesktopLocation: ("desktop",),
}

# The user's own terminal, most likely first. Started with no arguments.
TERMINALS = (
    "x-terminal-emulator", "gnome-terminal", "kgx", "ptyxis", "konsole",
    "xfce4-terminal", "mate-terminal", "tilix", "lxterminal", "xterm",
)


# ----------------------------------------------------------------------
# Plain helpers (no Qt objects; easy to test)
# ----------------------------------------------------------------------


def load_help_topics(path: Path = HELP_TOPICS_FILE) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        topics = data["topics"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    fields = ("category", "title", "summary", "details", "keywords", "action", "page")
    loaded = []
    for topic in topics:
        if not isinstance(topic, dict) or not topic.get("title"):
            continue
        entry = {field: str(topic.get(field, "")) for field in fields}
        # A topic about something with its own page gets an "Open …" button in
        # Help (Dec 22): only for pages Everstead really has.
        if entry["page"] not in PAGE_TITLES:
            entry["page"] = ""
        entry["pageTitle"] = PAGE_TITLES.get(entry["page"], "")
        loaded.append(entry)
    return loaded


def load_guide(path: Path, keywords: str = "") -> dict | None:
    """One guide as a Help topic: its "# " title, its first paragraph as the
    summary, and the rest (Markdown) as the details. None if it can't be read."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith("# "):
        return None
    title = lines[0][2:].strip()
    body = "\n".join(lines[1:]).strip()
    summary, _, rest = body.partition("\n\n")
    headings = " ".join(line.lstrip("#").strip() for line in body.splitlines() if line.startswith("## "))
    return {"category": GUIDE_CATEGORY, "title": title, "summary": summary.strip(),
            "details": rest.strip(), "keywords": (keywords + " " + headings).strip(),
            "action": "", "page": "", "pageTitle": "", "format": "markdown"}


def load_guides(folder: Path = GUIDES_DIR) -> list[dict]:
    """The setup guide and the FAQ. Missing ones are left out. They go after the
    other topics, so Home's three help matches prefer the short topics; Help's
    page lists the guides first."""
    return [g for g in (load_guide(Path(folder) / name, words) for name, words in GUIDE_FILES.items()) if g]


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", normalise(text).replace("'", ""))
            if w not in STOP_WORDS and len(w) > 1]


def search_help(topics: Sequence[dict], text: str, limit: int = 3) -> list[dict]:
    """Help topics for the typed text: the whole text, or every word, appears in the topic."""
    term = str(text or "").strip().lower()[:MAX_QUESTION_LENGTH]
    if not term:
        return []
    words = _words(term)
    found = []
    for index, topic in enumerate(topics):
        haystack = " ".join(topic.get(f, "") for f in
                            ("category", "title", "summary", "details", "keywords")).lower()
        title = topic.get("title", "").lower()
        if term in haystack:
            rank = 0 if term in title else 1
        elif words and all(re.search(r"\b" + re.escape(w), haystack) for w in words):
            rank = 2 if any(w in title for w in words) else 3
        else:
            continue
        found.append((rank, index, topic))
    found.sort(key=lambda item: (item[0], item[1]))
    return [topic for _rank, _index, topic in found[:limit]]


def panel_for(question: str) -> str:
    """The approved Settings panel the question names, or ""."""
    words = set(re.findall(r"[a-z]+", normalise(question)))
    for panel, panel_words in PANEL_WORDS.items():
        if panel in ApplicationLauncher.SETTINGS_PANELS and words & set(panel_words):
            return panel
    return ""


# Words around "install" that aren't the app's name.
INSTALL_FILLER = frozenset({
    "a", "an", "the", "app", "apps", "application", "applications", "program", "programs",
    "software", "new", "some", "how", "do", "i", "can", "to", "get", "download", "where",
    "please", "me", "my", "on", "this", "computer", "pc", "install", "want",
})


# Words of a general "I want to install something" question that names no app:
# Home opens Install apps straight away for these (Dec 26, 0.6.15).
GENERIC_INSTALL_WORDS = INSTALL_FILLER | frozenset({
    "add", "store", "stores", "center", "centre", "shop", "installer", "manager", "open", "show",
    "find", "more", "software", "softwares", "apps", "programs", "go", "take", "let", "like",
})
GENERIC_INSTALL_SUBJECTS = frozenset({"app", "apps", "application", "applications", "program", "programs",
                                      "software", "softwares", "store", "installer"})


def is_generic_install(question: str) -> bool:
    """ "install software", "get apps", "app store": a wish to install something,
    with no app named. True only if every word is one of those general words."""
    words = re.findall(r"[a-z0-9+]+", normalise(question))
    return (bool(words) and all(w in GENERIC_INSTALL_WORDS for w in words)
            and any(w in GENERIC_INSTALL_SUBJECTS for w in words))


def install_search_for(question: str) -> str:
    """"how do I install chrome" -> "chrome" (to search Install apps for); "" if none."""
    words = re.findall(r"[a-z0-9+]+", normalise(question))
    if "install" not in words:
        return ""
    wanted = [w for w in words[words.index("install") + 1:] if w not in INSTALL_FILLER]
    return " ".join(wanted[:4])


def folder_for(question: str) -> tuple[str, str]:
    """(path, name) of the user folder the question names, or ("", "")."""
    words = set(re.findall(r"[a-z]+", normalise(question)))
    for location, folder_words in FOLDER_WORDS.items():
        if words & set(folder_words):
            path = QStandardPaths.writableLocation(location)
            if path:
                return path, os.path.basename(path.rstrip("/")) or path
    return "", ""


def terminal_command(which: Callable[[str], Optional[str]] = shutil.which) -> list[str] | None:
    for name in TERMINALS:
        if which(name):
            return [name]
    return None


def explain(results: Sequence[dict]) -> str:
    """One plain-language sentence about the checks the answer ran."""
    if not results:
        return ""
    if any(r.get("checking") or r.get("status") == "checking" for r in results):
        return "Checking…"
    worth = [r for r in results if r.get("status") in ("problem", "attention")]
    unknown = [r for r in results if r.get("status") == "unknown"]
    if worth:
        names = ", ".join(r.get("title", "") for r in worth)
        if len(worth) == 1:
            return f"I found 1 thing worth a look: {names}."
        return f"I found {len(worth)} things worth a look: {names}."
    if unknown and len(unknown) == len(results):
        return "I couldn't check this on your computer. Show details on the card says why."
    return "Everything I checked looks fine."


def build_answer(question: str, match: Match, distro_name: str,
                 help_topics: Sequence[dict]) -> dict:
    """Everything the answer panel shows, as plain data. Nothing is run here."""
    question = str(question or "").strip()[:MAX_QUESTION_LENGTH]
    answer: dict = {
        "question": question,
        "confident": bool(match.confident and match.intent is not None),
        "score": round(float(match.score), 2),
        "intentId": "",
        "answer": "",
        "steps": [],
        "checks": [],
        "actions": [],
        "panel": "",
        "panelTitle": "",
        "page": "",
        "pageTitle": "",
        "folder": "",
        "apps": [],
        "showHistory": False,
        "helpTopic": "",
        "helpMatches": search_help(help_topics, question),
        "didYouMean": "",
        "chips": [dict(chip) for chip in CHIPS],
        "aiSuggested": False,
        "aiState": "",
        "aiSource": "",
        "onlineProblem": "",
        "windowsApp": None,
        "taskApp": None,
        "choices": [],
        "getApps": [],
        "link": None,
        "extraLink": None,
        "openPage": False,
    }
    if not answer["confident"]:
        answer["answer"] = NOT_SURE
        if match.intent is not None and match.score >= DID_YOU_MEAN_SCORE:
            answer["didYouMean"] = match.intent.phrases[0]
        return answer

    intent: Intent = match.intent
    answer.update(
        intentId=intent.id,
        answer=next((text for word, text in intent.answer_by_distro
                     if word.lower() in (distro_name or "").lower()), intent.answer)
        .replace("{distro}", distro_name or "Linux"),
        steps=[step.replace("{distro}", distro_name or "Linux") for step in intent.steps],
        checks=list(intent.checks),
        actions=[a for a in intent.actions if a in ACTIONS],
        page=intent.page,
        pageTitle=PAGE_TITLES.get(intent.page, ""),
        apps=list(intent.apps),
        showHistory=intent.show_history,
        helpTopic=intent.help_topic,
        getApps=[{"id": i, "name": n} for i, n in intent.get_apps],
        link=({"text": intent.link[0], "url": intent.link[1], "note": intent.link[2]}
              if intent.link else None),
    )
    if intent.extra_link:
        answer["extraLink"] = {"text": intent.extra_link[0], "url": intent.extra_link[1],
                               "note": intent.extra_link[2]}
    # "can I play Fortnite": a plain no first, for a game anti-cheat keeps off Linux (0.6.39).
    blocked = topic_words.anticheat_game(question) if intent.id in topic_words.GAME_INTENTS else ""
    if blocked:
        rest = answer["answer"].removeprefix("Yes. ").removeprefix("Many can. ")
        answer["answer"] = (f"{blocked} doesn't work on Linux right now: its anti-cheat blocks it. "
                            + rest[:1].upper() + rest[1:])
    # This distro's own guide, when the answer has one (0.6.38: dual boot).
    distro_link = next((link for word, link in intent.link_by_distro
                        if word.lower() in (distro_name or "").lower()), None)
    if distro_link:
        answer["link"] = {"text": distro_link[0], "url": distro_link[1], "note": distro_link[2]}
    panel = intent.panel
    if panel == "auto":
        panel = panel_for(question)
        if panel:
            title = ApplicationLauncher.SETTINGS_PANELS[panel]
            answer["answer"] = f"Here are your computer's {title} settings."
        else:
            answer["answer"] = (
                "Here are Everstead's settings. They also have buttons for your computer's "
                "own settings, such as Display, Sound and Network."
            )
    if panel in ApplicationLauncher.SETTINGS_PANELS:
        answer["panel"] = panel
        answer["panelTitle"] = intent.panel_title or f"Open {ApplicationLauncher.SETTINGS_PANELS[panel]} settings"
        answer["panelIfNoApp"] = intent.panel_if_no_app
    if intent.page == "installApps":
        wanted = install_search_for(question)
        if wanted:
            # The page's own value ("folder") carries the search for Install apps.
            answer["folder"] = wanted
            answer["pageTitle"] = f"Search Install apps for “{wanted}”"
        elif is_generic_install(question):
            answer["openPage"] = True       # Home opens Install apps straight away
    if intent.page == "myFiles":
        folder, name = folder_for(question)
        if folder:
            answer["folder"] = folder
            answer["pageTitle"] = f"Open {name}"
    return answer


def offered_actions(answer: dict, results: Sequence[dict]) -> list[str]:
    """The intent's own actions, then the fixes its checks suggest. Registered ids only."""
    offered: list[str] = []
    for action_id in list(answer.get("actions", [])) + [
        a for r in results for a in (r.get("actionIds") or [])
    ]:
        if action_id in ACTIONS and action_id not in offered:
            offered.append(action_id)
    return offered


def _distro_name() -> str:
    try:
        from horizon.system import system_info

        return system_info().distro.name
    except Exception:
        return "Linux"


def _launch_detached(argv: list[str], cwd: str) -> bool:
    executable = shutil.which(argv[0])
    if not executable:
        return False
    try:
        subprocess.Popen(
            [executable, *argv[1:]],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True


def windows_app_for(question: str, match: Match, windows_apps) -> dict | None:
    """A Windows app's name ("Microsoft Word", "install Photoshop"): Everstead's
    answer for it, or None. Only when the phrase library isn't sure, or for
    "install <app>" when the app isn't made for Linux (then Install apps'
    search finds nothing useful)."""
    install = match.confident and match.intent is not None and match.intent.id == "install_app"
    # "Windows Media Player": the word "windows" alone made it "what is Linux".
    # So did "looks like Windows" (0.6.28).
    about_linux = match.confident and match.intent is not None and match.intent.id in ("what_is_linux",
                                                                                      "windows_like")
    if match.confident and not install and not about_linux:
        return None
    if is_generic_install(question):
        return None                     # "install software": Install apps itself
    try:
        found = windows_apps.find(question) if windows_apps is not None else None
    except Exception:
        return None
    if found is None or (install and found.get("kind") == "same"):
        return None
    return found


def task_app_answer(task: dict) -> dict:
    """The parts of an answer that change for a task word ("email", "music")."""
    page, folder, title = task.get("page", ""), "", ""
    if task.get("folder"):
        folder, name = folder_for(task["folder"])
        if folder:
            page, title = "myFiles", f"Open your {name} folder"
    elif page:
        title = PAGE_TITLES.get(page, "")
    return {
        "confident": True,
        "intentId": "task_app",
        "answer": task["answer"],
        "didYouMean": "",
        "steps": [],
        "checks": [],
        "actions": [],
        "panel": "",
        "panelTitle": "",
        "apps": [],
        "helpTopic": "",
        "page": page,
        "pageTitle": title,
        "folder": folder,
        "openPage": False,
        "taskApp": task,
    }


TRANSFER_QUESTION = "What would you like to do?"


def transfer_choices(files: dict | None, browser: dict | None) -> list[dict]:
    """The three choices for "move file", "download" and the like. Apps are
    only ones this computer has; without a file manager, My Files instead."""
    choices = [{"key": "send", "label": "Send it to another device or person",
                "page": "sendFile", "app": ""}]
    files_app = (files or {}).get("open") or {}
    choices.append({"key": "folder", "label": "Move it to another folder on this PC",
                    "page": "" if files_app.get("id") else "myFiles",
                    "app": files_app.get("id", "")})
    browser_app = (browser or {}).get("open") or {}
    if browser_app.get("id"):
        choices.append({"key": "internet", "label": "Download something from the internet",
                        "page": "", "app": browser_app["id"]})
    return choices


def transfer_answer(choices: list[dict]) -> dict:
    """The parts of an answer that change for an unclear "move file"."""
    return {
        "confident": True,
        "intentId": "transfer_which",
        "answer": TRANSFER_QUESTION,
        "didYouMean": "",
        "steps": [],
        "checks": [],
        "actions": [],
        "panel": "",
        "panelTitle": "",
        "apps": [],
        "helpTopic": "",
        "page": "",
        "pageTitle": "",
        "folder": "",
        "openPage": False,
        "choices": choices,
    }


CLOSEST_QUESTION = "I'm not completely sure what you mean. Is it one of these?"


def closest_choices(ids, intents: Sequence[Intent], tasks=TASKS) -> list[dict]:
    """Buttons for the closest answers. Each asks that answer's own first phrase
    again, which matches it word for word (so nothing new can be run)."""
    by_intent = {i.id: i for i in intents}
    by_task = {t.key: t for t in tasks}
    choices = []
    for answer_id in ids:
        kind, _, key = str(answer_id).partition(":")
        if kind == "intent" and key in by_intent:
            phrase = by_intent[key].phrases[0]
            label = phrase[:1].upper() + phrase[1:]
        elif kind == "task" and key in by_task:
            task = by_task[key]
            phrase = task.words[0]
            label = f"Open your {task.label}" if task.label else phrase[:1].upper() + phrase[1:]
        else:
            continue
        choices.append({"key": key, "label": label, "question": phrase, "page": "", "app": ""})
    return choices


def closest_answer(choices: list[dict]) -> dict:
    """The parts of an answer that change for a "Closest matches" row."""
    answer = transfer_answer(choices)
    answer.update(intentId="closest_matches", answer=CLOSEST_QUESTION)
    return answer


def make_closest(service) -> "closest_module.ClosestAnswers | None":
    """Plain-language matching for this service (tests replace this)."""
    return closest_module.ClosestAnswers(
        lambda: closest_module.answer_phrases(service.intents(), TASKS))


def linux_word_match(word: "linux_words.Word", intents: Sequence[Intent]) -> Match | None:
    """The answer for a Linux word: its definition first, then its own Everstead
    answer (with that answer's buttons) or a short explanation (0.6.28)."""
    if word.intent:
        intent = next((i for i in intents if i.id == word.intent), None)
        if intent is None:
            return None
        return Match(dataclasses.replace(intent, answer=linux_words.answer_text(word, intent.answer)), 1.0, True)
    name = linux_words.title_for(word)
    meaning = Intent(id="linux_word", phrases=(f"what does {name} mean",), keywords=(),
                     answer=linux_words.answer_text(word))
    return Match(meaning, 1.0, True)


# "stop the noise", "it's so loud": the fan or the sound? (0.6.31) Clear ones
# ("the fan is loud", "mute sound") go straight to their answer instead.
NOISE_WORDS = frozenset("noise noises noisy loud louder racket din quiet quieter".split())
FAN_WORDS = frozenset("fan fans whirring whirr hum humming buzz buzzing hot heat overheating rattling clicking".split())
SOUND_WORDS = frozenset("""sound sounds volume speaker speakers music video videos audio mute muted headphones
song songs youtube film movie notification notifications beep beeping""".split())
NOISE_CHOICES = (
    ("too_hot", "Quiet a loud fan", "the fan is loud"),
    ("sound_volume", "Turn the sound down or mute", "turn the sound down"),
)


def noise_choices(question: str, intents: Sequence[Intent]) -> list[dict] | None:
    """The two "Closest matches" for an unclear noise question, or None."""
    words = set(re.findall(r"[a-z]+", normalise(question)))
    if not words & NOISE_WORDS or words & (FAN_WORDS | SOUND_WORDS | {"mode", "focus", "disturb"}):
        return None
    by_id = {i.id: i for i in intents}
    if not all(key in by_id for key, _label, _question in NOISE_CHOICES):
        return None
    return [{"key": "intent:" + key, "label": label, "question": asked, "page": "", "app": ""}
            for key, label, asked in NOISE_CHOICES]


UPDATES_TAIL = ("Everstead can check for new updates, and make a restore point before it opens your "
                "system's own update tool, where you install them.")


def updates_lead(results: Sequence[dict]) -> str:
    """The updates answer's first words, matching what the check found (0.6.31:
    it said "Here's what's waiting" when nothing was)."""
    found = next((r for r in results if r.get("id") == "updates"), None)
    status = (found or {}).get("status", "")
    if status == "ok":
        return "Your computer is up to date: no updates are waiting."
    if status in ("attention", "problem"):
        return "Updates are waiting."
    if status == "unknown":
        return "Everstead couldn't check for updates just now."
    return "Checking for waiting updates…"


# ----------------------------------------------------------------------
# Dictionary questions (0.6.35): "define serendipity", "how do you spell
# necessary". Spelling is checked offline; Look up opens Wiktionary only on click.
# ----------------------------------------------------------------------

WIKTIONARY = "https://en.wiktionary.org/wiki/"
DICTIONARY_NOTE = "Opens en.wiktionary.org (a free dictionary) in your web browser. This uses the internet."


def own_answer_named(word: str, intents: Sequence[Intent]) -> Intent | None:
    """The Everstead answer whose own name this is ("wifi", "password vault"), so
    "what does wifi mean" shows Everstead's Wi-Fi answer, not the dictionary."""
    wanted = " ".join(word.lower().replace("-", " ").split())
    for intent in intents:
        if intent.id != "dictionary" and intent.id.replace("_", " ") == wanted:
            return intent
    return None


def dictionary_info(request: "dictionary_words.DictionaryRequest", spell) -> dict:
    """Check each word's spelling offline, and pick the word to look up."""
    words = request.word.split()
    checked, correct, fixed = True, True, []
    for word in words:
        try:
            result = spell(word)
        except Exception:
            result = spelling.Spelling(False)
        if not result.available:
            checked = False
            fixed.append(word)
        elif result.correct:
            fixed.append(word)
        else:
            correct = False
            fixed.append(result.best or word)
    suggestion = " ".join(fixed) if fixed != words else ""
    return {
        "kind": request.kind,
        "word": request.word,
        "checked": checked,
        "correct": checked and correct,
        "suggestion": suggestion,
        "lookup": suggestion if request.kind == dictionary_words.SPELL and suggestion else request.word,
    }


def dictionary_answer(info: dict) -> dict:
    """The answer's words for a dictionary question."""
    word, suggestion = info["word"], info["suggestion"]
    if info["kind"] == dictionary_words.SPELL:
        if not info["checked"]:
            text = (f"Everstead couldn't check the spelling of “{word}”: this computer has no spell checker "
                    "installed. You can look it up in the dictionary instead.")
        elif info["correct"]:
            text = f"That's spelled correctly: {word}"
        elif suggestion:
            text = f"Did you mean “{suggestion}”? That's the usual spelling (you typed “{word}”)."
        else:
            text = (f"Everstead's spell checker doesn't know “{word}” and has no close match. "
                    "Try looking it up in the dictionary.")
    else:
        text = f"Everstead doesn't have a dictionary built in yet. You can look up “{word}” in Wiktionary, a free dictionary."
        if suggestion and info["checked"] and not info["correct"]:
            text += f" (Did you mean “{suggestion}”?)"
    return {"answer": text, "dictionary": dict(info), "steps": [], "actions": [], "checks": []}


def windows_app_answer(windows: dict) -> dict:
    """The parts of an answer that change for a Windows app's name."""
    return {
        "confident": True,
        "intentId": "windows_app",
        # "Dropbox is made for Linux too, so …" already says it all.
        "answer": windows["reason"] if windows.get("kind") == "same"
        else windows["heading"] + ". " + windows["reason"],
        "didYouMean": "",
        "steps": [],
        "checks": [],
        "actions": [],
        "page": windows.get("page", ""),
        "pageTitle": PAGE_TITLES.get(windows.get("page", ""), ""),
        "folder": "",
        "windowsApp": windows,
    }


class _Task(QRunnable):
    def __init__(self, job: Callable[[], None]) -> None:
        super().__init__()
        self._job = job

    def run(self) -> None:
        self._job()


# ----------------------------------------------------------------------
# The service QML talks to
# ----------------------------------------------------------------------


class AssistantService(QObject):
    """Answers questions typed in the Home command bar."""

    busyChanged = Signal()
    answerChanged = Signal()
    checksChanged = Signal()
    modeChanged = Signal()
    webSearchEngineChanged = Signal()
    notUnderstoodChanged = Signal()
    closestChanged = Signal()

    _matched = Signal(int, str, object)

    def __init__(
        self,
        health: QObject | None = None,
        provider: AssistantProvider | None = None,
        settings=None,
        pool: QThreadPool | None = None,
        distro_name: Callable[[], str] = _distro_name,
        which: Callable[[str], Optional[str]] = shutil.which,
        launch: Callable[[list[str], str], bool] = _launch_detached,
        help_topics: Sequence[dict] | None = None,
        windows_apps: WindowsAppAnswers | None = None,
        task_apps: TaskApps | None = None,
        find_app: Callable[[str], Optional[dict]] | None = None,
        closest=None,
        not_understood_log: "not_understood.NotUnderstoodLog | None" = None,
        close_apps: Callable[[], list] | None = None,
        spell: Callable | None = None,
        open_url: Callable[[str], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._health = health
        self._provider = provider or PhraseLibraryProvider()
        self._settings = settings if settings is not None else QSettings(
            brand.SETTINGS_ORG, brand.SETTINGS_APP)
        self._pool = pool or QThreadPool.globalInstance()
        self._distro_name = distro_name
        self._which = which
        self._launch = launch
        self._help_topics = (list(help_topics) if help_topics is not None
                             else load_help_topics() + load_guides())
        # Windows app names ("Microsoft Word"): what to use on Linux (0.6.14).
        self._windows_apps = windows_apps if windows_apps is not None else WindowsAppAnswers()
        # Plain task words ("email", "music"): the app this computer uses (0.6.15).
        self._task_apps = task_apps if task_apps is not None else TaskApps()
        # "download vlc": is it an app? The catalogs on this PC (0.6.25).
        self._find_app = find_app
        # Plain-language matching (0.6.26): loads in the background; until then
        # (or if it can't load) the older word matching answers.
        self._closest = closest if closest is not None else make_closest(self)
        # Questions Everstead didn't understand: only kept when the person turns it on.
        self._not_understood = not_understood_log or not_understood.NotUnderstoodLog()
        # (desktop id, name) of the installed apps, for "close <app>" (AppCloseService.app_names).
        self._close_apps = close_apps or (lambda: [])
        self._spell = spell or spelling.check          # offline spelling (0.6.35)
        self._open_url = open_url or (lambda href: QDesktopServices.openUrl(QUrl(href)))

        self._generation = 0
        self._busy = False
        self._answer: dict = {}
        self._check_results: list[dict] = []
        self._offered: list[str] = []

        mode = str(self._settings.value(MODE_SETTING, DEFAULT_MODE))
        self._mode = mode if mode in MODES else DEFAULT_MODE

        self._matched.connect(self._on_matched, Qt.ConnectionType.QueuedConnection)
        if self._closest is not None:
            self._pool.start(_Task(self._load_closest))
        if health is not None:
            health.resultsChanged.connect(self._update_checks)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def _get_busy(self) -> bool:
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_answer(self) -> dict:
        return dict(self._answer)

    answer = Property("QVariant", _get_answer, notify=answerChanged)

    def _get_check_results(self) -> list:
        return list(self._check_results)

    checkResults = Property("QVariant", _get_check_results, notify=checksChanged)

    def _get_check_summary(self) -> str:
        return explain(self._check_results)

    checkSummary = Property(str, _get_check_summary, notify=checksChanged)

    def _get_offered(self) -> list:
        return list(self._offered)

    offeredActions = Property("QVariant", _get_offered, notify=checksChanged)

    def _get_mode(self) -> str:
        return self._mode

    mode = Property(str, _get_mode, notify=modeChanged)

    def _get_web_search_engine(self) -> str:
        return web_search.engine_or_default(str(self._settings.value(web_search.SETTING, web_search.DEFAULT_ENGINE)))

    webSearchEngine = Property(str, _get_web_search_engine, notify=webSearchEngineChanged)

    def _load_closest(self) -> None:
        try:
            self._closest.load()
        finally:
            try:
                self.closestChanged.emit()
            except RuntimeError:
                pass   # Everstead is closing.

    def _get_closest_status(self) -> str:
        """For About: whether plain-language search is working, in plain language."""
        closest = self._closest
        if closest is None:
            return "Plain-language search is off."
        if closest.ready:
            return "Plain-language search is on. It runs on this PC only."
        return getattr(closest, "problem", "") or "Plain-language search is starting…"

    closestStatus = Property(str, _get_closest_status, notify=closestChanged)

    def _get_closest_credit(self) -> str:
        """For About and credits: the model, its makers and its license."""
        manifest = getattr(self._closest, "manifest", None) or closest_module.load_manifest()
        return (f"Plain-language search uses {manifest.get('credit', manifest.get('name', 'a sentence model'))}, "
                f"under the {('Apache License 2.0' if manifest.get('licence') == 'Apache-2.0' else manifest.get('licence', ''))}, "
                "run with ONNX Runtime (MIT license).")

    closestCredit = Property(str, _get_closest_credit, constant=True)

    def _get_not_understood_on(self) -> bool:
        return str(self._settings.value(not_understood.SETTING, "false")).lower() == "true"

    notUnderstoodOn = Property(bool, _get_not_understood_on, notify=notUnderstoodChanged)

    @Slot(bool)
    def setNotUnderstood(self, on: bool) -> None:
        """Settings → Privacy: keep a list of questions Everstead didn't understand."""
        self._settings.setValue(not_understood.SETTING, "true" if on else "false")
        self.notUnderstoodChanged.emit()

    @Slot(result=str)
    def notUnderstoodText(self) -> str:
        try:
            return self._not_understood.text()
        except OSError:
            return ""

    @Slot()
    def clearNotUnderstood(self) -> None:
        try:
            self._not_understood.clear()
        except OSError:
            pass
        self.notUnderstoodChanged.emit()

    @Slot(str)
    def noteChoice(self, label: str) -> None:
        """A "Closest matches" button was clicked: note which (if the list is on)."""
        if self._get_not_understood_on():
            log = self._not_understood
            self._pool.start(_Task(lambda: self._safely(lambda: log.note_choice(label))))

    @staticmethod
    def _safely(job) -> None:
        try:
            job()
        except OSError:
            pass

    def _remember_not_understood(self, question: str) -> None:
        if not self._get_not_understood_on():
            return
        answer = self._answer
        if answer.get("intentId") == "closest_matches":
            outcome = not_understood.CLOSEST
            offered = [c.get("label", "") for c in answer.get("choices", [])]
        elif not answer.get("confident"):
            outcome, offered = not_understood.NOT_SURE, None
        else:
            return
        log = self._not_understood
        self._pool.start(_Task(lambda: self._safely(lambda: log.add(question, outcome, offered))))

    def _get_web_search_note(self) -> str:
        host = web_search.engine_host(self._get_web_search_engine())
        return f"Opens {host} in your web browser. This uses the internet."

    webSearchNote = Property(str, _get_web_search_note, notify=webSearchEngineChanged)


    def _get_web_search_note(self) -> str:
        host = web_search.engine_host(self._get_web_search_engine())
        return f"Opens {host} in your web browser. This uses the internet."

    webSearchNote = Property(str, _get_web_search_note, notify=webSearchEngineChanged)

    @Slot(str, result=bool)
    def setWebSearchEngine(self, engine: str) -> bool:
        """Settings -> Privacy -> Web search engine."""
        if engine not in web_search.ENGINES:
            return False
        if engine != self._get_web_search_engine():
            self._settings.setValue(web_search.SETTING, engine)
            self.webSearchEngineChanged.emit()
        return True

    def _get_dictionary_note(self) -> str:
        return DICTIONARY_NOTE

    dictionaryNote = Property(str, _get_dictionary_note, constant=True)

    @Slot(result=str)
    def lookUpWord(self) -> str:
        """Open the word from the current dictionary answer in Wiktionary, only when
        clicked. The word comes from the answer itself, never from QML (0.6.35)."""
        info = self._answer.get("dictionary") if isinstance(self._answer, dict) else None
        lookup = (info or {}).get("lookup", "")
        if not lookup or not dictionary_words.parse("define " + lookup):
            return "There's no word to look up."
        url = WIKTIONARY + quote(lookup.replace(" ", "_"), safe="")
        if not self._open_url(url):
            return "Your web browser couldn't be opened."
        return f"Looking up “{lookup}” in Wiktionary in your web browser."

    @Slot(result=str)
    def searchWeb(self) -> str:
        """Search the web for the question that was asked (the words on the button),
        only when clicked. Never anything else from QML."""
        question = self._answer.get("question", "") if isinstance(self._answer, dict) else ""
        engine = self._get_web_search_engine()
        url = web_search.search_url(question, engine)
        if not url:
            return "There's nothing to search for."
        if not self._open_url(url):
            return "Your web browser couldn't be opened."
        return f"Searching {web_search.engine_name(engine)} in your web browser."

    def _get_chips(self) -> list:
        return [dict(chip) for chip in CHIPS]

    chips = Property("QVariant", _get_chips, constant=True)

    def _get_help_topics(self) -> list:
        return [dict(topic) for topic in self._help_topics]

    helpTopics = Property("QVariant", _get_help_topics, constant=True)

    def _get_terminal_available(self) -> bool:
        return terminal_command(self._which) is not None

    terminalAvailable = Property(bool, _get_terminal_available, constant=True)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def intents(self) -> list:
        """The phrase library's answers."""
        return list(getattr(getattr(self._provider, "matcher", None), "intents", []) or [])

    @Slot(str, result=bool)
    def ask(self, question: str) -> bool:
        """Ask the Assistant. The answer arrives in `answer`. Nothing typed is run."""
        question = str(question or "").strip()[:MAX_QUESTION_LENGTH]
        if not question:
            return False
        self._generation += 1
        generation = self._generation
        provider = self._provider
        self._busy = True
        self.busyChanged.emit()

        def job() -> None:
            try:
                match = provider.match(question)
            except Exception:
                match = Match(None, 0.0, False)

            def send(windows=None, task=None, choices=None) -> None:
                try:
                    self._matched.emit(generation, question, (match, windows, task, choices))
                except RuntimeError:
                    pass   # Everstead is closing.

            # "send video to my phone": Send a big file. "move file": ask which (0.6.24).
            kind = transfer_words.transfer_kind(question)
            if kind == transfer_words.SEND:
                send_file = next((i for i in self.intents() if i.id == "send_file"), None)
                if send_file is not None:
                    match = Match(send_file, 1.0, True)
                    return send()
            if kind == transfer_words.ASK:
                return send(choices=transfer_choices(self._task_apps.by_key("files"),
                                                     self._task_apps.by_key("browser")))
            # "what does sudo mean", "what is a distro": a Linux word, defined first
            # (0.6.27; 0.6.28: even when the question is an answer's own phrase).
            word = linux_words.word_in(question)
            if word is not None:
                match = linux_word_match(word, self.intents()) or match
                if match.confident:
                    return send()
            # "define serendipity", "how do you spell necessary": the dictionary (0.6.35),
            # unless the word is one of Everstead's own answers ("what does firewall mean").
            request = dictionary_words.parse(question)
            if request is not None and not (match.intent is not None and match.score >= 1.0
                                            and match.intent.id != "dictionary"):
                named = own_answer_named(request.word, self.intents())
                try:
                    own = provider.match(request.word)
                except Exception:
                    own = Match(None, 0.0, False)
                lookup = next((i for i in self.intents() if i.id == "dictionary"), None)
                if named is not None and request.kind == dictionary_words.DEFINE:
                    match = Match(named, 1.0, True)
                    return send()
                if lookup is not None and not (own.intent is not None and own.score >= 1.0
                                               and own.intent.id != "dictionary"):
                    info = dictionary_info(request, self._spell)
                    match = Match(lookup, 1.0, True)
                    return send(choices={"dictionary": info})
            # "close Firefox", "kill zoom", "app frozen": the Close-an-app card (0.6.29).
            # A plain "close/stop <x>" only when <x> is one of your apps ("stop updates"
            # isn't); "kill", "force close", the protected names and "app frozen" always.
            request = close_words.parse(question)
            if request is not None:
                try:
                    named_app = bool(request.name) and bool(
                        close_words.match_app(request.name, self._close_apps(), exact=request.thing))
                except Exception:
                    named_app = False
                if (request.vague or request.protected or request.strong) and not request.thing or named_app:
                    close_app = next((i for i in self.intents() if i.id == "close_app"), None)
                    if close_app is not None:
                        match = Match(close_app, 1.0, True)
                        return send()
            # USB drives and discs: "where's my usb", "eject the dvd" (0.6.33). Before the
            # plain "usb" task word; an exact phrase of another answer ("rescue usb") wins.
            drive_answer = drive_words.parse(question)
            if drive_answer and not (match.intent is not None and match.score >= 1.0
                                     and match.intent.id not in drive_words.INTENTS):
                drive_intent = next((i for i in self.intents() if i.id == drive_answer), None)
                if drive_intent is not None:
                    match = Match(drive_intent, 1.0, True)
                    return send()
            # "how do I play a non-Steam game", "how do I dual boot" (tester, Dec 27, 0.6.38).
            # An exact phrase of another answer still wins.
            topic = topic_words.parse(question)
            if topic and not (match.intent is not None and match.score >= 1.0
                              and match.intent.id not in topic_words.INTENTS):
                topic_intent = next((i for i in self.intents() if i.id == topic), None)
                if topic_intent is not None:
                    try:
                        self._matched.emit(generation, question, (Match(topic_intent, 1.0, True), "", ""))
                    except RuntimeError:
                        pass
                    return
            # "stop the noise": the fan or the sound? Both, as Closest matches (0.6.31).
            if not (match.intent is not None and match.score >= 1.0):
                noise = noise_choices(question, self.intents())
                if noise:
                    match = Match(None, 0.5, False)
                    return send(choices={"closest": noise})
            # A task word first ("photos" is the picture viewer, never Windows Photos),
            # unless the question is one of an answer's own phrases word for word
            # ("do i need the terminal" is the No-Terminal answer, not Open Terminal; 0.6.27).
            word_for_word = match.intent is not None and match.score >= 1.0
            try:
                task = None if word_for_word else self._task_apps.find(question)
            except Exception:
                task = None
            # "download vlc", "get gimp": that app in Install apps, if it is one (0.6.25).
            if task is None:
                name = install_words.app_name_in(question)
                finder = self._find_app or install_words.find_app
                app = finder(name) if name else None
                if app is not None:
                    task = install_words.install_task(app)
                elif name:
                    try:
                        found = self._windows_apps.find(name)
                    except Exception:
                        found = None
                    if found is not None:
                        return send(windows=found)
            closest = self._closest
            model_on = closest is not None and closest.ready
            exact = match.intent is not None and match.score >= 1.0
            # With the model on, the older word matching only counts word for word.
            loose = match if exact or not model_on else Match(match.intent, match.score, False)
            windows = None if task is not None else windows_app_for(question, loose, self._windows_apps)
            if task is not None or windows is not None or not model_on or exact:
                return send(windows, task)
            try:
                decision = closest.decide(question)
            except Exception:
                decision = closest_module.Decision(closest_module.NOT_SURE)
            if decision.kind == closest_module.SURE:
                kind, _, key = decision.ids[0].partition(":")
                intent = next((i for i in self.intents() if i.id == key), None) if kind == "intent" else None
                found = self._task_apps.by_key(key) if kind == "task" else None
                if intent is not None or found is not None:
                    match = Match(intent, decision.score, intent is not None)
                    return send(task=found)
            elif decision.kind == closest_module.CLOSE:
                choices = closest_choices(decision.ids, self.intents())
                if choices:
                    match = Match(None, decision.score, False)
                    return send(choices={"closest": choices})
            match = Match(None, decision.score, False)
            send()

        self._pool.start(_Task(job))
        return True

    @Slot()
    def clear(self) -> None:
        self._generation += 1
        self._busy = False
        self._answer = {}
        self._check_results = []
        self._offered = []
        self.busyChanged.emit()
        self.answerChanged.emit()
        self.checksChanged.emit()

    @Slot(str, result=bool)
    def setMode(self, mode: str) -> bool:
        if mode not in MODES:
            return False
        if mode != self._mode:
            self._mode = mode
            self._settings.setValue(MODE_SETTING, mode)
            self.modeChanged.emit()
        return True

    @Slot(str, result="QVariant")
    def searchHelp(self, text: str) -> list:
        return search_help(self._help_topics, text)

    @Slot(result=str)
    def openWindowsAppWebsite(self) -> str:
        """Open the website the current Windows-app answer offers (only offered
        when there's no Linux app). Only that https address, never one from QML."""
        windows = self._answer.get("windowsApp") if isinstance(self._answer, dict) else None
        web = windows.get("web") if isinstance(windows, dict) else None
        href = web.get("href", "") if isinstance(web, dict) else ""
        if not href.startswith("https://"):
            return "There's no website to open for this answer."
        if not self._open_url(href):
            return "Your web browser couldn't be opened."
        return f"Opening {web.get('host') or 'the website'} in your web browser."

    @Slot(result=str)
    def openAnswerLink(self) -> str:
        """Open the one https link the current answer offers (from intents.json,
        never from QML, the question or an AI)."""
        link = self._answer.get("link") if isinstance(self._answer, dict) else None
        href = link.get("url", "") if isinstance(link, dict) else ""
        if not href.startswith("https://"):
            return "There's no website to open for this answer."
        if not self._open_url(href):
            return "Your web browser couldn't be opened."
        host = QUrl(href).host().removeprefix("www.")
        return f"Opening {host or 'the website'} in your web browser."

    @Slot(result=str)
    def openExtraLink(self) -> str:
        """Open the answer's second fixed https link (from intents.json only; 0.6.39)."""
        link = self._answer.get("extraLink") if isinstance(self._answer, dict) else None
        href = link.get("url", "") if isinstance(link, dict) else ""
        if not href.startswith("https://"):
            return "There's no website to open for this answer."
        if not self._open_url(href):
            return "Your web browser couldn't be opened."
        host = QUrl(href).host().removeprefix("www.")
        return f"Opening {host or 'the website'} in your web browser."

    @Slot(result=str)
    def openTerminal(self) -> str:
        """Advanced mode only: open the user's own terminal. Nothing is typed into it."""
        if self._mode != "advanced":
            return ("Open in Terminal is only there when you choose “I know Linux” in "
                    "Settings → Asking Everstead.")
        command = terminal_command(self._which)
        if command is None:
            return "Couldn't find a Terminal app on this computer."
        if not self._launch(command, str(Path.home())):
            return "The Terminal couldn't be opened."
        return "Opening your Terminal."

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @Slot(int, str, object)
    def _on_matched(self, generation: int, question: str, match) -> None:
        if generation != self._generation:
            return   # an older question; a newer one is on its way
        choices = None
        if isinstance(match, tuple) and len(match) == 4:
            match, windows, task, choices = match
        else:
            match, windows, task = match if isinstance(match, tuple) else (match, None, None)
        self._set_answer(question, match)
        if isinstance(choices, dict) and "dictionary" in choices:
            self._answer.update(dictionary_answer(choices["dictionary"]))
        elif isinstance(choices, dict):
            self._answer.update(closest_answer(choices.get("closest", [])))
        elif choices is not None:
            self._answer.update(transfer_answer(choices))
        elif task is not None:
            self._answer.update(task_app_answer(task))
        elif windows is not None:
            self._answer.update(windows_app_answer(windows))
        self._remember_not_understood(question)
        self._busy = False
        self.busyChanged.emit()
        self.answerChanged.emit()
        self._run_checks(self._answer.get("checks", []))
        self._update_checks()

    def _set_answer(self, question: str, match: Match) -> None:
        try:
            distro = self._distro_name()
        except Exception:
            distro = "Linux"
        self._answer = build_answer(question, match, distro, self._help_topics)

    def _run_checks(self, check_ids: list[str]) -> None:
        if not check_ids or self._health is None:
            return
        from horizon.health.checks import TITLES

        if set(TITLES) <= set(check_ids):
            if not self._health.refresh():
                self._health.recheck(check_ids)   # one is running: queue the rest
        else:
            self._health.recheck(check_ids)

    @Slot()
    def _update_checks(self) -> None:
        wanted = set(self._answer.get("checks", []))
        if self._health is not None and wanted:
            self._check_results = [
                dict(entry) for entry in (self._health.results or [])
                # "drive_health" also covers its per-drive cards ("drive_health:<drive>").
                if entry.get("id") in wanted or str(entry.get("id", "")).split(":")[0] in wanted
            ]
        else:
            self._check_results = []
        self._offered = offered_actions(self._answer, self._check_results)
        if self._answer.get("intentId") == "updates" and self._answer.get("confident"):
            text = f"{updates_lead(self._check_results)} {UPDATES_TAIL}"
            if text != self._answer.get("answer"):
                self._answer["answer"] = text
                self.answerChanged.emit()
        self.checksChanged.emit()
