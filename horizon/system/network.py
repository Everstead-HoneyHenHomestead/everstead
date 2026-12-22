# SPDX-License-Identifier: GPL-3.0-or-later
"""The computer's network state, read from what it already knows.

Nothing here sends anything onto the network: no pings, no name lookups,
no web requests of Everstead's own (CLAUDE.md principle 2). It reads:

- NetworkManager over D-Bus (one GetManagedObjects call): its overall
  state, its own internet check result (Connectivity: FULL, LIMITED,
  PORTAL, NONE), the active connections and devices, and the DNS servers
  it handed out. NetworkManager's internet check is the system's own,
  made whether Everstead runs or not; Everstead only reads the answer;
- the kernel's routing table (/proc/net/route and /proc/net/ipv6_route)
  for a default route ("a way out");
- the resolver files (/run/systemd/resolve/resolv.conf, /etc/resolv.conf)
  for DNS servers.

It also has the one change Everstead makes to the network: `reconnect()`,
which re-activates the current connection through NetworkManager's
ActivateConnection, as `nmcli connection up` does. It is only ever given
object paths that came from NetworkManager's own list.

D-Bus messages are sent with `busctl` (part of systemd, on every
Ubuntu-family system), as horizon/system/udisks.py does: an argument
list, never a shell string, with "--" before the arguments.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

SERVICE = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop"
NM_PATH = "/org/freedesktop/NetworkManager"
PREFIX = "org.freedesktop.NetworkManager"
NM = PREFIX
ACTIVE = PREFIX + ".Connection.Active"
DEVICE = PREFIX + ".Device"
DNS_MANAGER = PREFIX + ".DnsManager"
IP4 = PREFIX + ".IP4Config"
IP6 = PREFIX + ".IP6Config"

READ_TIMEOUT = 8            # seconds for reading NetworkManager's objects
CALL_TIMEOUT = 15           # seconds for ActivateConnection to answer
RECONNECT_SECONDS = 45.0    # how long a reconnect may take to finish
SETTLE_SECONDS = 12.0       # then how long to wait for NetworkManager's internet check

SETTINGS_PATH = re.compile(r"^/org/freedesktop/NetworkManager/Settings/\d+$")
DEVICE_PATH = re.compile(r"^/org/freedesktop/NetworkManager/Devices/\d+$")
ACTIVE_PATH = re.compile(r"^/org/freedesktop/NetworkManager/ActiveConnection/\d+$")

# NetworkManager's numbers, in words.
CONNECTIVITY = {0: "unknown", 1: "none", 2: "portal", 3: "limited", 4: "full"}
NM_STATE = {
    0: "unknown", 10: "asleep", 20: "disconnected", 30: "disconnecting",
    40: "connecting", 50: "connected_local", 60: "connected_site", 70: "connected_global",
}
ACTIVE_STATE = {0: "unknown", 1: "activating", 2: "activated", 3: "deactivating", 4: "deactivated"}
DEVICE_STATE_ACTIVATED = 100
DEVICE_STATE_UNAVAILABLE = 20

# Connection types, as a person would say them.
KIND = {
    "802-3-ethernet": "wired",
    "802-11-wireless": "wifi",
    "gsm": "mobile",
    "cdma": "mobile",
    "bluetooth": "bluetooth",
    "vpn": "vpn",
    "wireguard": "vpn",
}
# Connections that never lead to the internet themselves.
SKIP_TYPES = {"loopback", "bridge", "tun", "dummy", "generic"}

RTF_UP = 0x0001
RTF_REJECT = 0x0200

# Local DNS stubs: 127.0.0.53 is systemd-resolved, which forwards to the
# servers listed in /run/systemd/resolve/resolv.conf.
RESOLVED_STUB = "127.0.0.53"
RESOLVED_FILE = Path("/run/systemd/resolve/resolv.conf")
RESOLV_CONF = Path("/etc/resolv.conf")
ROUTE4_FILE = Path("/proc/net/route")
ROUTE6_FILE = Path("/proc/net/ipv6_route")


# ----------------------------------------------------------------------
# What the check looks at
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class ActiveConnection:
    """One connection NetworkManager has switched on."""

    path: str                 # /org/freedesktop/NetworkManager/ActiveConnection/N
    settings: str             # /org/freedesktop/NetworkManager/Settings/N
    name: str                 # "Home Wi-Fi", "Wired connection 1"
    type: str                 # NetworkManager's type, e.g. "802-11-wireless"
    state: str                # activating / activated / deactivating / ...
    devices: tuple[str, ...]  # device object paths
    interfaces: tuple[str, ...] = ()
    default4: bool = False    # NetworkManager made this the IPv4 way out
    default6: bool = False
    vpn: bool = False

    @property
    def kind(self) -> str:
        """wired, wifi, mobile, bluetooth, vpn or other."""
        if self.vpn:
            return "vpn"
        return KIND.get(self.type, "other")


@dataclass(frozen=True)
class NetworkState:
    """Everything the Internet connection check needs, in plain values."""

    manager: bool = True             # NetworkManager answered
    networking_enabled: bool = True
    wifi_enabled: bool = True        # Wi-Fi switched on (software and hardware)
    has_wifi: bool = False           # there is a Wi-Fi device at all
    state: str = "unknown"           # NM_STATE words
    connectivity: str = "unknown"    # CONNECTIVITY words (NetworkManager's own check)
    check_enabled: bool = True       # NetworkManager's internet check is switched on
    ip4_connectivity: str = "unknown"  # of the main connection's device
    ip6_connectivity: str = "unknown"
    primary: str = ""                # path of NetworkManager's main connection
    connections: tuple[ActiveConnection, ...] = ()
    default4: tuple[str, ...] = ()   # interfaces with an IPv4 default route
    default6: tuple[str, ...] = ()   # interfaces with an IPv6 default route
    dns: tuple[str, ...] = ()        # DNS servers the computer will ask
    local_dns: str = ""              # another local resolver (e.g. dnsmasq) we can't see behind
    problems: tuple[str, ...] = ()   # what couldn't be read, for Show details

    def main_connection(self) -> ActiveConnection | None:
        """The connection to reconnect: NetworkManager's main one, unless it's a VPN.

        A VPN runs over another connection, so the one underneath it is
        picked (the one that carries the default route, else the first).
        """
        usable = [c for c in self.connections if not c.vpn and c.devices]
        if not usable:
            return None
        for connection in usable:
            if connection.path == self.primary:
                return connection
        for connection in usable:
            if connection.default4 or connection.default6:
                return connection
        return usable[0]


# ----------------------------------------------------------------------
# Reading D-Bus replies
# ----------------------------------------------------------------------


def _plain(value: Any) -> Any:
    """busctl's nested {"type", "data"} values -> plain Python."""
    if isinstance(value, dict):
        if set(value) == {"type", "data"}:
            kind, data = value["type"], value["data"]
            if kind == "ay" and isinstance(data, list):
                return bytes(data).rstrip(b"\0").decode("utf-8", "replace")
            return _plain(data)
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def parse_objects(text: str) -> dict[str, dict[str, dict[str, Any]]]:
    """busctl's JSON reply to GetManagedObjects -> {path: {interface: {property: value}}}."""
    reply = json.loads(text)
    data = reply["data"][0] if isinstance(reply, dict) else reply[0]
    return {
        path: {
            interface: {name: _plain(prop) for name, prop in properties.items()}
            for interface, properties in interfaces.items()
        }
        for path, interfaces in data.items()
    }


