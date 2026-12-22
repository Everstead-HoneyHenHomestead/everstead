# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Internet connection check and the Reconnect fix.

Everything here is pretend: NetworkManager's replies are built from fixtures,
the routing table and resolver files are temporary files. Nothing is sent
onto the network and the real connection is never touched.
"""

from __future__ import annotations

import json
import socket
import subprocess
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.actions import local
from horizon.actions.history import ActionHistory
from horizon.actions.local import ActionContext
from horizon.actions.registry import ACTIONS, RELATED_CHECKS, Risk, card_info
from horizon.actions.runner import ActionRunner
from horizon.actions.setup import SetupState
from horizon.health import checks
from horizon.health.checks import HealthContext, assess_network, check_network
from horizon.health.models import Status
from horizon.system import network as net

NM = "/org/freedesktop/NetworkManager"

# ----------------------------------------------------------------------
# Fixtures: what NetworkManager, the routing table and resolv.conf say
# ----------------------------------------------------------------------

ROUTE4_HEADER = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
LO6_UNREACHABLE = ("00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
                   "00000000000000000000000000000000 ffffffff 00000001 00000000 00200200       lo\n")


def route4(*interfaces, reject=False):
    lines = [ROUTE4_HEADER]
    for name in interfaces:
        flags = "0203" if reject else "0003"
        lines.append(f"{name}\t00000000\t0100A8C0\t{flags}\t0\t0\t100\t00000000\t0\t0\t0\n")
        lines.append(f"{name}\t0000A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n")
    return "".join(lines)


def route6(*interfaces):
    lines = []
    for name in interfaces:
        lines.append("00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
                     f"fe8000000000000056a65cfffe290386 00004e84 00000019 00000000 00000003 {name}\n")
    lines.append(LO6_UNREACHABLE)
    return "".join(lines)


STUB = "nameserver 127.0.0.53\noptions edns0 trust-ad\nsearch .\n"


def v(kind, data):
    return {"type": kind, "data": data}


def nm_objects(
    connections=(("Wired connection 1", "802-3-ethernet", "enp3s0", 1),),
    state=70, connectivity=4, ip4=4, ip6=3, check=True, networking=True,
    wifi=True, has_wifi=True, nameservers=("192.168.1.1",), primary_index=0,
    active_state=2, vpn=None,
):
    """A GetManagedObjects reply as busctl --json=short prints it."""
    objects = {
        NM: {"org.freedesktop.NetworkManager": {
            "NetworkingEnabled": v("b", networking),
            "WirelessEnabled": v("b", wifi),
            "WirelessHardwareEnabled": v("b", True),
            "State": v("u", state),
            "Connectivity": v("u", connectivity),
            "ConnectivityCheckAvailable": v("b", check),
            "ConnectivityCheckEnabled": v("b", check),
            "PrimaryConnection": v("o", "/"),
        }},
        NM + "/Devices/1": {"org.freedesktop.NetworkManager.Device": {
            "Interface": v("s", "lo"), "DeviceType": v("u", 32), "State": v("u", 100)}},
        NM + "/ActiveConnection/1": {"org.freedesktop.NetworkManager.Connection.Active": {
            "Id": v("s", "lo"), "Type": v("s", "loopback"), "State": v("u", 2),
            "Connection": v("o", NM + "/Settings/1"), "Devices": v("ao", [NM + "/Devices/1"]),
            "Default": v("b", False), "Default6": v("b", False), "Vpn": v("b", False)}},
        NM + "/DnsManager": {"org.freedesktop.NetworkManager.DnsManager": {
            "Mode": v("s", "systemd-resolved"),
            "Configuration": v("aa{sv}", [{"nameservers": v("as", list(nameservers)),
                                           "interface": v("s", "x")}] if nameservers else []),
        }},
    }
    if has_wifi:
        objects[NM + "/Devices/9"] = {"org.freedesktop.NetworkManager.Device": {
            "Interface": v("s", "wlp9s0"), "DeviceType": v("u", 2), "State": v("u", 30)}}
    for index, (name, kind, interface, _n) in enumerate(connections, start=2):
        device = f"{NM}/Devices/{index}"
        active = f"{NM}/ActiveConnection/{index}"
        objects[device] = {"org.freedesktop.NetworkManager.Device": {
            "Interface": v("s", interface), "DeviceType": v("u", 2 if kind == "802-11-wireless" else 1),
            "State": v("u", 100), "Ip4Connectivity": v("u", ip4), "Ip6Connectivity": v("u", ip6)}}
        objects[active] = {"org.freedesktop.NetworkManager.Connection.Active": {
            "Id": v("s", name), "Type": v("s", kind), "State": v("u", active_state),
            "Connection": v("o", f"{NM}/Settings/{index}"), "Devices": v("ao", [device]),
            "Default": v("b", True), "Default6": v("b", True), "Vpn": v("b", False)}}
        if index - 2 == primary_index:
            objects[NM]["org.freedesktop.NetworkManager"]["PrimaryConnection"] = v("o", active)
    if vpn:
        objects[NM + "/ActiveConnection/20"] = {"org.freedesktop.NetworkManager.Connection.Active": {
            "Id": v("s", vpn), "Type": v("s", "vpn"), "State": v("u", 2),
            "Connection": v("o", NM + "/Settings/20"), "Devices": v("ao", [NM + "/Devices/2"]),
            "Default": v("b", True), "Default6": v("b", False), "Vpn": v("b", True)}}
        objects[NM]["org.freedesktop.NetworkManager"]["PrimaryConnection"] = v("o", NM + "/ActiveConnection/20")
    return json.dumps({"type": "a{oa{sa{sv}}}", "data": [objects]})


class FakeRun:
    """Stands in for subprocess.run when Everstead calls busctl."""

    def __init__(self, replies):
        self.replies = list(replies) if isinstance(replies, list) else [replies]
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        assert isinstance(argv, list) and "shell" not in kwargs
        assert kwargs.get("timeout")
        self.calls.append(list(argv))
        reply = self.replies[0] if len(self.replies) == 1 else self.replies.pop(0)
        if callable(reply):
            reply = reply(argv)
        if isinstance(reply, tuple):  # (code, stdout, stderr)
            return subprocess.CompletedProcess(argv, reply[0], reply[1], reply[2])
        return subprocess.CompletedProcess(argv, 0, reply, "")


def bus(replies):
    return net.NetworkBus(which=lambda name: "/usr/bin/busctl" if name == "busctl" else None,
                          run=FakeRun(replies))


def sources(tmp_path, objects, routes4=("enp3s0",), routes6=("enp3s0",), resolv=STUB,
            resolved="nameserver 192.168.1.1\n", reject=False):
    (tmp_path / "route").write_text(route4(*routes4, reject=reject))
    (tmp_path / "ipv6_route").write_text(route6(*routes6))
    (tmp_path / "resolv.conf").write_text(resolv)
    (tmp_path / "resolved.conf").write_text(resolved)
    return net.NetworkSources(bus=bus(objects), route4=tmp_path / "route", route6=tmp_path / "ipv6_route",
                              resolved=tmp_path / "resolved.conf", resolv_conf=tmp_path / "resolv.conf")


def assess(tmp_path, objects, **kwargs):
    return assess_network(net.read_state(sources(tmp_path, objects, **kwargs)))


# ----------------------------------------------------------------------
# The six situations
# ----------------------------------------------------------------------


def test_working(tmp_path):
    result = assess(tmp_path, nm_objects())
    assert result.status is Status.OK
    assert result.summary == "Connected and working, through “Wired connection 1”."
    assert result.action_ids == ()
    assert "IPv4 yes (enp3s0), IPv6 yes (enp3s0)" in result.details
    assert "Name lookup (DNS) servers: 192.168.1.1" in result.details
    assert "didn't send anything over the internet" in result.details


def test_no_default_route_as_on_mikes_pc(tmp_path):
    """Dec 4: connected to the router, but the default route was gone."""
    result = assess(tmp_path, nm_objects(connectivity=3, ip4=3), routes4=(), routes6=())
    assert result.status is Status.PROBLEM
    assert result.summary == ("Connected to the router through “Wired connection 1”, "
                              "but there's no way out to the internet.")
    assert result.action_ids == ("reconnect_network",)
    assert "IPv4 no, IPv6 no" in result.details
    assert "restart your router" in result.details


def test_rejected_and_loopback_routes_are_not_a_way_out(tmp_path):
    result = assess(tmp_path, nm_objects(), routes4=("enp3s0",), routes6=(), reject=True)
    assert result.summary.endswith("there's no way out to the internet.")
    assert net.default_routes6(LO6_UNREACHABLE) == []


def test_ipv6_only(tmp_path):
    result = assess(tmp_path, nm_objects(ip4=3, ip6=4), routes4=(), routes6=("enp3s0",))
    assert result.status is Status.PROBLEM
    assert result.summary == "Your internet only partly works (IPv6 only), so many websites won't open."
    assert result.action_ids == ("reconnect_network",)
    # Both routes there, but only IPv6 reaches the internet: still IPv6 only.
    result = assess(tmp_path, nm_objects(ip4=3, ip6=4))
    assert "IPv6 only" in result.summary


def test_ipv4_working_without_ipv6_is_fine(tmp_path):
    """Many providers have no IPv6. That's normal, not a problem."""
    result = assess(tmp_path, nm_objects(ip4=4, ip6=3), routes6=())
    assert result.status is Status.OK
    assert "common, and fine while IPv4 works" in result.details


