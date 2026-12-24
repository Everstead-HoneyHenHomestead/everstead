# SPDX-License-Identifier: GPL-3.0-or-later
"""The printable one-page Recovery Kit (VAULT.md decision 2a).

The kit is built as simple HTML and drawn by Qt into a PDF. Printing hands
that PDF to the chosen printer (horizon/system/printers.py) from a private
temporary file (0600, in a 0700 folder) that is removed as soon as the
printer system has it. Saving it as a file happens only when the user asks,
after a warning, and is written owner-only too. Nothing about the kit is kept
anywhere else: not in logs, history or notifications.

There is deliberately no print dialog: on Wayland the toolkit's dialog could
open unseen and still block every click in Everstead's window.
"""

from __future__ import annotations

import html
import os
import shutil
import tempfile
import time
from pathlib import Path

from . import recovery_key

TITLE = "Everstead Password Vault: Recovery Kit"
JOB_TITLE = "Everstead Recovery Kit"


def kit_html(words: list[str], when: float) -> str:
    """The kit page: the 8 words, what they're for, where to keep them, how to use them."""
    date = time.strftime("%d %B %Y", time.localtime(when)).lstrip("0")
    cells = []
    for row in range(4):
        cells.append("<tr>" + "".join(
            f'<td style="padding:6px 18px 6px 0;"><span style="font-size:13pt;color:#555;">'
            f'{n + 1}.</span>&nbsp;<span style="font-size:22pt;font-weight:bold;">'
            f"{html.escape(words[n])}</span></td>"
            for n in (row, row + 4)) + "</tr>")
    typed = html.escape(recovery_key.join(words))
    return f"""
<html><body style="font-family:sans-serif;font-size:11pt;color:#111;">
<h1 style="font-size:20pt;margin-bottom:2px;">{TITLE}</h1>
<p style="color:#444;margin-top:0;">Made on {html.escape(date)}</p>
<p><b>This page opens your password vault.</b> If you forget your everyday password, or
your computer stops working, these 8 words are the only way to get your passwords back.
<b>If this page and your everyday password are both lost, nobody can open the vault:
not you, not Everstead, not anyone.</b></p>
<h2 style="font-size:14pt;">Your Recovery Key</h2>
<table cellspacing="0">{''.join(cells)}</table>
<p style="margin-top:10px;">Typed together (for KeePassXC):<br>
<span style="font-family:monospace;font-size:13pt;">{typed}</span></p>
<h2 style="font-size:14pt;">Where to keep it</h2>
<p>With your important papers (passport, birth certificate), <b>not on your computer</b>
and not in a photo on your phone. Anyone who has this page can open your vault.</p>
<h2 style="font-size:14pt;">How to use it</h2>
<p><b>In Everstead:</b> open Passwords, choose <i>Use my Recovery Key</i>, type the 8 words
(capitals and spaces don't matter), then choose a new everyday password.</p>
<p><b>On any other computer:</b> install KeePassXC (free, from keepassxc.org), open your vault
backup (a file named like <i>Everstead vault 2026-12-05 14-30-12.kdbx</i>) and type the words
exactly as on the "Typed together" line: small letters, with a hyphen between the words.</p>
<p style="color:#444;">If you make a new Recovery Key in Everstead, this page stops opening your
vault. Everstead will ask you to print a new one.</p>
</body></html>
"""


def _document(words: list[str], when: float):
    from PySide6.QtGui import QTextDocument

    document = QTextDocument()
    document.setHtml(kit_html(words, when))
    return document


def pdf_bytes(words: list[str], when: float) -> bytes:
    """The kit as a one-page PDF, made in memory."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMarginsF
    from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setTitle(TITLE)
    writer.setCreator("Everstead")
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4),
                                     QPageLayout.Orientation.Portrait, QMarginsF(18, 18, 18, 18),
                                     QPageLayout.Unit.Millimeter))
    _document(words, when).print_(writer)
    del writer
    buffer.close()
    return bytes(data.data())


def save_pdf(path: str | os.PathLike, data: bytes) -> Path:
    """Write the kit PDF owner-only (0600). Only called when the user asked."""
    target = Path(path)
    if target.suffix.lower() != ".pdf":
        target = target.with_name(target.name + ".pdf")
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
    os.chmod(target, 0o600)
    return target


def _private_temp_folder() -> Path:
    """A new 0700 folder in the user's own runtime folder (memory, not disk,
    on Ubuntu-family systems), or the normal temporary folder if there's none."""
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    base = runtime if runtime and os.path.isdir(runtime) else None
    return Path(tempfile.mkdtemp(prefix="everstead-print-", dir=base))


def print_pdf(printers, printer: str, data: bytes) -> None:
    """Print the kit PDF on ``printer`` (a name from ``printers.list()``).
    The temporary copy is always removed, whatever happens."""
    folder = _private_temp_folder()
    try:
        path = save_pdf(folder / "kit.pdf", data)
        printers.print_file(printer, str(path), JOB_TITLE)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
