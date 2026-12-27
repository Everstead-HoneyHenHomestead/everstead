"""0.6.31 retest fixes: Notifications, pausing updates, stop sharing, unclear
noise, the updates wording, and finding apps however they were installed."""

import time

import pytest

from horizon import installed_apps
from horizon.assistant import closest as cl
from horizon.assistant.assistant import NOISE_CHOICES, noise_choices, updates_lead
from horizon.assistant.matcher import load_intents
from horizon.system import settings_panels as sp
from horizon.task_apps import TASKS
from tests.test_settings_panels import MINT_CINNAMON_MODULES, ZORIN_GNOME_PANELS, which_from

INTENTS = load_intents()


class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


class _NoLog:
    def add(self, *a): pass
    def note_choice(self, *a): pass
    def text(self): return ""
    def clear(self): pass


@pytest.fixture(scope="module", params=["model", "no model"])
def ask(request, tmp_path_factory):
    """Home search, with the plain-language model and with the older matching."""
    from PySide6.QtCore import QCoreApplication, QThreadPool
    from horizon.assistant import assistant as assistant_module
    from horizon.assistant.assistant import AssistantService
    app = QCoreApplication.instance() or QCoreApplication([])
    patch = pytest.MonkeyPatch()
    closest = None
    if request.param == "model":
        manifest = cl.load_manifest()
        if not all((cl.model_folder(manifest) / f["name"]).is_file() for f in manifest["files"].values()):
            pytest.skip("the plain-language model isn't on this PC")
        closest = cl.ClosestAnswers(lambda: cl.answer_phrases(load_intents(), TASKS),
                                    cache_dir=tmp_path_factory.mktemp("cache"))
        assert closest.load()
    else:
        patch.setattr(assistant_module, "make_closest", lambda service: None)
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               find_app=lambda name: None, closest=closest, not_understood_log=_NoLog())

    def run(question):
        service.ask(question)
        end = time.monotonic() + 10
        while service.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        return service.property("answer")
    yield run
    pool.waitForDone()
    patch.undo()


# ---------------------------------------------------------------- Notifications

@pytest.mark.parametrize("question", ["stop notifications", "turn off pop-ups", "too many alerts", "do not disturb",
                                      "turn off notifications"])
def test_notifications_answer(ask, question):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == ("notifications", True), question
    assert answer["panel"] == "notifications" and answer["panelTitle"] == "Open Notifications settings"
    assert "Do Not Disturb" in answer["answer"] and "one app" in answer["answer"]


def test_notifications_and_sharing_pages_on_each_desktop(tmp_path):
    share = tmp_path / "share"
    (share / "applications").mkdir(parents=True)
    for panel in ZORIN_GNOME_PANELS:
        (share / "applications" / f"gnome-{panel}-panel.desktop").write_text("")
    gnome = sp.available_pages(sp.GNOME, which_from("gnome-control-center"), [share])
    assert {"notifications", "sharing"} <= set(gnome)
    modules = tmp_path / "mint" / "cinnamon" / "cinnamon-settings" / "modules"
    modules.mkdir(parents=True)
    for module in MINT_CINNAMON_MODULES:
        (modules / f"cs_{module}.py").write_text("")
    mint = sp.available_pages(sp.CINNAMON, which_from("cinnamon-settings"), [tmp_path / "mint"])
    assert "notifications" in mint and "sharing" not in mint          # Mint has no Sharing module
    cosmic = sp.available_pages(sp.COSMIC, which_from("cosmic-settings"), [tmp_path])
    assert "notifications" in cosmic


# ---------------------------------------------------------------- updates

@pytest.mark.parametrize("question", ["stop updates", "pause updates", "turn off automatic updates",
                                      "stop automatic updates", "updates keep popping up"])
def test_pausing_updates(ask, question):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == ("pause_updates", True), question
    assert "pause or delay them rather than turn them off" in answer["answer"]
    assert answer["apps"][0] == "software-properties-gtk.desktop" and "mintupdate.desktop" in answer["apps"]


def test_updates_wording_matches_the_check():
    assert updates_lead([{"id": "updates", "status": "ok"}]) == "Your computer is up to date: no updates are waiting."
    assert updates_lead([{"id": "updates", "status": "attention"}]) == "Updates are waiting."
    assert updates_lead([{"id": "updates", "status": "problem"}]) == "Updates are waiting."
    assert updates_lead([{"id": "updates", "status": "unknown"}]).startswith("Everstead couldn't check")
    assert updates_lead([]) == "Checking for waiting updates…"
    intent = next(i for i in INTENTS if i.id == "updates")
    assert "what's waiting" not in intent.answer.lower()


def test_updates_answer_follows_the_check_result(ask):
    from PySide6.QtCore import QCoreApplication, QObject, Signal

    class _Health(QObject):
        resultsChanged = Signal()

        def __init__(self, status):
            super().__init__()
            self.results = [{"id": "updates", "status": status, "summary": ""}]

        def recheck(self, ids): pass
        def refresh(self): return True

    from PySide6.QtCore import QThreadPool
    from horizon.assistant.assistant import AssistantService
    for status, lead in (("ok", "Your computer is up to date"), ("attention", "Updates are waiting.")):
        pool = QThreadPool()
        service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                                   find_app=lambda n: None, closest=None, not_understood_log=_NoLog(),
                                   health=_Health(status))
        service.ask("are there updates")
        end = time.monotonic() + 5
        while service.busy and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)
        service._update_checks()
        assert service.property("answer")["answer"].startswith(lead), status
        pool.waitForDone()


