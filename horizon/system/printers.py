# SPDX-License-Identifier: GPL-3.0-or-later
"""The PC's printers, through CUPS's own command-line tools (lpstat, lp).

Everstead prints without the toolkit's print dialog: on Wayland that dialog
could open where nobody saw it (behind Everstead or on another screen) while
still blocking every click in Everstead's window. Instead Everstead lists the
printers itself and hands a finished PDF to ``lp``.

CUPS and its ``lpstat``/``lp`` tools are the same on Zorin, Mint, Ubuntu and
Pop!_OS (package ``cups-client``). If they're missing, Everstead says printing
isn't available. Printer names only ever come from ``lpstat``'s own list;
nothing typed by the user goes on a command line.

Everything here can be slow (a network printer, a busy CUPS), so it is only
called from background threads.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Optional

LIST_TIMEOUT = 10
PRINT_TIMEOUT = 60

Runner = Callable[..., subprocess.CompletedProcess]
Which = Callable[[str], Optional[str]]


@dataclass(frozen=True)
class Printer:
    name: str          # CUPS's name, e.g. "Canon_D570_USB"
    label: str         # for people, e.g. "Canon D570 USB"
    default: bool
    ready: bool        # False if CUPS has it paused (disabled)

    def as_dict(self) -> dict:
        return {"name": self.name, "label": self.label, "isDefault": self.default,
                "ready": self.ready}


class PrintFailed(Exception):
    """lp refused the job. The message is plain language."""


class Unavailable(Exception):
    """This PC has no CUPS tools (or CUPS isn't answering)."""


def _env() -> dict:
    # Fixed English output, so the lines can be read the same on every PC.
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


class CupsPrinters:
    """Lists printers and prints a file. ``run`` and ``which`` can be replaced
    in tests; nothing else touches the system."""

    def __init__(self, run: Runner = subprocess.run, which: Which = shutil.which) -> None:
        self._run = run
        self._which = which

    def _tool(self, name: str) -> str:
        path = self._which(name)
        if not path:
            raise Unavailable(name)
        return path

    def _call(self, args: list[str], timeout: int) -> subprocess.CompletedProcess:
        try:
            return self._run(args, capture_output=True, text=True, timeout=timeout, env=_env(),
                             stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as error:
            raise Unavailable(args[0]) from error

    def list(self) -> list[Printer]:
        """Every printer CUPS knows, the default first. Raises Unavailable."""
        lpstat = self._tool("lpstat")
        names = [line.strip() for line in self._call([lpstat, "-e"], LIST_TIMEOUT).stdout.splitlines()
                 if line.strip()]
        default = ""
        for line in self._call([lpstat, "-d"], LIST_TIMEOUT).stdout.splitlines():
            if line.startswith("system default destination:"):
                default = line.split(":", 1)[1].strip()
        details = _details(self._call([lpstat, "-l", "-p"], LIST_TIMEOUT).stdout)
        printers = []
        for name in names:
            base = name.split("/", 1)[0]           # "Name/instance" shares its printer's state
            description, ready = details.get(base, ("", True))
            label = (description or name).replace("_", " ").strip() or name
            if "/" in name:
                label += f" ({name.split('/', 1)[1]})"
            printers.append(Printer(name, label, name == default, ready))
        printers.sort(key=lambda p: (not p.default, p.label.lower()))
        return printers

    def print_file(self, printer: str, path: str, title: str) -> None:
        """Send a PDF to a printer named by ``list``. lp copies the file to
        CUPS before it returns, so the caller may delete it straight after.
        Raises PrintFailed or Unavailable."""
        lp = self._tool("lp")
        result = self._call([lp, "-d", printer, "-t", title, "--", path], PRINT_TIMEOUT)
        if result.returncode != 0:
            raise PrintFailed("The printer didn't accept the page.")


def _details(text: str) -> dict[str, tuple[str, bool]]:
    """Description and enabled/disabled per printer, from ``lpstat -l -p``."""
    found: dict[str, tuple[str, bool]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("printer "):
            parts = line.split()
            if len(parts) >= 3:
                current = parts[1]
                found[current] = ("", "disabled" not in line)
        elif current and line.strip().startswith("Description:"):
            description = line.split(":", 1)[1].strip()
            found[current] = (description, found[current][1])
    return found
