# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix my printer: find out why printing doesn't work (Dec 26, 0.6.17).

Read-only. Everything comes from CUPS's own tools (``lpstat``, ``lpoptions``,
``ippfind``) and from the USB devices the kernel lists in ``/sys``. Nothing
here changes anything; the fixes live in ``horizon/printer_service.py`` and
only run after the person approves them.

The checks, in order:
  1. Is the print service (CUPS) running?
  2. Which printers are set up, and is any paused, refusing jobs or broken?
  3. Are print jobs stuck in the queue?
  4. Is the printer actually there (USB plugged in / seen on the network)?
  5. Did a printer lose its driver (it happens after some updates)? Most
     printers from the last ten years print without a driver ("driverless",
     IPP Everywhere): for a USB printer through ipp-usb, which shows it as a
     network printer on this computer only. Re-adding it that way is the fix
     that works by hand (a Canon D570 was the first test case).
  6. A printer that can't print without a driver: say it needs its maker's
     driver, offer the free driver package where one is known
     (horizon/system/printer_drivers.py) and point to Printers settings.

CUPS and these tools are the same on Zorin, Mint, Ubuntu and Pop!_OS
(cups-client, cups-ipp-utils, ipp-usb). If one is missing, that check is
skipped and the others still run.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote, urlsplit

from horizon.system import printer_drivers

TIMEOUT = 15
FIND_SECONDS = 3                       # how long ippfind listens for printers
NAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,127}$")
URI_RE = re.compile(r"^ipps?://[^\s'\"\\<>]{3,500}$")
DRIVERLESS_MODELS = ("ipp everywhere", "driverless", "everywhere")
# CUPS state reasons that mean the driver itself is broken or missing.
DRIVER_REASONS = ("cups-missing-filter", "cups-insecure-filter", "cups-filter-crashed")
DRIVER_MESSAGES = ("filter failed", "missing filter", "unable to locate printer driver", "no ppd",
                   "unable to open ppd", "unsupported document-format")
OFFLINE_REASONS = ("offline-report", "connecting-to-device", "timed-out")


@dataclass
class Queue:
    """One printer as CUPS has it set up ("queue")."""
    name: str
    description: str = ""
    uri: str = ""
    model: str = ""                    # printer-make-and-model
    enabled: bool = True               # False: paused ("disabled")
    accepting: bool = True             # False: refusing new jobs
    reasons: list = field(default_factory=list)
    message: str = ""                  # CUPS's last message about it
    default: bool = False
    jobs: int = 0

    @property
    def kind(self) -> str:
        """How it's connected: usb, usb-driverless, automatic, network or other."""
        uri = self.uri.lower()
        if uri.startswith("usb:"):
            return "usb"
        if uri.startswith("implicitclass:"):
            return "automatic"
        if is_local_ipp_usb(uri):
            return "usb-driverless"
        if uri.split(":", 1)[0] in ("ipp", "ipps", "dnssd", "socket", "lpd", "http", "https"):
            return "network"
        return "other"

    @property
    def driverless(self) -> bool:
        return any(word in self.model.lower() for word in DRIVERLESS_MODELS) or self.kind == "automatic"

    @property
    def driver_broken(self) -> bool:
        if any(reason.startswith(DRIVER_REASONS) for reason in self.reasons):
            return True
        return any(text in self.message.lower() for text in DRIVER_MESSAGES)

    @property
    def offline(self) -> bool:
        return any(reason.startswith(OFFLINE_REASONS) for reason in self.reasons)

    @property
    def label(self) -> str:
        """A friendly name: "Canon D570" for "Canon_D570_USB"."""
        return friendly_name(self.description or self.name)


@dataclass
class UsbPrinter:
    """A printer plugged in by USB, from /sys (no tools needed)."""
    maker: str
    product: str
    driverless: bool                   # speaks IPP over USB (interface protocol 4)
    vendor_id: str = ""                # "03f0" (HP), to know its driver

    @property
    def label(self) -> str:
        words = [w for w in self.product.split() if w.lower() not in DRIVER_WORDS]
        product = " ".join(words)
        if product.lower().startswith(self.maker.lower()):
            return product.strip()
        return f"{self.maker} {product}".strip()