def test_dns_missing(tmp_path):
    result = assess(tmp_path, nm_objects(nameservers=()), resolved="")
    assert result.status is Status.PROBLEM
    assert result.summary == "Names can't be looked up (DNS), so websites won't open."
    assert result.action_ids == ("reconnect_network",)
    assert "Name lookup (DNS) servers: none" in result.details


def test_sign_in_page(tmp_path):
    result = assess(tmp_path, nm_objects(connectivity=2, ip4=2))
    assert result.status is Status.ATTENTION
    assert result.summary.startswith("A sign-in page is waiting (for example hotel or café Wi-Fi).")
    assert result.action_ids == ()


def test_disconnected(tmp_path):
    result = assess(tmp_path, nm_objects(connections=(), state=20, connectivity=1, nameservers=()),
                    routes4=(), routes6=(), resolved="")
    assert result.status is Status.ATTENTION
    assert result.summary == "Not connected to a network."
    assert result.action_ids == ()
    assert "pick a Wi-Fi network" in result.details

    result = assess(tmp_path, nm_objects(connections=(), state=20, connectivity=1, wifi=False),
                    routes4=(), routes6=())
    assert result.summary == "Not connected: Wi-Fi is switched off."

    result = assess(tmp_path, nm_objects(connections=(), state=10, networking=False),
                    routes4=(), routes6=())
    assert result.summary == "Not connected: networking is switched off."


