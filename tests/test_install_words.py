"""Home search: "download vlc", "get gimp", "install zoom", "add steam" offer
that app in Install apps (0.6.25). Pretend catalog output only."""

import time

import pytest

from horizon.assistant.install_words import app_name_in, catalog_match, install_task
from horizon.assistant.install_words import find_app as real_find_app   # before conftest's stand-in
from horizon.system import software as sw

APPS = ["firefox", "vlc", "gimp", "zoom", "steam", "VLC", "Thunderbird", "libreoffice", "obs studio"]
LEADS = ["", "how do I ", "how to ", "I want to ", "can I ", "where can I ", "please "]
VERBS = ["download", "get", "install", "add"]


@pytest.mark.parametrize("question,name", [
    (f"{lead}{verb} {app}", app.lower()) for lead in LEADS for verb in VERBS for app in APPS
] + [("download the vlc app", "vlc"), ("install firefox on my computer", "firefox"),
     ("get the latest version of gimp", "gimp"), ("download zoom for linux", "zoom")])
def test_names_the_app(question, name):
    assert app_name_in(question) == name


@pytest.mark.parametrize("question", [
    "where are my downloads", "open downloads", "download", "get", "install", "download a video",
    "download photos", "get rid of ads", "add a printer", "get music", "install updates",
    "download my files", "get help", "add a user", "how do I get online", "free up space",
    "get started", "add bluetooth device", "download drivers",
])
def test_not_an_app_question(question):
    assert app_name_in(question) == ""


def _entry(app_id, name, kind="desktop-application", package="", origin=sw.FLATPAK):
    return sw.Entry(id=app_id, kind=kind, origin=origin, name=name, package=package)


CATALOG = [
    _entry("com.valvesoftware.Steam.desktop", "Steam (installer)", package="steam-installer", origin=sw.APT),
    _entry("com.valvesoftware.Steam", "Steam"),
    _entry("org.gimp.GIMP", "GNU Image Manipulation Program"),
    _entry("org.gimp.GIMP.Plugin.Resynthesizer", "Resynthesizer", kind="addon"),
    _entry("org.videolan.vlc", "VLC", package="vlc", origin=sw.APT),
    _entry("us.zoom.Zoom", "Zoom"),
    _entry("org.gnome.Music", "Music"),
    _entry("org.mozilla.firefox", "Firefox"),
]


@pytest.mark.parametrize("name,app_id", [
    ("steam", "com.valvesoftware.Steam"), ("gimp", "org.gimp.GIMP"), ("vlc", "org.videolan.vlc"),
    ("zoom", "us.zoom.Zoom"), ("firefox", "org.mozilla.firefox"), ("Firefox", "org.mozilla.firefox"),
])
def test_catalog_match(name, app_id):
    assert catalog_match(name, CATALOG).id == app_id


@pytest.mark.parametrize("name", ["resynthesizer", "nonsense", "", "ads"])
def test_no_catalog_match(name):
    assert catalog_match(name, CATALOG) is None


def _search_output(entries):
    blocks = []
    for e in entries:
        internal = ("system/package/apt/" if e.origin == sw.APT else "system/flatpak/flathub/") + e.id
        blocks.append(f"Identifier: {e.id} [{e.kind}]\nInternal ID: {internal}\nName: {e.name}\n"
                      f"Package: {e.package}\n")
    return "\n---\n".join(blocks)


class _Tools:
    def program(self, name):
        return "/usr/bin/" + name

    def has(self, name):
        return True


def test_find_app_reads_the_local_catalog_only():
    seen = []

    def run(argv):
        seen.append(argv)
        return _search_output(CATALOG)

    assert real_find_app("vlc", tools=_Tools(), run=run) == {"id": "org.videolan.vlc", "name": "VLC"}
    assert seen == [["/usr/bin/appstreamcli", "search", "--details", "--", "vlc"]]


def test_find_app_never_fails():
    def broken(argv):
        raise sw.ToolError("no appstreamcli")
    assert real_find_app("vlc", tools=_Tools(), run=broken) is None
    assert real_find_app("", tools=_Tools(), run=lambda argv: "") is None
    assert real_find_app("--evil", tools=_Tools(), run=lambda argv: _search_output(CATALOG)) is None


def test_install_task_offers_get():
    task = install_task({"id": "org.videolan.vlc", "name": "VLC"})
    assert task["install"] == {"id": "org.videolan.vlc", "name": "VLC"} and task["open"] is None
    assert task["answer"] == "You can get VLC from Install apps."


# Through Home itself.

class _Settings:
    def value(self, key, default=None):
        return default

    def setValue(self, key, value):
        pass


class _Windows:
    def find(self, question):
        if "photoshop" in question.lower():
            return {"kind": "alternative", "heading": "Photoshop isn't made for Linux",
                    "reason": "GIMP does the same job.", "page": "installApps"}
        return None


def _ask(question, catalog=None):
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant.assistant import AssistantService
    app = QCoreApplication.instance() or QCoreApplication([])
    pool = QThreadPool()
    known = {"vlc": {"id": "org.videolan.vlc", "name": "VLC"},
             "firefox": {"id": "org.mozilla.firefox", "name": "Firefox"},
             "steam": {"id": "com.valvesoftware.Steam", "name": "Steam"},
             "zoom": {"id": "us.zoom.Zoom", "name": "Zoom"},
             "gimp": {"id": "org.gimp.GIMP", "name": "GNU Image Manipulation Program"}}
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=_Windows(), find_app=lambda name: known.get(name))
    service.ask(question)
    end = time.monotonic() + 5
    while service.busy and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    pool.waitForDone()
    return service.answer


@pytest.mark.parametrize("question,app_id", [
    (f"{verb} {app}", known) for verb in VERBS
    for app, known in (("firefox", "org.mozilla.firefox"), ("vlc", "org.videolan.vlc"),
                       ("gimp", "org.gimp.GIMP"), ("zoom", "us.zoom.Zoom"), ("steam", "com.valvesoftware.Steam"))
] + [("how do I download VLC", "org.videolan.vlc")])
def test_home_offers_get_in_install_apps(question, app_id):
    answer = _ask(question)
    assert answer["taskApp"]["install"]["id"] == app_id
    assert answer["page"] == ""                 # not "Open Downloads"


def test_windows_name_gets_the_windows_answer():
    answer = _ask("download photoshop")
    assert answer["intentId"] == "windows_app" and "GIMP" in answer["answer"]


@pytest.mark.parametrize("question,intent", [
    ("where are my downloads", "find_files"), ("open downloads", "find_files"),
])
def test_downloads_folder_still_opens(question, intent):
    answer = _ask(question)
    assert answer["intentId"] == intent and answer["taskApp"] is None


def test_not_an_app_keeps_todays_answer():
    answer = _ask("download qwertyuiop")
    assert answer["taskApp"] is None
