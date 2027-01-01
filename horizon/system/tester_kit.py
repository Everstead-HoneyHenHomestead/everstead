# SPDX-License-Identifier: GPL-3.0-or-later
"""The Tester kit (Dec 14): a guided test of Everstead for a helper testing
in a virtual machine, started with ``everstead --tester``.

Everything here is plain logic with no window, so it can be tested directly:
- the test plan (horizon/tester_plan.json): groups of steps, each with what
  to do and what to expect, some marked optional or risky;
- progress: Pass / Fail / Skip and a note per step, saved after every change
  to ~/Everstead test results/ and to the hand-off folder;
- the hand-off folder (for example an encrypted USB stick passed back and
  forth): results, screenshots, "Questions for the developer", the developer's
  "Answers from the developer", and a newer Everstead .deb to install;
- removing personal details (the same cleaner as "Copy for a help forum").

The kit never runs commands or changes the system. Terminal checks are shown
for the tester to type; every change still goes through its normal card.
"""

from __future__ import annotations

import datetime
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from horizon.system import forum_copy

PLAN_FILE = Path(__file__).resolve().parent.parent / "tester_plan.json"
CONTACT = "support@honeyhenhomestead.com"
STATUSES = ("pass", "fail", "skip")

# The hand-off folder (Dec 14): simple folders, one level deep.
START_HERE = "START HERE.html"
QUESTIONS = "Questions for the developer.html"
ANSWERS = "Answers from the developer.txt"
RESULTS = "Results"
SCREENSHOTS = "Screenshots"
NEW_VERSION = "New version"
REPORT_HTML = "Everstead test results.html"
REPORT_JSON = "Everstead test results.json"
FINISHED_ZIP = "Everstead test results (finished).zip"
PROGRESS = "progress.json"

ANSWERS_DIVIDER = "--- write your answers under this line ---"
ANSWERS_TEMPLATE = (
    "Answers from the developer\n"
    "=================\n\n"
    "Write each answer under the line below, after its question number:\n"
    "Q1: answer, Q1 - answer, Q1. answer or Q1 answer all work.\n"
    "An answer can go over several lines. If a number is used twice, the last one counts.\n"
    "The Tester's guide shows each answer beside its question at its step.\n\n"
    "Example (not read): Q0: Yes, that's expected. Carry on with the next step.\n\n"
    + ANSWERS_DIVIDER + "\n\n"
)
# The first template (Dec 14), still on sticks made before the divider existed.
_OLD_TEMPLATE_EXAMPLE = "Q1: Yes, that's expected. Carry on with the next step."

# everstead_<version>_amd64.deb (horizon_... before the rename, 0.5.x)
_DEB_NAME = re.compile(r"^(?:everstead|horizon)_([0-9][A-Za-z0-9.+~-]*)_(amd64|all)\.deb$")
# "Q1: …", "Q1 - …", "Q1. …", "Q1) …" or "Q1 …" (any case); "Q1" alone starts a
# multi-line answer.
_ANSWER_START = re.compile(r"^\s*Q(\d{1,4})(?:\s*[:.)-]\s*|\s+|$)(.*)$", re.IGNORECASE)


# ----------------------------------------------------------------------
# The test plan
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    id: str
    do: str
    expect: str
    terminal: str = ""            # a command for the tester to type (never run by Everstead)
    terminal_expect: str = ""


@dataclass(frozen=True)
class Group:
    id: str
    title: str
    intro: str
    steps: tuple[Step, ...]
    optional: bool = False
    risky: bool = False           # "take a VM snapshot first"
    needs: str = ""               # e.g. "16 GB of memory for the VM"


@dataclass(frozen=True)
class Plan:
    title: str
    groups: tuple[Group, ...]

    def steps(self) -> list[tuple[Group, Step]]:
        return [(group, step) for group in self.groups for step in group.steps]

    def find(self, step_id: str) -> Optional[tuple[Group, Step]]:
        for group, step in self.steps():
            if step.id == step_id:
                return group, step
        return None


class PlanError(ValueError):
    pass


