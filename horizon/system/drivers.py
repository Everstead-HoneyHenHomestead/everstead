# SPDX-License-Identifier: GPL-3.0-or-later
"""Recommended drivers (Dec 26, 0.6.18): read-only.

Most drivers are part of Linux and update with normal updates. A few devices
work better (or only work) with an extra driver from their maker: NVIDIA
graphics cards, some Broadcom Wi-Fi cards, VirtualBox in a virtual machine.
Ubuntu-family systems list those with ``ubuntu-drivers`` (run as the person,
no internet, no admin). Installing goes through one fixed admin action
("install_recommended_drivers") after an approval card and a restore point.
The card shows the exact packages and versions (``ubuntu-drivers list
--recommended`` and ``apt-cache policy``, read here as the person) and the
driver each device uses now; the helper installs exactly that list with
``apt-get install pkg=version`` or stops and says why (0.6.49).

Where ``ubuntu-drivers`` isn't installed (Pop!_OS, some others), the page names
the system's own drivers tool instead (horizon/system/error_patterns.py).

Secure Boot: a driver built on this PC ("DKMS", e.g. Broadcom Wi-Fi) only loads
after its key is approved on a blue screen at restart, with a password chosen
first. The system's own Additional Drivers tool asks for that password;
Everstead can't, so in that case it sends the person there instead.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

TIMEOUT = 60


@dataclass
class DriverChoice:
    package: str                    # "nvidia-driver-550"
    recommended: bool = False
    free: bool = False              # "free" (open source) or "non-free"
    builtin: bool = False           # already part of Linux


@dataclass
class Device:
    vendor: str = ""                # "NVIDIA Corporation"
    model: str = ""                 # "TU106 [GeForce RTX 2060 Rev. A]"
    choices: list = field(default_factory=list)
    sys_path: str = ""              # "/sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0"
    in_use: str = ""                # the driver it uses now ("nouveau"; "" = none)

    @property
    def recommended(self) -> DriverChoice | None:
        return next((c for c in self.choices if c.recommended), None)

    @property
    def label(self) -> str:
        """"Your NVIDIA graphics card (GeForce RTX 2060)", in plain words."""
        return plain_device(self.vendor, self.model, self.recommended.package if self.recommended else "")


@dataclass
class DriverReport:
    tool: bool = True               # ubuntu-drivers is installed
    devices: list = field(default_factory=list)
    installed: dict = field(default_factory=dict)   # package -> installed?
    secure_boot: bool = False
    # What "Install" would install: [(package, version)], version "" if unknown.
    plan: list = field(default_factory=list)

    @property
    def needed(self) -> list:
        """Devices whose recommended (non-built-in) driver isn't installed yet."""
        return [d for d in self.devices if d.recommended and not d.recommended.builtin
                and not self.installed.get(d.recommended.package, False)]

    @property
    def needs_secure_boot_key(self) -> bool:
        """A driver to install is built on this PC and Secure Boot is on."""
        return self.secure_boot and any(builds_on_this_pc(d.recommended.package) for d in self.needed)


def builds_on_this_pc(package: str) -> bool:
    return package.endswith("-dkms") or package.endswith("-kernel-source") or "-dkms-" in package


def plain_device(vendor: str, model: str, package: str = "") -> str:
    vendor_l, package_l = vendor.lower(), package.lower()
    maker = ("NVIDIA" if "nvidia" in vendor_l else "AMD" if ("amd" in vendor_l or "ati" in vendor_l.split())
             else "Broadcom" if "broadcom" in vendor_l else "Intel" if "intel" in vendor_l
             else "VirtualBox" if "virtualbox" in vendor_l or "innotek" in vendor_l
             else vendor.split(" ")[0] if vendor else "")
    kind = ("graphics card" if package_l.startswith(("nvidia", "xserver-xorg-video", "amdgpu"))
            else "Wi-Fi card" if package_l.startswith(("bcmwl", "broadcom-sta", "firmware-b43"))
            else "virtual machine tools" if "virtualbox" in package_l
            else "device")
    name = re.search(r"\[([^\]]+)\]", model)
    detail = (name.group(1) if name else model).replace(" Rev. A", "").strip()
    text = f"Your {maker} {kind}".replace("  ", " ") if maker else f"Your {kind}"
    return f"{text} ({detail})" if detail and kind != "virtual machine tools" else text


