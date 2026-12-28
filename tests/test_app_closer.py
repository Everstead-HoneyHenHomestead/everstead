"""Close a frozen or stuck app from Home (0.6.29): the words, which app is
meant, protected processes, Flatpaks and copies, and the close → force path."""

import signal
import time

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.actions.history import ActionHistory
from horizon.actions.registry import ACTIONS, APP_CLOSE_ACTIONS, Risk
from horizon.app_closer import AppCloseService
from horizon.assistant import close_words as cw
from horizon.system import app_processes as ap
from horizon.system.app_processes import ProcessInfo
from tests.test_app_recovery import make_proc


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def wait_until(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


def proc(pid, name, ppid=1, program="", cgroup="", launched_by="", start=100):
    return ProcessInfo(pid=pid, ppid=ppid, name=name, program=program or name, argv0=program or name,
                       cgroup=cgroup, launched_by=launched_by, start_ticks=start)


APPS = [
    {"name": "Firefox Web Browser", "icon_url": "image://appicon/ff",
     "installations": [{"desktop_id": "org.mozilla.firefox", "source_file": "/x/ff.desktop"}]},
    {"name": "Spotify",
     "installations": [{"desktop_id": "com.spotify.Client", "source_file": "/x/sp.desktop"}]},
    {"name": "Terminal",
     "installations": [{"desktop_id": "org.gnome.Terminal", "source_file": "/x/term.desktop"}]},
    {"name": "Text Editor",
     "installations": [{"desktop_id": "org.gnome.TextEditor", "source_file": "/x/te.desktop"}]},
]
ENTRIES = {
    "/x/ff.desktop": {"exec": "/usr/lib/firefox/firefox %u"},
    "/x/sp.desktop": {"exec": "/usr/bin/flatpak run --branch=stable --command=spotify com.spotify.Client"},
    "/x/term.desktop": {"exec": "gnome-terminal"},
    "/x/te.desktop": {"exec": "gnome-text-editor"},
}
NAMES = [("org.mozilla.firefox", "Firefox Web Browser"), ("com.spotify.Client", "Spotify"),
         ("software-properties-gtk", "Software & Updates"), ("org.gnome.Settings", "Settings"),
         ("org.gnome.Terminal", "Terminal"), ("org.gnome.TextEditor", "Text Editor"),
         ("libreoffice-writer", "LibreOffice Writer"), ("org.gnome.Nautilus", "Files")]

# Firefox: 3 copies (windows started separately), each with helper processes.
FIREFOX = [proc(500, "firefox", start=10), proc(501, "Isolated Web Co", ppid=500, program="firefox", start=11),
           proc(510, "firefox", start=20), proc(520, "firefox", start=30),
           proc(521, "Socket Process", ppid=520, program="firefox", start=31)]
# Spotify as a Flatpak: found by its systemd scope, not by its program name.
SPOTIFY = [proc(600, "spotify", program="spotify", cgroup="/u/app-flatpak-com.spotify.Client-7.scope", start=40)]
SHELL = proc(300, "gnome-shell", start=1)
OWN = 900


# ----------------------------------------------------------------------
# The words
# ----------------------------------------------------------------------

@pytest.mark.parametrize("question, name, strong", [
    ("close firefox", "firefox", False),
    ("Close Firefox", "firefox", False),
    ("please close firefox", "firefox", False),
    ("can you close firefox please", "firefox", False),
    ("could you quit spotify for me", "spotify", False),
    ("end firefox", "firefox", False),
    ("exit text editor", "text editor", False),
    ("stop spotify", "spotify", False),
    ("kill zoom", "zoom", True),
    ("force close spotify", "spotify", True),
    ("force quit firefox now", "firefox", True),
    ("can you force close the spotify app", "spotify", True),
    ("end task for zoom", "zoom", True),
    ("end task firefox", "firefox", True),
    ("terminate teams", "teams", True),
    ("Firefox is frozen", "firefox", False),
    ("my firefox is not responding", "firefox", False),
    ("spotify won't close", "spotify", False),
    ("zoom keeps freezing", "zoom", False),
    ("libreoffice writer stopped responding", "libreoffice writer", False),
    ("close firefox.exe", "firefox", False),
])
def test_named_requests(question, name, strong):
    request = cw.parse(question)
    assert request is not None and (request.name, request.strong, request.protected) == (name, strong, "")


@pytest.mark.parametrize("question", [
    "app frozen", "an app is frozen", "my app is frozen", "program stuck", "not responding",
    "app not responding", "close an app", "force quit", "force close", "end task", "kill a program",
    "how do i force close an app", "something won't close", "the program won't close", "quit",
])
def test_vague_requests_show_the_list(question):
    request = cw.parse(question)
    assert request is not None and request.vague, question


@pytest.mark.parametrize("question", [
    "shut down", "shutdown", "my computer is frozen", "screen frozen", "my laptop is stuck",
    "the mouse is frozen", "how do i restart", "close the lid", "task manager", "free up space",
    "what is linux", "open firefox",
])
def test_not_about_closing_an_app(question):
    assert cw.parse(question) is None or (cw.parse(question).name and not cw.match_app(cw.parse(question).name, NAMES)
                                         and not cw.parse(question).strong), question


@pytest.mark.parametrize("question, kind", [
    ("close everstead", cw.SELF), ("quit horizon", cw.SELF),
    ("kill gnome shell", cw.DESKTOP), ("close the taskbar", cw.DESKTOP), ("kill explorer.exe", cw.DESKTOP),
    ("end task the desktop", cw.DESKTOP), ("stop pipewire", cw.SERVICE), ("kill systemd", cw.SERVICE),
    ("stop network manager", cw.SERVICE), ("kill the root helper", cw.HELPER), ("close pkexec", cw.HELPER),
])
def test_protected_names_get_an_explanation(question, kind):
    request = cw.parse(question)
    assert request is not None and request.protected == kind
    assert cw.EXPLAIN[kind]


@pytest.mark.parametrize("name, expected", [
    ("firefox", "org.mozilla.firefox"),          # the start of its name
    ("Firefox Web Browser", "org.mozilla.firefox"),
    ("spotify", "com.spotify.Client"),
    ("text editor", "org.gnome.TextEditor"),
    ("writer", "libreoffice-writer"),            # a whole word of its name
    ("files", "org.gnome.Nautilus"),
    ("nautilus", "org.gnome.Nautilus"),          # the last part of its id
    ("zoom", ""), ("x", ""), ("updates", "software-properties-gtk"),   # loosely (see thing words)
])
def test_which_installed_app(name, expected):
    assert cw.match_app(name, NAMES) == expected


# ----------------------------------------------------------------------
# Processes: Flatpak, copies, protected, ask then force
# ----------------------------------------------------------------------

def test_flatpak_and_copies():
    spotify = ap.identity_for("com.spotify.Client", ENTRIES["/x/sp.desktop"]["exec"])
    assert [p.pid for p in ap.app_processes(spotify, SPOTIFY + FIREFOX, own_pid=OWN)] == [600]
    firefox = ap.identity_for("org.mozilla.firefox", ENTRIES["/x/ff.desktop"]["exec"])
    mine = ap.app_processes(firefox, FIREFOX + SPOTIFY, own_pid=OWN)
    assert [p.pid for p in mine] == [500, 501, 510, 520, 521]
    assert ap.copies(mine) == 3


def test_everstead_the_desktop_and_what_runs_them_are_never_closed():
    everstead = proc(OWN, "python3", ppid=950, program="python3", start=50)
    terminal = proc(950, "gnome-terminal-", ppid=1, program="gnome-terminal-server",
                    cgroup="/u/app-gnome-org.gnome.Terminal-1.scope", start=49)
    term = ap.identity_for("org.gnome.Terminal", "gnome-terminal")
    processes = [SHELL, everstead, terminal]
    assert ap.app_processes(term, processes, own_pid=OWN) == []        # Everstead runs inside it
    assert ap.protected_matches(term, processes, own_pid=OWN)


def test_ask_to_close_then_force_only_what_is_left(tmp_path):
    make_proc(tmp_path, 11, "polite")
    make_proc(tmp_path, 12, "stubborn")
    targets = [ap.read_process(11, tmp_path), ap.read_process(12, tmp_path)]
    sent = []

    def gone(pid):
        for item in (tmp_path / str(pid)).iterdir():
            item.unlink()
        (tmp_path / str(pid)).rmdir()

    def kill(pid, sig):
        sent.append((pid, sig))
        if pid == 11 or sig == signal.SIGKILL:
            gone(pid)

    now = [0.0]
    clock = dict(sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])
    left = ap.ask_to_close(targets, proc=tmp_path, kill=kill, **clock)
    assert [p.pid for p in left] == [12]
    assert sent == [(11, signal.SIGTERM), (12, signal.SIGTERM)]     # nothing forced yet
    assert 5.0 <= now[0] < 6.0                                      # waited about 5 seconds
    assert ap.force_close(left, proc=tmp_path, kill=kill, **clock) == []
    assert sent[-1] == (12, signal.SIGKILL)