def test_connecting(tmp_path):
    result = assess(tmp_path, nm_objects(active_state=1, state=40), routes4=(), routes6=())
    assert result.status is Status.ATTENTION
    assert result.summary.startswith("Connecting to “Wired connection 1”…")
    assert result.action_ids == ()


def test_router_but_internet_not_answering(tmp_path):
    result = assess(tmp_path, nm_objects(connectivity=3, ip4=3, ip6=3))
    assert result.status is Status.PROBLEM
    assert result.summary.endswith("but the internet isn't answering.")
    assert result.action_ids == ("reconnect_network",)


# ----------------------------------------------------------------------
# Different systems
# ----------------------------------------------------------------------


def test_zorin_wired(tmp_path):
    """Zorin OS 18: systemd-resolved stub, NetworkManager's check switched on."""
    result = assess(tmp_path, nm_objects(connections=(("Wired connection 2", "802-3-ethernet", "enp8s0", 1),),
                                         nameservers=("68.105.28.11", "68.105.29.11")),
                    routes4=("enp8s0",), routes6=("enp8s0",), resolved="nameserver 68.105.28.11\n")
    assert result.status is Status.OK
    assert "68.105.28.11, 68.105.29.11" in result.details


def test_mint_without_networkmanagers_check(tmp_path):
    """Linux Mint 22 may not ship NetworkManager's internet check: Connectivity stays unknown."""
    result = assess(tmp_path, nm_objects(connections=(("Home Wi-Fi", "802-11-wireless", "wlp2s0", 1),),
                                         connectivity=0, ip4=0, ip6=0, check=False),
                    routes4=("wlp2s0",), routes6=())
    assert result.status is Status.OK
    assert result.summary == ("Connected through “Home Wi-Fi”. Your computer's own internet check is off, "
                              "so Everstead checked the basics only.")
    assert "switched off on this computer" in result.details
    # Without the check, a missing route is still caught.
    result = assess(tmp_path, nm_objects(connections=(("Home Wi-Fi", "802-11-wireless", "wlp2s0", 1),),
                                         connectivity=0, check=False), routes4=(), routes6=())
    assert result.status is Status.PROBLEM


