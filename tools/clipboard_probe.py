# SPDX-License-Identifier: GPL-3.0-or-later
"""Clipboard probe: shows what is on the clipboard right now, read-only.

For finding out exactly what the Files app puts on the clipboard for a
cut or copy (and what other apps see when Horizon copies or cuts).
It changes nothing: it only reads the clipboard and prints it.

How to use it:
  1. In Files, right-click a file and choose Cut (or press Ctrl+X).
  2. Open Terminal and run:
       cd <your Everstead folder> && .venv/bin/python tools/clipboard_probe.py
  3. A small window opens for a moment (on Wayland an app has to be in
     front to read the clipboard), the result is printed, and the window
     closes by itself. The result is also saved to
     tools/clipboard_probe_last.txt.

Add --x11 to read it the way an older (X11) app sees it.
Nothing is sent anywhere. Only the first 2,000 bytes of each format are
shown, so don't run it while a password is on the clipboard.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

if "--x11" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from horizon.system import file_clipboard as fc  # noqa: E402

SHOW_BYTES = 2000


def report() -> str:
    board = QGuiApplication.clipboard()
    data = board.mimeData()
    lines = [f"Display system: {QGuiApplication.platformName()}"
             f"  (session: {os.environ.get('XDG_SESSION_TYPE', '?')},"
             f" desktop: {os.environ.get('XDG_CURRENT_DESKTOP', '?')})"]
    if data is None or not data.formats():
        lines.append("The clipboard is empty (or this window couldn't read it).")
        return "\n".join(lines)
    formats = list(data.formats())
    lines.append(f"Formats offered ({len(formats)}):")
    lines.extend(f"  - {name}" for name in formats)
    found: dict[str, bytes] = {}
    for name in formats:
        raw = bytes(data.data(name))
        if name in fc.FILE_FORMATS + (fc.KDE_CUT,) + fc.TEXT_FORMATS:
            found[name] = raw
        lines.append("")
        lines.append(f"=== {name}  ({len(raw)} bytes)")
        shown = raw[:SHOW_BYTES]
        lines.append("  raw:  " + repr(shown) + (" ..." if len(raw) > SHOW_BYTES else ""))
        if not name.startswith("image/"):
            lines.append("  text: " + shown.decode("utf-8", "replace").replace("\n", "\n        "))
    # What Horizon would make of it (plain text only counts in older Files' exact form).
    usable = {k: v for k, v in found.items()
              if k not in fc.TEXT_FORMATS or fc.nautilus_text(v) is not None}
    got = fc.decode(usable)
    lines.append("")
    lines.append("=== What Horizon's Paste would do")
    if not got.has_files:
        lines.append("  Nothing: there are no files on the clipboard.")
    else:
        lines.append(f"  {'Move' if got.mode == fc.CUT else 'Copy'} {len(got.paths)} item(s)"
                     f"; {got.refused} address(es) refused.")
        lines.extend(f"    {path}" for path in got.paths[:20])
    return "\n".join(lines)


def main() -> int:
    app = QApplication(sys.argv[:1])
    window = QLabel("Reading the clipboard… (read-only)")
    window.setAlignment(Qt.AlignCenter)
    window.setWindowTitle("Clipboard probe")
    window.resize(360, 90)
    window.show()
    window.raise_()
    window.activateWindow()
    done = {"printed": False}

    def read_now():
        if done["printed"]:
            return
        done["printed"] = True
        text = report()
        print(text, flush=True)
        try:
            (HERE / "clipboard_probe_last.txt").write_text(text + "\n", encoding="utf-8")
            print(f"\n(Saved to {HERE / 'clipboard_probe_last.txt'})", flush=True)
        except OSError:
            pass
        QTimer.singleShot(400, app.quit)

    # On Wayland the clipboard can only be read once the window is in front.
    app.applicationStateChanged.connect(
        lambda state: QTimer.singleShot(300, read_now) if state == Qt.ApplicationActive else None)
    QTimer.singleShot(2500, read_now)          # read anyway if focus never comes
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