def test_a_reused_pid_is_never_signalled(tmp_path):
    make_proc(tmp_path, 13, "app", start=500)
    old = ap.read_process(13, tmp_path)
    (tmp_path / "13" / "stat").write_text("13 (other) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 999 0 0\n")
    sent = []
    assert ap.ask_to_close([old], proc=tmp_path, kill=lambda p, s: sent.append(p), sleep=lambda s: None) == []
    assert ap.force_close([old], proc=tmp_path, kill=lambda p, s: sent.append(p), sleep=lambda s: None) == []
    assert sent == []


def test_actions_are_registered_but_never_run_by_id():
    assert set(APP_CLOSE_ACTIONS) == {"close_app", "force_close_app"}
    assert not set(APP_CLOSE_ACTIONS) & set(ACTIONS)
    assert not any(a.needs_admin for a in APP_CLOSE_ACTIONS.values())
    assert APP_CLOSE_ACTIONS["close_app"].risk is Risk.MEDIUM
    assert APP_CLOSE_ACTIONS["force_close_app"].risk is Risk.HIGH


# ----------------------------------------------------------------------
# The service (the card)
# ----------------------------------------------------------------------

def make_service(tmp_path, processes, ask_left=(), force_left=()):
    calls = {"ask": [], "force": []}

    def ask(targets):
        calls["ask"].append([p.pid for p in targets])
        return [p for p in targets if p.pid in ask_left]

    def force(targets):
        calls["force"].append([p.pid for p in targets])
        return [p for p in targets if p.pid in force_left]

    service = AppCloseService(
        APPS, history=ActionHistory(tmp_path / "history.jsonl"), scan=lambda: list(processes),
        ask=ask, force=force, still=lambda targets: list(targets),
        read_entry=lambda path: ENTRIES.get(path, {"exec": ""}), own_pid=OWN)
    return service, calls


