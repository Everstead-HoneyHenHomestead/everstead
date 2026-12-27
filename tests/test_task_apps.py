# SPDX-License-Identifier: GPL-3.0-or-later
"""Plain task words in Home search (horizon/task_apps.py and
horizon/system/default_apps.py; Dec 26, 0.6.15): "email", "internet",
"music"… open the app this computer uses, or suggest a free one. Pretend
desktops only: this PC's real defaults are never read or changed here."""

import subprocess

import pytest

from horizon.assistant.assistant import build_answer, task_app_answer, windows_app_for
from horizon.assistant.matcher import Matcher, load_intents
from horizon.system import default_apps as da
from horizon.system.zorin_app_db import ZorinApp
from horizon.task_apps import TASKS, TaskApps, resolve, task_for
from horizon.windows_app_answers import WindowsAppAnswers

MATCHER = Matcher(load_intents())


def desktop(folder, desktop_id, name, extra=""):
    apps = folder / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / desktop_id).write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=x\n{extra}",
                                   encoding="utf-8")


@pytest.mark.parametrize("question, task", [
    ("email", "email"), ("Email", "email"), ("e-mail", "email"), ("mail", "email"), ("check my email", "email"),
    ("open email", "email"), ("internet", "browser"), ("the internet", "browser"), ("browser", "browser"),
    ("web", "browser"), ("open the web browser", "browser"), ("music", "music"), ("play music", "music"),
    ("photos", "photos"), ("pictures", "photos"), ("videos", "videos"), ("movies", "videos"),
    ("watch a movie", "videos"), ("documents", "documents"), ("word processor", "documents"),
    ("spreadsheet", "spreadsheet"), ("calculator", "calculator"), ("camera", "camera"),
    ("screenshot", "screenshot"), ("take a screenshot", "screenshot"), ("files", "files"),
    ("file manager", "files"),
])
def test_task_words(question, task):
    assert task_for(question).key == task


@pytest.mark.parametrize("question", [
    "my documents", "my photos", "my pictures", "my music", "my videos", "my files", "open my documents",
    "internet not working", "camera permissions", "word count", "email password reset", "print a document",
    "printer", "print", "", "photos " * 10,
])
def test_not_task_words(question):
    assert task_for(question) is None


def pretend(default="", installed=(), browsers=()):
    """resolve() on a pretend computer."""
    def installed_app(ids):
        names = dict(installed)
        return next(((i, names[i]) for i in ids if i in names), ("", ""))
    return dict(default_for=lambda mime: default, installed=installed_app, is_browser=lambda i: i in browsers)


def task(key):
    return next(t for t in TASKS if t.key == key)


def test_the_system_default_comes_first():
    found = resolve(task("email"), **pretend("org.gnome.Geary.desktop",
                                             [("org.gnome.Geary.desktop", "Geary"), ("thunderbird.desktop", "Thunderbird")]))
    assert found["open"] == {"id": "org.gnome.Geary.desktop", "name": "Geary"}
    assert found["install"] is None and found["answer"] == "Here's your email app: Geary."


def test_without_a_default_a_well_known_app_that_is_installed():
    found = resolve(task("email"), **pretend("", [("thunderbird_thunderbird.desktop", "Thunderbird Mail")]))
    assert found["open"]["id"] == "thunderbird_thunderbird.desktop"


def test_nothing_installed_suggests_a_free_app():
    found = resolve(task("email"), **pretend())
    assert found["open"] is None
    assert found["install"] == {"id": "org.mozilla.Thunderbird", "name": "Thunderbird"}
    assert found["answer"] == ("You don't have an email app yet. Thunderbird is a free one: "
                               "you can get it in Install apps.")
    assert resolve(task("documents"), **pretend())["install"]["name"] == "LibreOffice"
    assert resolve(task("spreadsheet"), **pretend())["install"]["name"] == "LibreOffice"


def test_a_browser_is_not_the_picture_viewer():
    # Chrome had claimed .jpg files on a test PC: use a real viewer instead.
    found = resolve(task("photos"), **pretend("com.google.Chrome.desktop",
                                              [("com.google.Chrome.desktop", "Google Chrome"),
                                               ("org.gnome.eog.desktop", "Image Viewer")],
                                              browsers={"com.google.Chrome.desktop"}))
    assert found["open"]["id"] == "org.gnome.eog.desktop"
    browser = resolve(task("browser"), **pretend("com.google.Chrome.desktop",
                                                  [("com.google.Chrome.desktop", "Google Chrome")],
                                                  browsers={"com.google.Chrome.desktop"}))
    assert browser["open"]["id"] == "com.google.Chrome.desktop"


def test_screenshot_always_tells_the_key():
    found = resolve(task("screenshot"), **pretend())
    assert found["open"] is None and found["install"] is None
    assert found["answer"].startswith("Press the Print Screen key")
    with_app = resolve(task("screenshot"), **pretend("", [("org.gnome.Screenshot.desktop", "Screenshot")]))
    assert with_app["answer"].endswith("Or use Screenshot.")