def load_plan(path: Path = PLAN_FILE) -> Plan:
    """Read and check the test plan. Raises PlanError if it's malformed."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PlanError(f"The test plan couldn't be read: {error}") from error
    seen: set[str] = set()
    groups = []
    for raw in data.get("groups", []):
        steps = []
        for item in raw.get("steps", []):
            step = Step(id=str(item["id"]), do=str(item["do"]).strip(), expect=str(item["expect"]).strip(),
                        terminal=str(item.get("terminal", "")).strip(),
                        terminal_expect=str(item.get("terminal_expect", "")).strip())
            if not step.id or not step.do or not step.expect:
                raise PlanError(f"Step {step.id!r} needs an id, what to do and what to expect.")
            if step.id in seen:
                raise PlanError(f"Step id {step.id!r} is used twice.")
            seen.add(step.id)
            steps.append(step)
        group = Group(id=str(raw["id"]), title=str(raw["title"]), intro=str(raw.get("intro", "")),
                      steps=tuple(steps), optional=bool(raw.get("optional")),
                      risky=bool(raw.get("risky")), needs=str(raw.get("needs", "")))
        if group.risky and not group.optional:
            raise PlanError(f"Risky group {group.id!r} must be optional.")
        if not steps:
            raise PlanError(f"Group {group.id!r} has no steps.")
        groups.append(group)
    if not groups:
        raise PlanError("The test plan has no steps.")
    return Plan(title=str(data.get("title", "Everstead test")), groups=tuple(groups))


# ----------------------------------------------------------------------
# Progress: what the tester has done so far
# ----------------------------------------------------------------------


@dataclass
class Progress:
    results: dict[str, dict] = field(default_factory=dict)     # step id -> {status, note, time, screenshots}
    questions: list[dict] = field(default_factory=list)        # {number, step, group, text, context, time}
    current: str = ""
    folder: str = ""
    started: str = ""
    finished: str = ""

    def to_dict(self) -> dict:
        return {"version": 1, "results": self.results, "questions": self.questions,
                "current": self.current, "folder": self.folder,
                "started": self.started, "finished": self.finished}

    @classmethod
    def from_dict(cls, data: dict) -> "Progress":
        progress = cls()
        if not isinstance(data, dict):
            return progress
        results = data.get("results")
        if isinstance(results, dict):
            progress.results = {str(k): v for k, v in results.items() if isinstance(v, dict)}
        questions = data.get("questions")
        if isinstance(questions, list):
            progress.questions = [q for q in questions if isinstance(q, dict) and "number" in q]
        for name in ("current", "folder", "started", "finished"):
            value = data.get(name)
            if isinstance(value, str):
                setattr(progress, name, value)
        return progress


def now_text(now: Optional[datetime.datetime] = None) -> str:
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")


def results_folder(home: Optional[Path] = None) -> Path:
    """~/Everstead test results: always kept on this PC, stick or no stick."""
    return (home or Path.home()) / "Everstead test results"


def load_progress(folder: Path) -> Progress:
    try:
        return Progress.from_dict(json.loads((folder / PROGRESS).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return Progress()


def write_atomic(path: Path, data: bytes | str) -> None:
    """Write a whole file at once, so a pulled-out stick never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    fd, temp = tempfile.mkstemp(prefix=".everstead-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def counts(plan: Plan, progress: Progress) -> dict:
    found = {"pass": 0, "fail": 0, "skip": 0, "left": 0, "total": 0}
    for _group, step in plan.steps():
        found["total"] += 1
        status = progress.results.get(step.id, {}).get("status")
        found[status if status in STATUSES else "left"] += 1
    return found


def next_unanswered(plan: Plan, progress: Progress, after: str = "") -> str:
    """The first step without a result, starting after ``after`` and wrapping round."""
    ids = [step.id for _g, step in plan.steps()]
    start = ids.index(after) + 1 if after in ids else 0
    for step_id in ids[start:] + ids[:start]:
        if progress.results.get(step_id, {}).get("status") not in STATUSES:
            return step_id
    return ""


# ----------------------------------------------------------------------
# Personal details (Dec 14: Everstead's existing cleaner, and the tester
# sees what will be saved)
# ----------------------------------------------------------------------


def cleaner(details: Optional[forum_copy.PersonalDetails] = None) -> Callable[[str], str]:
    details = details or forum_copy.personal_details()

    def clean(text: str) -> str:
        # The cleaner keeps 20,000 characters at a time; long logs are cleaned in parts.
        text = str(text or "")
        limit = forum_copy.MAX_CHARS
        if len(text) <= limit:
            return forum_copy.clean(text, details)
        lines, parts, size = text.splitlines(keepends=True), [], 0
        chunk: list[str] = []
        for line in lines:
            if size + len(line) > limit and chunk:
                parts.append("".join(chunk))
                chunk, size = [], 0
            chunk.append(line[:limit])
            size += len(chunk[-1])
        parts.append("".join(chunk))
        return "".join(forum_copy.clean(part, details) for part in parts)

    return clean


# ----------------------------------------------------------------------
# The hand-off folder
# ----------------------------------------------------------------------


def drive_folders(user: Optional[str] = None) -> list[Path]:
    """Where the desktop mounts USB sticks for this person (CLAUDE.md: /media/<user>
    and /run/media/<user> only)."""
    user = user or os.environ.get("USER", "") or Path.home().name
    return [Path("/media") / user, Path("/run/media") / user]


SKIP_NAMES = {"lost+found", "System Volume Information", "$RECYCLE.BIN", ".Trash-1000"}


def _subfolders(folder: Path) -> list[Path]:
    """Readable folders inside ``folder``. Any filesystem error (no permission, a
    stick pulled out, a read error) means "none": never a crash (Dec 14)."""
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return []
    found = []
    for entry in entries:
        if entry.name in SKIP_NAMES or entry.name.startswith("."):
            continue
        try:
            if entry.is_symlink() or not entry.is_dir() or not os.access(entry, os.R_OK | os.X_OK):
                continue
        except OSError:
            continue
        found.append(entry)
    return found


def _has_file(folder: Path, name: str) -> bool:
    try:
        return (folder / name).is_file()
    except OSError:
        return False


def encrypted_mounts(mountinfo: Path = Path("/proc/self/mountinfo")) -> set[str]:
    """Mount points of encrypted drives (LUKS opens as /dev/mapper/luks-… or /dev/dm-…)."""
    found: set[str] = set()
    try:
        lines = mountinfo.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        before, _sep, after = line.partition(" - ")
        fields, tail = before.split(), after.split()
        if len(fields) < 5 or len(tail) < 2:
            continue
        source = tail[1]
        if source.startswith(("/dev/mapper/", "/dev/dm-")):
            # Spaces and similar are written as \040 etc. in mountinfo.
            found.add(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4]))
    return found


