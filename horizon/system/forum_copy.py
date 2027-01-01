# SPDX-License-Identifier: GPL-3.0-or-later
""""Copy for a help forum": an error message with personal details removed.

Replaced before anything is copied:
- the home folder path (/home/alex -> /home/USER) and the username;
- the account's full name (from the system's user list);
- the computer's name;
- email addresses, IP addresses (v4 and v6) and MAC addresses;
- long ids: UUIDs, long hex strings (machine ids, hashes) and
  serial-number-like codes.

A short header says which system it is (distro, version, desktop) and
what Everstead made of it. The person sees exactly this text before it's
copied. Nothing here goes online: the computer's name comes from
os.uname(), not the network. No Qt here.
"""

from __future__ import annotations

import os
import pwd
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

MAX_CHARS = 20_000

# Names too common to replace everywhere they appear (they'd ruin the message
# and say nothing about the person).
COMMON_WORDS = frozenset({
    "user", "users", "root", "admin", "test", "guest", "linux", "ubuntu", "zorin", "mint",
    "pop", "pop-os", "debian", "localhost", "home", "computer", "desktop", "laptop", "pc",
})

_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_MAC = re.compile(r"(?<![0-9a-f:-])[0-9a-f]{2}([:-])[0-9a-f]{2}(?:\1[0-9a-f]{2}){4}(?![0-9a-f:-])", re.I)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_IPV6 = re.compile(r"(?<![\w:./])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?:%\w{1,16})?(?![\w:/])", re.I)
_IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w]|\.\d)")
_LONG_HEX = re.compile(r"\b[0-9a-f]{16,128}\b", re.I)
_SERIAL = re.compile(r"(?<![\w-])(?=[A-Z0-9_-]{10,40}(?![\w-]))(?=[A-Z0-9_-]{0,39}\d)(?=[A-Z0-9_-]{0,39}[A-Z])"
                     r"[A-Z0-9][A-Z0-9_-]{9,39}(?![\w-])")


@dataclass(frozen=True)
class PersonalDetails:
    """What identifies this person and computer (only used to remove it)."""

    user: str = ""
    home: str = ""
    hostname: str = ""
    real_names: tuple[str, ...] = ()


def personal_details() -> PersonalDetails:
    """This account's username, home folder, full name and the computer's name."""
    user, real = "", ()
    try:
        entry = pwd.getpwuid(os.getuid())
        user = entry.pw_name
        full = entry.pw_gecos.split(",")[0].strip()
        real = tuple(part for part in [full] + full.split() if len(part) >= 3)
    except (KeyError, OSError):
        user = os.environ.get("USER", "")
    try:
        hostname = os.uname().nodename
    except OSError:
        hostname = ""
    return PersonalDetails(user=user, home=str(Path.home()), hostname=hostname, real_names=real)


def _ipv6(found: re.Match) -> str:
    text = found.group(0)
    hexes = re.sub(r"%\w{1,16}$", "", text)
    if "::" in hexes and len(hexes) > 3 and re.search(r"[0-9a-f]{2}", hexes, re.I):
        return "IP-ADDRESS"
    if hexes.count(":") == 7:
        return "IP-ADDRESS"            # the full eight-group form
    return text                        # times (12:34:56), PCI slots, register dumps stay


def _ipv4(found: re.Match) -> str:
    parts = [int(p) for p in found.groups()]
    if any(p > 255 for p in parts):
        return found.group(0)          # not an address (a version number or similar)
    if parts[0] == 127 or parts == [0, 0, 0, 0]:
        return found.group(0)          # "this computer": not personal
    return "IP-ADDRESS"


def _serial(found: re.Match) -> str:
    text = found.group(0)
    if text.startswith("CVE-"):
        return text                    # public security advisory numbers are useful
    return "SERIAL"


def _whole_word(text: str, word: str, replacement: str) -> str:
    if not word or word.lower() in COMMON_WORDS or len(word) < 2:
        return text
    return re.sub(r"(?<![\w-])" + re.escape(word) + r"(?![\w-])", replacement, text, flags=re.I)


def clean(text: str, details: PersonalDetails) -> str:
    """The text with personal details replaced by placeholders."""
    text = str(text or "")[:MAX_CHARS]
    homes = {details.home, os.path.realpath(details.home)} if details.home else set()
    for home in sorted((h for h in homes if h and h != "/"), key=len, reverse=True):
        text = re.sub(re.escape(home) + r"(?![\w.-])", "/home/USER", text)
    text = _EMAIL.sub("EMAIL", text)
    text = _MAC.sub("MAC-ADDRESS", text)
    text = _UUID.sub("ID", text)
    text = _IPV6.sub(_ipv6, text)
    text = _IPV4.sub(_ipv4, text)
    text = _LONG_HEX.sub("ID", text)
    text = _SERIAL.sub(_serial, text)
    if details.hostname:
        text = _whole_word(text, details.hostname, "HOSTNAME")
        short = details.hostname.split(".")[0]
        if short != details.hostname:
            text = _whole_word(text, short, "HOSTNAME")
    if len(details.user) >= 3:            # first, so /media/alex becomes /media/USER
        text = _whole_word(text, details.user, "USER")
    for name in sorted(details.real_names, key=len, reverse=True):
        if len(name) >= 3:
            text = _whole_word(text, name, "NAME")
    return text


def header(system: Mapping[str, str], reading: Mapping[str, str]) -> str:
    """The short header: which system, and Everstead's plain-language reading."""
    distro = system.get("distro") or "Linux"
    desktop = system.get("desktop") or "unknown desktop"
    session = system.get("session") or ""
    desktop_text = f"{desktop} ({session.capitalize()})" if session and session != "unknown" else desktop
    title = reading.get("title") or "not recognized"
    serious = reading.get("seriousnessText") or ""
    reading_text = f"{title} ({serious})" if serious and reading.get("known") else title
    return "\n".join([
        "--- Copied from Everstead (personal details removed) ---",
        f"System: {distro} · Desktop: {desktop_text}",
        f"Everstead's reading: {reading_text}",
        "-" * 54,
    ])


def forum_text(text: str, reading: Mapping[str, str], system: Mapping[str, str],
               details: Optional[PersonalDetails] = None) -> str:
    """Header plus the cleaned message: exactly what "Copy for a help forum" copies."""
    details = details if details is not None else personal_details()
    body = clean(text, details).strip()
    return header(system, reading) + "\n" + body + "\n"
