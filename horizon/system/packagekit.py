# SPDX-License-Identifier: GPL-3.0-or-later
"""PackageKit, the system's own install service, for apt packages.

Everstead never runs apt or dpkg to change software. It runs its small
PackageKit client (packagekit_client.py, next to this file) with the
system's own Python, which talks to PackageKit over D-Bus; PackageKit asks
for the password itself (polkit). Every command is an argument list, with
"--" before the package names, and the client checks them again.

Read-only questions (resolve, owner, details, simulations, can-authorize)
run with a time limit. Install and remove stream progress (the service
reads it), and `--expect` makes the client refuse if the change isn't
exactly what the approval card showed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

CLIENT = Path(__file__).resolve().with_name("packagekit_client.py")
SYSTEM_PYTHON = "/usr/bin/python3"
QUERY_TIMEOUT = 120

PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]{0,127}$")
PACKAGE_ID = re.compile(
    r"^[a-z0-9][a-z0-9.+-]{0,127};[A-Za-z0-9.+~:_-]{1,128};[a-z0-9_]{0,32};[A-Za-z0-9.+~:_@/-]{0,256}$")

INSTALL_PERMISSION = "org.freedesktop.packagekit.package-install"
REMOVE_PERMISSION = "org.freedesktop.packagekit.package-remove"

# Exit codes of the client.
DONE, FAILED, REFUSED, UNREACHABLE, CHANGED = 0, 1, 2, 3, 4

UNREACHABLE_TEXT = ("Everstead can't reach your system's install service (PackageKit), so it can't "
                    "install or remove software from your system's software here. Your Software "
                    "app can still do it.")

# PackageKit's error codes, in plain language.
ERROR_TEXT = {
    "not-authorized": "The password wasn't accepted, so nothing was changed.",
    "transaction-cancelled": "Canceled. Nothing was changed.",
    "no-network": "Your computer isn't connected to the internet. Connect and try again.",
    "package-download-failed": "The download didn't finish. Check your internet connection and try again.",
    "cannot-get-lock": "Another program is installing or updating software right now. Try again in a few minutes.",
    "no-space-on-device": "There isn't enough free space on your computer.",
    "dep-resolution-failed": "Your system's software couldn't work out what else this needs.",
    "package-conflicts": "It conflicts with software already on your computer.",
    "bad-gpg-signature": "The download's safety signature didn't check out, so it wasn't installed.",
    "missing-gpg-signature": "The download had no safety signature, so it wasn't installed.",
    "cannot-remove-system-package": "Your system needs it, so it can't be removed.",
    "failed-due-to-running-process": "It's still running. Close it and try again.",
    "changed": "Your system's software changed since Everstead checked. Nothing was changed; please try again.",
    "package-not-found": "It isn't in your system's software lists any more.",
}


class PackageKitError(Exception):
    """PackageKit couldn't be asked, or said no. The message is plain language."""


@dataclass(frozen=True)
class Package:
    info: str          # installed, available, installing, removing, updating, ...
    id: str            # PackageKit id: name;version;arch;data
    summary: str = ""
    stage: str = ""    # simulate-remove: "deps" (needed by) or "auto" (with leftovers)

    @property
    def name(self) -> str:
        return self.id.split(";")[0]

    @property
    def version(self) -> str:
        parts = self.id.split(";")
        return parts[1] if len(parts) > 1 else ""

    @property
    def change(self) -> str:
        """"installing:gimp", the form the client compares with --expect."""
        return f"{self.info}:{self.name}"