def test_the_answer_offers_the_folder_or_page_too():
    photos = task_app_answer(resolve(task("photos"), **pretend("", [("org.gnome.Loupe.desktop", "Image Viewer")])))
    assert photos["intentId"] == "task_app" and photos["confident"] is True
    assert photos["page"] == "myFiles" and photos["pageTitle"].startswith("Open your ") and photos["folder"]
    files = task_app_answer(resolve(task("files"), **pretend("org.gnome.Nautilus.desktop",
                                                            [("org.gnome.Nautilus.desktop", "Files")])))
    assert files["page"] == "myFiles" and files["pageTitle"] == "Open My Files"
    email = task_app_answer(resolve(task("email"), **pretend()))
    assert email["page"] == "" and email["openPage"] is False


@pytest.mark.parametrize("word", ["photos", "pictures", "music", "documents", "calculator", "camera",
                                  "mail", "email", "internet", "videos", "screenshot", "files"])
def test_task_words_never_become_windows_app_answers(word):
    zorin = [ZorinApp(name=word.title(), web_href="https://example.org"),
             ZorinApp(name="Windows " + word.title(), web_href="https://example.org")]
    answers = WindowsAppAnswers(zorin_loader=lambda: zorin)
    # The task word wins in Home search (asked first); and the Windows list never says "photos".
    assert TaskApps(**pretend()).find(word) is not None
    from horizon.assistant.matcher import Match
    assert windows_app_for("windows photos", Match(None, 0.0, False), answers)["name"] == "Windows Photos"


def test_printer_words_keep_their_own_answer():
    for question in ("printer", "print"):
        answer = build_answer(question, MATCHER.match(question), "Zorin OS", [])
        assert answer["intentId"] == "printer" and answer["panel"] == "printers"


# The system default (pretend xdg-mime and desktop files) --------------------

def test_reads_the_default_with_xdg_mime():
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs.get("timeout")))
        return subprocess.CompletedProcess(argv, 0, stdout="thunderbird.desktop\n")
    assert da.default_desktop_id("x-scheme-handler/mailto", which=lambda _: "/usr/bin/xdg-mime", run=run) \
        == "thunderbird.desktop"
    assert calls == [(["/usr/bin/xdg-mime", "query", "default", "x-scheme-handler/mailto"], 5)]


@pytest.mark.parametrize("output, which", [("", "/usr/bin/xdg-mime"), ("not an id\n", "/usr/bin/xdg-mime"),
                                           ("x.desktop", None)])
def test_no_default_gives_nothing(output, which):
    run = lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, stdout=output)  # noqa: E731
    assert da.default_desktop_id("audio/mpeg", which=lambda _: which, run=run) == ""
    assert da.default_desktop_id("not a mime; rm", which=lambda _: "/usr/bin/xdg-mime", run=run) == ""


def test_finds_installed_shown_apps(tmp_path):
    desktop(tmp_path, "hidden.desktop", "Hidden", "NoDisplay=true\n")
    desktop(tmp_path, "org.gnome.Loupe.desktop", "Image Viewer")
    desktop(tmp_path, "chrome.desktop", "Chrome", "Categories=Network;WebBrowser;\n")
    assert da.installed_app(["missing.desktop", "hidden.desktop", "org.gnome.Loupe.desktop"], [tmp_path]) \
        == ("org.gnome.Loupe.desktop", "Image Viewer")
    assert da.installed_app(["../../etc/passwd"], [tmp_path]) == ("", "")
    assert da.is_web_browser("chrome.desktop", [tmp_path]) is True
    assert da.is_web_browser("org.gnome.Loupe.desktop", [tmp_path]) is False


def test_task_apps_never_fail():
    broken = TaskApps(default_for=lambda mime: 1 / 0)
    assert broken.find("email") is None
    assert TaskApps(**pretend()).find("nothing like a task") is None


# Notes, and what a Windows newcomer types (Dec 26) ---------------------

@pytest.mark.parametrize("question", ["notes", "notepad", "note pad", "text editor", "open notepad"])
def test_notes_open_the_text_editor(question):
    assert task_for(question).key == "notes"
    found = resolve(task_for(question), **pretend("org.gnome.TextEditor.desktop",
                                                  [("org.gnome.TextEditor.desktop", "Text Editor")]))
    assert found["open"]["id"] == "org.gnome.TextEditor.desktop" and found["answer"] == "Here's your Text Editor."


def test_sticky_notes_suggest_an_app_if_none():
    assert task_for("sticky notes").key == "sticky"
    found = resolve(task("sticky"), **pretend())
    assert found["install"] == {"id": "com.vixalien.sticky", "name": "Sticky Notes"}
    assert resolve(task("sticky"), **pretend("", [("com.vixalien.sticky.desktop", "Sticky Notes")]))["open"]


