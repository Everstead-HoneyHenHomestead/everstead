# SPDX-License-Identifier: GPL-3.0-or-later
"""Home search answers for Windows app names (horizon/windows_app_answers.py;
Dec 26, 0.6.14): Everstead's own list first, Zorin's list for the rest,
a website only when there's no Linux app. The real window is checked through
tests/windows_app_answer_driver.py."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from horizon.assistant.assistant import windows_app_answer, windows_app_for
from horizon.assistant.matcher import Match
from horizon.system.zorin_app_db import ZorinApp
from horizon.windows_app_answers import WindowsAppAnswers, find
from horizon.windows_programs import ALTERNATIVES_FILE, load_known
from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]
KNOWN = load_known()
ZORIN = [
    ZorinApp(name="TeamSpeak", flatpak_id="com.teamspeak.TeamSpeak"),
    ZorinApp(name="Notion", web_href="https://www.notion.so/desktop", web_message="You can use Notion on the web."),
    ZorinApp(name="Apache OpenOffice", linux_name="LibreOffice", package="libreoffice",
             launcher="libreoffice-startcenter.desktop"),
    # The same name twice: the Linux app wins over the website.
    ZorinApp(name="Euro Office", web_href="https://example.org/euro"),
    ZorinApp(name="Euro Office", flatpak_id="org.example.EuroOffice"),
    # Zorin also lists Office (as a website): Everstead's own answer wins.
    ZorinApp(name="Microsoft Office", web_href="https://www.office.com"),
]


def ask(question, zorin=ZORIN):
    return find(question, KNOWN, zorin)


@pytest.mark.parametrize("question, name", [
    ("Microsoft Word", "Microsoft Office"),
    ("word", "Microsoft Office"),
    ("how do I get Microsoft Word on Linux", "Microsoft Office"),
    ("where is Excel", "Microsoft Office"),
    ("Photoshop", "Adobe Photoshop"),
    ("install photoshop", "Adobe Photoshop"),
    ("I need Outlook", "Microsoft Outlook"),
    ("iTunes", "iTunes"),
    ("ms paint", "Microsoft Paint"),
    ("acrobat", "Adobe Acrobat Reader"),
    ("premiere pro", "Adobe Premiere"),
    ("windows photos", "Windows Photos"),
    ("Kindle for PC", "Kindle"),
    ("indesign", "Microsoft Publisher"),
])
def test_everstead_s_list_answers_names_people_type(question, name):
    answer = ask(question)
    assert answer["name"] == name and answer["source"] == "everstead"
    assert answer["alternatives"] and answer["web"] is None


@pytest.mark.parametrize("question", [
    "word count", "open a Word document", "photos", "music", "where are my photos",
    "my screen is too dark", "", "teams meeting tomorrow at ten", "a " * 30,
])
def test_only_when_the_question_is_just_the_name(question):
    assert ask(question) is None


def test_zorin_s_list_fills_the_gaps():
    teamspeak = ask("TeamSpeak")
    assert teamspeak["source"] == "zorin" and teamspeak["kind"] == "same"
    assert teamspeak["alternatives"] == [{"id": "com.teamspeak.TeamSpeak", "name": "TeamSpeak", "sameFiles": False}]
    assert teamspeak["sourceNote"] == "From Zorin OS's own list of Windows apps."
    openoffice = ask("Apache OpenOffice")
    assert openoffice["kind"] == "alternative" and openoffice["alternatives"][0]["name"] == "LibreOffice"


def test_everstead_s_answer_comes_first():
    assert ask("Microsoft Office")["source"] == "everstead"


def test_a_website_only_when_there_is_no_linux_app():
    notion = ask("Notion")
    assert notion["kind"] == "web" and notion["alternatives"] == []
    assert notion["web"] == {"href": "https://www.notion.so/desktop", "host": "www.notion.so",
                             "note": "Opens www.notion.so in your web browser. This uses the internet."}
    euro = ask("Euro Office")
    assert euro["kind"] == "same" and euro["web"] is None
    # Everstead's own list never offers websites.
    assert all(ask(name)["web"] is None for name in ("teams", "whatsapp", "itunes"))


def test_other_distros_use_everstead_s_list_only():
    answers = WindowsAppAnswers(zorin_loader=lambda: [])
    assert answers.find("Microsoft Word")["name"] == "Microsoft Office"
    assert answers.find("TeamSpeak") is None
    broken = WindowsAppAnswers(zorin_loader=lambda: 1 / 0)
    assert broken.find("photoshop")["name"] == "Adobe Photoshop"


class Intent:
    def __init__(self, id):
        self.id = id


def test_home_search_asks_only_when_the_library_isn_t_sure():
    answers = WindowsAppAnswers(zorin_loader=lambda: ZORIN)
    unsure = Match(None, 0.0, False)
    assert windows_app_for("Photoshop", unsure, answers)["name"] == "Adobe Photoshop"
    sure = Match(Intent("free_space"), 0.9, True)
    assert windows_app_for("Photoshop", sure, answers) is None


def test_install_a_windows_only_app_shows_the_alternatives():
    answers = WindowsAppAnswers(zorin_loader=lambda: ZORIN)
    install = Match(Intent("install_app"), 0.58, True)
    assert windows_app_for("install photoshop", install, answers)["name"] == "Adobe Photoshop"
    # An app made for Linux too: Install apps' own search stays.
    assert windows_app_for("install spotify", install, answers) is None


def test_the_answer_text():
    photoshop = windows_app_answer(ask("Photoshop"))
    assert photoshop["confident"] and photoshop["intentId"] == "windows_app"
    assert photoshop["answer"].startswith("On Linux, use another app instead of Adobe Photoshop. GIMP")
    dropbox = windows_app_answer(ask("dropbox"))
    assert dropbox["answer"] == "Dropbox is made for Linux too, so you don't need the Windows version."


# Everstead's own list (GPL) -------------------------------------------------

def test_the_list_s_new_apps_and_search_words():
    data = json.loads(ALTERNATIVES_FILE.read_text(encoding="utf-8"))
    names = [p["name"] for p in data["programs"]]
    assert len(names) == len(set(names)) == 78
    for new in ("Slack", "Evernote", "Microsoft OneNote", "Microsoft Publisher", "AutoCAD", "Windows Photos",
                "Windows Movie Maker", "Sticky Notes", "Microsoft Access", "Kindle"):
        assert new in names
    office = next(p for p in data["programs"] if p["name"] == "Microsoft Office")
    assert {"word", "excel", "powerpoint"} <= set(office["search"])
    app_id = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)+$")
    for program in data["programs"]:
        assert all(isinstance(w, str) and w for w in program.get("search", []))
        assert all(app_id.match(a["id"]) for a in program["alternatives"]), program["name"]


def test_the_deb_never_carries_zorin_s_list():
    build = (ROOT / "packaging" / "build-deb.sh").read_text()
    assert "zorin-exec-guard" not in build and "app_db.json" not in build
    shipped = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout
    assert "app_db.json" not in shipped


# The real window -----------------------------------------------------------

@pytest.fixture(scope="module")
def window(tmp_path_factory):
    folder = tmp_path_factory.mktemp("windows-apps")
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "windows_app_answer_driver.py"),
                             str(folder / "settings")],
                            cwd=ROOT, env=page_env(tmp_path_factory), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report


def test_window_shows_the_linux_apps(window):
    word = window["steps"]["word"]
    assert word["intentId"] == "windows_app" and word["panel"] is True
    # "Open …" when it's installed here, "Get …" (Install apps) when not.
    assert len(word["choices"]) == 2
    assert all(c.startswith("Open ") or c in ("Get LibreOffice…", "Get ONLYOFFICE…") for c in word["choices"])
    assert word["website_button"] is False and word["source_note"] == ""
    assert window["steps"]["photoshop"]["intentId"] == "windows_app"


def test_window_labels_a_website_and_opens_only_that_one(window):
    free = window["steps"]["freeoffice"]
    assert free["kind"] == "web" and free["website_button"] is True and free["choices"] == []
    assert free["website_note"] == "Opens www.freeoffice.com in your web browser. This uses the internet."
    assert free["source_note"] == "From Zorin OS's own list of Windows apps."
    assert free["clicked"] == "Opening www.freeoffice.com in your web browser."
    # Only what was clicked: this website, then (later) the web search.
    assert window["opened"] == ["https://www.freeoffice.com/linux", "https://duckduckgo.com/?q=word+count"]


def test_window_zorin_app_and_no_false_match(window):
    assert window["steps"]["teamspeak"]["choices"] in (["Get TeamSpeak…"], ["Open TeamSpeak"])
    count = window["steps"]["count"]
    assert count["intentId"] != "windows_app" and count["panel"] is False


# General install phrases open Install apps (Dec 26, 0.6.15) ----------

GENERIC = ["install software", "install apps", "install a program", "add software", "get apps",
           "app store", "software store", "Install Software", "install an app", "get new software"]
TRICKY_ZORIN = ZORIN + [ZorinApp(name="Software Store", web_href="https://example.org/store"),
                        ZorinApp(name="App Store", web_href="https://example.org/apps"),
                        ZorinApp(name="Apps", flatpak_id="org.example.Apps")]


@pytest.mark.parametrize("question", GENERIC)
def test_general_install_phrases_open_install_apps(question):
    from horizon.assistant.assistant import build_answer
    from horizon.assistant.matcher import Matcher, load_intents
    match = Matcher(load_intents()).match(question)
    assert match.confident and match.intent.id == "install_app"
    answer = build_answer(question, match, "Zorin OS", [])
    assert answer["page"] == "installApps" and answer["openPage"] is True and answer["folder"] == ""
    # Never caught by the Windows-app answers, even if Zorin's list had such names.
    assert windows_app_for(question, match, WindowsAppAnswers(zorin_loader=lambda: TRICKY_ZORIN)) is None


@pytest.mark.parametrize("question, folder", [("install photoshop", "photoshop"), ("install spotify", "spotify"),
                                              ("how do i install chrome", "chrome")])
def test_naming_an_app_still_answers_it(question, folder):
    from horizon.assistant.assistant import build_answer, is_generic_install
    from horizon.assistant.matcher import Matcher, load_intents
    match = Matcher(load_intents()).match(question)
    answer = build_answer(question, match, "Zorin OS", [])
    assert not is_generic_install(question)
    assert answer["openPage"] is False and answer["folder"] == folder


def test_other_answers_never_open_a_page_by_themselves():
    from horizon.assistant.assistant import build_answer
    from horizon.assistant.matcher import Matcher, load_intents
    matcher = Matcher(load_intents())
    for question in ("free up space", "open my downloads", "why is my pc slow", "word count"):
        assert build_answer(question, matcher.match(question), "Zorin OS", [])["openPage"] is False


def test_window_opens_install_apps_for_install_software(window):
    generic = window["steps"]["generic"]
    assert generic["page"] == "installAppsPage" and generic["depth"] == 2
    assert generic["answer_cleared"] is True and generic["search_text"] == ""


def test_window_task_words_open_or_get_the_app(window):
    email = window["steps"]["email"]
    assert email["intentId"] == "task_app" and email["task_panel"] is True and email["panel"] is False
    assert email["task_buttons"] == ["Open Thunderbird"]
    sticky = window["steps"]["sticky"]
    assert sticky["task_buttons"] == ["Get Sticky Notes…"]
    photos = window["steps"]["photos"]          # the picture viewer, never Windows Photos
    assert photos["intentId"] == "task_app" and photos["kind"] is None
    assert photos["task_buttons"] == ["Open Image Viewer"] and photos["page"] == "myFiles"


def test_window_offers_a_web_search_only_on_click(window):
    count = window["steps"]["count"]                 # not sure: offered first
    assert count["web_search_unsure"] is True and count["web_search_extra"] is False
    assert count["web_search_text"] == "Search the web for “word count”"
    assert count["web_search_note"] == "Opens duckduckgo.com in your web browser. This uses the internet."
    assert "https://duckduckgo.com/?q=word+count" not in count["opened_before_click"]
    assert count["searched"] == "Searching DuckDuckGo in your web browser."
    assert window["opened"][-1] == "https://duckduckgo.com/?q=word+count"
    word = window["steps"]["word"]                   # an answer: offered as an extra
    assert word["web_search_extra"] is True and word["web_search_unsure"] is False


def test_window_settings_privacy_picks_the_engine(window):
    settings = window["steps"]["settings"]
    assert settings["card"] is True
    assert settings["engines"] == ["Brave Search", "DuckDuckGo", "Google", "Startpage"]
    assert settings["chosen"] == "startpage"
    assert settings["note"] == "Opens startpage.com in your web browser. This uses the internet."