@dataclass
class FoundPrinter:
    """A driverless printer seen by ippfind (network, or USB through ipp-usb)."""
    name: str                          # "Canon D570 (USB)"
    uri: str                           # "ipp://my-pc.local:60000/ipp/print"
    model: str = ""                    # "Canon D570"

    @property
    def usb(self) -> bool:
        return self.name.endswith("(USB)") or is_local_ipp_usb(self.uri)

    @property
    def label(self) -> str:
        return self.model or self.name.replace(" (USB)", "")

    @property
    def setup_uri(self) -> str:
        """The address to set it up with. For a USB printer, its name on this computer
        ("ipp://Canon%20D570%20(USB)._ipp._tcp.local/", the form that works by hand):
        it keeps working if ipp-usb hands out a different port next time."""
        if self.usb and self.name.endswith("(USB)"):
            uri = f"ipp://{quote(self.name, safe='()')}._ipp._tcp.local/"
            if URI_RE.match(uri):
                return uri
        return self.uri


@dataclass
class Report:
    tools: bool = True                 # lpstat is installed
    running: bool = True               # the print service answers
    queues: list = field(default_factory=list)
    usb: list = field(default_factory=list)
    found: list = field(default_factory=list)
    can_find: bool = True              # ippfind is installed
    can_change: bool = True            # this account may change printers (lpadmin group)
    installed: dict = field(default_factory=dict)   # driver package -> installed?


# -- small helpers -------------------------------------------------------

# Words in printer names that are only the printer's language or range, for
# every maker ("UFRII", "PCL6", "PS", "series").
DRIVER_WORDS = ("ufrii", "ufr", "lt", "pcl", "pcl5", "pcl6", "ps", "series", "printer", "usb", "ipp", "gdi")

def friendly_name(name: str) -> str:
    text = name.replace("_", " ").strip()
    for tail in (" USB", " (USB)"):
        if text.endswith(tail):
            text = text[: -len(tail)]
    return text or name


def this_host() -> str:
    try:
        return socket.gethostname().split(".")[0].lower()
    except OSError:
        return ""


def is_local_ipp_usb(uri: str, host: Optional[str] = None) -> bool:
    """ipp-usb shows USB printers on this computer at ports 60000 and up."""
    uri = uri.lower()
    if "(usb)._ipp" in uri or "%20(usb)._ipp" in uri or "%28usb%29._ipp" in uri:
        return True
    try:
        parts = urlsplit(uri)
        hostname, port = (parts.hostname or ""), parts.port
    except ValueError:
        return False
    if not port or not 60000 <= port <= 60099:
        return False
    host = this_host() if host is None else host
    return hostname in ("localhost", "127.0.0.1", "::1") or (bool(host) and hostname in (host, host + ".local"))


def safe_queue_name(text: str) -> str:
    """A CUPS name from a printer's name: "Canon D570" -> "Canon_D570"."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")[:60]
    return name or "Printer"


def same_printer(a: str, b: str) -> bool:
    """Whether two names are the same printer ("Canon D570" / "D570 UFRII LT")."""
    def words(text):
        return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) > 1 and w not in DRIVER_WORDS}
    left, right = words(a), words(b)
    models = {w for w in left & right if any(ch.isdigit() for ch in w)}
    return bool(models)


def _in_admin_group(groups_of=None) -> bool:
    """CUPS lets members of lpadmin (Ubuntu's printer admins) change printers."""
    try:
        import grp

        names = groups_of() if groups_of else {grp.getgrgid(g).gr_name for g in os.getgroups()}
    except (KeyError, OSError, ImportError):
        return False
    return bool({"lpadmin", "root", "sys"} & set(names))


# -- reading ---------------------------------------------------------------

def _env() -> dict:
    env = dict(os.environ)
    env["LANG"] = env["LC_ALL"] = "C"
    return env


def default_run(argv: list, timeout: int = TIMEOUT) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=_env())
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return done.returncode, done.stdout