@pytest.mark.parametrize("question, key, page", [
    ("control panel", "control", "settings"), ("device manager", "devices", "devices"),
    ("start menu", "start", "applications"), ("regedit", "registry", "settings"), ("defrag", "defrag", "health"),
    ("antivirus", "antivirus", "health"), ("windows defender", "antivirus", "health"), ("restart", "power", ""),
    ("shut down", "power", ""), ("microsoft store", "store", "installApps"), ("usb stick", "usb", "devices"),
    ("clipboard", "clipboard", ""),
])
def test_windows_features_point_to_their_place(question, key, page):
    found = TaskApps(**pretend()).find(question)
    assert found["task"] == key and found["page"] == page and found["open"] is None and found["install"] is None
    assert len(found["answer"]) > 30


@pytest.mark.parametrize("question, key", [
    ("task manager", "monitor"), ("ctrl alt delete", "monitor"), ("cmd", "terminal"),
    ("command prompt", "terminal"), ("powershell", "terminal"), ("file explorer", "files"), ("this pc", "files"),
    ("my computer", "files"), ("internet explorer", "browser"), ("wordpad", "documents"), ("pdf", "pdf"),
    ("recycle bin", "trash"), ("backup", "backup"),
])
def test_windows_tools_open_the_linux_one(question, key):
    assert task_for(question).key == key


NEWCOMER = """email|internet|browser|music|photos|videos|documents|spreadsheet|calculator|camera|printer|
screenshot|files|notes|notepad|sticky notes|text editor|paint|control panel|task manager|file explorer|
windows explorer|settings|device manager|microsoft word|excel|powerpoint|outlook|microsoft edge|internet explorer|
windows media player|command prompt|cmd|powershell|regedit|disk cleanup|defrag|windows update|windows defender|
antivirus|add or remove programs|uninstall a program|this pc|my computer|recycle bin|start menu|snipping tool|
wordpad|microsoft store|ctrl alt delete|system restore|wifi|bluetooth|volume|display settings|shut down|restart|
clipboard|pdf|usb|backup|install software|app store|photoshop|itunes""".replace("\n", "").split("|")


def test_what_a_windows_newcomer_types_gets_an_answer():
    """Each one, the way Home search asks: task words, then the phrase library, then Windows apps."""
    tasks = TaskApps(**pretend())
    windows = WindowsAppAnswers(zorin_loader=lambda: [])
    unanswered = []
    for question in NEWCOMER:
        match = MATCHER.match(question)
        if tasks.find(question) or windows_app_for(question, match, windows) or match.confident:
            continue
        unanswered.append(question)
    assert len(NEWCOMER) >= 60
    assert unanswered == []


# Contacts (0.6.24): GNOME Contacts, or Thunderbird's Address Book; GNOME Contacts to install.
CONTACT_WORDS = ["contacts", "address book", "rolodex", "phone numbers", "my contacts", "open my contacts",
                 "Contacts", "show me my contacts", "phone book", "contact list"]


@pytest.mark.parametrize("question", CONTACT_WORDS)
def test_contact_words(question):
    assert task_for(question).key == "contacts"


def _contacts(installed_id="", name=""):
    task = next(t for t in TASKS if t.key == "contacts")
    return resolve(task, lambda mime: "", lambda ids: (installed_id, name) if installed_id in ids else ("", ""))


SYNC = "Want them kept in sync with a Google or Nextcloud account? Add the account in Settings → Online Accounts."


def test_contacts_opens_gnome_contacts():
    result = _contacts("org.gnome.Contacts.desktop", "Contacts")
    assert result["open"] == {"id": "org.gnome.Contacts.desktop", "name": "Contacts"}
    assert result["install"] is None and result["answer"].endswith(SYNC)


def test_contacts_in_thunderbird_says_address_book():
    result = _contacts("thunderbird.desktop", "Thunderbird")
    assert result["open"]["id"] == "thunderbird.desktop"
    assert result["answer"] == f"Here's your contacts app: Thunderbird. Your contacts are in its Address Book. {SYNC}"


def test_no_contacts_app_offers_gnome_contacts():
    result = _contacts()
    assert result["open"] is None
    assert result["install"] == {"id": "org.gnome.Contacts", "name": "GNOME Contacts"}
    assert "GNOME Contacts is a free one" in result["answer"] and result["answer"].endswith(SYNC)


def test_gnome_contacts_comes_before_thunderbird():
    task = next(t for t in TASKS if t.key == "contacts")
    assert task.known.index("org.gnome.Contacts.desktop") < task.known.index("thunderbird.desktop")


@pytest.mark.parametrize("question", ["phone numbers", "contacts", "my contacts"])
def test_contact_words_are_not_file_sending(question):
    from horizon.assistant.transfer_words import transfer_kind
    assert transfer_kind(question) == ""
