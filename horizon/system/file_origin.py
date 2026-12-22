# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a downloaded file came from.

Web browsers on Linux (Firefox, Chrome and others) record a download's
address in an extended attribute of the file, `user.xdg.origin.url`.
Everstead reads it (read-only) to say "Downloaded from example.com". Only the
site's name is shown: the full address can hold private details.

Files copied from a USB stick, unpacked from a zip, or on a drive that
doesn't keep these attributes simply have no origin.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

ORIGIN_ATTRIBUTE = "user.xdg.origin.url"
MAX_URL_BYTES = 4096


def read_origin_url(path: str | Path,
                    getxattr: Callable[[str, str], bytes] | None = None) -> str:
    """The address the file was downloaded from, or "" if it doesn't say."""
    getxattr = getxattr or getattr(os, "getxattr", None)
    if getxattr is None:
        return ""
    try:
        raw = getxattr(str(path), ORIGIN_ATTRIBUTE)
    except (OSError, ValueError):
        return ""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_URL_BYTES:
        return ""
    return bytes(raw).split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def site_of(url: str) -> str:
    """The site's name from an address: "https://www.example.com/a?b" -> "example.com"."""
    try:
        parts = urlsplit(url or "")
        host = parts.hostname or ""
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https", "ftp", "ftps") or not host:
        return ""
    host = host.rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    if not all(ch.isalnum() or ch in ".-:" for ch in host):
        return ""
    return host


def day_text(timestamp: float, now: float) -> str:
    """ "5 Dec" this year, "5 Dec 2025" otherwise."""
    when = datetime.fromtimestamp(timestamp)
    text = f"{when.day} {when.strftime('%b')}"
    if when.year != datetime.fromtimestamp(now).year:
        text += f" {when.year}"
    return text


def origin_sentence(path: str | Path, now: float,
                    getxattr: Callable[[str, str], bytes] | None = None) -> str:
    """ "Downloaded from example.com on 5 Dec", or "" if the file doesn't say."""
    site = site_of(read_origin_url(path, getxattr))
    if not site:
        return ""
    try:
        when = os.stat(path).st_mtime
    except OSError:
        return f"Downloaded from {site}"
    return f"Downloaded from {site} on {day_text(when, now)}"