def state(service):
    return service.card.get("state", "")


def test_running_list_with_copies(app, tmp_path):
    service, _ = make_service(tmp_path, FIREFOX + SPOTIFY + [SHELL])
    service.refreshRunning()
    assert wait_until(app, lambda: service.runningApps)
    assert [a["name"] for a in service.runningApps] == ["Firefox Web Browser", "Spotify"]
    assert all("copies" not in a for a in service.runningApps)            # no counts (0.6.30)


def test_close_politely(app, tmp_path):
    service, calls = make_service(tmp_path, FIREFOX)
    assert service.openFromQuestion("please close firefox")
    assert wait_until(app, lambda: state(service) == "confirm")
    card = service.card
    # Processes aren't windows (3 windows showed "2 copies"): no number (0.6.30).
    assert card["message"] == ("Firefox Web Browser is running. "
                               "Everstead will close all of Firefox Web Browser's windows.")
    assert not any(ch.isdigit() for ch in card["message"])
    assert "haven't saved" in card["warning"] and card["closeTitle"] == "Close Firefox Web Browser"
    assert calls["ask"] == []                                 # nothing before Approve
    service.approve()
    assert wait_until(app, lambda: state(service) == "done")
    assert service.card["ok"] and service.card["message"] == "Firefox Web Browser is closed."
    assert calls == {"ask": [[500, 501, 510, 520, 521]], "force": []}
    assert service._history.entries()[0].action_id == "close_app"


def test_still_running_then_force_close_needs_a_second_click(app, tmp_path):
    service, calls = make_service(tmp_path, SPOTIFY, ask_left={600})
    service.openFromQuestion("force close spotify")
    assert wait_until(app, lambda: state(service) == "confirm")
    service.forceClose()                                      # not offered yet: ignored
    assert calls["force"] == []
    service.approve()
    assert wait_until(app, lambda: state(service) == "stillRunning")
    assert service.card["message"] == "Spotify is still running. It may be frozen."
    assert calls["force"] == []
    service.forceClose()
    assert wait_until(app, lambda: state(service) == "done")
    assert service.card["ok"] and service.card["message"] == "Spotify was forced to close."
    assert calls["force"] == [[600]]