def parse_printers(text: str) -> list[Queue]:
    """``lpstat -l -p``: name, enabled, description, alerts and CUPS's message."""
    queues: list[Queue] = []
    current: Optional[Queue] = None
    for line in text.splitlines():
        head = re.match(r"^printer (\S+) (?:is |now )?(.*)$", line)
        if head:
            current = Queue(name=head.group(1))
            current.enabled = not head.group(2).startswith("disabled")
            queues.append(current)
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("Description:"):
            current.description = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Alerts:"):
            alerts = stripped.split(":", 1)[1].split()
            current.reasons += [a for a in alerts if a != "none"]
        elif line.startswith("\t") and not line.startswith("\t\t") and ":" not in stripped and stripped \
                and not current.message and stripped not in ("Banner required",):
            current.message = stripped           # e.g. "Filter failed", "Paused"
    return queues


def parse_accepting(text: str) -> dict[str, bool]:
    result = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            result[parts[0]] = parts[1] == "accepting"
    return result


def parse_uris(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        match = re.match(r"^device for (\S+): (\S+)", line)
        if match:
            result[match.group(1)] = match.group(2)
    return result


def parse_default(text: str) -> str:
    match = re.search(r"system default destination: (\S+)", text)
    return match.group(1) if match else ""


def parse_jobs(text: str) -> dict[str, int]:
    """``lpstat -o``: how many jobs wait on each printer ("Canon_D570-12 user ...")."""
    counts: dict[str, int] = {}
    for line in text.splitlines():
        first = line.split(" ", 1)[0]
        if "-" in first:
            printer = first.rsplit("-", 1)[0]
            counts[printer] = counts.get(printer, 0) + 1
    return counts


def parse_options(text: str) -> tuple[str, list]:
    """``lpoptions -p NAME``: the make and model, and the state reasons."""
    model = ""
    match = re.search(r"printer-make-and-model='([^']*)'", text) or re.search(r"printer-make-and-model=(\S+)", text)
    if match:
        model = match.group(1).replace("\\ ", " ")
    reasons: list = []
    match = re.search(r"printer-state-reasons=(\S+)", text)
    if match:
        reasons = [r for r in match.group(1).split(",") if r and r != "none"]
    return model, reasons


def parse_found(text: str) -> list[FoundPrinter]:
    """Our ippfind --exec lines, tab-separated: name, URI, model (ty), maker and model (USB)."""
    found, seen = [], set()
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not URI_RE.match(parts[1].strip()):
            continue
        uri = parts[1].strip()
        if uri in seen:
            continue
        seen.add(uri)
        extra = [part.strip() for part in parts[2:5]] + ["", "", ""]
        ty, maker, model = extra[0], extra[1], extra[2]
        if maker and model:
            label = model if model.lower().startswith(maker.lower()) else f"{maker} {model}"
        else:
            label = ty
        found.append(FoundPrinter(parts[0].strip()[:120], uri, label[:120]))
    return found


def usb_printers(root: Path = Path("/sys/bus/usb/devices")) -> list[UsbPrinter]:
    """Printers plugged in by USB: devices with a printer interface (class 07)."""
    printers = []
    try:
        devices = sorted(root.iterdir())
    except OSError:
        return []

    def read(path: Path) -> str:
        try:
            return path.read_text(errors="replace").strip()
        except OSError:
            return ""

    for device in devices:
        if not (device / "idVendor").exists():
            continue
        protocols = []
        try:
            interfaces = [p for p in device.iterdir() if ":" in p.name]
        except OSError:
            continue
        for interface in interfaces:
            if read(interface / "bInterfaceClass") == "07":
                protocols.append(read(interface / "bInterfaceProtocol"))
        if protocols:
            vendor = read(device / "idVendor").lower()
            maker = read(device / "manufacturer") or printer_drivers.USB_VENDORS.get(vendor, "Printer")
            printers.append(UsbPrinter(maker, read(device / "product"), "04" in protocols, vendor))
    return printers


def installed_packages(run: Callable = default_run, which: Callable = shutil.which) -> dict:
    """Which of the known driver packages are installed ({} if dpkg-query is missing)."""
    dpkg_query = which("dpkg-query")
    if not dpkg_query:
        return {}
    names = sorted(printer_drivers.PACKAGES)
    _code, out = run([dpkg_query, "-W", "-f=${Package} ${Status}\\n"] + names)
    found = {name: False for name in names}
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] in found:
            found[parts[0]] = line.endswith("install ok installed")
    return found


