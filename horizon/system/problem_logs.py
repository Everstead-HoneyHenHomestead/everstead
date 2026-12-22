# SPDX-License-Identifier: GPL-3.0-or-later
"""Recent problems from the PC's own records (read-only, for the Error explainer).

Two sources, last 24 hours only:

1. The systemd journal, priority "err" or worse, through journalctl
   (JSON output, a fixed argument list, a time limit and a cap on the
   number of entries).
   - People in the "adm" or "systemd-journal" group may read system
     messages (drives, drivers, hardware); everyone else gets only their
     own session's messages, and the result says so plainly.
2. Crash reports the user owns in /var/crash (apport, Ubuntu family),
   read only for the program's name and the time. Only the first part
   of each file is read, at most MAX_CRASH_FILES files.

Crashes recorded by systemd-coredump appear in the journal ("Process …
dumped core") and are covered by (1). Nothing is changed, deleted, run
or sent anywhere. No Qt here.
"""

from __future__ import annotations

import grp
import json
import os
import re
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

HOURS = 24
MAX_ENTRIES = 2_000          # newest journal entries read
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_MESSAGE_CHARS = 1_000
TIMEOUT_SECONDS = 20
CRASH_FOLDER = Path("/var/crash")
MAX_CRASH_FILES = 50
MAX_CRASH_BYTES = 64 * 1024
JOURNAL_GROUPS = ("adm", "systemd-journal")
FIELDS = "MESSAGE,SYSLOG_IDENTIFIER,_COMM,PRIORITY"

Runner = Callable[..., "subprocess.CompletedProcess"]


@dataclass(frozen=True)
class LogEntry:
    """One message: when, which program, what it said, and where it came from."""

    time: float                 # seconds since 1970
    program: str
    message: str
    source: str                 # "journal" or "crash"
    priority: int = 3


@dataclass
class ProblemLog:
    """What was read, and what couldn't be."""

    entries: list[LogEntry] = field(default_factory=list)
    system_readable: bool = False
    journal_available: bool = True
    journal_failed: bool = False
    crash_reports: int = 0


def can_read_system_journal(uid: Optional[int] = None, group_names: Optional[Iterable[str]] = None) -> bool:
    """True if this account may read the system's messages (root, adm or systemd-journal)."""
    if uid is None:
        uid = os.getuid()
    if uid == 0:
        return True
    if group_names is None:
        group_names = []
        for gid in os.getgroups():
            try:
                group_names.append(grp.getgrgid(gid).gr_name)
            except KeyError:
                continue
    return bool(set(group_names) & set(JOURNAL_GROUPS))


def journal_argv(journalctl: str, system: bool, since: float, max_entries: int = MAX_ENTRIES) -> list[str]:
    """The fixed journalctl arguments. Nothing in them comes from the user."""
    argv = [journalctl, "--no-pager", "--quiet", "--output=json", f"--output-fields={FIELDS}",
            "--priority=0..3", f"--since=@{int(since)}", f"--lines={int(max_entries)}"]
    if not system:
        argv.append("--user")
    return argv


def _text(value) -> str:
    if isinstance(value, list):                   # binary messages come as a list of bytes
        try:
            value = bytes(int(b) & 0xFF for b in value[:MAX_MESSAGE_CHARS * 4]).decode("utf-8", "replace")
        except (TypeError, ValueError):
            return ""
    return value if isinstance(value, str) else ""


def parse_journal(lines: Iterable[str | bytes]) -> list[LogEntry]:
    """journalctl --output=json lines -> entries (bad lines are skipped)."""
    entries: list[LogEntry] = []
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", "replace")
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        message = _text(data.get("MESSAGE")).strip()
        if not message:
            continue
        program = _text(data.get("SYSLOG_IDENTIFIER")) or _text(data.get("_COMM")) or "unknown"
        try:
            when = int(data.get("__REALTIME_TIMESTAMP", "0")) / 1_000_000
        except (TypeError, ValueError):
            when = 0.0
        try:
            priority = int(data.get("PRIORITY", 3))
        except (TypeError, ValueError):
            priority = 3
        entries.append(LogEntry(when, program.strip()[:60], message[:MAX_MESSAGE_CHARS], "journal", priority))
    return entries