def _ip6_text(raw: Any) -> str:
    """An IPv6 address from IP6Config.Nameservers (16 bytes) as text."""
    import ipaddress

    if isinstance(raw, str):
        raw = raw.encode("latin-1", "replace")
    try:
        return str(ipaddress.IPv6Address(bytes(raw)))
    except (ValueError, TypeError):
        return ""


def nameservers(objects: dict) -> list[str]:
    """DNS servers NetworkManager configured (its DnsManager, then each IP config)."""
    found: list[str] = []
    dns = objects.get(NM_PATH + "/DnsManager", {}).get(DNS_MANAGER, {})
    for entry in dns.get("Configuration") or []:
        for server in entry.get("nameservers") or []:
            if isinstance(server, str) and server and server not in found:
                found.append(server)
    for interfaces in objects.values():
        for entry in interfaces.get(IP4, {}).get("NameserverData") or []:
            address = entry.get("address") if isinstance(entry, dict) else None
            if isinstance(address, str) and address and address not in found:
                found.append(address)
        for raw in interfaces.get(IP6, {}).get("Nameservers") or []:
            address = _ip6_text(raw)
            if address and address not in found:
                found.append(address)
    return found


def _connectivity(number: Any) -> str:
    return CONNECTIVITY.get(number, "unknown") if isinstance(number, int) else "unknown"


