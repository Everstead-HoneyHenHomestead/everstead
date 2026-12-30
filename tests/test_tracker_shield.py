# SPDX-License-Identifier: GPL-3.0-or-later
"""Tracker Shield (Dec 12): the helper's shield steps against a pretend
system, the user-side lists and status, the actions, the automatic
fallback, and the page in the real window. Nothing here changes the real
DNS, needs admin rights or uses the network.
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import pwd
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.actions import local
from horizon.actions.history import ActionHistory
from horizon.actions.local import ActionContext, ActionOutcome
from horizon.actions.registry import SHIELD_ACTIONS, card_info, get_action
from horizon.system import tracker_shield as shield
from horizon.tracker_shield_service import TrackerShieldService
from tests.page_env import page_env
from tests.test_helper import POLICY_FILE, ROOT, UNINSTALL, load_helper

THIS_PC_STATUS = """Global
         Protocols: -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
  resolv.conf mode: stub

Link 2 (enp8s0)
    Current Scopes: none
         Protocols: -DefaultRoute -LLMNR -mDNS +DNSOverTLS DNSSEC=no/unsupported

Link 5 (myvpn_wg)
    Current Scopes: DNS
         Protocols: +DefaultRoute -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
Current DNS Server: 151.236.14.64
       DNS Servers: 151.236.14.64 203.21.66.129
        DNS Domain: ~.
