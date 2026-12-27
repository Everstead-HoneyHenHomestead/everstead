# SPDX-License-Identifier: GPL-3.0-or-later
"""The Tester kit's side panel (``everstead --tester``; Dec 14).

Shows one step at a time beside the normal app, records Pass / Fail / Skip
and notes, saves after every change (on this PC and in the hand-off folder),
and handles questions, the developer's answers, screenshots and a newer .deb on the
stick. It never runs commands or changes the system: every real change in
Everstead still goes through its normal approval card.

Disk work (the stick can be slow) runs on one background thread and reports
back by signal, so the window never freezes.
"""

from __future__ import annotations

import functools
import shutil
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable, Optional

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from horizon.actions.history import default_history_path
from horizon.system import tester_kit as kit

START_HERE_SOURCE = Path(__file__).resolve().parent.parent / "tester" / kit.START_HERE


def log(text: str) -> None:
    """One line in the Terminal Everstead was started from (Dec 14: so a click
    that seems to do nothing can be traced)."""
    print("Everstead tester: " + text, file=sys.stderr, flush=True)


def guarded(default=None):
    """Every action of the guide: an error is logged in full and shown in the panel,
    never silently swallowed (a failing click used to look like nothing happened)."""
    def wrap(method):
        @functools.wraps(method)
        def run(self, *args):
            try:
                return method(self, *args)
            except Exception as error:  # noqa: BLE001 - reported, never hidden
                self._report_error(method.__name__, error)
                return default
        return run
    return wrap


