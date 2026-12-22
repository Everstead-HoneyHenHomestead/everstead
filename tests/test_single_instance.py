# SPDX-License-Identifier: GPL-3.0-or-later
"""One Everstead at a time (horizon/single_instance.py): a new launch brings
the same version forward, and replaces an older running copy. The "running
copy" here is a small separate process on a private socket name."""

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtNetwork")

from horizon import single_instance  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

OLD_COPY = """
import sys
from PySide6.QtCore import QCoreApplication, QTimer
sys.path.insert(0, sys.argv[3])
from horizon.single_instance import InstanceServer
app = QCoreApplication([])
server = InstanceServer(int(sys.argv[2]), sys.argv[1], tester=sys.argv[4] == "1")
assert server.listen()
server.raiseRequested.connect(lambda: print("RAISE", flush=True))
def quit_now():
    print("QUIT", flush=True)
    QTimer.singleShot(300, app.quit)      # like Everstead finishing its own quit
server.quitRequested.connect(quit_now)
app.aboutToQuit.connect(server.close)
print("READY", flush=True)
QTimer.singleShot(20000, app.quit)
app.exec()
"""


@pytest.fixture
def app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def start_old_copy(name, version, tester=False):
    proc = subprocess.Popen([sys.executable, "-c", OLD_COPY, name, str(version), str(ROOT),
                             "1" if tester else "0"],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "READY"
    return proc


def test_nobody_running(app):
    assert single_instance.ask_running(5, "horizon-test-" + uuid.uuid4().hex) == "none"


def test_same_version_brings_the_window_forward(app):
    name = "horizon-test-" + uuid.uuid4().hex
    old = start_old_copy(name, 100)
    try:
        assert single_instance.ask_running(100, name) == "raised"
        assert old.stdout.readline().strip() == "RAISE"
        assert single_instance.ask_running(99, name) == "raised"     # an even older launch
        assert old.poll() is None                                     # still running
    finally:
        old.kill()
        old.wait()


def test_newer_code_replaces_the_running_copy(app):
    name = "horizon-test-" + uuid.uuid4().hex
    old = start_old_copy(name, 100)
    try:
        assert single_instance.ask_running(101, name, wait_quit=10) == "replaced"
        assert old.stdout.readline().strip() == "QUIT"
        assert old.wait(10) == 0
        # The name is free: the new copy can listen.
        server = single_instance.InstanceServer(101, name)
        assert server.listen()
        server.close()
    finally:
        old.kill()
        old.wait()


def test_code_version_is_the_newest_source_file(tmp_path):
    (tmp_path / "horizon").mkdir()
    (tmp_path / "qml").mkdir()
    for name in ("main.py", "horizon/a.py", "qml/Main.qml"):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, ns=(1_000_000_000, 1_000_000_000))
    assert single_instance.code_version(tmp_path) == 1_000_000_000
    later = time.time_ns()
    os.utime(tmp_path / "qml/Main.qml", ns=(later, later))
    assert single_instance.code_version(tmp_path) == later


def test_tests_never_reach_a_real_horizon(monkeypatch, tmp_path):
    from tests.page_env import page_env

    env = page_env(tmp_path)
    assert env["HORIZON_INSTANCE_NAME"].startswith("horizon-test-")
    monkeypatch.delenv("HORIZON_INSTANCE_NAME", raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert not single_instance.enabled()
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")
    assert single_instance.enabled()
    assert single_instance.server_name() == f"project-horizon-{os.getuid()}"


def test_horizon_tester_replaces_the_normal_app(app):              # Dec 14
    name = "horizon-test-" + uuid.uuid4().hex
    old = start_old_copy(name, 100)
    try:
        assert single_instance.ask_running(100, name, wait_quit=10, tester=True) == "replaced"
        assert old.stdout.readline().strip() == "QUIT"
    finally:
        old.kill()
        old.wait()


def test_horizon_tester_brings_a_running_tester_forward(app):
    name = "horizon-test-" + uuid.uuid4().hex
    old = start_old_copy(name, 100, tester=True)
    try:
        assert single_instance.ask_running(100, name, tester=True) == "raised"
        assert single_instance.ask_running(100, name) == "raised"     # a normal launch too
        assert old.stdout.readline().strip() == "RAISE"
    finally:
        old.kill()
        old.wait()