def state_from_objects(objects: dict) -> dict:
    """NetworkManager's part of NetworkState, from GetManagedObjects."""
    manager = objects.get(NM_PATH, {}).get(NM, {})
    devices = {path: ifaces[DEVICE] for path, ifaces in objects.items() if DEVICE in ifaces}
    connections: list[ActiveConnection] = []
    for path, interfaces in objects.items():
        active = interfaces.get(ACTIVE)
        if active is None or not ACTIVE_PATH.match(path):
            continue
        kind = str(active.get("Type") or "")
        if kind in SKIP_TYPES:
            continue
        device_paths = tuple(p for p in active.get("Devices") or [] if isinstance(p, str))
        connections.append(ActiveConnection(
            path=path,
            settings=str(active.get("Connection") or ""),
            name=str(active.get("Id") or ""),
            type=kind,
            state=ACTIVE_STATE.get(active.get("State"), "unknown"),
            devices=device_paths,
            interfaces=tuple(str(devices.get(p, {}).get("Interface") or "") for p in device_paths),
            default4=bool(active.get("Default")),
            default6=bool(active.get("Default6")),
            vpn=bool(active.get("Vpn")) or kind in ("vpn", "wireguard"),
        ))
    connections.sort(key=lambda c: c.path)

    primary = str(manager.get("PrimaryConnection") or "")
    if primary == "/":
        primary = ""
    # Per-family internet check, from the main connection's device.
    ip4 = ip6 = "unknown"
    main = NetworkState(connections=tuple(connections), primary=primary).main_connection()
    if main is not None and main.devices:
        device = devices.get(main.devices[0], {})
        ip4 = _connectivity(device.get("Ip4Connectivity"))
        ip6 = _connectivity(device.get("Ip6Connectivity"))

    has_wifi = any(d.get("DeviceType") == 2 for d in devices.values())
    return {
        "networking_enabled": bool(manager.get("NetworkingEnabled", True)),
        "wifi_enabled": bool(manager.get("WirelessEnabled", True))
        and bool(manager.get("WirelessHardwareEnabled", True)),
        "has_wifi": has_wifi,
        "state": NM_STATE.get(manager.get("State"), "unknown"),
        "connectivity": _connectivity(manager.get("Connectivity")),
        "check_enabled": bool(manager.get("ConnectivityCheckEnabled", True))
        and bool(manager.get("ConnectivityCheckAvailable", True)),
        "ip4_connectivity": ip4,
        "ip6_connectivity": ip6,
        "primary": primary,
        "connections": tuple(connections),
    }


# ----------------------------------------------------------------------
# The routing table and resolver files
# ----------------------------------------------------------------------


def default_routes4(text: str | None) -> list[str]:
    """Interfaces with a working IPv4 default route, from /proc/net/route."""
    found: list[str] = []
    for line in (text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) < 8:
            continue
        interface, destination, flags, mask = parts[0], parts[1], parts[3], parts[7]
        try:
            flags_value = int(flags, 16)
        except ValueError:
            continue
        if destination == "00000000" and mask == "00000000" and interface != "lo" \
                and flags_value & RTF_UP and not flags_value & RTF_REJECT:
            if interface not in found:
                found.append(interface)
    return found


def default_routes6(text: str | None) -> list[str]:
    """Interfaces with a working IPv6 default route, from /proc/net/ipv6_route.

    The kernel always lists an "unreachable" default on the loopback; that
    one isn't a way out and is skipped.
    """
    found: list[str] = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        destination, prefix, flags, interface = parts[0], parts[1], parts[8], parts[9]
        try:
            flags_value = int(flags, 16)
        except ValueError:
            continue
        if destination == "0" * 32 and prefix == "00" and interface != "lo" \
                and flags_value & RTF_UP and not flags_value & RTF_REJECT:
            if interface not in found:
                found.append(interface)
    return found


def resolv_servers(text: str | None) -> list[str]:
    """The nameserver lines of a resolv.conf file."""
    found: list[str] = []
    for line in (text or "").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0] == "nameserver" and parts[1] not in found:
            found.append(parts[1])
    return found


def _loopback(address: str) -> bool:
    return address.startswith("127.") or address == "::1"


