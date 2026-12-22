# SPDX-License-Identifier: GPL-3.0-or-later
"""Files on the system clipboard, in the formats file managers use.

Copy or Cut in Files (Nautilus), Nemo, Caja or Everstead puts these on the
clipboard:

- "text/uri-list": one file:// address per line (lines end in CRLF;
  lines starting with "#" are comments). Every file manager reads it.
- "x-special/gnome-copied-files": the word "copy" or "cut", then one
  file:// address per line. GNOME's Files, Nemo and Caja use it to know
  whether Paste should copy or move.
- "application/x-kde-cutselection": "1" when the files were cut (KDE's
  Dolphin). Written for Dolphin, read as a hint.
- Plain text starting exactly with the line "x-special/nautilus-clipboard",
  then "copy" or "cut", then file:// lines: what older Files (Nautilus
  3.30 to 43) put on the clipboard. Read only when it starts exactly so;
  written for a cut.

Everstead writes all of them. For a copy, the plain text is the paths, so
pasting into a text editor gives the file's location; for a cut it is
the Nautilus text above. When pasting, any other plain text is never
turned into paths, and only local file:// addresses count (no other
computer, no other kind of address).

No Qt here: the Qt side (QClipboard) is in horizon/file_actions.py.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping
from urllib.parse import quote, unquote_to_bytes, urlsplit

URI_LIST = "text/uri-list"
GNOME_FILES = "x-special/gnome-copied-files"
KDE_CUT = "application/x-kde-cutselection"
PLAIN_TEXT = "text/plain"
PLAIN_TEXT_UTF8 = "text/plain;charset=utf-8"
TEXT_FORMATS = (PLAIN_TEXT, PLAIN_TEXT_UTF8)
FILE_FORMATS = (GNOME_FILES, URI_LIST)
NAUTILUS_HEADER = "x-special/nautilus-clipboard"

COPY = "copy"
CUT = "cut"
MAX_BYTES = 4 * 1024 * 1024      # a clipboard this big isn't a list of files
MAX_ITEMS = 10_000


def path_to_uri(path: str | os.PathLike) -> str:
    """"/home/u/My file.txt" -> "file:///home/u/My%20file.txt"."""
    raw = os.fsencode(os.path.abspath(os.fspath(path)))
    return "file://" + quote(raw, safe="/-._~!$&'()*+,;=:@")


def uri_to_path(uri: str) -> Path | None:
    """A local file:// address -> its path, or None for anything else
    (other computers, http://, smb://, relative or odd addresses)."""
    if not isinstance(uri, str) or not uri or len(uri) > 8192:
        return None
    try:
        parts = urlsplit(uri.strip())
    except ValueError:
        return None
    if parts.scheme.lower() != "file" or parts.netloc.lower() not in ("", "localhost"):
        return None
    if parts.query or parts.fragment or not parts.path.startswith("/"):
        return None
    raw = unquote_to_bytes(parts.path)
    if b"\0" in raw:
        return None
    return Path(os.fsdecode(raw))


def encode(paths: Iterable[str | os.PathLike], mode: str) -> dict[str, bytes]:
    """The clipboard formats for these files, copied or cut."""
    if mode not in (COPY, CUT):
        raise ValueError("mode must be copy or cut")
    items = [os.fspath(path) for path in paths]
    uris = [path_to_uri(path) for path in items]
    if mode == CUT:
        text = "".join(line + "\n" for line in [NAUTILUS_HEADER, mode] + uris).encode("ascii")
    else:
        text = "\n".join(items).encode("utf-8", "surrogateescape")
    return {
        URI_LIST: "".join(uri + "\r\n" for uri in uris).encode("ascii"),
        GNOME_FILES: "\n".join([mode] + uris).encode("ascii"),   # no empty lines: Files refuses them
        KDE_CUT: b"1" if mode == CUT else b"0",
        PLAIN_TEXT: text,
        PLAIN_TEXT_UTF8: text,
    }


def nautilus_text(data: bytes | None) -> tuple[str, list[str]] | None:
    """Plain text in older Files' clipboard form -> (mode, addresses), or
    None for any other text. It must start exactly with the header line,
    then "copy" or "cut"; nothing else is ever read from plain text."""
    if not data or len(data) > MAX_BYTES or not data.startswith(NAUTILUS_HEADER.encode() + b"\n"):
        return None
    lines = _lines(data)
    if len(lines) < 2 or lines[1] not in (COPY, CUT):
        return None
    return lines[1], [line for line in lines[2:] if line]


@dataclass
class ClipboardFiles:
    """What a paste would get from the clipboard."""

    mode: str = COPY
    paths: list[Path] = field(default_factory=list)
    refused: int = 0             # addresses that aren't local files
    has_files: bool = False      # a file format was there at all


def _lines(data: bytes) -> list[str]:
    text = data.decode("utf-8", "replace")
    return [line.strip() for line in text.replace("\r\n", "\n").split("\n")]


def decode(formats: Mapping[str, bytes]) -> ClipboardFiles:
    """The files on the clipboard. GNOME's format wins (it says copy or
    cut), then older Files' plain text (only if it starts exactly with
    "x-special/nautilus-clipboard"); otherwise text/uri-list, as a copy
    unless KDE says it was cut. Any other plain text is ignored."""
    result = ClipboardFiles()
    gnome = formats.get(GNOME_FILES)
    uri_list = formats.get(URI_LIST)
    uris: list[str] = []
    if gnome and len(gnome) <= MAX_BYTES:
        lines = [line for line in _lines(gnome) if line]
        if lines and lines[0] in (COPY, CUT):
            result.mode = lines[0]
            uris = lines[1:]
            result.has_files = True
    if not result.has_files:
        for name in TEXT_FORMATS:
            found = nautilus_text(formats.get(name))
            if found:
                result.mode, uris = found
                result.has_files = True
                break
    if not result.has_files and uri_list and len(uri_list) <= MAX_BYTES:
        uris = [line for line in _lines(uri_list) if line and not line.startswith("#")]
        result.has_files = True
        if (formats.get(KDE_CUT) or b"").strip() == b"1":
            result.mode = CUT
    for uri in uris[:MAX_ITEMS]:
        path = uri_to_path(uri)
        if path is None:
            result.refused += 1
        elif path not in result.paths:
            result.paths.append(path)
    result.refused += max(0, len(uris) - MAX_ITEMS)
    return result