def candidate_folders(roots: Iterable[Path], encrypted: Optional[set[str]] = None) -> list[dict]:
    """Where the hand-off folder can be: each mounted drive (and any folder on it,
    one level down, that holds a START HERE.html).

    The two-part stick (Dec 14): "READ ME" (exFAT, readable on Windows) and
    "Everstead handoff" (encrypted). When an encrypted drive is mounted, only
    encrypted places are offered, so results never land on the open part."""
    encrypted = encrypted_mounts() if encrypted is None else encrypted
    places: list[dict] = []
    for root in roots:
        for drive in _subfolders(root):
            locked = str(drive) in encrypted
            places.append({"path": str(drive), "label": drive.name, "encrypted": locked})
            for inner in _subfolders(drive):
                if _has_file(inner, START_HERE):
                    places.append({"path": str(inner), "label": drive.name + " / " + inner.name,
                                   "encrypted": locked})
    if any(place["encrypted"] for place in places):
        places = [place for place in places if place["encrypted"]]
    return places


def folder_problem(folder: Path) -> str:
    """"" if Everstead can save there, or a plain-language reason."""
    try:
        usable = folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)
        present = folder.is_dir()
    except OSError:
        usable = present = False
    if not present:
        return "That folder isn't there. If it's on a USB stick, check that the stick is plugged in and unlocked."
    if not usable:
        return "Everstead can't save in that folder. Pick another one."
    return ""


