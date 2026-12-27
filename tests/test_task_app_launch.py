"""Every Home task-word "Open" button's app passes the approved-app check
(0.6.24 retest: "Move it to another folder" and "Download something from the
internet" said "not in the approved application list", because task words name
apps as "x.desktop" and the app list keeps them without it). Pretend desktops."""

import pytest

from horizon import application_discovery as ad
from horizon.application_launcher import ApplicationLauncher
from horizon.assistant.assistant import transfer_choices
from horizon.system import default_apps
from horizon.system.launch_guard import LaunchGuard
from horizon.task_apps import TASKS, resolve

ALL_KNOWN = sorted({i for task in TASKS for i in task.known})
REFUSED = "This application is not in the approved application list."


def _write(directory, desktop_id, name):
    apps = directory / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / desktop_id).write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=true\n",
                                   encoding="utf-8")


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    usr = tmp_path / "usr/share"
    usr.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home/.local/share"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(usr))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "zorin:GNOME")
    monkeypatch.setenv("LANG", "C")
    flatpak = tmp_path / "var/lib/flatpak/exports/share"
    flatpak.mkdir(parents=True)
    monkeypatch.setattr(ad, "SYSTEM_FLATPAK_DATA_DIR", flatpak)
    monkeypatch.setattr(ad, "SNAP_DATA_DIR", tmp_path / "var/lib/snapd/desktop")
    return usr, flatpak


def _launcher():
    started = []
    launcher = ApplicationLauncher(ad.group_applications(ad.discover_applications()),
                                   popen=lambda argv, **kw: started.append(argv),
                                   guard=LaunchGuard(processes=lambda: []))
    return launcher, started


@pytest.mark.parametrize("desktop_id", ALL_KNOWN)
def test_each_known_task_app_is_approved(desktop, desktop_id):
    usr, _ = desktop
    _write(usr, desktop_id, "App " + desktop_id)
    launcher, started = _launcher()
    result = launcher.launch(desktop_id)
    assert result != REFUSED and result.startswith("Launch request sent")
    assert started == [["gtk-launch", desktop_id[: -len(".desktop")]]]


@pytest.mark.parametrize("task", [t for t in TASKS if t.known], ids=lambda t: t.key)
def test_every_task_open_button_launches(desktop, task):
    usr, _ = desktop
    _write(usr, task.known[0], task.label.title())
    result = resolve(task, lambda mime: "", lambda ids: default_apps.installed_app(ids, [usr]))
    assert result["open"] is not None
    launcher, _ = _launcher()
    assert launcher.launch(result["open"]["id"]).startswith("Launch request sent")


def test_second_copy_of_an_app_is_approved_too(desktop):
    # A deb and a Flatpak Firefox are one entry in Applications; the default may be either.
    usr, flatpak = desktop
    _write(usr, "firefox.desktop", "Firefox")
    _write(flatpak, "org.mozilla.firefox.desktop", "Firefox")
    launcher, _ = _launcher()
    assert launcher.launch("firefox.desktop").startswith("Launch request sent")
    assert launcher.launch("org.mozilla.firefox.desktop").startswith("Launch request sent")


def test_move_and_download_choices_launch(desktop):
    usr, _ = desktop
    _write(usr, "org.gnome.Nautilus.desktop", "Files")
    _write(usr, "firefox.desktop", "Firefox")
    files = resolve(next(t for t in TASKS if t.key == "files"), lambda m: "",
                    lambda ids: default_apps.installed_app(ids, [usr]))
    browser = resolve(next(t for t in TASKS if t.key == "browser"), lambda m: "",
                      lambda ids: default_apps.installed_app(ids, [usr]))
    launcher, started = _launcher()
    for choice in transfer_choices(files, browser)[1:]:
        assert launcher.launch(choice["app"]).startswith("Launch request sent")
    assert started == [["gtk-launch", "org.gnome.Nautilus"], ["gtk-launch", "firefox"]]


def test_unknown_apps_are_still_refused(desktop):
    launcher, started = _launcher()
    assert launcher.launch("evil.desktop") == REFUSED
    assert launcher.launch("../../bin/sh") == REFUSED
    assert started == []
