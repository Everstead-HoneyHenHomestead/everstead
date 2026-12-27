# SPDX-License-Identifier: GPL-3.0-or-later
"""Ctrl+Alt+Del opens Everstead's close-an-app list (tester, Dec 27, 0.6.38).

A pretend gsettings stands in for the desktop's settings: nothing here
changes the real keyboard shortcuts.
"""

import json
import time

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.system import ctrl_alt_del as cad
from horizon.system.ctrl_alt_del import CtrlAltDel

GNOME = {"XDG_CURRENT_DESKTOP": "zorin:GNOME"}
MK = cad.MEDIA_KEYS
OURS = f"{cad.CUSTOM_SCHEMA}:{cad.OUR_PATH}"


class FakeGSettings:
    """Zorin OS 18's media-keys: Ctrl+Alt+Del opens the Log Out window."""

    def __init__(self, fail_on: str = ""):
        self.values = {(MK, "logout"): "['<Control><Alt>Delete']",
                       (MK, "screensaver"): "['<Super>l']",
                       (MK, "custom-keybindings"): "@as []"}
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, argv):
        self.calls.append(list(argv))
        _gs, verb, *rest = argv
        if verb == "list-keys":
            return 0, "\n".join(sorted(k for s, k in self.values if s == MK))
        if verb == "get":
            return (0, self.values[tuple(rest)]) if tuple(rest) in self.values else (1, "")
        if verb == "set":
            schema, key, value = rest
            if key == self.fail_on:
                return 1, ""
            self.values[(schema, key)] = value
            return 0, ""
        if verb == "reset":
            self.values.pop(tuple(rest), None)
            return 0, ""
        return 1, ""

    def sets(self):
        return [c for c in self.calls if c[1] in ("set", "reset")]


def which(name):
    return {"gsettings": "/usr/bin/gsettings", "everstead": "/usr/bin/everstead"}.get(name)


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


@pytest.fixture
def fake():
    return FakeGSettings()


def shortcut(fake, tmp_path, environ=GNOME, which_=which):
    return CtrlAltDel(run=fake, which=which_, state_dir=tmp_path, environ=environ)


def test_status_says_what_it_does_now(fake, tmp_path):
    status = shortcut(fake, tmp_path).status()
    assert status.available and not status.on
    assert status.before == "open the Log Out window"
    assert fake.sets() == []                                # reading changes nothing


def test_turning_on_takes_it_from_log_out_and_runs_everstead(fake, tmp_path):
    result = shortcut(fake, tmp_path).turn_on()
    assert result.ok and "Press Ctrl+Alt+Del" in result.message
    assert fake.values[(MK, "logout")] == "@as []"
    assert fake.values[(MK, "screensaver")] == "['<Super>l']"           # other shortcuts untouched
    assert fake.values[(MK, "custom-keybindings")] == f"['{cad.OUR_PATH}']"
    assert fake.values[(OURS, "name")] == "'Everstead: close an app'"
    assert fake.values[(OURS, "command")] == "'/usr/bin/everstead --close-app'"
    assert fake.values[(OURS, "binding")] == "'<Control><Alt>Delete'"
    saved = json.loads((tmp_path / cad.STATE_FILE).read_text())
    assert saved == {"keys": {"logout": ["<Control><Alt>Delete"]}}
    status = shortcut(fake, tmp_path).status()
    assert status.on and status.before == "open the Log Out window"
    # Every command is an argument list from fixed text, never a shell line.
    assert all(isinstance(part, str) for call in fake.calls for part in call)


def test_undo_puts_everything_back_exactly(fake, tmp_path):
    before = dict(fake.values)
    shortcut(fake, tmp_path).turn_on()
    result = shortcut(fake, tmp_path).turn_off()
    assert result.ok and result.message == "Done. Ctrl+Alt+Del works as it did before."
    assert fake.values[(MK, "logout")] == "['<Control><Alt>Delete']"
    assert fake.values[(MK, "custom-keybindings")] == "@as []"
    assert {k: v for k, v in fake.values.items() if k[0] == MK} == {k: v for k, v in before.items()}
    assert not any(k[0] == OURS for k in fake.values)
    assert not (tmp_path / cad.STATE_FILE).exists()
    assert not shortcut(fake, tmp_path).remembered()


def test_undo_keeps_other_custom_shortcuts_and_later_additions(fake, tmp_path):
    other = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom0/"
    fake.values[(MK, "custom-keybindings")] = f"['{other}']"
    shortcut(fake, tmp_path).turn_on()
    assert fake.values[(MK, "custom-keybindings")] == f"['{other}', '{cad.OUR_PATH}']"
    fake.values[(MK, "logout")] = "['<Super>Escape']"       # the person added one since
    shortcut(fake, tmp_path).turn_off()
    assert fake.values[(MK, "custom-keybindings")] == f"['{other}']"
    assert fake.values[(MK, "logout")] == "['<Control><Alt>Delete', '<Super>Escape']"


def test_turning_on_twice_changes_nothing_more(fake, tmp_path):
    shortcut(fake, tmp_path).turn_on()
    count = len(fake.sets())
    result = shortcut(fake, tmp_path).turn_on()
    assert result.ok and "already" in result.message and len(fake.sets()) == count