# ---------------------------------------------------------------- sharing and noise

@pytest.mark.parametrize("question", ["stop sharing", "stop sharing my screen", "turn off screen sharing"])
def test_stop_sharing(ask, question):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == ("stop_sharing", True), question
    assert answer["panel"] == "sharing" and answer["page"] == "privacy"


@pytest.mark.parametrize("question", ["stop the noise", "it's so loud", "make it quieter", "too loud",
                                      "what is that noise", "so much noise"])
def test_unclear_noise_offers_the_fan_and_the_sound(ask, question):
    answer = ask(question)
    assert answer["intentId"] == "closest_matches", question
    assert [c["label"] for c in answer["choices"]] == ["Quiet a loud fan", "Turn the sound down or mute"]
    assert [c["question"] for c in answer["choices"]] == ["the fan is loud", "turn the sound down"]


@pytest.mark.parametrize("question, intent", [
    ("the fan is loud", "too_hot"), ("my fan is so noisy", "too_hot"), ("mute sound", "sound_volume"),
    ("the sound is too loud", "sound_volume"), ("turn the volume down", "sound_volume"),
])
def test_clear_noise_goes_straight_to_its_answer(ask, question, intent):
    answer = ask(question)
    assert (answer["intentId"], answer["confident"]) == (intent, True), question


def test_noise_rule_words():
    assert noise_choices("stop the noise", INTENTS)
    for clear in ("the fan is loud", "mute the sound", "quiet mode", "loud music", "free up space"):
        assert noise_choices(clear, INTENTS) is None, clear
    assert {key for key, _l, _q in NOISE_CHOICES} <= {i.id for i in INTENTS}


# ---------------------------------------------------------------- installed however it was installed

def _app(name, *ids):
    return {"name": name, "installations": [{"desktop_id": i} for i in ids]}


@pytest.mark.parametrize("apps, expected", [
    ([_app("Text Editor", "org.gnome.TextEditor"), _app("Brave Web Browser", "brave-browser")], 1),   # .deb
    ([_app("Brave", "com.brave.Browser")], 0),                                                        # Flatpak
    ([_app("Text Editor", "org.gnome.TextEditor"), _app("Brave", "brave_brave")], 1),                 # snap
    ([_app("brave", "brave")], 0),
    ([_app("Text Editor", "org.gnome.TextEditor")], -1),                                              # not here
    ([_app("Bravely Default", "bravely")], -1),
])
def test_brave_is_found_as_deb_flatpak_or_snap(apps, expected):
    assert installed_apps.find_installed(apps, "com.brave.Browser", "Brave") == expected


def test_the_id_wins_then_the_name():
    apps = [_app("Brave Web Browser", "brave-browser"), _app("Brave", "com.brave.Browser.desktop")]
    assert installed_apps.find_installed(apps, "com.brave.Browser", "Brave") == 1
    apps = [_app("LibreOffice", "libreoffice-startcenter"), _app("LibreOffice Writer", "libreoffice-writer")]
    assert installed_apps.find_installed(apps, "org.libreoffice.LibreOffice", "LibreOffice") == 0


def test_the_launcher_answers_for_qml():
    from horizon.application_launcher import ApplicationLauncher
    apps = [{"name": "Text Editor", "installations": [{"desktop_id": "org.gnome.TextEditor", "source_file": "/x"}]},
            {"name": "Brave Web Browser", "installations": [{"desktop_id": "brave-browser", "source_file": "/y"}]}]
    launcher = ApplicationLauncher(apps)
    assert launcher.installedIndex("com.brave.Browser", "Brave") == 1
    assert launcher.installedIndex("com.spotify.Client", "Spotify") == -1
    launcher.set_applications(apps[:1])
    assert launcher.installedIndex("com.brave.Browser", "Brave") == -1


def test_home_panel_uses_the_python_check():
    from pathlib import Path
    panel = (Path(__file__).resolve().parents[1] / "qml" / "AssistantPanel.qml").read_text()
    assert "applicationLauncher.installedIndex(" in panel


# ---------------------------------------------------------------- tester guide

def test_tester_finish_is_always_there():
    from pathlib import Path
    qml = (Path(__file__).resolve().parents[1] / "qml" / "TesterPanel.qml").read_text()
    assert "Save the results again" not in qml
    assert qml.count('text: "Finish and save the results"') == 3       # guide, bottom bar, review heading
    assert 'objectName: "testerFinishBar"' in qml


def test_public_tester_guide_names_no_one():
    from pathlib import Path
    qml = (Path(__file__).resolve().parents[1] / "qml" / "TesterPanel.qml").read_text()
    import re
    assert 'text: "Ask a question"' in qml
    assert not re.search(r'text: "Ask [A-Z][a-z]+ a question"', qml)      # no one's name