def parse_lines(text: str) -> list[dict[str, Any]]:
    """The client's JSON lines (anything else is ignored)."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                out.append(data)
    return out


def packages_of(lines: Iterable[dict]) -> list[Package]:
    """Package lines -> Packages, without repeats (PackageKit repeats some)."""
    seen, out = set(), []
    for line in lines:
        data = line.get("package")
        if not isinstance(data, dict) or not PACKAGE_ID.match(str(data.get("id", ""))):
            continue
        package = Package(str(data.get("info", "")), data["id"], str(data.get("summary", "")),
                          str(data.get("stage", "")))
        key = (package.info, package.id, package.stage)
        if key not in seen:
            seen.add(key)
            out.append(package)
    return out


def error_of(lines: Iterable[dict]) -> tuple[str, str]:
    """(code, plain-language message) of the last error, or ("", "")."""
    code, details = "", ""
    for line in lines:
        error = line.get("error")
        if isinstance(error, dict):
            code, details = str(error.get("code", "")), str(error.get("details", ""))
    if not code:
        return "", ""
    if code in ("no-gi", "no-packagekit"):
        return code, UNREACHABLE_TEXT
    text = ERROR_TEXT.get(code)
    if text is None:
        text = "Your system's software said: " + (details.strip().splitlines()[-1] if details.strip() else code)
    return code, text


def finished_of(lines: Iterable[dict]) -> str:
    result = ""
    for line in lines:
        if "finished" in line:
            result = str(line["finished"])
    return result


class PackageKit:
    """Asks PackageKit through the client. Tests replace `run` and `exists`."""

    def __init__(self, run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 exists: Callable[[str], bool] = os.path.exists,
                 python: str = SYSTEM_PYTHON, client: Path = CLIENT) -> None:
        self.run = run
        self.exists = exists
        self.python = python
        self.client = client

    # -- commands -----------------------------------------------------

    def argv(self, command: str, args: Iterable[str], expect: Iterable[str] = ()) -> list[str]:
        """The client command line. Raises PackageKitError if it can't run here."""
        if not self.exists(self.python) or not self.exists(str(self.client)):
            raise PackageKitError(UNREACHABLE_TEXT)
        argv = [self.python, "-I", str(self.client), command]
        expect = sorted(set(expect))
        if expect:
            argv += ["--expect", *expect]
        return argv + ["--", *args]

    def _ask(self, command: str, args: list[str], timeout: int = QUERY_TIMEOUT) -> list[dict]:
        argv = self.argv(command, args)
        try:
            done = self.run(argv, capture_output=True, text=True, timeout=timeout,
                            stdin=subprocess.DEVNULL, errors="replace")
        except subprocess.TimeoutExpired:
            raise PackageKitError("Your system's install service didn't answer in time. Try again.") from None
        except OSError:
            raise PackageKitError(UNREACHABLE_TEXT) from None
        lines = parse_lines(done.stdout or "")
        if done.returncode != DONE:
            code, text = error_of(lines)
            raise PackageKitError(text or UNREACHABLE_TEXT)
        return lines

    def resolve(self, names: Iterable[str]) -> dict[str, Package]:
        """{name: Package} for these package names: the installed one if
        installed, otherwise the newest available. Unknown names are left out."""
        wanted = sorted({n for n in names if PACKAGE.match(n or "")})
        if not wanted:
            return {}
        found: dict[str, Package] = {}
        for package in packages_of(self._ask("resolve", wanted)):
            current = found.get(package.name)
            if current is None or (package.info == "installed" and current.info != "installed"):
                found[package.name] = package
        return found

    def owner(self, launcher: str, timeout: int = QUERY_TIMEOUT) -> Package | None:
        """The installed package that a system app launcher belongs to."""
        packages = packages_of(self._ask("owner", [launcher], timeout))
        return packages[0] if packages else None

    def details(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """{package id: {"size", "license", "url", ...}}."""
        wanted = [i for i in dict.fromkeys(ids) if PACKAGE_ID.match(i)]
        if not wanted:
            return {}
        out = {}
        for line in self._ask("details", wanted):
            data = line.get("details")
            if isinstance(data, dict) and data.get("package-id"):
                out[str(data["package-id"])] = data
        return out

    def simulate_install(self, ids: Iterable[str]) -> list[Package]:
        """Everything installing these would change."""
        return packages_of(self._ask("simulate-install", list(ids)))

    def simulate_remove(self, ids: Iterable[str]) -> list[Package]:
        """Everything removing these would change: stage "deps" (what needs
        them) and stage "auto" (also their leftovers)."""
        return packages_of(self._ask("simulate-remove", list(ids)))

    def can_authorize(self, permission: str) -> str:
        """yes, interactive (a password window), no or unknown."""
        try:
            lines = self._ask("can-authorize", [permission], timeout=30)
        except PackageKitError:
            return "unknown"
        for line in lines:
            if "authorize" in line:
                return str(line["authorize"])
        return "unknown"

    def install_argv(self, ids: Iterable[str], expect: Iterable[str]) -> list[str]:
        return self.argv("install", list(ids), expect)

    def remove_argv(self, ids: Iterable[str], expect: Iterable[str]) -> list[str]:
        return self.argv("remove", list(ids), expect)


def progress_of(line: dict) -> tuple[int, str, bool] | None:
    """(percent or -1, status, can cancel) from a progress line."""
    data = line.get("progress")
    if not isinstance(data, dict):
        return None
    try:
        percent = int(data.get("percent", -1))
    except (TypeError, ValueError):
        percent = -1
    return (percent if 0 <= percent <= 100 else -1, str(data.get("status", "")),
            bool(data.get("allow_cancel", False)))


STATUS_TEXT = {
    "download": "Downloading", "install": "Installing", "remove": "Removing", "commit": "Making the changes",
    "dep-resolve": "Checking what it needs", "waiting-for-lock": "Waiting for another program to finish",
    "waiting-for-auth": "Waiting for your password", "sig-check": "Checking it's safe",
    "cleanup": "Tidying up", "setup": "Getting ready", "query": "Getting ready", "wait": "Waiting",
}