def prepare_folder(folder: Path, start_here: Optional[Path] = None) -> None:
    """The simple layout. Never overwrites anything already there."""
    for name in (RESULTS, SCREENSHOTS, NEW_VERSION):
        (folder / name).mkdir(exist_ok=True)
    answers = folder / ANSWERS
    if not answers.exists():
        write_atomic(answers, ANSWERS_TEMPLATE)
    if start_here is not None and start_here.is_file() and not (folder / START_HERE).exists():
        shutil.copyfile(start_here, folder / START_HERE)


def read_answers(folder: Path) -> dict[int, str]:
    """The developer's answers, by question number. Only what's under the divider line is
    read (the instructions above it never count; Dec 14). A line starting
    with a question number begins an answer; the lines after it belong to it.
    If a number appears twice, the last one counts. Empty answers are left out."""
    try:
        text = (folder / ANSWERS).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    lines = text.splitlines()
    divider = next((i for i, line in enumerate(lines) if line.strip() == ANSWERS_DIVIDER), None)
    if divider is not None:
        lines = lines[divider + 1:]
    else:   # an older file, or the divider was deleted: never read the old example
        lines = [line for line in lines if line.strip() != _OLD_TEMPLATE_EXAMPLE
                 and not line.lstrip().lower().startswith("example")]
    answers: dict[int, list[str]] = {}
    current: Optional[int] = None
    for line in lines:
        start = _ANSWER_START.match(line)
        if start and int(start.group(1)) > 0:
            current = int(start.group(1))
            answers[current] = [start.group(2)]          # a repeat replaces the earlier one
        elif start:
            current = None                               # Q0: the example number
        elif current is not None:
            answers[current].append(line)
    return {number: "\n".join(parts).strip() for number, parts in answers.items()
            if "\n".join(parts).strip()}


def add_question(progress: Progress, step_id: str, group_title: str, text: str,
                 context: str, clean: Callable[[str], str],
                 now: Optional[datetime.datetime] = None) -> dict:
    question = {"number": max((int(q["number"]) for q in progress.questions), default=0) + 1,
                "step": step_id, "group": group_title, "text": clean(text).strip(),
                "context": clean(context).strip(), "time": now_text(now)}
    progress.questions.append(question)
    return question


def email_link(question: dict) -> str:
    """A mailto: link that opens the tester's e-mail app with the question filled
    in. It never sends anything by itself."""
    subject = f"Everstead test: question {question['number']} (step {question['step']})"
    body = (f"Question {question['number']}, step {question['step']} ({question['group']}):\n\n"
            f"{question['text']}\n\n{question['context']}\n")
    return "mailto:" + CONTACT + "?" + urllib.parse.urlencode(
        {"subject": subject, "body": body}, quote_via=urllib.parse.quote)


# ----------------------------------------------------------------------
# A newer Everstead on the stick (Dec 14: offered, never installed by itself)
# ----------------------------------------------------------------------


Runner = Callable[[list[str], float], Optional[tuple[int, str]]]