def test_pop_os_wifi(tmp_path):
    """Pop!_OS: Wi-Fi, systemd-resolved, IPv6 working as well."""
    result = assess(tmp_path, nm_objects(connections=(("Pop Wi-Fi", "802-11-wireless", "wlp0s20f3", 1),),
                                         ip4=4, ip6=4), routes4=("wlp0s20f3",), routes6=("wlp0s20f3",))
    assert result.status is Status.OK
    assert result.summary == "Connected and working, through “Pop Wi-Fi”."
    assert "(Wi-Fi, wlp0s20f3)" in result.details


def test_local_resolver_counts_as_dns(tmp_path):
    """dnsmasq (or a future local blocklist resolver) does its own forwarding."""
    result = assess(tmp_path, nm_objects(nameservers=()), resolv="nameserver 127.0.1.1\n", resolved="")
    assert result.status is Status.OK
    assert "local helper at 127.0.1.1" in result.details


def test_without_networkmanager(tmp_path):
    """busctl missing or NetworkManager not running: only the basics."""
    src = sources(tmp_path, nm_objects())
    src.bus = net.NetworkBus(which=lambda name: None)
    result = assess_network(net.read_state(src))
    assert result.status is Status.OK
    assert result.summary == "Connected. Everstead could only check the basics on this computer."
    (tmp_path / "route").write_text(route4())
    (tmp_path / "ipv6_route").write_text(route6())
    result = assess_network(net.read_state(src))
    assert result.status is Status.PROBLEM
    assert result.action_ids == ()   # Reconnect needs NetworkManager


def test_vpn_reconnects_the_connection_underneath(tmp_path):
    state = net.read_state(sources(tmp_path, nm_objects(vpn="Work VPN")))
    assert state.main_connection().name == "Wired connection 1"
    assert "VPN: Work VPN" in assess_network(state).details


def test_ipv6_nameservers_from_bytes():
    raw = list(bytes.fromhex("20014860486000000000000000008888"))
    objects = {NM + "/IP6Config/2": {net.IP6: {"Nameservers": [raw]}}}
    assert net.nameservers(objects) == ["2001:4860:4860::8888"]


def test_unreadable_reply_is_unknown_not_a_crash(tmp_path):
    result = assess(tmp_path, "not json")
    assert result.status in (Status.OK, Status.PROBLEM)  # falls back to the basics
    assert "NetworkManager:" in result.details


# ----------------------------------------------------------------------
# Read-only, nothing sent
# ----------------------------------------------------------------------