def dns_servers(nm_servers: Sequence[str], resolved_text: str | None,
                resolv_text: str | None) -> tuple[list[str], str]:
    """(DNS servers the computer will ask, another local resolver or "").

    /etc/resolv.conf usually points at systemd-resolved's stub
    (127.0.0.53), which forwards to the servers in its own file and the
    ones NetworkManager gave it. Any other local address (dnsmasq, or a
    blocklist resolver) does its own forwarding, which Everstead can't see,
    so it's reported separately rather than as "no DNS".
    """
    servers: list[str] = []
    local = ""
    system = resolv_servers(resolv_text)
    for server in system:
        if not _loopback(server):
            servers.append(server)
        elif server != RESOLVED_STUB and not local:
            local = server
    if RESOLVED_STUB in system or not system:
        for server in list(resolv_servers(resolved_text)) + list(nm_servers):
            if not _loopback(server) and server not in servers:
                servers.append(server)
    return servers, local


# ----------------------------------------------------------------------
# Talking to NetworkManager
# ----------------------------------------------------------------------


class NetworkError(Exception):
    """NetworkManager couldn't be reached, refused, or gave an unreadable answer."""

    def __init__(self, message: str, name: str = ""):
        super().__init__(message)
        self.name = name


@dataclass
class NetworkBus:
    """The real D-Bus connection to NetworkManager. Tests replace `run`."""

    which: Callable[[str], "str | None"] = shutil.which
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run

    def _busctl(self) -> str:
        program = self.which("busctl")
        if not program:
            raise NetworkError("Everstead can't reach the network service on this computer (busctl is missing).")
        return program

    def _call(self, argv: Sequence[str], timeout: int) -> str:
        try:
            result = self.run(list(argv), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise NetworkError("The network service didn't answer in time.")
        except OSError:
            raise NetworkError("Everstead can't reach the network service on this computer.")
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            name = ""
            match = re.search(r"\b((?:org\.freedesktop|org\.freedesktop\.NetworkManager)\.[\w.]+)", stderr)
            if match:
                name = match.group(1)
            raise NetworkError(stderr or "The network service refused.", name)
        return result.stdout

    def objects(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Everything NetworkManager knows: connections, devices, DNS (read-only)."""
        text = self._call(
            [self._busctl(), "--system", "--json=short", f"--timeout={READ_TIMEOUT - 2}", "call", "--",
             SERVICE, ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"],
            READ_TIMEOUT,
        )
        try:
            return parse_objects(text)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise NetworkError("The network service gave an answer Everstead couldn't read.")

    def activate(self, settings: str, device: str) -> str:
        """Switch a saved connection on again on its device (ActivateConnection).

        Only paths shaped like NetworkManager's own are accepted. No
        password prompt is allowed: if the computer wants one, this fails
        and says so, so a password window never appears out of nowhere.
        """
        if not (isinstance(settings, str) and SETTINGS_PATH.match(settings)
                and isinstance(device, str) and DEVICE_PATH.match(device)):
            raise NetworkError("That isn't a connection Everstead knows.")
        text = self._call(
            [self._busctl(), "--system", "--json=short", f"--timeout={CALL_TIMEOUT - 5}",
             "--allow-interactive-authorization=no", "call", "--",
             SERVICE, NM_PATH, NM, "ActivateConnection", "ooo", settings, device, "/"],
            CALL_TIMEOUT,
        )
        try:
            path = json.loads(text)["data"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            return ""
        return path if isinstance(path, str) and ACTIVE_PATH.match(path) else ""


def _read(path: Path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


@dataclass
class NetworkSources:
    """Where the network state is read from. Tests replace these."""

    bus: Any = field(default_factory=NetworkBus)
    route4: Path = ROUTE4_FILE
    route6: Path = ROUTE6_FILE
    resolved: Path = RESOLVED_FILE
    resolv_conf: Path = RESOLV_CONF


def read_state(sources: NetworkSources | None = None) -> NetworkState:
    """The network state right now. Never raises; read-only; sends nothing out."""
    sources = sources or NetworkSources()
    problems: list[str] = []
    nm: dict = {}
    nm_dns: list[str] = []
    manager = True
    try:
        objects = sources.bus.objects()
        if NM_PATH not in objects:
            raise NetworkError("NetworkManager isn't running.")
        nm = state_from_objects(objects)
        nm_dns = nameservers(objects)
    except NetworkError as error:
        manager = False
        problems.append(f"NetworkManager: {error}")
    except Exception as error:  # an unexpected reply shape
        manager = False
        problems.append(f"NetworkManager: {type(error).__name__}: {error}")

    route4 = _read(sources.route4)
    route6 = _read(sources.route6)
    if route4 is None:
        problems.append(f"Couldn't read {sources.route4}")
    servers, local = dns_servers(nm_dns, _read(sources.resolved), _read(sources.resolv_conf))
    return NetworkState(
        manager=manager,
        default4=tuple(default_routes4(route4)),
        default6=tuple(default_routes6(route6)),
        dns=tuple(servers),
        local_dns=local,
        problems=tuple(problems),
        **nm,
    )


# ----------------------------------------------------------------------
# Reconnect
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class ReconnectResult:
    """How a reconnect ended."""

    status: str        # "done", "failed" or "cancelled"
    message: str
    details: str = ""


def _connection_word(connection: ActiveConnection) -> str:
    name = connection.name or "your connection"
    return f"“{name}”"


def reconnect(
    sources: NetworkSources | None = None,
    report: Callable[[str], None] = lambda text: None,
    stop: threading.Event | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ReconnectResult:
    """Re-activate the current connection, then wait for it and NetworkManager's check.

    The same thing `nmcli connection up <current connection>` does: the
    saved connection is switched on again on the same device, which makes
    NetworkManager ask the router for a fresh address, route and DNS.
    """
    sources = sources or NetworkSources()
    stop = stop or threading.Event()
    before = read_state(sources)
    if not before.manager:
        return ReconnectResult(
            "failed",
            "Everstead couldn't reach NetworkManager, the part of your computer that "
            "manages connections, so nothing was changed.",
            "\n".join(before.problems),
        )
    connection = before.main_connection()
    if connection is None:
        return ReconnectResult(
            "failed",
            "You're not connected to a network, so there's nothing to reconnect. "
            "Open Network settings to pick a Wi-Fi network or check the cable.",
        )
    label = _connection_word(connection)
    report(f"Reconnecting to {label}…")
    try:
        active_path = sources.bus.activate(connection.settings, connection.devices[0])
    except NetworkError as error:
        if "AccessDenied" in error.name or "NotAuthorized" in error.name or "PermissionDenied" in error.name:
            return ReconnectResult(
                "failed",
                "Your computer only allows reconnecting with a password, so Everstead didn't "
                "do it. You can switch the connection off and on in Network settings.",
                str(error),
            )
        return ReconnectResult("failed", f"Couldn't reconnect to {label}. Nothing else was changed.",
                               str(error))

    # Wait for the connection to come back up.
    started = clock()
    deadline = started + RECONNECT_SECONDS
    state = before
    while True:
        if stop.is_set():
            return ReconnectResult("cancelled", "Everstead was closed while reconnecting. "
                                   "Your computer finishes reconnecting by itself.")
        sleep(0.5)
        state = read_state(sources)
        current = next((c for c in state.connections if c.path == active_path), None) if active_path \
            else next((c for c in state.connections if c.settings == connection.settings), None)
        if current is not None and current.state == "activated":
            break
        if active_path and current is None and clock() - started > 3:
            # The new connection vanished: it failed to come up.
            return ReconnectResult(
                "failed",
                f"{label} didn't come back. Check the cable or Wi-Fi, or restart your router "
                "(unplug it, wait 30 seconds, and plug it back in).",
            )
        if clock() >= deadline:
            return ReconnectResult(
                "failed",
                f"{label} is taking a long time to come back. It may still connect by itself; "
                "if not, restart your router (unplug it, wait 30 seconds, and plug it back in).",
            )

    # Give NetworkManager's own internet check a moment to run again.
    report("Checking the connection works…")
    settle = clock() + SETTLE_SECONDS
    while state.connectivity not in ("full", "portal") and state.check_enabled and clock() < settle:
        if stop.is_set():
            break
        sleep(0.5)
        state = read_state(sources)

    if state.connectivity == "full" or (not state.check_enabled and (state.default4 or state.default6)):
        return ReconnectResult("done", f"Reconnected to {label}. The internet is working again.")
    if state.connectivity == "portal":
        return ReconnectResult(
            "done",
            f"Reconnected to {label}. A sign-in page is waiting: open your web browser to sign in.",
        )
    return ReconnectResult(
        "done",
        f"Reconnected to {label}, but the internet still isn't answering. Restart your router "
        "(unplug it, wait 30 seconds, and plug it back in). If that doesn't help, the problem "
        "is probably with your internet provider.",
    )
