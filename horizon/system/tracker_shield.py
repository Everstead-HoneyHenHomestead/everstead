# SPDX-License-Identifier: GPL-3.0-or-later
"""Tracker Shield: system-wide ad and tracker blocking (Dec 12).

How it works (decisions 1-4, Dec 12):
- A local blocklist in dnscrypt-proxy (from Ubuntu's own repositories) blocks
  ads and trackers on this PC and sends every other lookup encrypted to one
  provider (Quad9 by default, or Mullvad or AdGuard).
- systemd-resolved is pointed at it by one file of Everstead's own. Turning
  the shield off deletes that file, so DNS is back exactly as it was.
- A VPN that handles DNS itself is never touched; the page says plainly
  that some ads may get through while it's connected.
- If lookups stop working, Everstead turns the shield off by itself and says so.

The root helper (helper/horizon-helper) makes every system change. This
module only reads the system and writes the user's own lists into the
list folder, which the helper hands to the user.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence
from horizon import brand

# The same paths and providers as the helper's SHIELD tables (a test checks).
RESOLVED_DROPIN = "/etc/systemd/resolved.conf.d/90-everstead-shield.conf"
CONFIG = "/etc/everstead/shield/dnscrypt-proxy.toml"
MARKER = "/etc/everstead/shield/installed-by-everstead"
LISTS_DIR = "/var/lib/everstead/shield"
# Before the rename (Horizon 0.5.x). Normally gone: the old package's uninstall
# removes them. If one is left, the shield counts as on and Off removes it.
OLD_RESOLVED_DROPIN = "/etc/systemd/resolved.conf.d/90-horizon-shield.conf"
PROGRAM = "/usr/sbin/dnscrypt-proxy"
HEADER = "# Made by Everstead's Tracker Shield."
OLD_HEADER = "# Made by Horizon's Tracker Shield."
TEST_NAME = "example.com"

# The blocklist: Steven Black's "unified hosts" (ads and malware; MIT licence).
BLOCKLIST_URL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"
BLOCKLIST_NAME = "Steven Black's hosts list (GitHub)"
MAX_BLOCKLIST_BYTES = 20 * 1024 * 1024

DEFAULT_PROVIDER = "quad9"

# Dec 12: "Your blocklist is a month old — Update now?" (one click, the user's OK
# on the approval card). "Not now" asks again a week later.
REMIND_AFTER_DAYS = 30
SNOOZE_DAYS = 7
REMINDER_TEXT = "Your blocklist is a month old — Update now?"


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    detail: str
    address: str
    host: str
    path: str


PROVIDERS: tuple[Provider, ...] = (
    Provider("quad9", "Quad9", "Swiss non-profit. Doesn't log who you are. Also blocks "
             "dangerous sites.", "9.9.9.9", "dns.quad9.net", "/dns-query"),
    Provider("mullvad", "Mullvad", "Swedish privacy company. Keeps no logs.",
             "194.242.2.4", "base.dns.mullvad.net", "/dns-query"),
    Provider("adguard", "AdGuard", "Ad-blocking company in Cyprus. Keeps only anonymous "
             "totals.", "94.140.14.14", "dns.adguard-dns.com", "/dns-query"),
)
PROVIDER_IDS = tuple(p.id for p in PROVIDERS)


def provider(provider_id: str) -> Provider:
    """The provider with this id (Quad9 for anything unknown)."""
    return next((p for p in PROVIDERS if p.id == provider_id), PROVIDERS[0])


VPN_NOTE = (
    "Your VPN is also answering lookups, so some ads may get through. "
    "If your VPN has its own ad blocker, turning it on can help."
)
def uninstall_note(status: dict) -> str:
    """Settings → Before you uninstall Everstead: what uninstalling does to the
    internet settings, from what Tracker Shield really did (0.6.49: it read as if
    Everstead had already changed them on every PC)."""
    if not status:
        return "Checking Tracker Shield…"
    if status.get("foreign"):
        return ("Everstead hasn't changed your internet settings: another blocker set them up, and "
                "uninstalling Everstead leaves it alone.")
    if status.get("on"):
        return ("Tracker Shield is on, so Everstead changed how your PC looks up websites. Uninstalling "
                "Everstead turns Tracker Shield off and puts your internet settings back by itself.")
    return "Tracker Shield is off, so Everstead hasn't changed your internet settings."


FALLBACK_TEXT = (
    "Websites stopped loading with Tracker Shield on, so Everstead turned it off and put your "
    "normal DNS back. Your internet works as before. Turn the shield back on when you like."
)
RENAMED_TEXT = (
    "Tracker Shield was switched off when Horizon was replaced by Everstead (Horizon's new "
    "name). Your internet works as normal. Turn the shield back on to block trackers again."
)
FOREIGN_TEXT = (
    "dnscrypt-proxy was already installed on this PC before Everstead, so Everstead won't change "
    "its setup."
)


def _state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return brand.pick(Path(base)) / "tracker_shield.json"


@dataclass(frozen=True)
class ShieldPaths:
    """Where the shield's files are. Tests point these at a temporary folder."""

    resolved_dropin: Path = Path(RESOLVED_DROPIN)
    old_resolved_dropin: Path = Path(OLD_RESOLVED_DROPIN)
    config: Path = Path(CONFIG)
    marker: Path = Path(MARKER)
    lists_dir: Path = Path(LISTS_DIR)
    program: Path = Path(PROGRAM)
    state: Path = field(default_factory=_state_file)


