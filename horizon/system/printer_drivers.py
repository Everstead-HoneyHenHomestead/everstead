# SPDX-License-Identifier: GPL-3.0-or-later
"""Which driver a printer needs, for printers that can't print without one
(Fix my printer; Dec 26, 0.6.17).

Most printers from the last ten years print "driverless" (IPP Everywhere,
AirPrint, IPP over USB): Fix my printer sets those up with no driver at all.
Older or cheaper ones need their maker's driver. Where a free driver is
packaged by the system, Everstead names the package so it can be installed
through the usual approval card (horizon/system/missing_tools.py). Where
there isn't one, it says the maker provides it on its website; Everstead
never downloads drivers from websites itself.

The package names are the same on Ubuntu, Zorin, Linux Mint and Pop!_OS.
Nothing here is specific to one printer: makers are recognised from the USB
vendor id or the printer's name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# USB vendor ids of printer makers (from the USB ID list).
USB_VENDORS = {
    "03f0": "HP", "04f9": "Brother", "04b8": "Epson", "04e8": "Samsung", "04a9": "Canon",
    "0924": "Xerox", "0922": "Dymo", "043d": "Lexmark", "0482": "Kyocera", "05ca": "Ricoh",
    "06bc": "OKI", "132b": "Konica Minolta", "0a5f": "Zebra", "04da": "Panasonic",
}

MAKER_WORDS = {
    "hp": "HP", "hewlett": "HP", "brother": "Brother", "epson": "Epson", "samsung": "Samsung",
    "canon": "Canon", "xerox": "Xerox", "dymo": "Dymo", "lexmark": "Lexmark", "kyocera": "Kyocera",
    "ricoh": "Ricoh", "oki": "OKI", "konica": "Konica Minolta", "minolta": "Konica Minolta",
}


@dataclass(frozen=True)
class DriverHint:
    package: str           # "" when no free driver is packaged
    title: str             # "HP's printer driver (HPLIP)"
    note: str = ""         # said when there's no package


PACKAGES = {
    "hplip": "HP's printer driver (HPLIP)",
    "printer-driver-brlaser": "the driver for Brother laser printers",
    "printer-driver-ptouch": "the driver for Brother label printers",
    "printer-driver-escpr": "the driver for Epson printers",
    "printer-driver-splix": "the driver for Samsung and Xerox printers",
    "printer-driver-gutenprint": "Gutenprint, drivers for many inkjet printers",
    "printer-driver-dymo": "the driver for Dymo label printers",
    "printer-driver-oki": "the driver for OKI printers",
    "printer-driver-foo2zjs": "the driver for Konica Minolta and older HP laser printers",
    "openprinting-ppds": "OpenPrinting drivers for many office printers",
}


def maker_of(vendor_id: str = "", *names: str) -> str:
    """"HP", "Brother"… from the USB vendor id, else from the printer's names."""
    found = USB_VENDORS.get((vendor_id or "").lower())
    if found:
        return found
    for name in names:
        for word in re.split(r"[^a-z]+", (name or "").lower()):
            if word in MAKER_WORDS:
                return MAKER_WORDS[word]
    return ""


def _website(maker: str) -> DriverHint:
    who = maker or "Its maker"
    return DriverHint("", "", f"{who} provides the driver for this printer on its website.")


def driver_for(maker: str, model: str) -> DriverHint:
    """The free driver package for this printer, or a note saying where its driver comes from."""
    model_l = (model or "").lower()
    if maker == "HP":
        return DriverHint("hplip", PACKAGES["hplip"])
    if maker == "Brother":
        if re.search(r"\b(pt|ql)-|p-touch", model_l):
            return DriverHint("printer-driver-ptouch", PACKAGES["printer-driver-ptouch"])
        if re.search(r"\b(mfc|dcp)-?j", model_l):
            return _website("Brother")                      # inkjets: Brother's own driver
        return DriverHint("printer-driver-brlaser", PACKAGES["printer-driver-brlaser"])
    if maker == "Epson":
        return DriverHint("printer-driver-escpr", PACKAGES["printer-driver-escpr"])
    if maker in ("Samsung", "Xerox"):
        return DriverHint("printer-driver-splix", PACKAGES["printer-driver-splix"])
    if maker == "Canon":
        if re.search(r"\b(lbp|ufr|i-sensys|imagerunner|imageclass)|\bmf\s?\d|\bd\d{3}\b", model_l):
            return _website("Canon")                        # UFR II lasers: Canon's own driver
        return DriverHint("printer-driver-gutenprint", PACKAGES["printer-driver-gutenprint"])
    if maker == "Dymo":
        return DriverHint("printer-driver-dymo", PACKAGES["printer-driver-dymo"])
    if maker == "OKI":
        return DriverHint("printer-driver-oki", PACKAGES["printer-driver-oki"])
    if maker == "Konica Minolta":
        return DriverHint("printer-driver-foo2zjs", PACKAGES["printer-driver-foo2zjs"])
    if maker in ("Kyocera", "Ricoh", "Lexmark"):
        return DriverHint("openprinting-ppds", PACKAGES["openprinting-ppds"])
    return _website(maker)