def scan(run: Callable = default_run, which: Callable = shutil.which,
         usb_root: Path = Path("/sys/bus/usb/devices"), in_admin_group: Callable = _in_admin_group) -> Report:
    """Everything the checks need. Slow (up to ~20 seconds): background threads only."""
    report = Report(usb=usb_printers(usb_root), can_change=bool(in_admin_group()))
    report.installed = installed_packages(run, which)
    lpstat = which("lpstat")
    if not lpstat:
        report.tools = report.running = False
        return report
    code, out = run([lpstat, "-r"])
    report.running = "scheduler is running" in out
    if not report.running:
        return report
    queues = parse_printers(run([lpstat, "-l", "-p"])[1])
    accepting = parse_accepting(run([lpstat, "-a"])[1])
    uris = parse_uris(run([lpstat, "-v"])[1])
    default = parse_default(run([lpstat, "-d"])[1])
    jobs = parse_jobs(run([lpstat, "-o"])[1])
    lpoptions = which("lpoptions")
    for queue in queues:
        queue.accepting = accepting.get(queue.name, True)
        queue.uri = uris.get(queue.name, "")
        queue.default = queue.name == default
        queue.jobs = jobs.get(queue.name, 0)
        if lpoptions:
            model, reasons = parse_options(run([lpoptions, "-p", queue.name])[1])
            queue.model = model
            queue.reasons = sorted(set(queue.reasons) | set(reasons))
    report.queues = queues
    ippfind, printf = which("ippfind"), which("printf")
    report.can_find = bool(ippfind and printf)
    if report.can_find:
        code, out = run([ippfind, "-T", str(FIND_SECONDS), "--exec", printf, r"%s\t%s\t%s\t%s\t%s\n",
                         "{service_name}", "{service_uri}", "{txt_ty}", "{txt_usb_MFG}", "{txt_usb_MDL}", ";"],
                        FIND_SECONDS + 12)
        report.found = parse_found(out)
    return report


# -- deciding --------------------------------------------------------------

@dataclass
class Finding:
    """One thing found, in plain language, with the fix (if Everstead has one)."""
    id: str
    severity: str                      # "problem", "note" or "ok"
    title: str
    text: str
    fix: str = ""                      # "start_service", "resume", "clear_jobs",
                                       # "setup_driverless", "set_default", "test_page"
    fix_label: str = ""
    printer: str = ""                  # the CUPS name the fix is for
    uri: str = ""                      # for setup_driverless
    settings: bool = False             # also offer Printers settings
    package: str = ""                  # for install_driver: a package from missing_tools

    def as_dict(self) -> dict:
        return {"id": self.id, "severity": self.severity, "title": self.title, "text": self.text,
                "fix": self.fix, "fixLabel": self.fix_label, "printer": self.printer, "uri": self.uri,
                "settings": self.settings, "package": self.package}


def _driverless_for(name: str, found: list[FoundPrinter], usb_only: bool = False) -> Optional[FoundPrinter]:
    for printer in found:
        if usb_only and not printer.usb:
            continue
        if same_printer(name, printer.label) or same_printer(name, printer.name):
            return printer
    return None


def _works(queue: Queue) -> bool:
    return queue.enabled and queue.accepting and not queue.driver_broken