def run_command(argv: list[str], timeout: float) -> Optional[tuple[int, str]]:
    program = shutil.which(argv[0])
    if not program:
        return None
    try:
        done = subprocess.run([program] + argv[1:], capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout


def installed_version(run: Runner = run_command) -> str:
    for package in ("everstead", "horizon"):      # Horizon was Everstead's old name
        result = run(["dpkg-query", "-W", "-f=${Version}", package], 10)
        if result and result[0] == 0 and result[1].strip():
            return result[1].strip()
    return ""


def is_newer(candidate: str, installed: str, run: Runner = run_command) -> bool:
    result = run(["dpkg", "--compare-versions", candidate, "gt", installed], 10)
    return bool(result) and result[0] == 0


def newer_package(folder: Path, installed: str, run: Runner = run_command) -> Optional[dict]:
    """The newest everstead_<version>_amd64.deb in "New version" that is newer than
    the installed Everstead, or None."""
    if not installed:
        return None
    try:
        files = sorted((folder / NEW_VERSION).iterdir())
    except OSError:
        return None
    best: Optional[tuple[str, Path]] = None
    for path in files:
        found = _DEB_NAME.match(path.name)
        if not found or not _has_file(path.parent, path.name):
            continue
        version = found.group(1)
        if not is_newer(version, installed, run):
            continue
        if best is None or is_newer(version, best[0], run):
            best = (version, path)
    if best is None:
        return None
    return {"version": best[0], "path": str(best[1]), "installed": installed,
            "command": "sudo apt install " + shlex_quote(str(best[1]))}


def shlex_quote(text: str) -> str:
    """For the Terminal fallback shown to the tester (never run by Everstead)."""
    return "'" + text.replace("'", "'\"'\"'") + "'"


# ----------------------------------------------------------------------
# Writing the results
# ----------------------------------------------------------------------


def system_summary(os_release: Path = Path("/etc/os-release"),
                   environ: Optional[dict] = None) -> str:
    environ = os.environ if environ is None else environ
    name = ""
    try:
        for line in os_release.read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                name = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    desktop = environ.get("XDG_CURRENT_DESKTOP", "") or "unknown desktop"
    session = environ.get("XDG_SESSION_TYPE", "") or "unknown session"
    return f"{name or 'Unknown system'}, {desktop} ({session})"


def results_data(plan: Plan, progress: Progress, system: str, version: str) -> dict:
    groups = []
    for group in plan.groups:
        steps = []
        for step in group.steps:
            result = progress.results.get(step.id, {})
            steps.append({"id": step.id, "do": step.do, "expect": step.expect,
                          "status": result.get("status", ""), "note": result.get("note", ""),
                          "time": result.get("time", ""),
                          "screenshots": list(result.get("screenshots", []))})
        groups.append({"id": group.id, "title": group.title, "optional": group.optional,
                       "risky": group.risky, "steps": steps})
    return {"plan": plan.title, "system": system, "horizon": version,
            "started": progress.started, "finished": progress.finished,
            "counts": counts(plan, progress), "groups": groups, "questions": progress.questions}


_STATUS_WORDS = {"pass": "✔ Pass", "fail": "✘ Fail", "skip": "– Skipped", "": "Not done yet"}
_STYLE = ("body{font-family:sans-serif;max-width:56em;margin:2em auto;padding:0 1em;line-height:1.45}"
          "h2{margin-top:1.6em;border-bottom:1px solid #ccc}"
          ".pass{color:#1b7a2f}.fail{color:#b3261e;font-weight:bold}.skip{color:#777}"
          ".step{margin:.6em 0;padding:.5em .8em;border-left:4px solid #ddd}"
          ".note,.answer{white-space:pre-wrap;background:#f4f4f4;padding:.4em .6em;border-radius:4px}"
          ".answer{background:#e8f2ff}")


def report_html(data: dict) -> str:
    esc = html.escape
    c = data["counts"]
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{esc(data['plan'])}</title>"
             f"<style>{_STYLE}</style></head><body>",
             f"<h1>{esc(data['plan'])}</h1>",
             f"<p>{esc(data['system'])} · Everstead {esc(data['horizon'] or 'version unknown')}"
             f" · started {esc(data['started'] or '–')}"
             + (f" · finished {esc(data['finished'])}" if data['finished'] else "") + "</p>",
             f"<p><b>{c['pass']} passed, {c['fail']} failed, {c['skip']} skipped, "
             f"{c['left']} not done yet</b> (of {c['total']}).</p>"]
    for group in data["groups"]:
        tag = "" if "(optional" in group["title"] else (
            " (optional, risky: VM snapshot first)" if group["risky"] else (
                " (optional)" if group["optional"] else ""))
        parts.append(f"<h2>{esc(group['title'])}{esc(tag)}</h2>")
        for step in group["steps"]:
            status = step["status"]
            parts.append(f"<div class='step'><b>{esc(step['id'])}.</b> {esc(step['do'])}"
                         f"<br><i>Expected:</i> {esc(step['expect'])}"
                         f"<br><span class='{esc(status)}'>{esc(_STATUS_WORDS.get(status, status))}</span>"
                         + (f" ({esc(step['time'])})" if step["time"] else ""))
            if step["note"]:
                parts.append(f"<div class='note'>{esc(step['note'])}</div>")
            for shot in step["screenshots"]:
                parts.append(f"<div>Screenshot: <a href='../{esc(SCREENSHOTS)}/{esc(shot)}'>{esc(shot)}</a></div>")
            parts.append("</div>")
    if data["questions"]:
        parts.append("<h2>Questions for the developer</h2>")
        for q in data["questions"]:
            parts.append(f"<div class='step'><b>Q{q['number']}</b> (step {esc(q['step'])}, {esc(q['time'])}): "
                         f"{esc(q['text'])}</div>")
    parts.append("</body></html>")
    return "\n".join(parts)