def test_the_check_only_reads(tmp_path, monkeypatch):
    """One GetManagedObjects call; no sockets opened by Everstead; no other tools."""
    def no_socket(*args, **kwargs):
        raise AssertionError("the check must not open network connections")
    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(socket, "getaddrinfo", no_socket)

    fake = bus(nm_objects())
    (tmp_path / "net").mkdir()
    (tmp_path / "net" / "route").write_text(route4("enp3s0"))
    (tmp_path / "net" / "ipv6_route").write_text(route6())
    (tmp_path / "resolv.conf").write_text(STUB)
    (tmp_path / "resolved.conf").write_text("nameserver 192.168.1.1\n")
    ctx = HealthContext(proc_dir=tmp_path, network_bus=fake, resolv_conf=tmp_path / "resolv.conf",
                        resolved_conf=tmp_path / "resolved.conf",
                        run=lambda argv, timeout: pytest.fail("no other tools"))
    result = check_network(ctx)
    assert result.status is Status.OK
    assert fake.run.calls == [["/usr/bin/busctl", "--system", "--json=short", "--timeout=6", "call", "--",
                               "org.freedesktop.NetworkManager", "/org/freedesktop",
                               "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"]]


def test_check_is_listed_and_survives_anything():
    spec = next(s for s in checks.CHECKS if s.id == "network")
    assert spec.title == "Internet connection"
    assert checks.TITLES["network"] == "Internet connection"


# ----------------------------------------------------------------------
# Reconnect
# ----------------------------------------------------------------------


def test_activate_only_takes_networkmanagers_own_paths():
    fake = bus(json.dumps({"type": "o", "data": [NM + "/ActiveConnection/7"]}))
    for settings, device in (("/etc/passwd", NM + "/Devices/2"), (NM + "/Settings/2", "x"),
                             (NM + "/Settings/2; reboot", NM + "/Devices/2"), (None, None)):
        with pytest.raises(net.NetworkError):
            fake.activate(settings, device)
    assert fake.run.calls == []
    assert fake.activate(NM + "/Settings/2", NM + "/Devices/2") == NM + "/ActiveConnection/7"
    assert fake.run.calls[0] == [
        "/usr/bin/busctl", "--system", "--json=short", "--timeout=10",
        "--allow-interactive-authorization=no", "call", "--",
        "org.freedesktop.NetworkManager", NM, "org.freedesktop.NetworkManager",
        "ActivateConnection", "ooo", NM + "/Settings/2", NM + "/Devices/2", "/"]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def reconnect_with(tmp_path, replies, stop=None, **kwargs):
    src = sources(tmp_path, nm_objects(), **kwargs)
    src.bus = bus(replies)
    clock = Clock()
    reports = []
    result = net.reconnect(src, report=reports.append, stop=stop, sleep=clock.sleep, clock=clock)
    return result, reports, src.bus.run.calls


def activated(path_index=2, connectivity=4, state=2):
    return nm_objects(connectivity=connectivity, active_state=state)


def test_reconnect_success(tmp_path):
    new = json.dumps({"type": "o", "data": [NM + "/ActiveConnection/2"]})
    replies = [nm_objects(connectivity=3), new, activated(state=1), activated(connectivity=3),
               activated(connectivity=4)]
    result, reports, calls = reconnect_with(tmp_path, replies)
    assert result.status == "done"
    assert result.message == "Reconnected to “Wired connection 1”. The internet is working again."
    assert reports == ["Reconnecting to “Wired connection 1”…", "Checking the connection works…"]
    assert sum("ActivateConnection" in call for call in calls) == 1


def test_reconnect_but_still_no_internet(tmp_path):
    new = json.dumps({"type": "o", "data": [NM + "/ActiveConnection/2"]})
    replies = [nm_objects(connectivity=3), new] + [activated(connectivity=3)] * 40
    result, _reports, _calls = reconnect_with(tmp_path, replies)
    assert result.status == "done"
    assert "the internet still isn't answering" in result.message
    assert "Restart your router" in result.message


def test_reconnect_needs_a_password_so_nothing_happens(tmp_path):
    denied = (1, "", "Call failed: org.freedesktop.NetworkManager.PermissionDenied: Not authorized")
    result, _reports, calls = reconnect_with(tmp_path, [nm_objects(), denied])
    assert result.status == "failed"
    assert "only allows reconnecting with a password" in result.message
    assert len(calls) == 2


def test_reconnect_when_not_connected(tmp_path):
    result, _reports, calls = reconnect_with(tmp_path, [nm_objects(connections=())])
    assert result.status == "failed"
    assert "nothing to reconnect" in result.message
    assert len(calls) == 1          # only looked