def diagnose(report: Report) -> list[Finding]:
    """What's wrong, most important first. Empty never: says "ready" when all's well."""
    if not report.tools:
        return [Finding("no_tools", "problem", "Printing isn't set up on this computer",
                        "The part of your system that prints (CUPS) isn't installed. Open Printers settings "
                        "to set up printing.", settings=True)]
    if not report.running:
        return [Finding("service_stopped", "problem", "The print service isn't running",
                        "Your computer's print service has stopped, so nothing can print. Everstead can "
                        "start it again.", fix="start_service", fix_label="Start the print service")]
    findings: list[Finding] = []
    queues = report.queues

    # A USB printer that's plugged in but has no working printer set up: the
    # "lost its driver after an update" case (seen with a Canon D570).
    covered_usb = set()
    for usb in report.usb:
        mine = [q for q in queues if same_printer(usb.label, q.label) or same_printer(usb.label, q.model)]
        # Set up (or paused, which has its own fix below) with a driver that works.
        working = [q for q in mine if q.kind != "automatic" and not q.driver_broken]
        found = _driverless_for(usb.label, report.found, usb_only=True)
        if working:
            covered_usb.add(usb.label)
            continue
        broken = next((q for q in mine if q.kind != "automatic"), None)
        name = broken.name if broken else safe_queue_name(usb.label)
        if found:
            covered_usb.add(usb.label)
            lost = broken is not None and broken.driver_broken
            findings.append(Finding(
                "driver_missing", "problem",
                f"Your {usb.label} lost its printer driver" if lost
                else f"Your {usb.label} is plugged in but isn't set up to print",
                ("This can happen after an update. " if lost else "")
                + f"Your {usb.label} can print without a separate driver. Everstead can set it up that "
                  "way and make it your main printer.",
                fix="setup_driverless", fix_label=f"Set up {usb.label}", printer=name, uri=found.setup_uri))
        elif broken is not None and broken.driver_broken:
            covered_usb.add(usb.label)
            maker = (printer_drivers.maker_of(usb.vendor_id, usb.maker, usb.label) or usb.maker.replace("Printer", "").strip())
            findings.append(_broken_driver(usb.label, maker, f"{usb.product} {broken.model}", report, broken.name))
        elif broken is None and not usb.driverless:
            # Plugged in, never set up, and it can't print without a driver.
            covered_usb.add(usb.label)
            maker = (printer_drivers.maker_of(usb.vendor_id, usb.maker, usb.label) or usb.maker.replace("Printer", "").strip())
            findings.append(needs_driver(usb.label, maker, usb.product, report.installed))
        elif broken is None:
            # It could print without a driver, but this computer can't see it that way
            # (ipp-usb or ippfind missing): Printers settings can still add it.
            covered_usb.add(usb.label)
            findings.append(Finding(
                "not_set_up", "problem", f"Your {usb.label} is plugged in but isn't set up to print",
                f"Open Printers settings and choose Add Printer: your {usb.label} should be listed. It can print "
                "without a separate driver.", settings=True))

    for queue in queues:
        if queue.kind == "automatic":
            continue
        if queue.driver_broken and not any(f.printer == queue.name for f in findings):
            found = _driverless_for(queue.label, report.found)
            if found:
                findings.append(Finding(
                    "driver_missing", "problem", f"{queue.label} lost its printer driver",
                    f"This can happen after an update. {queue.label} can print without a separate driver. "
                    "Everstead can set it up that way and make it your main printer.",
                    fix="setup_driverless", fix_label=f"Set up {queue.label}", printer=queue.name, uri=found.setup_uri))
            else:
                maker = printer_drivers.maker_of("", queue.model, queue.description, queue.name)
                findings.append(_broken_driver(queue.label, maker, f"{queue.model} {queue.description}",
                                               report, queue.name))
        being_set_up = any(f.fix == "setup_driverless" and f.printer == queue.name for f in findings)
        if (not queue.enabled or not queue.accepting) and not being_set_up:
            findings.append(Finding(
                "paused", "problem", f"{queue.label} is paused",
                f"{queue.label} has been paused, so it won't print anything. This sometimes happens "
                "after a printing error. Everstead can switch it back on.",
                fix="resume", fix_label=f"Switch {queue.label} back on", printer=queue.name))
        usb_missing = queue.kind in ("usb", "usb-driverless") and not any(
            same_printer(u.label, queue.label) or same_printer(u.label, queue.model) for u in report.usb)
        if usb_missing:
            findings.append(Finding(
                "not_connected", "problem", f"Everstead can't see {queue.label}",
                f"{queue.label} is set up, but it isn't plugged in or switched on. Check it's switched on "
                "and its USB cable is plugged in at both ends, then choose Check again.", printer=queue.name))
        elif queue.offline and queue.kind == "network":
            findings.append(Finding(
                "offline", "problem", f"{queue.label} is offline",
                f"This computer can't reach {queue.label}. Check it's switched on and connected to the "
                "same Wi-Fi as this computer, then choose Check again.", printer=queue.name))
        if queue.jobs:
            many = "job is" if queue.jobs == 1 else "jobs are"
            findings.append(Finding(
                "stuck_jobs", "problem", f"{queue.jobs} print {many} waiting for {queue.label}",
                "Waiting print jobs can stop everything after them. If nothing is printing right now, "
                "Everstead can clear them; then print again.",
                fix="clear_jobs", fix_label="Clear the waiting print jobs", printer=queue.name))

    usable = [q for q in queues if _works(q) and q.kind != "automatic"]
    default = next((q for q in queues if q.default), None)
    if usable and (default is None or not _works(default)):
        best = sorted(usable, key=lambda q: (not q.driverless, q.kind != "usb-driverless"))[0]
        findings.append(Finding(
            "no_default", "problem", "Your main printer isn't set",
            f"Apps print to your main printer unless you choose another. Everstead can make {best.label} "
            "your main printer.", fix="set_default", fix_label=f"Make {best.label} my main printer",
            printer=best.name))

    # Notes: the same printer twice (one made automatically).
    for queue in queues:
        if queue.kind != "automatic":
            continue
        twin = next((q for q in usable if same_printer(q.label, queue.label)), None)
        if twin:
            findings.append(Finding(
                "duplicate", "note", f"{twin.label} appears twice",
                f"Your system also added “{queue.name.replace('_', ' ')}” by itself. Both are the same "
                f"printer; when you print, choose “{twin.name.replace('_', ' ')}”.", printer=twin.name))

    if not queues and not findings:
        if report.found:
            first = report.found[0]
            findings.append(Finding(
                "no_printers", "problem", "No printer is set up yet",
                f"Everstead found {first.label}. It can print without a separate driver: Everstead can set it "
                "up and make it your main printer.", fix="setup_driverless",
                fix_label=f"Set up {first.label}", printer=safe_queue_name(first.label), uri=first.setup_uri))
        else:
            findings.append(Finding(
                "no_printers", "problem", "No printer is set up, and none was found",
                "Switch your printer on. For a USB printer, plug in its cable; for a Wi-Fi printer, make "
                "sure it's on the same Wi-Fi as this computer. Then choose Check again, or add it in Printers "
                "settings.", settings=True))

    if not any(f.severity == "problem" for f in findings):
        ready = default if default is not None and _works(default) else (usable[0] if usable else None)
        if ready is not None:
            findings.insert(0, Finding(
                "ready", "ok", f"{ready.label} looks ready to print",
                "Everstead didn't find anything wrong. If printing still doesn't work, print a test page; "
                "check the printer has paper and ink, or switch it off and on again.",
                fix="test_page", fix_label="Print a test page", printer=ready.name))
    return findings