def test_force_close_that_fails_says_so(app, tmp_path):
    service, _ = make_service(tmp_path, SPOTIFY, ask_left={600}, force_left={600})
    service.open("com.spotify.Client")
    assert wait_until(app, lambda: state(service) == "confirm")
    service.approve()
    assert wait_until(app, lambda: state(service) == "stillRunning")
    service.forceClose()
    assert wait_until(app, lambda: state(service) == "done")
    assert not service.card["ok"] and "Restarting your computer" in service.card["message"]


def test_cancel_closes_nothing(app, tmp_path):
    service, calls = make_service(tmp_path, FIREFOX)
    service.openFromQuestion("close firefox")
    assert wait_until(app, lambda: state(service) == "confirm")
    service.close()
    assert service.card == {} and calls == {"ask": [], "force": []}
    assert service._history.entries()[0].result == "cancelled"


def test_not_running(app, tmp_path):
    service, calls = make_service(tmp_path, SPOTIFY)
    service.openFromQuestion("close text editor")
    assert wait_until(app, lambda: state(service) == "notRunning")
    assert service.card["message"] == "Text Editor isn't running, so there's nothing to close."
    service.openFromQuestion("kill zoom")
    assert state(service) == "notRunning" and "“zoom”" in service.card["message"]
    assert calls["ask"] == []


def test_protected_names_and_apps(app, tmp_path):
    service, calls = make_service(tmp_path, [SHELL])
    service.openFromQuestion("close everstead")
    assert state(service) == "protected" and "can't close itself" in service.card["message"]
    service.openFromQuestion("kill gnome shell")
    assert state(service) == "protected" and "part of your desktop" in service.card["message"]
    everstead = proc(OWN, "python3", ppid=950, program="python3", start=50)
    terminal = proc(950, "gnome-terminal-", ppid=1, program="gnome-terminal-server",
                    cgroup="/u/app-gnome-org.gnome.Terminal-1.scope", start=49)
    service, calls = make_service(tmp_path, [everstead, terminal])
    service.openFromQuestion("close terminal")
    assert wait_until(app, lambda: state(service) == "protected")
    assert "won't close Terminal" in service.card["message"]
    service.approve()
    assert calls["ask"] == []


def test_vague_questions_leave_the_card_closed(tmp_path):
    service, _ = make_service(tmp_path, FIREFOX)
    assert service.openFromQuestion("app frozen") is False and service.card == {}


# ----------------------------------------------------------------------
# Home search
# ----------------------------------------------------------------------

class _Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value


@pytest.fixture(scope="module")
def home(app):
    from PySide6.QtCore import QThreadPool
    from horizon.assistant import assistant as assistant_module
    from horizon.assistant.assistant import AssistantService
    patch = pytest.MonkeyPatch()            # the older matching here; the model is tested in test_own_words
    patch.setattr(assistant_module, "make_closest", lambda service: None)
    pool = QThreadPool()
    service = AssistantService(settings=_Settings(), pool=pool, distro_name=lambda: "Zorin OS",
                               which=lambda n: None, launch=lambda a, c: False, help_topics=[],
                               windows_apps=None, find_app=lambda n: None, close_apps=lambda: NAMES)

    def ask(question):
        service.ask(question)
        wait_until(app, lambda: not service.busy)
        return service.property("answer")
    yield ask
    pool.waitForDone()
    patch.undo()


@pytest.mark.parametrize("question", [
    "close firefox", "please close Firefox", "force quit spotify", "kill zoom", "Firefox is frozen",
    "app frozen", "program stuck", "not responding", "end task", "close everstead", "kill gnome shell",
    "stop pipewire", "my program is frozen", "libreoffice writer is not responding",
])
def test_home_shows_the_close_card(home, question):
    answer = home(question)
    assert (answer["intentId"], answer["confident"]) == ("close_app", True), question


@pytest.mark.parametrize("question, not_intent", [
    ("stop updates", "close_app"), ("close my account", "close_app"), ("my computer is frozen", "close_app"),
    ("shut down", "close_app"), ("open firefox", "close_app"),
    # "stop <a thing>" (0.6.30): "updates" is a word of "Software & Updates", still not an app close.
    ("stop notifications", "close_app"), ("stop sharing", "close_app"), ("stop the noise", "close_app"),
    ("stop sharing my screen", "close_app"), ("stop automatic updates", "close_app"),
    ("stop the music", "close_app"), ("stop downloads", "close_app"), ("please stop the updates", "close_app"),
])
def test_home_leaves_other_questions_alone(home, question, not_intent):
    assert home(question)["intentId"] != not_intent


