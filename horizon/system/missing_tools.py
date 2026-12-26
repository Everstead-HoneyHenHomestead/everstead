# SPDX-License-Identifier: GPL-3.0-or-later
"""Free system packages Everstead offers to install when a feature needs one
("Install missing tools"). Only packages in this list can be installed
this way, and always through PackageKit and an approval card.

The package names are the same on Ubuntu, Zorin, Linux Mint and Pop!_OS.
A distro that names one differently gets an entry in RENAMED.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class MissingTool:
    package: str
    title: str          # what the user sees: "exFAT drive tools"
    purpose: str        # "lets Everstead format drives as exFAT"


TOOLS: dict[str, MissingTool] = {tool.package: tool for tool in (
    MissingTool("exfatprogs", "exFAT drive tools", "Lets Everstead format drives as exFAT."),
    MissingTool("dosfstools", "FAT32 drive tools", "Lets Everstead format drives as FAT32."),
    MissingTool("e2fsprogs", "Linux drive tools", "Lets Everstead format drives for Linux (ext4)."),
    MissingTool("appstream", "App catalog tools", "Lets Everstead search for apps to install."),
    MissingTool("flatpak", "Flatpak", "Lets Everstead install apps from Flathub."),
    # Printer drivers, offered by Fix my printer for printers that can't print
    # without one (horizon/system/printer_drivers.py; 0.6.17).
    MissingTool("hplip", "HP's printer driver (HPLIP)", "Lets HP printers print."),
    MissingTool("printer-driver-brlaser", "Brother laser printer driver", "Lets Brother laser printers print."),
    MissingTool("printer-driver-ptouch", "Brother label printer driver", "Lets Brother label printers print."),
    MissingTool("printer-driver-escpr", "Epson printer driver", "Lets Epson printers print."),
    MissingTool("printer-driver-splix", "Samsung and Xerox printer driver", "Lets Samsung and Xerox printers print."),
    MissingTool("printer-driver-gutenprint", "Gutenprint printer drivers", "Lets many inkjet printers print."),
    MissingTool("printer-driver-dymo", "Dymo label printer driver", "Lets Dymo label printers print."),
    MissingTool("printer-driver-oki", "OKI printer driver", "Lets OKI printers print."),
    MissingTool("printer-driver-foo2zjs", "Konica Minolta and older HP laser driver",
                "Lets Konica Minolta and some older HP laser printers print."),
    MissingTool("openprinting-ppds", "OpenPrinting printer drivers", "Lets many office printers print."),
)}

# {os-release ID: {package: that distro's name}}. None needed yet.
RENAMED: dict[str, dict[str, str]] = {}


def tool(package: str, os_release: Mapping[str, str] | None = None) -> MissingTool | None:
    """The tool for a package Everstead said was missing, or None if it's not offered."""
    found = TOOLS.get(package)
    if found is None:
        return None
    renamed = RENAMED.get((os_release or {}).get("ID", ""), {}).get(package)
    return MissingTool(renamed, found.title, found.purpose) if renamed else found