def valid_name(name: str) -> bool:
    return bool(NAME_RE.match(name or ""))


def valid_uri(uri: str) -> bool:
    return bool(URI_RE.match(uri or ""))


def needs_driver(label: str, maker: str, model: str, installed: dict, name: str = "") -> Finding:
    """A printer that can't print without its maker's driver, in plain words."""
    hint = printer_drivers.driver_for(maker, model)
    title = f"Your {label} needs its maker's driver"
    text = (f"Your {label} can't print without a separate driver from its maker. ")
    if hint.package and installed.get(hint.package):
        return Finding("needs_driver", "problem", title,
                       text + f"The driver it needs ({hint.title}) is already installed. Open Printers settings, "
                       f"choose Add Printer, and pick your {label}.", printer=name, settings=True)
    if hint.package:
        return Finding("needs_driver", "problem", title,
                       text + f"Everstead can install {hint.title}. Then open Printers settings, choose Add "
                       f"Printer, and pick your {label}.", fix="install_driver",
                       fix_label=f"Install {hint.title}", printer=name, settings=True, package=hint.package)
    return Finding("needs_driver", "problem", title,
                   text + hint.note + " Install it from there, then open Printers settings and choose Add Printer.",
                   printer=name, settings=True)


def _broken_driver(label: str, maker: str, model: str, report: Report, name: str) -> Finding:
    """A printer whose maker's driver stopped working (often after an update)."""
    finding = needs_driver(label, maker, model, report.installed, name)
    finding.id = "driver_broken"
    finding.title = f"{label}'s printer driver isn't working"
    finding.text = ("This can happen after an update. "
                    + finding.text.replace(f"Your {label} can't print without a separate driver from its maker. ",
                                           f"{label} needs its maker's driver. ")
                    .replace("choose Add Printer, and pick", "remove the printer, add it again, and pick")
                    .replace("then open Printers settings and choose Add Printer.",
                             "then open Printers settings, remove the printer and add it again."))
    return finding