def test_task_manager_still_opens_system_monitor(home):
    assert (home("task manager").get("taskApp") or {}).get("task") == "monitor"


def test_real_processes_close_when_asked_or_are_forced():
    """Two throwaway processes of this test's own: one closes when asked, one
    ignores the request (like a frozen app) and is only stopped by Force close."""
    import shutil
    import subprocess
    sleep, bash = shutil.which("sleep"), shutil.which("bash")
    polite = subprocess.Popen([sleep, "60"])
    stubborn = subprocess.Popen([bash, "-c", "trap '' TERM; while :; do sleep 0.1; done"])
    try:
        time.sleep(0.3)
        targets = [ap.read_process(polite.pid), ap.read_process(stubborn.pid)]
        assert all(targets)
        reaped = lambda: [p.poll() for p in (polite, stubborn)]       # noqa: E731 (zombies aren't running)
        left = ap.ask_to_close(targets, grace=1.0, sleep=lambda s: (reaped(), time.sleep(s)))
        assert [p.pid for p in left] == [stubborn.pid]
        assert polite.wait(timeout=2) is not None
        assert ap.force_close(left, sleep=lambda s: (reaped(), time.sleep(s))) == []
        assert stubborn.wait(timeout=2) == -signal.SIGKILL
    finally:
        for process in (polite, stubborn):
            if process.poll() is None:
                process.kill()
                process.wait()



def test_stop_updates_gives_the_updates_answer(home):
    # 0.6.31: its own "pause updates" answer, never the running-apps list.
    assert home("stop updates")["intentId"] == "pause_updates"


@pytest.mark.parametrize("question", ["close software and updates", "kill updates", "quit settings"])
def test_a_real_app_with_such_a_word_can_still_be_closed(home, question):
    assert home(question)["intentId"] == "close_app"


def test_thing_words_only_match_an_app_exactly():
    request = cw.parse("stop updates")
    assert request.thing and cw.match_app(request.name, NAMES, exact=True) == ""
    assert cw.match_app("updates", NAMES) == "software-properties-gtk"        # loosely, it would


class _Notifier:
    def __init__(self):
        self.shown = []

    def show(self, message, kind="info"):
        self.shown.append((message, kind))
        return 1


def test_every_close_and_force_close_goes_to_notification_history(app, tmp_path):
    notifier = _Notifier()
    service, _ = make_service(tmp_path, FIREFOX)
    service._notifier = notifier
    service.openFromQuestion("close firefox")
    assert wait_until(app, lambda: state(service) == "confirm")
    assert notifier.shown == []                               # nothing until something happened
    service.approve()
    assert wait_until(app, lambda: state(service) == "done")
    assert notifier.shown == [("Firefox Web Browser is closed.", "success")]

    service, _ = make_service(tmp_path, SPOTIFY, ask_left={600}, force_left={600})
    service._notifier = notifier
    service.open("com.spotify.Client")
    assert wait_until(app, lambda: state(service) == "confirm")
    service.approve()
    assert wait_until(app, lambda: state(service) == "stillRunning")
    service.forceClose()
    assert wait_until(app, lambda: state(service) == "done")
    assert notifier.shown[-1][1] == "error" and "couldn't close Spotify" in notifier.shown[-1][0]


def test_main_passes_notification_history_to_the_close_card():
    from pathlib import Path
    main = (Path(__file__).resolve().parents[1] / "main.py").read_text()
    assert "AppCloseService(applications, notifier=notification_manager)" in main


@pytest.mark.parametrize("question", [
    "ctrl alt delete", "ctrl+alt+delete", "ctrl alt del", "control alt delete", "press ctrl alt delete",
    "ctrl-alt-del doesn't work",
])
def test_ctrl_alt_delete_is_the_close_an_app_answer(home, question):
    """0.6.47 (beta guide check): "ctrl alt delete" gave Free up space, from the word "delete"."""
    answer = home(question)
    assert (answer["intentId"], answer["confident"]) == ("close_app", True), question
    assert "ctrl_alt_del_on" in str(answer), question


@pytest.mark.parametrize("question", ["delete files", "delete old files"])
def test_delete_still_means_free_up_space(home, question):
    assert home(question)["intentId"] == "free_space"


def test_close_everstead_names_quit_not_the_x():
    """0.6.47: the × keeps Everstead in the tray, so it isn't how to quit."""
    assert "Quit Everstead" in cw.EXPLAIN[cw.SELF] and "×" not in cw.EXPLAIN[cw.SELF]