def parse_devices(text: str) -> list[Device]:
    """``ubuntu-drivers devices``."""
    devices: list[Device] = []
    current = None
    for line in text.splitlines():
        if line.startswith("== "):
            current = Device(sys_path=line.strip().strip("=").strip())
            devices.append(current)
            continue
        if current is None or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        if key == "vendor":
            current.vendor = value
        elif key == "model":
            current.model = value
        elif key == "driver":
            words = value.split()
            if not words:
                continue
            tags = value.split(" - ", 1)[1].split() if " - " in value else []
            current.choices.append(DriverChoice(words[0], "recommended" in tags, "free" in tags, "builtin" in tags))
    return [d for d in devices if d.choices]


# The same package=version shape the helper accepts (helper/everstead-helper).
PLAN_LINE = re.compile(r"^([a-z0-9][a-z0-9+.-]{0,99})=([A-Za-z0-9][A-Za-z0-9.+~:-]{0,99})$")


def recommended_packages(text: str) -> list[str]:
    """``ubuntu-drivers list --recommended``: each driver, and the ready-made kernel
    modules package it names. Same rules as the helper's recommended_driver_packages."""
    packages = []
    for line in text.splitlines():
        if not line.strip():
            continue
        packages.append(line.split(",")[0].split()[0])
        modules = re.search(r"kernel modules provided by ([a-z0-9][a-z0-9+.-]*)", line)
        if modules:
            packages.append(modules.group(1))
    return [p for p in dict.fromkeys(packages) if PLAN_LINE.match(p + "=0")]


def candidate_versions(text: str) -> dict[str, str]:
    """{package: version apt would install} from ``apt-cache policy``. Same as the helper's."""
    versions, package = {}, ""
    for line in text.splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":"):
            package = line.strip()[:-1]
        elif line.strip().startswith("Candidate:") and package:
            version = line.split(":", 1)[1].strip()
            if version and version != "(none)":
                versions[package] = version
    return versions


def plan_text(plan: list) -> str:
    """What Everstead sends the helper: one "package=version" line each, sorted."""
    return "".join(f"{p}={v}\n" for p, v in sorted(plan))


def driver_in_use(sys_path: str, root: str = "/") -> str:
    """The kernel driver a device uses now, from /sys (read only). "" = none."""
    if not sys_path.startswith("/sys/devices/") or ".." in sys_path:
        return ""
    link = os.path.join(root, sys_path.lstrip("/"), "driver")
    try:
        return os.path.basename(os.readlink(link))
    except OSError:
        return ""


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


def scan(run: Callable = default_run, which: Callable = shutil.which,
         sys_root: str = "/") -> DriverReport:
    """Slow (a few seconds): background threads only."""
    report = DriverReport()
    tool = which("ubuntu-drivers")
    if not tool:
        report.tool = False
        return report
    report.devices = parse_devices(run([tool, "devices"])[1])
    packages = sorted({c.package for d in report.devices for c in d.choices})
    dpkg_query = which("dpkg-query")
    if packages and dpkg_query:
        _code, out = run([dpkg_query, "-W", "-f=${Package} ${Status}\\n"] + packages)
        report.installed = {p: False for p in packages}
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0] in report.installed:
                report.installed[parts[0]] = line.endswith("install ok installed")
    mokutil = which("mokutil")
    if mokutil:
        report.secure_boot = "SecureBoot enabled" in run([mokutil, "--sb-state"], 15)[1]
    for device in report.devices:
        device.in_use = driver_in_use(device.sys_path, sys_root)
    # The exact packages and versions "Install" would install (0.6.49).
    if report.needed:
        code, listed = run([tool, "list", "--recommended"])
        packages = recommended_packages(listed) if code == 0 else []
        apt_cache = which("apt-cache")
        versions = {}
        if packages and apt_cache:
            code, policy = run([apt_cache, "policy"] + packages)
            versions = candidate_versions(policy) if code == 0 else {}
        report.plan = [(p, versions.get(p, "")) for p in packages]
    return report