class TesterService(QObject):
    changed = Signal()
    errorChanged = Signal()
    saveChanged = Signal()
    shotChanged = Signal()
    _saved = Signal(str)
    _checked = Signal(object)
    _finished = Signal(str)
    _found = Signal(object)

    def __init__(self, active: bool, plan: Optional[kit.Plan] = None,
                 results_dir: Optional[Path] = None,
                 roots: Optional[Iterable[Path]] = None,
                 history_path: Optional[Path] = None,
                 clean: Optional[Callable[[str], str]] = None,
                 run: kit.Runner = kit.run_command,
                 start_here: Path = START_HERE_SOURCE,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._active = bool(active)
        self._plan = plan
        self._problem = ""
        if self._active and self._plan is None:
            try:
                self._plan = kit.load_plan()
            except kit.PlanError as error:
                self._problem = str(error)
                self._active = False
        self._results_dir = results_dir or kit.results_folder()
        self._roots = list(roots) if roots is not None else kit.drive_folders()
        self._history_path = history_path or default_history_path()
        self._clean = clean
        self._run = run
        self._start_here = start_here
        self._progress = kit.Progress()
        self._answers: dict[int, str] = {}
        self._newer: dict = {}
        self._version = ""
        self._system = ""
        self._save_message = ""
        self._finish_message = ""
        self._include_not_understood = False      # Finish: off unless ticked (0.6.26)
        self._error = ""
        self._folder_problem = ""
        self._candidates: list[dict] = []
        self._pending_shot: Optional[Path] = None
        self._window = None
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="horizon-tester")
        self._saved.connect(self._on_saved)
        self._checked.connect(self._on_checked)
        self._finished.connect(self._on_finished)
        self._found.connect(self._on_found)
        if self._active:
            self._progress = kit.load_progress(self._results_dir)
            if not self._progress.started:
                self._progress.started = kit.now_text()
            if not self._plan.find(self._progress.current):
                self._progress.current = kit.next_unanswered(self._plan, self._progress) \
                    or self._plan.steps()[0][1].id
            self._system = kit.system_summary()
            if self._progress.folder:
                self._folder_problem = kit.folder_problem(Path(self._progress.folder))
            self.refreshFolders()
            self._check_folder()

    # ------------------------------------------------------------------
    # Wiring
    # ------------------------------------------------------------------

    def set_window(self, window) -> None:
        """The main window, for screenshots of Everstead only (never the desktop)."""
        self._window = window

    def _cleaner(self) -> Callable[[str], str]:
        if self._clean is None:
            self._clean = kit.cleaner()
        return self._clean

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)

    def _report_error(self, what: str, error: BaseException) -> None:
        log(f"{what} failed:\n" + "".join(traceback.format_exception(error)).rstrip())
        self._error = (f"Something went wrong ({what}: {type(error).__name__}: {error}). "
                       "Your results so far are saved. Please tell the developer, with a screenshot.")
        self.errorChanged.emit()

    @Property(str, notify=errorChanged)
    def errorMessage(self) -> str:
        return self._error

    @Slot()
    def clearError(self) -> None:
        self._error = ""
        self.errorChanged.emit()

    # ------------------------------------------------------------------
    # Properties for the panel
    # ------------------------------------------------------------------

    @Property(bool, constant=True)
    def active(self) -> bool:
        return self._active

    @Property(str, constant=True)
    def problem(self) -> str:
        return self._problem

    @Property(str, constant=True)
    def title(self) -> str:
        return self._plan.title if self._plan else ""

    @Property(str, constant=True)
    def contact(self) -> str:
        return kit.CONTACT

    @Property("QVariant", notify=changed)
    def groups(self) -> list:
        if not self._active:
            return []
        out = []
        for group in self._plan.groups:
            statuses = [self._progress.results.get(s.id, {}).get("status", "") for s in group.steps]
            out.append({"id": group.id, "title": group.title, "optional": group.optional,
                        "risky": group.risky, "first": group.steps[0].id,
                        "done": sum(1 for s in statuses if s), "total": len(statuses),
                        "current": any(s.id == self._progress.current for s in group.steps)})
        return out

    @Property("QVariant", notify=changed)
    def step(self) -> dict:
        if not self._active:
            return {}
        found = self._plan.find(self._progress.current)
        group, step = found
        ids = [s.id for _g, s in self._plan.steps()]
        result = self._progress.results.get(step.id, {})
        questions = [{"number": q["number"], "text": q["text"],
                      "answer": self._answers.get(int(q["number"]), "")}
                     for q in self._progress.questions if q.get("step") == step.id]
        return {"id": step.id, "do": step.do, "expect": step.expect,
                "terminal": step.terminal, "terminalExpect": step.terminal_expect,
                "group": group.title, "intro": group.intro, "optional": group.optional,
                "risky": group.risky, "needs": group.needs,
                "firstInGroup": group.steps[0].id == step.id,
                "status": result.get("status", ""), "note": result.get("note", ""),
                "screenshots": list(result.get("screenshots", [])),
                "number": ids.index(step.id) + 1, "total": len(ids), "questions": questions}

    @Property("QVariant", notify=changed)
    def counts(self) -> dict:
        return kit.counts(self._plan, self._progress) if self._active else {}

    @Property(str, notify=changed)
    def folder(self) -> str:
        return self._progress.folder

    @Property(str, notify=changed)
    def folderProblem(self) -> str:
        return self._folder_problem

    @Property("QVariant", notify=changed)
    def candidates(self) -> list:
        return list(self._candidates)

    @Property("QVariant", notify=changed)
    def newer(self) -> dict:
        return dict(self._newer)

    @Property(int, notify=changed)
    def answeredCount(self) -> int:
        return sum(1 for q in self._progress.questions if int(q["number"]) in self._answers)

    @Property(bool, notify=changed)
    def finished(self) -> bool:
        return bool(self._progress.finished)

    @Property(str, notify=saveChanged)
    def saveMessage(self) -> str:
        return self._save_message

    @Property(str, notify=shotChanged)
    def pendingShot(self) -> str:
        return QUrl.fromLocalFile(str(self._pending_shot)).toString() if self._pending_shot else ""

    # ------------------------------------------------------------------
    # Moving through the steps and recording results
    # ------------------------------------------------------------------

    @Slot(str)
    @guarded(None)
    def goTo(self, step_id: str) -> None:
        if self._active and self._plan.find(step_id):
            self._progress.current = step_id
            self.changed.emit()
            self._save()

    @Slot(int)
    @guarded(None)
    def move(self, delta: int) -> None:
        if not self._active:
            return
        ids = [s.id for _g, s in self._plan.steps()]
        index = max(0, min(len(ids) - 1, ids.index(self._progress.current) + int(delta)))
        self.goTo(ids[index])

    @Slot(str, str)
    @guarded(None)
    def mark(self, status: str, note: str) -> None:
        """Pass, Fail or Skip for the current step, with an optional note, then
        on to the next step without a result."""
        if not self._active or status not in kit.STATUSES:
            return
        entry = self._progress.results.setdefault(self._progress.current, {})
        entry.update({"status": status, "note": self._cleaner()(note).strip(), "time": kit.now_text()})
        following = kit.next_unanswered(self._plan, self._progress, self._progress.current)
        if following:
            self._progress.current = following
        self.changed.emit()
        self._save()

    @Slot(str)
    @guarded(None)
    def skipGroup(self, group_id: str) -> None:
        """Skip every step of an optional group that has no result yet."""
        group = next((g for g in self._plan.groups if g.id == group_id), None) if self._active else None
        if group is None or not group.optional:
            return
        for step in group.steps:
            entry = self._progress.results.setdefault(step.id, {})
            if entry.get("status") not in kit.STATUSES:
                entry.update({"status": "skip", "note": "Optional group skipped.", "time": kit.now_text()})
        self._progress.current = kit.next_unanswered(self._plan, self._progress, group.steps[-1].id) \
            or self._progress.current
        self.changed.emit()
        self._save()

    @Slot(str, result=str)
    @guarded("")
    def preview(self, text: str) -> str:
        """Exactly what will be saved: the text with personal details replaced."""
        return self._cleaner()(text) if text else ""

    # ------------------------------------------------------------------
    # Questions for the developer
    # ------------------------------------------------------------------

    @Slot(str, result="QVariant")
    @guarded({})
    def ask(self, text: str) -> dict:
        """Save a question with its step and context. Returns the question with a
        mailto: link (the e-mail app opens only if the tester clicks it)."""
        if not self._active or not text.strip():
            return {}
        group, step = self._plan.find(self._progress.current)
        result = self._progress.results.get(step.id, {})
        context = (f"Step {step.id} ({group.title}): {step.do} Expected: {step.expect}"
                   + (f" Marked: {result['status']}." if result.get("status") else "")
                   + f" System: {self._system}. Everstead {self._version or 'version unknown'}.")
        question = kit.add_question(self._progress, step.id, group.title, text, context, self._cleaner())
        self.changed.emit()
        self._save()
        return dict(question, email=kit.email_link(question))

    @Slot()
    @guarded(None)
    def checkFolder(self) -> None:
        """Read the developer's answers and look for a newer Everstead again."""
        self.refreshFolders()
        self._check_folder()

    # ------------------------------------------------------------------
    # The hand-off folder
    # ------------------------------------------------------------------

    @Slot()
    @guarded(None)
    def refreshFolders(self) -> None:
        """Look for USB drives on the background thread: a slow or failing stick
        never freezes the window, and any error just means "nothing found"."""
        if not self._active:
            return
        roots = list(self._roots)

        def work():
            try:
                return kit.candidate_folders(roots)
            except OSError:
                return []

        future = self._pool.submit(work)
        future.add_done_callback(lambda f: self._found.emit(f.result() if not f.exception() else []))

    def _on_found(self, places) -> None:
        self._candidates = list(places or [])
        self.changed.emit()

    @Slot(str, result=str)
    @guarded("Something went wrong; see the message at the top.")
    def useFolder(self, path: str) -> str:
        """Use one of the offered folders (only those: never a typed-in path)."""
        if path not in [place["path"] for place in self._candidates]:
            return "Pick one of the folders in the list."
        problem = kit.folder_problem(Path(path))
        if problem:
            return problem
        self._progress.folder = path
        self._folder_problem = ""
        self.changed.emit()
        self._save()
        self._check_folder()
        return ""

    def _check_folder(self) -> None:
        folder = self._progress.folder
        if not self._active:
            return

        def work():
            answers, newer, problem = {}, None, ""
            version = kit.installed_version(self._run)
            if folder:
                problem = kit.folder_problem(Path(folder))
                if not problem:
                    try:   # puts back a deleted Answers file or folder (never overwrites)
                        kit.prepare_folder(Path(folder), self._start_here)
                    except OSError:
                        pass
                    answers = kit.read_answers(Path(folder))
                    newer = kit.newer_package(Path(folder), version, self._run)
            return {"answers": answers, "newer": newer, "problem": problem, "version": version}

        def checked(future) -> None:
            error = future.exception()
            if error is not None:
                log("checking the hand-off folder failed:\n"
                    + "".join(traceback.format_exception(error)).rstrip())
                self._checked.emit(None)
            else:
                self._checked.emit(future.result())

        self._pool.submit(work).add_done_callback(checked)

    def _on_checked(self, found) -> None:
        if not found:
            return
        self._answers = found["answers"]
        self._version = found["version"]
        self._folder_problem = found["problem"]
        newer = found["newer"]
        self._newer = dict(newer, url=QUrl.fromLocalFile(newer["path"]).toString()) if newer else {}
        self.changed.emit()

    # ------------------------------------------------------------------
    # Saving (after every change)
    # ------------------------------------------------------------------

    def _snapshot(self) -> tuple[dict, dict, str, dict]:
        data = kit.results_data(self._plan, self._progress, self._system, self._version)
        return (self._progress.to_dict(), data, self._progress.folder, dict(self._answers))

    def _save(self) -> None:
        if not self._active:
            return
        progress, data, folder, answers = self._snapshot()
        questions = kit.Progress.from_dict(progress)
        results_dir, start_here = self._results_dir, self._start_here

        def work() -> str:
            import json

            with self._lock:
                try:
                    kit.write_atomic(results_dir / kit.PROGRESS, json.dumps(progress, indent=2))
                    kit.write_atomic(results_dir / kit.REPORT_HTML, kit.report_html(data))
                    kit.write_atomic(results_dir / kit.REPORT_JSON, json.dumps(data, indent=2, ensure_ascii=False))
                except OSError:
                    return "Couldn't save on this PC. Is the disk full?"
                when = kit.now_text().split(" ")[1]
                if not folder:
                    return f"Saved on this PC at {when}. Pick a hand-off folder to save there too."
                target = Path(folder)
                try:
                    if kit.folder_problem(target):
                        raise OSError
                    kit.prepare_folder(target, start_here)
                    kit.write_atomic(target / kit.RESULTS / kit.REPORT_HTML, kit.report_html(data))
                    kit.write_atomic(target / kit.RESULTS / kit.REPORT_JSON,
                                     json.dumps(data, indent=2, ensure_ascii=False))
                    kit.write_atomic(target / kit.QUESTIONS, kit.questions_html(questions, answers))
                    for shot in (results_dir / kit.SCREENSHOTS).glob("*.png"):
                        copy = target / kit.SCREENSHOTS / shot.name
                        if not copy.exists():
                            shutil.copyfile(shot, copy)
                except OSError:
                    return (f"Saved on this PC at {when}, but not in the hand-off folder. "
                            "Check that the stick is plugged in and unlocked.")
                return f"Saved at {when}, on this PC and in the hand-off folder."

        def saved(future) -> None:
            error = future.exception()
            if error is not None:
                log("saving failed:\n" + "".join(traceback.format_exception(error)).rstrip())
                self._saved.emit(f"Couldn't save just now ({type(error).__name__}: {error}).")
            else:
                self._saved.emit(future.result())

        self._pool.submit(work).add_done_callback(saved)

    def _on_saved(self, message: str) -> None:
        self._save_message = message
        self.saveChanged.emit()

    @Slot(result=bool)
    def flush(self) -> bool:
        """Wait for saving to finish (tests, and quitting)."""
        self._pool.submit(lambda: None).result(timeout=30)
        return True

    # ------------------------------------------------------------------
    # Screenshots (of Everstead's window only; the tester sees each one first)
    # ------------------------------------------------------------------

    @Slot()
    @guarded(None)
    def takeScreenshot(self) -> None:
        if not self._active or self._window is None:
            return
        image = self._window.grabWindow()
        path = self._results_dir / "screenshot-to-check.png"
        try:
            self._results_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            image = None
        if image is None or image.isNull() or not image.save(str(path)):
            self._save_message = "Couldn't take a screenshot."
            self.saveChanged.emit()
            return
        self._pending_shot = path
        self.shotChanged.emit()

    @Slot()
    @guarded(None)
    def keepScreenshot(self) -> None:
        if self._pending_shot is None:
            return
        entry = self._progress.results.setdefault(self._progress.current, {})
        shots = entry.setdefault("screenshots", [])
        name = f"step {self._progress.current} ({len(shots) + 1}).png"
        target = self._results_dir / kit.SCREENSHOTS / name
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            self._pending_shot.replace(target)
        except OSError:
            self._save_message = "Couldn't keep the screenshot. Is the disk full?"
            self.saveChanged.emit()
            return
        shots.append(name)
        self._pending_shot = None
        self.shotChanged.emit()
        self.changed.emit()
        self._save()

    @Slot()
    @guarded(None)
    def discardScreenshot(self) -> None:
        if self._pending_shot is not None:
            try:
                self._pending_shot.unlink(missing_ok=True)
            except OSError:
                pass
            self._pending_shot = None
            self.shotChanged.emit()

    # ------------------------------------------------------------------
    # Finish: one bundle, shown first
    # ------------------------------------------------------------------

    @Slot(result=str)
    @guarded("")
    def finishPreview(self) -> str:
        """The cleaned log that will go into the bundle, for the tester to read first."""
        if not self._active:
            return ""
        log("Finish clicked: preparing the review.")
        c = kit.counts(self._plan, self._progress)
        text = self._cleaner()(
            f"{self._system}\nEverstead {self._version or 'version unknown'}\n"
            f"{c['pass']} passed, {c['fail']} failed, {c['skip']} skipped, {c['left']} not done yet.\n\n"
            "What Everstead changed during the test:\n" + kit.history_text(self._history_path))
        log(f"Finish review ready ({len(text)} characters).")
        return text

    @Property(str, notify=saveChanged)
    def finishMessage(self) -> str:
        return self._finish_message

    @Slot(result=str)
    @guarded("")
    def notUnderstoodText(self) -> str:
        """The questions Everstead didn't understand (personal details already
        removed), shown at Finish before the tester chooses to include them."""
        from horizon.assistant.not_understood import NotUnderstoodLog
        return self._cleaner()(NotUnderstoodLog().text())

    @Slot(bool)
    def setIncludeNotUnderstood(self, include: bool) -> None:
        """Finish's "Include the questions Everstead didn't understand" box (off by default)."""
        self._include_not_understood = bool(include)

    @Slot()
    @guarded(None)
    def finish(self) -> None:
        """Write the finished bundle (report, results, cleaned log, screenshots) on
        the background thread; finishMessage says how it went."""
        if not self._active:
            return
        log("Save the results clicked.")
        bundle_log = self.finishPreview()
        if not bundle_log:
            return                       # the error is already shown in the panel
        self._progress.finished = kit.now_text()
        self._finish_message = "Saving your results…"
        self.changed.emit()
        self.saveChanged.emit()
        _progress, data, folder, _answers = self._snapshot()
        results_dir = self._results_dir
        extra = self.notUnderstoodText() if self._include_not_understood else ""
        self._save()

        def work() -> str:
            try:
                shots = sorted((results_dir / kit.SCREENSHOTS).glob("*.png"))
                bundle = kit.finished_bundle(data, bundle_log, shots, extra)
                kit.write_atomic(results_dir / kit.FINISHED_ZIP, bundle)
            except OSError:
                return "Couldn't save the results on this PC. Is the disk full?"
            if folder and not kit.folder_problem(Path(folder)):
                try:
                    kit.write_atomic(Path(folder) / kit.RESULTS / kit.FINISHED_ZIP, bundle)
                except OSError:
                    pass
                else:
                    return ("Done. The results are in the hand-off folder (Results, "
                            f"\"{kit.FINISHED_ZIP}\"). Pass the stick back to the developer, or e-mail that file "
                            f"to {kit.CONTACT}.")
            return (f"Done. The results are in your home folder, \"Everstead test results\" "
                    f"(\"{kit.FINISHED_ZIP}\"). E-mail that file to {kit.CONTACT}.")

        def done(future) -> None:
            error = future.exception()
            if error is not None:
                log("saving the results failed:\n" + "".join(traceback.format_exception(error)).rstrip())
                self._finished.emit(f"Couldn't save the results ({type(error).__name__}: {error}). "
                                    "Please tell the developer, with a screenshot.")
            else:
                self._finished.emit(future.result())

        self._pool.submit(work).add_done_callback(done)

    def _on_finished(self, message: str) -> None:
        log("Finish: " + message)
        self._finish_message = message
        self.saveChanged.emit()