# ----------------------------------------------------------------------
# The user's settings (Everstead's own file, never a system file)
# ----------------------------------------------------------------------


@dataclass
class ShieldState:
    provider: str = DEFAULT_PROVIDER
    fell_back: str = ""                       # set when Everstead turned the shield off itself
    remind_after: str = ""                    # ISO date: "Not now" on the monthly reminder


def load_state(paths: ShieldPaths) -> ShieldState:
    try:
        data = json.loads(paths.state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ShieldState()
    if not isinstance(data, dict):
        return ShieldState()
    chosen = data.get("provider")
    return ShieldState(
        provider=chosen if chosen in PROVIDER_IDS else DEFAULT_PROVIDER,
        fell_back=data.get("fell_back") if isinstance(data.get("fell_back"), str) else "",
        remind_after=_iso_date(data.get("remind_after")),
    )


def _iso_date(value) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat() if isinstance(value, str) else ""
    except ValueError:
        return ""


def save_state(paths: ShieldPaths, state: ShieldState) -> None:
    data = {"provider": state.provider, "fell_back": state.fell_back}
    if state.remind_after:
        data["remind_after"] = state.remind_after
    _write_atomically(paths.state, json.dumps(data, indent=1) + "\n")


def _write_atomically(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


# ----------------------------------------------------------------------
# Sites and lists
# ----------------------------------------------------------------------

_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_DOMAIN = re.compile(rf"^(?:{_LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})$")
_NOT_SITES = {"localhost", "localhost.localdomain", "local", "broadcasthost", "0.0.0.0"}


def is_domain(name: str) -> bool:
    """A plain site name such as ads.example.com (no wildcards, no spaces)."""
    return len(name) <= 253 and bool(_DOMAIN.match(name))


def parse_hosts(text: str) -> list[str]:
    """Site names from a hosts-format blocklist ("0.0.0.0 ads.example.com")."""
    names: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        parts = line.split()
        if len(parts) < 2 or parts[0] not in ("0.0.0.0", "127.0.0.1", "::", "::1"):
            continue
        for name in parts[1:]:
            name = name.lower().rstrip(".")
            if name in _NOT_SITES or name in seen or not is_domain(name):
                continue
            seen.add(name)
            names.append(name)
    return names


class DownloadFailed(Exception):
    pass


def fetch_url(url: str, limit: int = MAX_BLOCKLIST_BYTES, timeout: float = 30) -> bytes:
    """Download one fixed URL (only when the user asked), up to `limit` bytes."""
    request = urllib.request.Request(url, headers={"User-Agent": "Everstead"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise DownloadFailed("too big")
    return data


def download_blocklist(fetch: Callable[[str], bytes] = fetch_url) -> list[str]:
    try:
        data = fetch(BLOCKLIST_URL)
    except DownloadFailed:
        raise
    except Exception as error:  # network errors come in many shapes
        raise DownloadFailed(str(error)) from error
    names = parse_hosts(data.decode("utf-8", errors="replace"))
    if len(names) < 1000:
        raise DownloadFailed(f"only {len(names)} names")
    return names


def list_text(names: Sequence[str]) -> str:
    """One site per line. In dnscrypt-proxy a plain name also covers its subdomains."""
    lines = [name for name in names if is_domain(name)]
    return "\n".join(lines) + ("\n" if lines else "")


def lists_writable(paths: ShieldPaths) -> bool:
    folder = paths.lists_dir
    return folder.is_dir() and not folder.is_symlink() and os.access(folder, os.W_OK)


def write_lists(paths: ShieldPaths, blocked: Sequence[str]) -> None:
    """Write the lists dnscrypt-proxy reads (its allow list stays empty)."""
    if not lists_writable(paths):
        raise OSError("The shield's list folder isn't ready.")
    _write_atomically(paths.lists_dir / "blocked-names.txt", list_text(blocked))
    _write_atomically(paths.lists_dir / "allowed-names.txt", "")


def blocklist_days(paths: ShieldPaths, now: Optional[float] = None) -> int:
    """How many days old the blocklist is (-1 if there isn't one)."""
    try:
        changed = (paths.lists_dir / "blocked-names.txt").stat().st_mtime
    except OSError:
        return -1
    seconds = (now if now is not None else time.time()) - changed
    return max(0, int(seconds // 86400))


def reminder_due(on: bool, days: int, remind_after: str, today: datetime.date) -> bool:
    """Show the monthly "Update now?" reminder?"""
    if not on or days < REMIND_AFTER_DAYS:
        return False
    return not remind_after or today.isoformat() >= remind_after


def blocklist_size(paths: ShieldPaths) -> int:
    try:
        with open(paths.lists_dir / "blocked-names.txt", encoding="utf-8", errors="replace") as handle:
            return sum(1 for line in handle if line.strip())
    except OSError:
        return 0


# ----------------------------------------------------------------------
# Reading the system (no changes, no network)
# ----------------------------------------------------------------------

Runner = Callable[[Sequence[str], float], "tuple[int, str] | None"]


def run_command(argv: Sequence[str], timeout: float) -> "tuple[int, str] | None":
    """Run a fixed read-only command; None if it's missing or too slow."""
    try:
        done = subprocess.run(list(argv), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout + done.stderr


def _ours(path: Path) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            start = handle.read(200)
        return start.startswith(HEADER) or start.startswith(OLD_HEADER)
    except OSError:
        return False


def shield_files_present(paths: ShieldPaths) -> bool:
    """The shield is on: its DNS drop-in is there (or Horizon's, from before the rename)."""
    return _ours(paths.resolved_dropin) or _ours(paths.old_resolved_dropin)


def config_provider(paths: ShieldPaths) -> str:
    try:
        text = paths.config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = re.search(r"^server_names = \['([a-z0-9]+)'\]$", text, re.MULTILINE)
    return found.group(1) if found and found.group(1) in PROVIDER_IDS else ""


def vpn_dns_links(resolvectl_status: str) -> list[str]:
    """Links (other than Global) that claim every lookup ("DNS Domain: ~.")."""
    links: list[str] = []
    current = ""
    for line in resolvectl_status.splitlines():
        header = re.match(r"^Link \d+ \((.+)\)$", line.strip())
        if header:
            current = header.group(1)
            continue
        if line.strip() == "Global":
            current = ""
            continue
        found = re.match(r"^\s*DNS Domain:\s*(.*)$", line)
        if current and found and "~." in found.group(1).split():
            links.append(current)
    return links


def read_status(paths: ShieldPaths, run: Runner = run_command,
                now: Optional[float] = None) -> dict:
    """What the page shows. Never raises."""
    installed = paths.program.is_file()
    ours = paths.marker.is_file() and not paths.marker.is_symlink()
    on = shield_files_present(paths)
    running = False
    vpn: list[str] = []
    if on:
        result = run(["systemctl", "is-active", "dnscrypt-proxy.service"], 10)
        running = bool(result and result[1].strip() == "active")
    result = run(["resolvectl", "status"], 10)
    if result and result[0] == 0:
        vpn = vpn_dns_links(result[1])
    state = load_state(paths)
    days = blocklist_days(paths, now) if on else -1
    today = datetime.date.fromtimestamp(now) if now is not None else datetime.date.today()
    return {
        "installed": installed,
        "ours": ours,
        "foreign": installed and not ours,
        "on": on,
        "running": running,
        # Set up: the blocker's config says. Not yet: the choice for setup.
        "provider": config_provider(paths) or state.provider,
        "chosenProvider": state.provider,
        "vpnLinks": vpn,
        "fellBack": state.fell_back,
        "fellBackText": RENAMED_TEXT if state.fell_back == "renamed" else FALLBACK_TEXT,
        "blocklistSize": blocklist_size(paths) if on else 0,
        "blocklistDays": days,
        "reminder": reminder_due(on, days, state.remind_after, today),
    }


def network_state(run: Runner = run_command) -> tuple[str, str, str]:
    """(state, connectivity, active connections) from NetworkManager, '' if unknown."""
    state = connectivity = active = ""
    result = run(["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"], 10)
    if result and result[0] == 0 and result[1].strip():
        parts = result[1].strip().splitlines()[0].split(":")
        state = parts[0]
        connectivity = parts[1] if len(parts) > 1 else ""
    result = run(["nmcli", "-t", "-f", "UUID", "connection", "show", "--active"], 10)
    if result and result[0] == 0:
        active = ",".join(sorted(result[1].split()))
    return state, connectivity, active


def lookups_work(run: Runner = run_command) -> bool:
    """One test lookup through the system's DNS (systemd-resolved)."""
    result = run(["resolvectl", "query", "--cache=no", "--legend=no", TEST_NAME], 15)
    return bool(result and result[0] == 0)


def should_fall_back(on: bool, state: str, working: bool) -> bool:
    """Turn the shield off only while connected to a network and lookups fail."""
    return on and state.startswith("connected") and not working
