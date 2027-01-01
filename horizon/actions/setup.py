# SPDX-License-Identifier: GPL-3.0-or-later
"""Is the computer ready for admin fixes and restore points?

Two plain questions, answered by reading files (never by running anything
as admin), so they are safe to ask in the background at any time:

- The root helper (gap G8): installed, safe, and the same version as this
  copy of Everstead?
- Timeshift (gap G5): installed, and set up with a place to save restore
  points? A fix that needs a restore point first doesn't run without one.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import stat
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

# Must equal HELPER_VERSION in helper/everstead-helper (a test checks this).
HELPER_VERSION = "14"

HELPER_PATH = Path("/usr/libexec/everstead/everstead-helper")
POLICY_PATH = Path("/usr/share/polkit-1/actions/com.honeyhenhomestead.everstead.policy")
TIMESHIFT_CONFIG = Path("/etc/timeshift/timeshift.json")
INSTALL_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "install-helper.sh"

HELPER_READY = "ready"
HELPER_MISSING = "missing"
HELPER_OUTDATED = "outdated"
HELPER_UNSAFE = "unsafe"

TIMESHIFT_READY = "ready"
TIMESHIFT_NOT_INSTALLED = "not_installed"
TIMESHIFT_NOT_SET_UP = "not_set_up"

_VERSION_LINE = re.compile(r'^HELPER_VERSION = "([^"\n]*)"$', re.MULTILINE)


def install_command(script: Path = INSTALL_SCRIPT) -> str:
    """The exact command to type once (Everstead never runs it itself). From the
    source folder: the install script. Installed from the .deb (no script there):
    reinstall the package, which puts the matching helper back."""
    if script.is_file():
        return "sudo " + shlex.quote(str(script))
    return "sudo apt install --reinstall everstead"


def installed_helper_version(path: Path) -> Optional[str]:
    """The version written in the installed helper, or None if unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read(200_000)
    except OSError:
        return None
    match = _VERSION_LINE.search(text)
    return match.group(1) if match else None


def _safe_root_file(path: Path) -> bool:
    """A real file or folder (not a link), owned by root, that nobody else can change."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return (
        (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
        and info.st_uid == 0
        and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    )


def helper_state(
    path: Path = HELPER_PATH,
    policy: Path = POLICY_PATH,
    expected_version: str = HELPER_VERSION,
    safe: Callable[[Path], bool] = _safe_root_file,
) -> str:
    """ready, missing, outdated (gap G8) or unsafe.

    The helper runs as root, so it only counts as ready when it (and its
    folder) belong to root and can't be changed by anyone else.
    """
    path, policy = Path(path), Path(policy)
    if not os.path.lexists(path) or not policy.is_file():
        return HELPER_MISSING
    if not safe(path) or not safe(path.parent) or not os.access(path, os.X_OK):
        return HELPER_UNSAFE
    if installed_helper_version(path) != expected_version:
        return HELPER_OUTDATED
    return HELPER_READY


def pkexec_rule(policy_text: str, argv1: str, path: str = str(HELPER_PATH)) -> Optional[dict]:
    """The rule pkexec 124 would use for `helper <argv1>`, worst case.

    pkexec takes the FIRST rule whose exec.path matches and whose exec.argv1
    is missing or equal, in no fixed order. So if a rule without argv1
    exists, it may be the one used: that rule is returned whenever it asks
    for more than the specific one. Returns {"id", "allow_active"} or None.
    """
    try:
        root = ET.fromstring(policy_text)
    except ET.ParseError:
        return None
    candidates = []
    for action in root.findall("action"):
        notes = {a.get("key"): (a.text or "") for a in action.findall("annotate")}
        if notes.get("org.freedesktop.policykit.exec.path") != path:
            continue
        rule_argv1 = notes.get("org.freedesktop.policykit.exec.argv1")
        if rule_argv1 is not None and rule_argv1 != argv1:
            continue
        defaults = action.find("defaults")
        allow = defaults.findtext("allow_active", "") if defaults is not None else ""
        candidates.append({"id": action.get("id", ""), "allow_active": allow.strip()})
    if not candidates:
        return None
    # Any rule may win, so the strictest one counts.
    return next((c for c in candidates if c["allow_active"] != "yes"), candidates[0])


def asks_no_password(action_id: str, policy: Path = POLICY_PATH,
                     safe: Callable[[Path], bool] = _safe_root_file) -> bool:
    """True only if the INSTALLED policy lets `pkexec helper <action_id>` run
    without a password in this session. Everstead checks this before every
    request it makes in the background, so a password box never appears
    out of nowhere."""
    policy = Path(policy)
    if not safe(policy):
        return False
    try:
        text = policy.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    rule = pkexec_rule(text, action_id)
    return bool(rule) and rule["allow_active"] == "yes"


def timeshift_state(
    which: Callable[[str], Optional[str]] = shutil.which,
    config: Path = TIMESHIFT_CONFIG,
) -> str:
    """ready, not_installed or not_set_up (gap G5).

    "Set up" means a place to save restore points has been chosen, the same
    test the root helper makes before it relies on Timeshift.
    """
    if which("timeshift") is None:
        return TIMESHIFT_NOT_INSTALLED
    try:
        data = json.loads(Path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return TIMESHIFT_NOT_SET_UP
    if not isinstance(data, dict):
        return TIMESHIFT_NOT_SET_UP
    if str(data.get("do_first_run", "false")).strip().lower() == "true":
        return TIMESHIFT_NOT_SET_UP
    if not str(data.get("backup_device_uuid", "")).strip():
        return TIMESHIFT_NOT_SET_UP
    return TIMESHIFT_READY


@dataclass(frozen=True)
class SetupState:
    helper: str = HELPER_MISSING
    timeshift: str = TIMESHIFT_NOT_INSTALLED


def read_setup_state(
    helper: Callable[[], str] = helper_state,
    timeshift: Callable[[], str] = timeshift_state,
) -> SetupState:
    """Both answers at once. Never raises: anything odd counts as not ready."""
    try:
        helper_value = helper()
    except Exception:
        helper_value = HELPER_MISSING
    try:
        timeshift_value = timeshift()
    except Exception:
        timeshift_value = TIMESHIFT_NOT_SET_UP
    return SetupState(helper_value, timeshift_value)


# ----------------------------------------------------------------------
# Plain-language text for the approval card
# ----------------------------------------------------------------------

HELPER_TEXT = {
    HELPER_MISSING: (
        "This fix needs a one-time setup that lets Everstead make admin changes safely. "
        "Run this command in the Terminal once, then try again:"
    ),
    HELPER_OUTDATED: (
        "Everstead's helper needs updating to match this version of Everstead. "
        "Run this command in the Terminal, then try again:"
    ),
    HELPER_UNSAFE: (
        "Everstead's helper isn't installed safely, so admin fixes are switched off. "
        "Run this command in the Terminal to install it again:"
    ),
}

TIMESHIFT_TEXT = {
    TIMESHIFT_NOT_INSTALLED: (
        "This fix makes a restore point first, so you can go back if anything stops "
        "working. Restore points need the Timeshift app, which isn't installed yet. "
        "Nothing will be changed until restore points are set up."
    ),
    TIMESHIFT_NOT_SET_UP: (
        "This fix makes a restore point first, so you can go back if anything stops "
        "working. Restore points haven't been set up yet: Timeshift needs to know where "
        "to save them. Nothing will be changed until they're set up."
    ),
}