def read_journal(system: bool, now: Optional[float] = None, hours: int = HOURS,
                 runner: Runner = subprocess.run,
                 which: Callable[[str], Optional[str]] = shutil.which) -> tuple[list[LogEntry], bool, bool]:
    """(entries, journal available, failed). Never raises."""
    journalctl = which("journalctl")
    if not journalctl:
        return [], False, False
    since = (now if now is not None else time.time()) - hours * 3600
    try:
        done = runner(journal_argv(journalctl, system, since), capture_output=True,
                      timeout=TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return [], True, True
    output = done.stdout or b""
    if isinstance(output, str):
        output = output.encode("utf-8", "replace")
    entries = parse_journal(output[:MAX_OUTPUT_BYTES].splitlines())
    return entries, True, (done.returncode != 0 and not entries)


_APPORT_NAME = re.compile(r"^_?(?P<path>[\w.+@-]{1,200})\.\d{1,10}\.crash$")


def crash_program(text: str, file_name: str = "") -> str:
    """The program's name from an apport crash report (ExecutablePath, else Package, else the file name)."""
    for line in text.splitlines()[:200]:
        if line.startswith("ExecutablePath:"):
            name = os.path.basename(line.split(":", 1)[1].strip())
            if name:
                return name[:60]
    for line in text.splitlines()[:200]:
        if line.startswith("Package:"):
            name = line.split(":", 1)[1].strip().split(" ")[0]
            if name:
                return name[:60]
    found = _APPORT_NAME.match(file_name)
    if found:
        return found.group("path").split("_")[-1][:60] or "an app"
    return "an app"


def read_crash_reports(folder: Path = CRASH_FOLDER, uid: Optional[int] = None,
                       now: Optional[float] = None, hours: int = HOURS) -> list[LogEntry]:
    """Crash reports this user owns from the last `hours`, read only for the program and time."""
    uid = os.getuid() if uid is None else uid
    now = time.time() if now is None else now
    entries: list[LogEntry] = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    for name in names:
        if len(entries) >= MAX_CRASH_FILES:
            break
        if not name.endswith(".crash"):
            continue
        path = Path(folder) / name
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_mtime < now - hours * 3600:
                continue
            with open(path, "rb", buffering=0) as handle:
                head = handle.read(MAX_CRASH_BYTES).decode("utf-8", "replace")
        except OSError:
            continue
        program = crash_program(head, name)
        entries.append(LogEntry(info.st_mtime, program, f"{program} has crashed", "crash", 2))
    return entries


def read_recent(now: Optional[float] = None, hours: int = HOURS,
                runner: Runner = subprocess.run,
                which: Callable[[str], Optional[str]] = shutil.which,
                system_readable: Optional[bool] = None,
                crash_folder: Path = CRASH_FOLDER,
                uid: Optional[int] = None) -> ProblemLog:
    """Everything from the last `hours`: the journal (system too, if allowed) and crash reports."""
    readable = can_read_system_journal(uid) if system_readable is None else system_readable
    entries, available, failed = read_journal(readable, now, hours, runner, which)
    crashes = read_crash_reports(crash_folder, uid, now, hours)
    return ProblemLog(entries=entries + crashes, system_readable=readable,
                      journal_available=available, journal_failed=failed,
                      crash_reports=len(crashes))


def journal_note(log: ProblemLog) -> str:
    """One plain sentence about what could be read."""
    if not log.journal_available:
        return ("This system doesn't keep a systemd journal, so Everstead could only look at "
                "crash reports.")
    if log.journal_failed:
        return "Everstead couldn't read the system's messages this time. Try Refresh in a moment."
    if not log.system_readable:
        return ("Everstead can only see problems from your own apps. System messages (drives, "
                "drivers, hardware) are only readable by administrators' accounts, so they "
                "aren't included.")
    return "From your apps and the system, in the last 24 hours."


__all__: Sequence[str] = (
    "LogEntry", "ProblemLog", "can_read_system_journal", "journal_argv", "parse_journal",
    "read_journal", "crash_program", "read_crash_reports", "read_recent", "journal_note",
)