"""


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


# ----------------------------------------------------------------------
# The helper against a pretend system
# ----------------------------------------------------------------------


class FakeSystem:
    """Plays apt-get, systemctl and resolvectl for the helper."""

    def __init__(self, helper, root: Path, dns_ok=True, install_ok=True):
        self.helper = helper
        self.root = root
        self.calls: list[list[str]] = []
        self.dns_ok = dns_ok
        self.install_ok = install_ok
        self.order: list[str] = []

    def run(self, argv, timeout):
        self.calls.append(list(argv))
        name = os.path.basename(argv[0])
        if name == "apt-get" and argv[1] == "install":
            self.order.append("install")
            self.order.append("mask present" if os.path.islink(self.helper.SHIELD["resolvconf_mask"])
                              else "mask missing")
            if self.install_ok:
                Path(self.helper.SHIELD["program"]).write_text("binary")
                return 0, ""
            return 100, "E: Failed to fetch http://archive.ubuntu.com/ Temporary failure resolving"
        if name == "apt-get" and argv[1] == "purge":
            os.unlink(self.helper.SHIELD["program"])
            return 0, ""
        if name == "resolvectl" and argv[1] == "query":
            return (0, "example.com: 93.184.215.14") if self.dns_ok else (1, "resolve call failed")
        if name == "resolvectl" and argv[1] == "dns":
            return 0, "Link 1 (lo):\n"
        return 0, ""

    def ran(self, *start):
        return any(call[1:1 + len(start)] == list(start) for call in self.calls)


@pytest.fixture
def system(tmp_path, monkeypatch):
    helper = load_helper()
    root = tmp_path / "sys"
    for key, value in list(helper.SHIELD.items()):
        helper.SHIELD[key] = str(root / value.lstrip("/"))
    helper.OLD_SHIELD = {key: str(root / value.lstrip("/").replace("nonexistent-everstead-test/", ""))
                         for key, value in helper.OLD_SHIELD.items()}
    helper.OLD_SYSTEM_FOLDERS = tuple(str(root / path.lstrip("/").replace("nonexistent-everstead-test/", ""))
                                      for path in helper.OLD_SYSTEM_FOLDERS)
    (root / "etc/systemd/system").mkdir(parents=True)
    (root / "var/log/dnscrypt-proxy").mkdir(parents=True)
    (root / "usr/sbin").mkdir(parents=True)
    fake = FakeSystem(helper, root)
    monkeypatch.setattr(helper, "run", fake.run)
    monkeypatch.setattr(helper.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(helper, "apt_busy", lambda: False)
    monkeypatch.setenv("PKEXEC_UID", str(os.getuid()))
    return helper, fake


def call(helper, action_id):
    out = StringIO()
    with redirect_stdout(out):
        code = helper.main(["everstead-helper", action_id], euid=0)
    summary = json.loads(out.getvalue().strip().splitlines()[-1])
    return code, summary


def test_turn_on_first_time_masks_before_installing(system):
    helper, fake = system
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 0 and summary["ok"], summary
    assert fake.order == ["install", "mask present"]
    assert os.readlink(helper.SHIELD["resolvconf_mask"]) == "/dev/null"
    dropin = Path(helper.SHIELD["resolved_dropin"]).read_text()
    assert "DNS=127.0.2.1\n" in dropin and "Domains=~.\n" in dropin
    assert dropin.startswith(helper.SHIELD_HEADER)
    assert "-config " + shield.CONFIG in Path(helper.SHIELD["service_dropin"]).read_text()
    config = Path(helper.SHIELD["config"]).read_text()
    assert "server_names = ['quad9']" in config and "[query_log]" not in config
    lists = Path(helper.SHIELD["lists_dir"])
    assert sorted(p.name for p in lists.iterdir()) == ["allowed-names.txt", "blocked-names.txt"]
    assert lists.stat().st_uid == os.getuid()
    assert fake.ran("restart", "systemd-resolved.service")
    assert Path(helper.SHIELD["marker"]).exists()


def test_turn_on_falls_back_when_lookups_fail(system):
    helper, fake = system
    fake.dns_ok = False
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 1 and summary["fell_back"] is True
    assert summary["message"] == helper.SHIELD_FALLBACK_MESSAGE
    assert not os.path.exists(helper.SHIELD["resolved_dropin"])
    assert fake.ran("disable", "--now", "dnscrypt-proxy.service", "dnscrypt-proxy.socket")


def test_failed_install_changes_nothing(system):
    helper, fake = system
    fake.install_ok = False
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 1 and "online" in summary["message"]
    root = Path(helper.SHIELD["config"]).parents[2]
    assert not os.path.exists(helper.SHIELD["resolved_dropin"])
    assert not os.path.exists(helper.SHIELD["marker"])
    assert not os.path.lexists(helper.SHIELD["resolvconf_mask"])
    assert not os.path.exists(helper.SHIELD["lists_dir"])
    assert root.exists()


def test_a_dnscrypt_proxy_horizon_didnt_install_is_left_alone(system):
    helper, fake = system
    Path(helper.SHIELD["program"]).write_text("someone else's")
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 1 and summary["message"] == helper.SHIELD_NOT_OURS_MESSAGE
    assert fake.calls == []
    code, summary = call(helper, "remove_tracker_shield")
    assert code == 1 and not fake.ran("purge", "-y", "dnscrypt-proxy")


def test_turn_off_puts_dns_back_and_clears_an_old_blocked_log(system):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    log = Path(helper.SHIELD["blocked_log"])
    log.write_text("[2026-12-12 10:00:00]\t127.0.0.1\tads.example.net\t*.example.net\n")
    code, summary = call(helper, "turn_off_tracker_shield")
    assert code == 0 and "exactly how it was" in summary["message"]
    assert not os.path.exists(helper.SHIELD["resolved_dropin"])
    assert log.read_text() == ""
    # Off again is harmless.
    assert call(helper, "turn_off_tracker_shield")[0] == 0


def test_turn_off_never_deletes_a_file_horizon_didnt_write(system):
    helper, fake = system
    path = Path(helper.SHIELD["resolved_dropin"])
    path.parent.mkdir(parents=True)
    path.write_text("[Resolve]\nDNS=1.1.1.1\n")
    call(helper, "turn_off_tracker_shield")
    assert path.read_text() == "[Resolve]\nDNS=1.1.1.1\n"


def test_reload_falls_back_if_new_lists_break_lookups(system):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    fake.dns_ok = False
    code, summary = call(helper, "reload_tracker_shield")
    assert code == 1 and summary.get("fell_back") is True
    assert not os.path.exists(helper.SHIELD["resolved_dropin"])


def test_switching_provider_keeps_the_old_one_if_the_new_one_fails(system):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    assert call(helper, "shield_use_mullvad")[1]["ok"]
    assert "server_names = ['mullvad']" in Path(helper.SHIELD["config"]).read_text()
    answers = iter([1, 1, 1, 0])   # AdGuard fails 3 tries, then Mullvad works again
    real = fake.run

    def flaky(argv, timeout):
        if argv[1] == "query":
            fake.calls.append(list(argv))
            return (0, "") if next(answers) == 0 else (1, "")
        return real(argv, timeout)

    helper.run = flaky
    code, summary = call(helper, "shield_use_adguard")
    assert code == 1 and "stays with Mullvad" in summary["message"]
    assert "server_names = ['mullvad']" in Path(helper.SHIELD["config"]).read_text()
    assert os.path.exists(helper.SHIELD["resolved_dropin"])


def test_remove_takes_away_everything_horizon_made(system):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    code, summary = call(helper, "remove_tracker_shield")
    assert code == 0, summary
    assert fake.ran("purge", "-y", "dnscrypt-proxy")
    for key in ("resolved_dropin", "config", "marker", "service_dropin", "lists_dir", "program"):
        assert not os.path.exists(helper.SHIELD[key]), key
    assert not os.path.lexists(helper.SHIELD["resolvconf_mask"])


def test_stamps_describe_the_providers(system):
    helper, _ = system
    stamp = helper.doh_stamp("9.9.9.9", "dns.quad9.net", "/dns-query", 3)
    data = base64.urlsafe_b64decode(stamp[len("sdns://"):] + "==")
    assert data[0] == 2 and int.from_bytes(data[1:9], "little") == 3
    assert data[9:10] == bytes([7]) and data[10:17] == b"9.9.9.9" and data[17] == 0
    assert data[18] == len("dns.quad9.net") and data.endswith(b"/dns-query")


def test_helper_and_horizon_agree():
    helper = load_helper()
    assert {p.id: (p.address, p.host, p.path) for p in shield.PROVIDERS} == {
        key: value[:3] for key, value in helper.SHIELD_PROVIDERS.items()}
    assert helper.SHIELD["resolved_dropin"] == shield.RESOLVED_DROPIN
    assert helper.SHIELD["config"] == shield.CONFIG
    assert helper.SHIELD["marker"] == shield.MARKER
    assert helper.SHIELD["lists_dir"] == shield.LISTS_DIR
    assert helper.SHIELD["program"] == shield.PROGRAM
    assert helper.SHIELD_HEADER == shield.HEADER
    assert helper.SHIELD_DEFAULT_PROVIDER == shield.DEFAULT_PROVIDER
    # The helper runs exactly the shield actions that don't do local steps first.
    local_only = {"update_tracker_blocklist"}
    assert set(helper.SHIELD_HANDLERS) == set(SHIELD_ACTIONS) - local_only
    assert all(SHIELD_ACTIONS[a].needs_admin for a in SHIELD_ACTIONS)


def test_password_free_requests_match_the_policy():
    from horizon.actions.setup import pkexec_rule

    text = POLICY_FILE.read_text()
    for action in SHIELD_ACTIONS.values():
        if action.local_function and action.id != "turn_on_tracker_shield":
            continue   # local steps: they only ask for reload (password-free)
        rule = pkexec_rule(text, action.id)
        assert (rule["allow_active"] == "yes") == action.password_free, action.id
    assert "You may be asked for your password (not if you entered it in the last few minutes)." in \
        card_info(SHIELD_ACTIONS["turn_on_tracker_shield"])["notes"]
    assert "You'll be asked for your password." in card_info(SHIELD_ACTIONS["remove_tracker_shield"])["notes"]
    for action_id in ("shield_use_mullvad",):
        assert "No password needed." in card_info(SHIELD_ACTIONS[action_id])["notes"]
    assert card_info(SHIELD_ACTIONS["turn_off_tracker_shield"])["notes"][0].startswith("No password needed: ")


def test_uninstalling_horizon_puts_dns_back():
    text = UNINSTALL.read_text()
    assert '"$HELPER" remove_tracker_shield' in text
    assert text.index("remove_tracker_shield") < text.index('rm -f -- "$HELPER" "$POLICY"')


def test_shield_actions_ask_first():
    for action in SHIELD_ACTIONS.values():
        assert get_action(action.id) is action
        assert action.needs_card
    assert SHIELD_ACTIONS["turn_on_tracker_shield"].uses_internet
    assert SHIELD_ACTIONS["update_tracker_blocklist"].uses_internet


# ----------------------------------------------------------------------
# Sites, lists and status (no root)
# ----------------------------------------------------------------------


def test_parse_hosts():
    text = ("# comment\n127.0.0.1 localhost\n0.0.0.0 0.0.0.0\n0.0.0.0 ads.example.net\n"
            "0.0.0.0 ADS.example.net # dup\n0.0.0.0 bad_name!\n::1 ip6-localhost\n"
            "0.0.0.0 tracker.example.org extra.example.org\n192.168.1.1 router.example.com\n")
    assert shield.parse_hosts(text) == ["ads.example.net", "tracker.example.org", "extra.example.org"]


def test_download_refuses_a_tiny_or_failed_list():
    with pytest.raises(shield.DownloadFailed):
        shield.download_blocklist(lambda url: b"0.0.0.0 ads.example.net\n")

    def offline(url):
        raise OSError("Network is unreachable")

    with pytest.raises(shield.DownloadFailed):
        shield.download_blocklist(offline)
    big = "".join(f"0.0.0.0 ad{n}.example.net\n" for n in range(1500)).encode()
    assert len(shield.download_blocklist(lambda url: big)) == 1500


def test_vpn_links_on_this_pc():
    assert shield.vpn_dns_links(THIS_PC_STATUS) == ["myvpn_wg"]
    assert shield.vpn_dns_links("Global\n        DNS Domain: ~.\n") == []


def test_should_fall_back():
    assert shield.should_fall_back(True, "connected", False)
    assert not shield.should_fall_back(True, "connected", True)
    assert not shield.should_fall_back(True, "disconnected", False)   # no network: not the shield
    assert not shield.should_fall_back(False, "connected", False)


def make_paths(tmp_path, on=True, ours=True) -> shield.ShieldPaths:
    root = tmp_path / "pc"
    lists = root / "lists"
    lists.mkdir(parents=True)
    paths = shield.ShieldPaths(resolved_dropin=root / "dropin.conf", old_resolved_dropin=root / "old-dropin.conf",
                               config=root / "config.toml",
                               marker=root / "marker", lists_dir=lists, program=root / "dnscrypt-proxy",
                               state=tmp_path / "state" / "tracker_shield.json")
    if ours:
        paths.marker.write_text(shield.HEADER)
        paths.program.write_text("x")
        paths.config.write_text(shield.HEADER + "\nserver_names = ['quad9']\n")
    if on:
        paths.resolved_dropin.write_text(shield.HEADER + "\n[Resolve]\n")
    return paths


def test_read_status(tmp_path):
    paths = make_paths(tmp_path)
    (paths.lists_dir / "blocked-names.txt").write_text("a.example\nb.example\n")

    def run(argv, timeout):
        if argv[:2] == ["resolvectl", "status"]:
            return 0, THIS_PC_STATUS
        return 0, "active\n"

    status = shield.read_status(paths, run)
    assert status["on"] and status["ours"] and status["running"] and not status["foreign"]
    assert status["provider"] == "quad9" and status["vpnLinks"] == ["myvpn_wg"]
    assert status["blocklistSize"] == 2
    paths.marker.unlink()
    assert shield.read_status(paths, lambda argv, t: None)["foreign"] is True


def test_state_file_survives_rubbish(tmp_path):
    paths = make_paths(tmp_path)
    paths.state.parent.mkdir(parents=True)
    paths.state.write_text('{"provider": "evil", "fell_back": 5, "remind_after": "soon"}')
    state = shield.load_state(paths)
    assert state.provider == "quad9" and state.fell_back == "" and state.remind_after == ""
    paths.state.write_text("not json")
    assert shield.load_state(paths) == shield.ShieldState()


# ----------------------------------------------------------------------
# The actions' local steps
# ----------------------------------------------------------------------

BIG_LIST = "".join(f"0.0.0.0 ad{n}.example.net\n" for n in range(1200)).encode()


class FakeAdmin:
    def __init__(self, results=None, on_call=None):
        self.calls = []
        self.results = results or {}
        self.on_call = on_call

    def __call__(self, action_id, report):
        self.calls.append(action_id)
        if self.on_call:
            self.on_call(action_id)
        status, message = self.results.get(action_id, ("done", "Done."))
        return ActionOutcome(status, message), False


def test_turn_on_does_nothing_if_the_download_fails(tmp_path):
    paths = make_paths(tmp_path, on=False)
    admin = FakeAdmin()

    def offline(url):
        raise OSError("offline")

    ctx = ActionContext(admin=admin, fetch=offline, shield_paths=paths)
    outcome = local.turn_on_tracker_shield(ctx, lambda t: None, threading.Event())
    assert outcome.status == "failed" and "Nothing was changed" in outcome.message
    assert admin.calls == []


def test_turn_on_the_first_time_writes_lists_after_the_helper(tmp_path):
    paths = make_paths(tmp_path, on=False, ours=False)
    paths.lists_dir.rmdir()
    shield.save_state(paths, shield.ShieldState(provider="mullvad", fell_back="2026-12-12 09:00"))

    def helper_made_folder(action_id):
        if action_id == "turn_on_tracker_shield":
            paths.lists_dir.mkdir()
            paths.config.write_text("server_names = ['quad9']\n")

    admin = FakeAdmin({"turn_on_tracker_shield": ("done", "Tracker Shield is on.")},
                      on_call=helper_made_folder)
    ctx = ActionContext(admin=admin, fetch=lambda url: BIG_LIST, shield_paths=paths)
    outcome = local.turn_on_tracker_shield(ctx, lambda t: None, threading.Event())
    assert outcome.status == "done", outcome
    assert admin.calls == ["turn_on_tracker_shield", "reload_tracker_shield", "shield_use_mullvad"]
    assert len((paths.lists_dir / "blocked-names.txt").read_text().split()) == 1200
    assert (paths.lists_dir / "allowed-names.txt").read_text() == ""       # no allow list
    assert shield.load_state(paths).fell_back == ""


def test_runner_gives_local_shield_steps_its_own_helper_runner(app, tmp_path, monkeypatch):
    from horizon.actions.runner import ActionRunner
    from horizon.actions.setup import HELPER_READY, TIMESHIFT_READY, SetupState

    seen = []

    def fake_local(ctx, report, stop):
        seen.append(ctx.admin)
        return ActionOutcome("done", "ok")

    monkeypatch.setitem(local.LOCAL_FUNCTIONS, "update_tracker_blocklist", fake_local)
    admin = FakeAdmin()
    runner = ActionRunner(history=ActionHistory(tmp_path / "history.jsonl"),
                          setup_reader=lambda: SetupState(helper=HELPER_READY, timeshift=TIMESHIFT_READY),
                          admin_runner=admin)
    runner._setup = SetupState(helper=HELPER_READY, timeshift=TIMESHIFT_READY)
    assert runner.request("update_tracker_blocklist") == "card"
    assert runner.approve("update_tracker_blocklist")
    deadline = time.time() + 5
    while runner.busy and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert seen == [admin]
    assert runner.lastResult["status"] == "done"


# ----------------------------------------------------------------------
# The service: the automatic fallback
# ----------------------------------------------------------------------


class Net:
    def __init__(self, state="connected", connectivity="full", active="a", lookups=(True,)):
        self.state, self.connectivity, self.active = state, connectivity, active
        self.lookups = list(lookups)

    def run(self, argv, timeout):
        if argv[:2] == ["systemctl", "is-active"]:
            return 0, "active\n"
        if argv[:2] == ["resolvectl", "status"]:
            return 0, ""
        if argv[:2] == ["resolvectl", "query"]:
            ok = self.lookups.pop(0) if len(self.lookups) > 1 else self.lookups[0]
            return (0, "") if ok else (1, "")
        if "STATE,CONNECTIVITY" in argv:
            return 0, f"{self.state}:{self.connectivity}\n"
        if "UUID" in argv:
            return 0, self.active + "\n"
        return 1, ""


def make_service(app, paths, net, admin_results=None, busy=False, history=None):
    calls = []

    def admin(action_id):
        calls.append(action_id)
        if action_id == "turn_off_tracker_shield":
            paths.resolved_dropin.unlink(missing_ok=True)
        status, message = (admin_results or {}).get(action_id, ("done", "7"))
        return ActionOutcome(status, message), False

    service = TrackerShieldService(paths=paths, run=net.run, admin=admin, helper_ready=lambda: True,
                                   asks_no_password=lambda action_id: True,
                                   is_busy=lambda: busy, history=history, sleep=lambda s: None,
                                   interval_ms=3_600_000)
    return service, calls


def settle(app, service, seconds=2.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        app.processEvents()
        if not service._checking:
            time.sleep(0.05)
            app.processEvents()
            if not service._checking:
                return
        time.sleep(0.01)


def test_fallback_when_lookups_fail_on_a_network(app, tmp_path):
    paths = make_paths(tmp_path)
    history = ActionHistory(tmp_path / "history.jsonl")
    service, calls = make_service(app, paths, Net(lookups=[False]), history=history)
    message = service._check_once()
    assert message == shield.FALLBACK_TEXT
    assert calls == ["turn_off_tracker_shield"]
    assert shield.load_state(paths).fell_back
    assert history.entries(5)[0].title == "Tracker Shield turned off by itself"


def test_no_fallback_when_lookups_work_or_there_is_no_network(app, tmp_path):
    paths = make_paths(tmp_path)
    service, calls = make_service(app, paths, Net(lookups=[True]))
    assert service._check_once() == "" and calls == []
    service, calls = make_service(app, paths, Net(state="disconnected", lookups=[False]))
    assert service._check_once() == "" and calls == []
    # A failure that clears up on the second try isn't the shield's fault.
    service, calls = make_service(app, paths, Net(lookups=[False, True]))
    assert service._check_once() == "" and calls == []


def test_no_lookup_while_nothing_changed(app, tmp_path):
    paths = make_paths(tmp_path)
    net = Net(lookups=[True])
    service, calls = make_service(app, paths, net)
    service._check_once()
    net.lookups = [False]           # would fail, but the network is the same
    assert service._check_once() == "" and calls == []
    net.connectivity = "portal"     # hotel Wi-Fi sign-in page
    assert service._check_once() == shield.FALLBACK_TEXT


def test_no_checks_while_an_action_runs_or_the_helper_isnt_ready(app, tmp_path):
    paths = make_paths(tmp_path)
    service, calls = make_service(app, paths, Net(lookups=[False]), busy=True)
    service.check()
    settle(app, service)
    assert calls == []
    service2 = TrackerShieldService(paths=paths, run=Net(lookups=[False]).run,
                                    admin=lambda a: pytest.fail("no helper call"),
                                    helper_ready=lambda: False, interval_ms=3_600_000)
    service2.check()
    assert not service2._checking


def test_provider_choice_is_remembered(app, tmp_path):
    paths = make_paths(tmp_path)
    service, _ = make_service(app, paths, Net())
    service.chooseProvider("adguard")
    service.chooseProvider("evil")
    assert shield.load_state(paths).provider == "adguard"


# ----------------------------------------------------------------------
# The page in the real window
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def page_run(tmp_path_factory):
    pytest.importorskip("PySide6.QtQuick")
    base = tmp_path_factory.mktemp("shield-page")
    (base / "settings").mkdir()
    env = page_env(tmp_path_factory, XDG_DATA_HOME=str(base / "data"))
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "shield_driver.py"),
                             str(base / "settings"), str(base / "pc")],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("SHIELD ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    return json.loads(lines[-1][len("SHIELD "):])


def test_page_shows_the_shield(page_run):
    steps = page_run["steps"]
    assert page_run["errors"] == []
    assert steps["intent"]["page"] == "trackerShield"
    assert steps["state"] == "Tracker Shield is on"
    assert steps["count"] is None                                  # no blocked count
    assert steps["vpn note"] == shield.VPN_NOTE
    assert steps["switch on"] is True and steps["providers"] == 3
    assert steps["browser notes"] == []                            # no browser protection
    assert steps["allow card shown"] is False                      # no allow list
    assert steps["reminder"] == [True]
    assert steps["reminder card"] == "update_tracker_blocklist"   # one click, then the user's OK


def test_page_switch_asks_first(page_run):
    steps = page_run["steps"]
    assert steps["switch card"]["id"] == "turn_off_tracker_shield"
    assert steps["switch card"]["notes"][0].startswith("No password needed: turning Tracker Shield off is always allowed")
    assert steps["switch still on"] is True
    assert steps["modal windows"] == []


def test_page_approved_off_reaches_the_helper(page_run):
    steps = page_run["steps"]
    assert steps["helper ran"] == ["turn_off_tracker_shield"]
    assert steps["after off"] == "Tracker Shield is off"
    assert steps["off result"] == "Tracker Shield is off."
    assert steps["refused"] == "That card was out of date, so nothing was changed. Please try again."


def test_lookups_get_about_a_minute_to_come_back(app, tmp_path):
    paths = make_paths(tmp_path)
    slept = []
    service, calls = make_service(app, paths, Net(lookups=[False, False, False, True]))
    service._sleep = slept.append
    assert service._check_once() == "" and calls == []
    assert slept == [15, 15, 15]


def test_no_background_request_unless_the_installed_policy_needs_no_password(app, tmp_path):
    paths = make_paths(tmp_path)
    asked = []
    service = TrackerShieldService(paths=paths, run=Net(lookups=[False]).run,
                                   admin=lambda a: pytest.fail("no helper call"),
                                   helper_ready=lambda: True,
                                   asks_no_password=lambda a: asked.append(a) or False,
                                   interval_ms=3_600_000)
    service._status = {"on": True}
    service.check()
    assert asked == ["turn_off_tracker_shield"]
    assert not service._checking


def wait_for(app, condition, seconds=3.0):
    deadline = time.time() + seconds
    while not condition() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


# ----------------------------------------------------------------------
# Dec 12 decisions: History and the monthly reminder
# ----------------------------------------------------------------------


def test_password_free_changes_are_in_history(app, tmp_path):
    """Off and the provider go through the action runner,
    which writes History; the automatic fallback writes its own entry
    (test_fallback_when_lookups_fail_on_a_network)."""
    from horizon.actions.runner import ActionRunner
    from horizon.actions.setup import HELPER_READY, TIMESHIFT_READY, SetupState

    paths = make_paths(tmp_path)
    ready = SetupState(helper=HELPER_READY, timeshift=TIMESHIFT_READY)
    history = ActionHistory(tmp_path / "history.jsonl")
    runner = ActionRunner(history=history, setup_reader=lambda: ready, admin_runner=FakeAdmin(),
                          context=ActionContext(admin=FakeAdmin(), shield_paths=paths))
    runner._setup = ready
    for action_id in ("turn_off_tracker_shield", "shield_use_mullvad"):
        assert SHIELD_ACTIONS[action_id].password_free
        assert runner.request(action_id) == "card"
        assert runner.approve(action_id)
        assert wait_for(app, lambda: not runner.busy)
    assert [e.action_id for e in history.entries(10)][:2] == [
        "shield_use_mullvad", "turn_off_tracker_shield"]
    assert all(e.result == "done" for e in history.entries(2))


@pytest.mark.parametrize("on, days, after, due", [
    (True, 30, "", True),
    (True, 29, "", False),
    (False, 90, "", False),
    (True, 45, "2026-12-19", False),   # "Not now" a few days ago
    (True, 45, "2026-12-12", True),    # the week is up
])
def test_reminder_due(on, days, after, due):
    assert shield.reminder_due(on, days, after, datetime.date(2026, 12, 12)) is due


def test_status_reminds_when_the_blocklist_is_a_month_old(app, tmp_path):
    paths = make_paths(tmp_path)
    listed = paths.lists_dir / "blocked-names.txt"
    listed.write_text("a.example\n")
    now = time.time()
    os.utime(listed, (now - 31 * 86400, now - 31 * 86400))
    status = shield.read_status(paths, Net().run, now=now)
    assert status["blocklistDays"] == 31 and status["reminder"] is True
    os.utime(listed, (now, now))   # "Update now" writes a new list
    assert shield.read_status(paths, Net().run, now=now)["reminder"] is False

    os.utime(listed, (now - 31 * 86400, now - 31 * 86400))
    service, _ = make_service(app, paths, Net())
    told = []
    service.reminderDue.connect(told.append)
    service.refresh()
    assert wait_for(app, lambda: told)
    service.refresh()
    wait_for(app, lambda: False, 0.3)
    assert told == [shield.REMINDER_TEXT]   # once per run
    service.snoozeReminder()
    assert wait_for(app, lambda: service.status.get("reminder") is False)
    assert shield.load_state(paths).remind_after == (
        datetime.date.today() + datetime.timedelta(days=7)).isoformat()


# ----------------------------------------------------------------------
# Browser policy files from an earlier Everstead: this version never writes
# them, but takes its own away whenever DNS goes back.
# ----------------------------------------------------------------------


@pytest.fixture
def browsers(system, tmp_path):
    """Firefox (Flatpak) and Chrome got policy files from an earlier Everstead."""
    helper, fake = system
    root = tmp_path / "sys"
    (root / "etc/opt/chrome").mkdir(parents=True)          # there before Everstead
    table = [
        ("Firefox", (str(root / "flatpak/app/org.mozilla.firefox"),),
         str(root / "flatpak/extension/org.mozilla.firefox.systemconfig/x86_64/stable/policies/policies.json"),
         helper.FIREFOX_POLICY_TEXT),
        ("Chrome", (str(root / "flatpak/app/com.google.Chrome"),),
         str(root / "etc/opt/chrome/policies/managed/everstead-shield.json"), helper.CHROMIUM_POLICY_TEXT),
    ]
    helper.SHIELD_BROWSERS[:] = table
    return helper, fake, root, table


def leave_old_policies(helper, root, table):
    """What an earlier Everstead left: its policy files, and a record of them."""
    made = []
    for _name, _signs, path, text in table:
        missing, folder = [], Path(path).parent
        while not folder.exists():
            missing.append(str(folder))
            folder = folder.parent
        Path(path).parent.mkdir(parents=True)
        made += missing
        Path(path).write_text(text)
    record = Path(helper.SHIELD["browser_record"])
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"files": [path for _n, _s, path, _t in table], "dirs": made}))


def test_turning_on_writes_no_browser_policy(browsers):
    helper, fake, root, table = browsers
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 0 and summary["message"].startswith("Tracker Shield is on."), summary
    assert "managed by your organization" not in summary["message"]
    assert not any(Path(path).exists() for _n, _s, path, _t in table)
    assert "shield_protect_browsers" not in helper.HANDLERS


def test_off_removes_an_earlier_versions_policies(browsers):
    helper, fake, root, table = browsers
    call(helper, "turn_on_tracker_shield")
    leave_old_policies(helper, root, table)
    assert call(helper, "turn_off_tracker_shield")[0] == 0
    assert not any(Path(path).exists() for _n, _s, path, _t in table)
    assert not (root / "etc/opt/chrome/policies").exists()
    assert (root / "etc/opt/chrome").is_dir()       # it was there before Everstead
    assert not os.path.exists(helper.SHIELD["browser_record"])


def test_a_policy_file_someone_else_wrote_is_left_alone(browsers):
    helper, fake, root, table = browsers
    call(helper, "turn_on_tracker_shield")
    leave_old_policies(helper, root, table)
    chrome = Path(table[1][2])
    chrome.write_text('{"DnsOverHttpsMode": "secure"}')         # changed by someone else since
    call(helper, "turn_off_tracker_shield")
    assert chrome.read_text() == '{"DnsOverHttpsMode": "secure"}'


def test_fallback_and_remove_take_the_policies_away(browsers):
    helper, fake, root, table = browsers
    call(helper, "turn_on_tracker_shield")
    leave_old_policies(helper, root, table)
    fake.dns_ok = False
    assert call(helper, "reload_tracker_shield")[1]["fell_back"] is True
    assert not any(Path(path).exists() for _n, _s, path, _t in table)
    fake.dns_ok = True
    call(helper, "turn_on_tracker_shield")
    leave_old_policies(helper, root, table)
    assert call(helper, "remove_tracker_shield")[0] == 0
    assert not any(Path(path).exists() for _n, _s, path, _t in table)


def test_no_blocked_names_are_logged(system):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    config = Path(helper.SHIELD["config"]).read_text()
    assert "log_file =" not in config and "blocked_names_file" in config
    assert "count_tracker_shield" not in helper.HANDLERS


# ----------------------------------------------------------------------
# The .deb's removal (Dec 14): "apt remove horizon" undoes the shield
# ----------------------------------------------------------------------


def test_package_removal_undoes_the_shield_without_apt(browsers, monkeypatch):
    helper, fake, root, table = browsers
    call(helper, "turn_on_tracker_shield")
    leave_old_policies(helper, root, table)
    monkeypatch.delenv("PKEXEC_UID", raising=False)              # dpkg runs it as root directly
    code, summary = call(helper, "package_cleanup")
    assert code == 0 and summary["ok"], summary
    assert "sudo apt purge dnscrypt-proxy" in summary["message"]   # it was installed by Everstead
    assert not fake.ran("purge", "-y", "dnscrypt-proxy")          # apt is busy: never called
    assert not any(Path(path).exists() for _n, _s, path, _t in table)
    for key in ("resolved_dropin", "config", "service_dropin", "lists_dir"):
        assert not os.path.exists(helper.SHIELD[key]), key
    assert not os.path.lexists(helper.SHIELD["resolvconf_mask"])
    # dnscrypt-proxy stays installed, so the note that Everstead installed it stays too
    # (Dec 14): it went, and Everstead then refused to use its own dnscrypt-proxy.
    assert os.path.isfile(helper.SHIELD["marker"])


def test_after_package_removal_a_reinstalled_horizon_can_turn_the_shield_on(system, monkeypatch):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    call(helper, "package_cleanup")                                # apt remove horizon
    monkeypatch.setenv("PKEXEC_UID", str(os.getuid()))
    status = shield.read_status(shield.ShieldPaths(program=Path(helper.SHIELD["program"]),
                                                   marker=Path(helper.SHIELD["marker"]),
                                                   resolved_dropin=Path(helper.SHIELD["resolved_dropin"]),
                                                   old_resolved_dropin=Path(helper.OLD_SHIELD["resolved_dropin"])),
                                run=lambda argv, timeout: (0, ""))
    assert status["installed"] and status["ours"] and not status["foreign"]
    code, summary = call(helper, "turn_on_tracker_shield")         # reinstalled Everstead
    assert code == 0 and summary["ok"], summary
    assert "already installed on this PC before Everstead" not in summary["message"]
    assert fake.calls.count(["/usr/bin/apt-get", "install", "-y", "--no-install-recommends",
                             "dnscrypt-proxy"]) == 1               # not installed a second time


def test_package_removal_tells_the_desktop(system, tmp_path, monkeypatch):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    run_user = tmp_path / "run-user"
    (run_user / str(os.getuid())).mkdir(parents=True)
    (run_user / str(os.getuid()) / "bus").write_text("")
    (run_user / "0").mkdir()                                       # never root's session
    gdbus = tmp_path / "gdbus"
    gdbus.write_text("")
    monkeypatch.setattr(helper, "RUN_USER", str(run_user))
    monkeypatch.setattr(helper, "GDBUS", str(gdbus))
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    call(helper, "package_cleanup")
    notes = [c for c in fake.calls if "org.freedesktop.Notifications.Notify" in c]
    if os.getuid() < 1000:
        assert notes == []
        return
    assert len(notes) == 1
    note = notes[0]
    assert note[:3] == [helper.RUNUSER, "-u", pwd.getpwuid(os.getuid()).pw_name]
    assert "DBUS_SESSION_BUS_ADDRESS=unix:path=" + str(run_user / str(os.getuid()) / "bus") in note
    assert any("sudo apt purge dnscrypt-proxy" in part for part in note)


def test_package_removal_without_a_desktop_is_fine(system, tmp_path, monkeypatch):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    monkeypatch.setattr(helper, "RUN_USER", str(tmp_path / "missing"))
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    code, summary = call(helper, "package_cleanup")
    assert code == 0 and summary["ok"]
    assert not [c for c in fake.calls if "org.freedesktop.Notifications.Notify" in c]


def test_package_cleanup_drops_an_out_of_date_note(system, monkeypatch):
    helper, _fake = system
    call(helper, "turn_on_tracker_shield")
    os.unlink(helper.SHIELD["program"])                            # dnscrypt-proxy removed since
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    code, summary = call(helper, "package_cleanup")
    assert code == 0 and "DNS is as before" in summary["message"]
    assert not os.path.exists(helper.SHIELD["marker"])


def test_package_cleanup_is_never_available_through_pkexec(system, monkeypatch):
    helper, fake = system
    call(helper, "turn_on_tracker_shield")
    monkeypatch.setenv("PKEXEC_UID", "1000")
    code, summary = call(helper, "package_cleanup")
    assert code != 0 and "refused" in summary["message"]
    assert os.path.exists(helper.SHIELD["resolved_dropin"])        # nothing changed
    assert "package_cleanup" not in helper.HANDLERS
    assert "package_cleanup" not in POLICY_FILE.read_text()


def test_package_cleanup_with_nothing_to_undo(system, monkeypatch):
    helper, _ = system
    monkeypatch.delenv("PKEXEC_UID", raising=False)
    code, summary = call(helper, "package_cleanup")
    assert code == 0 and "DNS is as before" in summary["message"]


# ----------------------------------------------------------------------
# The free build keeps basic Tracker Shield: the on/off switch works
# ----------------------------------------------------------------------


def test_free_build_switch_reaches_an_allowed_helper_action(system, page_run):
    """On and off are free: the page has the switch, the actions have cards, the
    root helper and its password rules allow both, and both really run."""
    helper, fake = system
    steps = page_run["steps"]
    assert steps["switch on"] is True                                  # the switch is drawn
    assert steps["switch card"]["id"] == "turn_off_tracker_shield"      # and asks first
    assert steps["helper ran"] == ["turn_off_tracker_shield"]           # Approve reaches the helper
    policy = POLICY_FILE.read_text()
    for action_id in ("turn_on_tracker_shield", "turn_off_tracker_shield"):
        assert get_action(action_id) is SHIELD_ACTIONS[action_id] and SHIELD_ACTIONS[action_id].needs_card
        assert action_id in helper.HANDLERS
        assert f'<annotate key="org.freedesktop.policykit.exec.argv1">{action_id}</annotate>' in policy
    code, summary = call(helper, "turn_on_tracker_shield")
    assert code == 0 and summary["ok"], summary
    code, summary = call(helper, "turn_off_tracker_shield")
    assert code == 0 and summary["ok"], summary


# ------------------------------------------- a cancel never falls through (0.6.43)
# Tester report, Dec 27: "cancelled the password prompt, yet the shield turned
# off". The journal showed the turn-off ran without any prompt (it is password-free
# by design); the prompt cancelled was a restore point's, a few minutes later.

def test_turning_off_says_why_it_needs_no_password():
    notes = card_info(SHIELD_ACTIONS["turn_off_tracker_shield"])["notes"]
    assert any(note.startswith("No password needed: turning Tracker Shield off is always allowed")
               for note in notes)
    assert "You'll be asked for your password." not in notes
    text = POLICY_FILE.read_text()
    from horizon.actions.setup import pkexec_rule
    assert pkexec_rule(text, "turn_off_tracker_shield")["allow_active"] == "yes"


def test_only_password_free_actions_say_no_password_and_only_turn_off_explains():
    import horizon.actions.registry as registry
    for name in dir(registry):
        table = getattr(registry, name)
        if not (name.endswith("ACTIONS") and isinstance(table, dict)):
            continue
        for action in table.values():
            notes = card_info(action)["notes"]
            if action.needs_admin and not action.password_free:
                assert any(n.startswith(("You'll be asked for your password", "You may be asked for your password"))
                           for n in notes), action.id
                assert not any(n.startswith("No password needed") for n in notes), action.id
            if action.no_password_why:
                assert action.id == "turn_off_tracker_shield"


@pytest.mark.parametrize("status", ["cancelled", "failed"])
def test_turn_on_stops_at_a_cancel_or_failure(tmp_path, status):
    paths = make_paths(tmp_path, on=False)
    admin = FakeAdmin({"turn_on_tracker_shield": (status, "You cancelled the password prompt, so nothing was changed.")})
    ctx = ActionContext(admin=admin, fetch=lambda url: BIG_LIST, shield_paths=paths)
    outcome = local.turn_on_tracker_shield(ctx, lambda t: None, threading.Event())
    assert outcome.status == status
    assert admin.calls == ["turn_on_tracker_shield"]        # nothing else runs after it


def test_blocklist_update_stops_at_a_cancel(tmp_path):
    paths = make_paths(tmp_path)
    cancelled = {"reload_tracker_shield": ("cancelled", "You cancelled the password prompt, so nothing was changed.")}
    admin = FakeAdmin(cancelled)
    outcome = local.update_tracker_blocklist(ActionContext(admin=admin, fetch=lambda url: BIG_LIST, shield_paths=paths),
                                             lambda t: None, threading.Event())
    assert outcome.status == "cancelled" and admin.calls == ["reload_tracker_shield"]


def test_the_automatic_fallback_does_nothing_if_turning_off_is_cancelled(app, tmp_path):
    paths = make_paths(tmp_path)
    history = ActionHistory(tmp_path / "history.jsonl")
    service, calls = make_service(app, paths, Net(lookups=[False]), history=history,
                                  admin_results={"turn_off_tracker_shield": ("cancelled", "You cancelled.")})
    assert service._check_once() == ""
    assert calls == ["turn_off_tracker_shield"]
    assert not shield.load_state(paths).fell_back
    assert history.entries(5) == []


def test_the_automatic_fallback_never_asks_for_a_password(app, tmp_path):
    paths = make_paths(tmp_path)
    calls = []
    service = TrackerShieldService(paths=paths, run=Net(lookups=[False]).run,
                                   admin=lambda a: (calls.append(a), (ActionOutcome("done", "7"), False))[1],
                                   helper_ready=lambda: True, asks_no_password=lambda action_id: False,
                                   is_busy=lambda: False, history=None, sleep=lambda s: None,
                                   interval_ms=3_600_000)
    assert service._check_once() == ""
    assert "turn_off_tracker_shield" not in calls       # would need a password: it doesn't try


# Settings → Before you uninstall Everstead (0.6.49): says what Everstead really changed.
def test_uninstall_note_off_says_nothing_was_changed():
    note = shield.uninstall_note({"on": False, "installed": True, "ours": True, "foreign": False})
    assert note == "Tracker Shield is off, so Everstead hasn't changed your internet settings."


def test_uninstall_note_on_says_uninstalling_puts_them_back():
    note = shield.uninstall_note({"on": True, "installed": True, "ours": True, "foreign": False})
    assert "Tracker Shield is on" in note and "puts your internet settings back by itself" in note


def test_uninstall_note_another_blocker_and_checking():
    assert "hasn't changed your internet settings" in shield.uninstall_note({"foreign": True, "on": False})
    assert shield.uninstall_note({}) == "Checking Tracker Shield…"