def test_a_refused_step_puts_everything_back(tmp_path):
    fake = FakeGSettings(fail_on="custom-keybindings")
    result = shortcut(fake, tmp_path).turn_on()
    assert not result.ok and "Everything was put back" in result.message
    assert fake.values[(MK, "logout")] == "['<Control><Alt>Delete']"
    assert not any(k[0] == OURS for k in fake.values)


@pytest.mark.parametrize("desktop", ["X-Cinnamon", "KDE", "COSMIC", "XFCE", ""])
def test_other_desktops_are_told_plainly_and_nothing_runs(fake, tmp_path, desktop):
    one = shortcut(fake, tmp_path, environ={"XDG_CURRENT_DESKTOP": desktop})
    assert one.status() == cad.Status(False, False, problem=cad.NOT_HERE)
    result = one.turn_on()
    assert not result.ok and "Nothing was changed" in result.message
    assert fake.calls == []


@pytest.mark.parametrize("desktop", ["zorin:GNOME", "ubuntu:GNOME", "pop:GNOME", "GNOME"])
def test_gnome_family_desktops(desktop):
    assert cad.is_gnome({"XDG_CURRENT_DESKTOP": desktop})


def test_without_an_installed_everstead_nothing_changes(fake, tmp_path):
    result = shortcut(fake, tmp_path, which_=lambda n: "/usr/bin/gsettings" if n == "gsettings" else None).turn_on()
    assert not result.ok and "Nothing was changed" in result.message
    assert fake.sets() == []


def test_values_are_quoted_safely():
    assert cad.gvariant_string("it's \\ odd") == "'it\\'s \\\\ odd'"
    assert cad.gvariant_strings([]) == "@as []"
    assert cad.parse_strings("@as []") == []
    assert cad.parse_strings("['<Control><Alt>Delete', '<Super>l']") == ["<Control><Alt>Delete", "<Super>l"]
    assert cad.parse_strings("not a list") is None


def test_the_actions_are_approval_cards_without_a_password(fake, tmp_path):
    from horizon.actions.local import ActionContext, LOCAL_FUNCTIONS
    from horizon.actions.registry import ACTIONS
    import threading

    for action_id in ("ctrl_alt_del_on", "ctrl_alt_del_off"):
        action = ACTIONS[action_id]
        assert action.needs_card and not action.needs_admin and not action.uses_internet
        assert action.local_function == action_id
    ctx = ActionContext(home=tmp_path, ctrl_alt_del=shortcut(fake, tmp_path))
    on = LOCAL_FUNCTIONS["ctrl_alt_del_on"](ctx, lambda text: None, threading.Event())
    assert on.status == "done" and fake.values[(MK, "logout")] == "@as []"
    off = LOCAL_FUNCTIONS["ctrl_alt_del_off"](ctx, lambda text: None, threading.Event())
    assert off.status == "done" and fake.values[(MK, "logout")] == "['<Control><Alt>Delete']"


def test_before_uninstalling_ctrl_alt_del_is_put_back(fake, tmp_path):
    from horizon.actions.local import ActionContext, LOCAL_FUNCTIONS
    import threading

    ctx = ActionContext(home=tmp_path, ctrl_alt_del=shortcut(fake, tmp_path))
    shortcut(fake, tmp_path).turn_on()
    outcome = LOCAL_FUNCTIONS["undo_my_horizon_changes"](ctx, lambda text: None, threading.Event())
    assert "Ctrl+Alt+Del" in outcome.message
    assert fake.values[(MK, "logout")] == "['<Control><Alt>Delete']"


def test_the_service_reads_in_the_background(app, fake, tmp_path):
    from PySide6.QtCore import QThreadPool
    from horizon.ctrl_alt_del_service import CtrlAltDelService

    pool = QThreadPool()
    service = CtrlAltDelService(shortcut(fake, tmp_path), pool=pool)
    assert service.property("status")["loaded"] is False
    service.refresh()
    wait_until(app, lambda: service.property("status")["loaded"])
    assert service.property("status")["available"] and not service.property("status")["on"]
    shortcut(fake, tmp_path).turn_on()
    service.actionFinished({"actionId": "ctrl_alt_del_on"})
    wait_until(app, lambda: service.property("status")["on"])
    pool.waitForDone()


def test_a_new_launch_can_ask_only_for_the_close_app_list(app):
    from horizon import single_instance
    import uuid

    name = "everstead-test-" + uuid.uuid4().hex[:8]
    server = single_instance.InstanceServer(5, name=name)
    assert server.listen()
    shown, raised = [], []
    server.showRequested.connect(shown.append)
    server.raiseRequested.connect(lambda: raised.append(True))
    try:
        for show in ("closeApp", "rm -rf /", ""):
            import threading
            answers = []
            thread = threading.Thread(target=lambda s=show: answers.append(
                single_instance.ask_running(5, name=name, show=s)))
            thread.start()
            deadline = time.monotonic() + 5
            while thread.is_alive() and time.monotonic() < deadline:
                QCoreApplication.processEvents()
                time.sleep(0.01)
            thread.join(1)
            assert answers == ["raised"]
        for _ in range(20):
            QCoreApplication.processEvents()
    finally:
        server.close()
    assert shown == ["closeApp"] and len(raised) == 2       # anything else just raises the window
