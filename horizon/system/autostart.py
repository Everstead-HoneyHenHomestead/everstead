# SPDX-License-Identifier: GPL-3.0-or-later
"""'Start Everstead when I log in': an autostart entry in ~/.config/autostart.

The entry is a standard freedesktop ``.desktop`` file, which GNOME (Zorin,
Ubuntu), Cinnamon (Mint), COSMIC (Pop!_OS), KDE, MATE and Xfce all read. It
starts Everstead with ``--tray`` so it waits in the tray instead of opening a
window at login. Everstead only ever removes an entry it wrote itself (marked
with ``X-Everstead-Autostart=true``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Sequence

FILE_NAME = "everstead.desktop"
MARKER = "X-Everstead-Autostart=true"
# Horizon's entry from before the rename (0.5.x): moved by horizon/migration.py.
OLD_FILE_NAME = "horizon.desktop"
OLD_MARKER = "X-Horizon-Autostart=true"
TRAY_ARGUMENT = "--tray"
PROJECT_DIR = Path(__file__).resolve().parent.parent.parent

# Characters that make a desktop-entry Exec argument need quoting.
_RESERVED = set(' \t\n"\'\\><~|&;$*?#()`')


def autostart_folder(environ: Mapping[str, str] | None = None) -> Path:
    """$XDG_CONFIG_HOME/autostart, or ~/.config/autostart."""
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart"


def entry_path(environ: Mapping[str, str] | None = None) -> Path:
    return autostart_folder(environ) / FILE_NAME


def quote_argument(argument: str) -> str:
    """Quote one Exec argument as the Desktop Entry spec says."""
    text = argument.replace("%", "%%")
    if any(character in _RESERVED for character in text):
        for special in ("\\", '"', "`", "$"):
            text = text.replace(special, "\\" + special)
        text = f'"{text}"'
    # The whole value is then a desktop-entry string: backslashes are doubled.
    return text.replace("\\", "\\\\")


def launch_command(python: str | None = None, main: Path | None = None) -> list[str]:
    """How Everstead is started at login: this Python, main.py, --tray."""
    return [python or sys.executable, str(main or PROJECT_DIR / "main.py"), TRAY_ARGUMENT]


def entry_text(command: Sequence[str], icon: Path) -> str:
    """The autostart file's contents."""
    exec_line = " ".join(quote_argument(part) for part in command)
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=Everstead",
        "Comment=Start Everstead in the tray when you log in",
        f"Exec={exec_line}",
        f"Path={quote_path(PROJECT_DIR)}",
        f"Icon={quote_path(icon)}",
        "Terminal=false",
        "X-GNOME-Autostart-enabled=true",
        MARKER,
        "",
    ])


def default_icon() -> Path:
    from horizon.system import tray
    return tray.APP_ICON


def quote_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\")


def is_ours(path: Path) -> bool:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return MARKER in lines or OLD_MARKER in lines
    except OSError:
        return False


def is_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """True if Everstead's own autostart entry is there and not switched off."""
    path = entry_path(environ)
    if path.is_symlink() or not is_ours(path):
        return False
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "Hidden=true" not in lines and "X-GNOME-Autostart-enabled=false" not in lines


def enable(icon: Path, command: Sequence[str] | None = None,
           environ: Mapping[str, str] | None = None) -> str:
    """Write the entry. Returns "" or a plain-language problem."""
    path = entry_path(environ)
    if (path.exists() or path.is_symlink()) and not is_ours(path):
        return ("There's already a start-up entry called everstead.desktop that Everstead didn't make, "
                "so Everstead left it alone.")
    text = entry_text(command or launch_command(), icon)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{FILE_NAME}.tmp")
        temporary.write_text(text, encoding="utf-8")
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except OSError:
        return "Everstead couldn't save the start-up setting. Is your home folder full?"
    return ""


def disable(environ: Mapping[str, str] | None = None) -> str:
    """Remove Everstead's entry (only if Everstead wrote it)."""
    path = entry_path(environ)
    if not path.exists() and not path.is_symlink():
        return ""
    if path.is_symlink() or not is_ours(path):
        return "The start-up entry wasn't made by Everstead, so Everstead left it alone."
    try:
        path.unlink()
    except OSError:
        return "Everstead couldn't remove the start-up setting."
    return ""


def refresh(icon: Path, command: Sequence[str] | None = None,
            environ: Mapping[str, str] | None = None) -> None:
    """If the entry is on but points somewhere old (Everstead moved), rewrite it."""
    if not is_enabled(environ):
        return
    path = entry_path(environ)
    wanted = entry_text(command or launch_command(), icon)
    try:
        if path.read_text(encoding="utf-8") != wanted:
            enable(icon, command, environ)
    except OSError:
        pass