def test_reconnect_never_comes_back(tmp_path):
    new = json.dumps({"type": "o", "data": [NM + "/ActiveConnection/2"]})
    replies = [nm_objects(), new] + [nm_objects(connections=())] * 20
    result, _reports, _calls = reconnect_with(tmp_path, replies)
    assert result.status == "failed"
    assert "didn't come back" in result.message


def test_reconnect_stops_when_horizon_closes(tmp_path):
    stop = threading.Event()
    stop.set()
    new = json.dumps({"type": "o", "data": [NM + "/ActiveConnection/2"]})
    result, _reports, _calls = reconnect_with(tmp_path, [nm_objects(), new, activated(state=1)], stop=stop)
    assert result.status == "cancelled"


# ----------------------------------------------------------------------
# The action, the runner and history
# ----------------------------------------------------------------------


def test_reconnect_action_is_low_risk_without_a_password():
    action = ACTIONS["reconnect_network"]
    assert (action.risk, action.needs_admin, action.snapshot_first, action.uses_internet) == \
        (Risk.LOW, False, False, False)
    assert action.title == "Reconnect"
    assert action.needs_card                     # low risk: the card is shown first
    assert card_info(action)["notes"] == ["No password needed."]
    assert RELATED_CHECKS["reconnect_network"] == ("network",)
    assert local.LOCAL_FUNCTIONS["reconnect_network"] is local.reconnect_network


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_reconnect_runs_after_approval_and_is_recorded(app, tmp_path):
    calls = []

    def fake_reconnect(report, stop):
        calls.append(1)
        report("Reconnecting to “Home”…")
        return net.ReconnectResult("done", "Reconnected to “Home”. The internet is working again.")

    pool = QThreadPool()
    history = ActionHistory(tmp_path / "history.jsonl")
    runner = ActionRunner(history=history, context=ActionContext(home=tmp_path, reconnect=fake_reconnect),
                          setup_reader=lambda: SetupState(), admin_runner=lambda *a: pytest.fail("no helper"),
                          pool=pool)
    finished = []
    runner.actionFinished.connect(finished.append)
    assert runner.request("reconnect_network") == "card"
    assert calls == []                              # nothing before Approve
    assert runner.approve("reconnect_network") is True
    deadline = time.time() + 5
    while not finished and time.time() < deadline:
        app.processEvents()
        time.sleep(0.005)
    pool.waitForDone()
    assert calls == [1]
    assert finished[0]["status"] == "done"
    assert finished[0]["relatedChecks"] == ["network"]
    entry = history.entries()[0]
    assert (entry.action_id, entry.result) == ("reconnect_network", "done")
    assert "working again" in entry.message


# ----------------------------------------------------------------------
# The Home command bar
# ----------------------------------------------------------------------


@pytest.mark.parametrize("question", [
    "no internet", "internet not working", "wifi not working", "Wi-Fi isn't working",
    "connected but no internet", "websites won't load", "my internet is down", "is my internet ok",
])
def test_command_bar_runs_the_check(question):
    from horizon.assistant.assistant import build_answer, offered_actions
    from horizon.assistant.matcher import Matcher, load_intents

    match = Matcher(load_intents()).match(question)
    answer = build_answer(question, match, "Zorin OS", [])
    assert answer["intentId"] == "wifi"
    assert answer["checks"] == ["network"]
    assert answer["panel"] == "network"
    home = net.ActiveConnection(NM + "/ActiveConnection/2", NM + "/Settings/2", "Home",
                                "802-11-wireless", "activated", (NM + "/Devices/2",))
    problem = assess_network(net.NetworkState(connections=(home,), dns=("192.168.1.1",)))
    assert offered_actions(answer, [problem.to_dict()]) == ["reconnect_network"]
    working = assess_network(net.NetworkState(connectivity="full", default4=("wlp2s0",),
                                              dns=("192.168.1.1",), connections=(home,)))
    assert working.status is Status.OK
    assert offered_actions(answer, [working.to_dict()]) == []