def questions_html(progress: Progress, answers: dict[int, str]) -> str:
    """"Questions for the developer": one readable file, each question with its step and
    context, and the answer if the developer has written one."""
    esc = html.escape
    parts = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Questions for the developer</title>"
             f"<style>{_STYLE}</style></head><body><h1>Questions for the developer</h1>",
             f"<p>Answer in <b>{esc(ANSWERS)}</b> in this folder, like <code>Q1: your answer</code>, "
             f"or by e-mail to {esc(CONTACT)}.</p>"]
    if not progress.questions:
        parts.append("<p>No questions yet.</p>")
    for q in progress.questions:
        parts.append(f"<h2>Q{q['number']}: step {esc(q['step'])} ({esc(q['group'])})</h2>"
                     f"<p class='note'>{esc(q['text'])}</p>"
                     f"<p><i>Context:</i> {esc(q['context'])}<br><i>Asked:</i> {esc(q['time'])}</p>")
        answer = answers.get(int(q["number"]))
        parts.append(f"<p class='answer'><b>Answer:</b> {esc(answer)}</p>" if answer
                     else "<p><i>Not answered yet.</i></p>")
    parts.append("</body></html>")
    return "\n".join(parts)


def history_text(path: Path, limit: int = 300) -> str:
    """The most recent entries of Everstead's change history, newest first, read with
    Everstead's own history reader (fixed fields only; damaged lines are skipped).
    Never raises: a real history (Dec 14) has times written as text, which an
    earlier version of this couldn't read, and Finish then silently did nothing."""
    from horizon.actions.history import ActionHistory

    try:
        entries = ActionHistory(path).entries(limit)
    except Exception as error:  # noqa: BLE001 - the bundle is still made without it
        return f"(Everstead's change history couldn't be read: {type(error).__name__}.)"
    out = []
    for entry in entries:
        try:
            when = datetime.datetime.fromtimestamp(entry.time).strftime("%Y-%m-%d %H:%M")
        except (ValueError, OverflowError, OSError):
            when = "unknown time"
        out.append(f"{when}  {entry.title}: {entry.result}. {entry.message}")
    return "\n".join(out) or "(No change history yet.)"


NOT_UNDERSTOOD_TXT = "Questions Everstead didn't understand.txt"


def finished_bundle(data: dict, log: str, screenshots: Iterable[Path], not_understood: str = "") -> bytes:
    """One zip with the report, the results, the cleaned log and the screenshots;
    plus the questions Everstead didn't understand, only if the tester ticked it."""
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(f"{RESULTS}/{REPORT_HTML}", report_html(data))
        bundle.writestr(f"{RESULTS}/{REPORT_JSON}", json.dumps(data, indent=2, ensure_ascii=False))
        bundle.writestr(f"{RESULTS}/Everstead log (personal details removed).txt", log)
        if not_understood.strip():
            bundle.writestr(f"{RESULTS}/{NOT_UNDERSTOOD_TXT}", not_understood)
        for shot in screenshots:
            if shot.is_file():
                bundle.write(shot, f"{SCREENSHOTS}/{shot.name}")
    return buffer.getvalue()
