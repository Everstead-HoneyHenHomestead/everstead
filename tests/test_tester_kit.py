# SPDX-License-Identifier: GPL-3.0-or-later
"""The Tester kit (Dec 14): the test plan, progress, the hand-off folder
(a pretend one in tmp_path, never a real stick), questions and answers, a newer
.deb, personal details removed, and that nothing ever runs by itself."""

import json
import re
import urllib.parse
import zipfile
from pathlib import Path

import pytest

from horizon.system import forum_copy
from horizon.system import tester_kit as kit

ROOT = Path(__file__).resolve().parent.parent
DETAILS = forum_copy.PersonalDetails(user="sam", home="/home/sam", hostname="sams-pc",
                                     real_names=("Sam Tester", "Sam", "Tester"))
CLEAN = kit.cleaner(DETAILS)
RISKY = {"shield"}


def fake_dpkg(installed="0.5.2"):
    """Plays dpkg-query and dpkg --compare-versions (simple numeric compare)."""
    calls = []

    def key(version):
        main, _, test = version.partition("~")
        return tuple(int(p) for p in main.split(".")), (0 if test else 1), test

    def run(argv, timeout):
        calls.append(argv)
        if argv[0] == "dpkg-query":
            return (0, installed) if installed else (1, "")
        if argv[:2] == ["dpkg", "--compare-versions"]:
            return (0 if key(argv[2]) > key(argv[4]) else 1, "")
        return None
    run.calls = calls
    return run


@pytest.fixture
def qt_app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def write_real_history(path):
    """Everstead's real history file, written by Everstead's own writer (time as text,
    "timestamp" and "action"), plus an older line and a damaged one (Dec 14)."""
    from horizon.actions.history import ActionHistory

    ActionHistory(path, clock=lambda: 1797295695.0).record(
        "empty_trash", "Empty the Trash", "done", "Emptied /home/sam/.local/share/Trash")
    with path.open("a") as handle:
        handle.write(json.dumps({"time": "2026-12-03T16:04:55-0500", "timestamp": 1796331895.06,
                                 "action": "clear_thumbnails", "title": "Clear picture previews",
                                 "result": "done", "message": "Picture previews cleared."}) + "\n")
        handle.write(json.dumps({"time": "2026-12-03T16:04:55-0500", "action": "x"}) + "\n")
        handle.write("not json\n")


# ----------------------------------------------------------------------
# The plan
# ----------------------------------------------------------------------


def test_the_plan_is_the_beta():                                  # Dec 28 (0.6.47)
    plan = kit.load_plan()
    groups = {g.id: g for g in plan.groups}
    assert plan.title == "Everstead tester's guide, beta (Zorin OS 18; a virtual machine is safest)"
    assert 75 <= len(plan.steps()) <= 95
    assert {g.id for g in plan.groups if g.risky} == RISKY
    for group in plan.groups:
        if group.risky:                     # VM only; on a real PC, read the card and Cancel
            assert group.optional and "snapshot" in group.intro.lower()
            assert "only in a virtual machine" in group.intro and "click Cancel" in group.intro
            assert "snapshot" in group.steps[0].do.lower()
    core = [g for g in plan.groups if not g.optional]
    assert [g.id for g in core][:6] == ["start", "welcome", "home", "words", "windows", "health"]
    updates = groups["updates"]
    assert "Step 13.3 is optional" in updates.intro and "click Cancel" in updates.intro
    assert updates.steps[2].id == "13.3" and updates.steps[2].do.startswith("Optional, VM only")
    assert "rescue" not in groups and "browser" not in groups        # not in the free version
    usb = groups["usb"]
    assert usb.optional and not usb.risky and "skip this group if you can't pass a USB stick" in usb.intro
    assert "Never approve a format" in usb.intro
    assert "drag the stick" in usb.steps[2].do and "click Cancel" in usb.steps[4].do
    home = groups["home"]
    assert "type 10 questions in your own words" in home.steps[6].do
    assert "Show the list" in home.steps[7].do
    assert "Health → \"What Everstead changed\"" in groups["notifications"].steps[1].expect
    assert not any("Make it use the shield" in step.do for _g, step in plan.steps())


def test_terminal_checks_are_only_shown_never_run():
    plan = kit.load_plan()
    commands = [s.terminal for _g, s in plan.steps() if s.terminal]
    assert commands and all(s.terminal_expect for _g, s in plan.steps() if s.terminal)
    for command in commands:                                       # read-only checks
        assert not re.search(r"\b(rm|sudo|dd|mkfs|apt install|apt remove)\b", command)
    source = (ROOT / "horizon" / "tester_service.py").read_text()
    assert "terminal" not in re.findall(r"self\._run\(\[([^\]]*)", source)


@pytest.mark.parametrize("broken, problem", [
    ({"groups": []}, "no steps"),
    ({"groups": [{"id": "a", "title": "A", "steps": []}]}, "has no steps"),
    ({"groups": [{"id": "a", "title": "A", "risky": True,
                  "steps": [{"id": "1", "do": "x", "expect": "y"}]}]}, "must be optional"),
    ({"groups": [{"id": "a", "title": "A", "steps": [{"id": "1", "do": "x", "expect": "y"},
                                                       {"id": "1", "do": "x", "expect": "y"}]}]}, "used twice"),
])
def test_a_broken_plan_is_refused(tmp_path, broken, problem):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(broken))
    with pytest.raises(kit.PlanError, match=problem):
        kit.load_plan(path)


# ----------------------------------------------------------------------
# Personal details
# ----------------------------------------------------------------------


def test_notes_and_logs_are_cleaned_with_horizons_cleaner():
    text = ("sam on sams-pc: /home/sam/Documents/x failed, mail sam@example.org, Sam Tester, "
            "192.168.1.20, frobnicator[2211]")
    cleaned = CLEAN(text)
    for private in ("sams-pc", "/home/sam/", "sam@example.org", "Sam Tester", "192.168.1.20"):
        assert private not in cleaned
    assert "frobnicator[2211]" in cleaned and "/home/USER/Documents" in cleaned
    long_log = ("line for sam on sams-pc\n" * 3000)                 # longer than one clean
    assert "sam " not in CLEAN(long_log) and CLEAN(long_log).count("USER") == 3000


# ----------------------------------------------------------------------
# The hand-off folder
# ----------------------------------------------------------------------


@pytest.fixture
def stick(tmp_path):
    """A pretend /media/<user> with an open READ ME part and the encrypted part."""
    media = tmp_path / "media" / "sam"
    (media / "READ ME").mkdir(parents=True)
    (media / "READ ME" / kit.START_HERE).write_text("<html>")
    handoff = media / "Everstead handoff"
    handoff.mkdir()
    return media, handoff


def paths(places):
    return [place["path"] for place in places]


def test_candidates_are_the_drives_and_folders_with_start_here(stick, tmp_path):
    media, handoff = stick
    inner = handoff / "Round 1"
    inner.mkdir()
    (inner / kit.START_HERE).write_text("x")
    (handoff / "Other").mkdir()
    found = kit.candidate_folders([media, tmp_path / "missing"], encrypted=set())
    assert paths(found) == [str(media / "Everstead handoff"), str(inner), str(media / "READ ME")]
    assert found[1]["label"] == "Everstead handoff / Round 1"
    assert kit.drive_folders("sam") == [Path("/media/sam"), Path("/run/media/sam")]


def test_only_the_encrypted_part_is_offered_when_it_is_open(stick):
    """The two-part stick (Dec 14): results go on "Everstead handoff" (LUKS),
    never on the open "READ ME" part that Windows can read."""
    media, handoff = stick
    found = kit.candidate_folders([media], encrypted={str(handoff)})
    assert found == [{"path": str(handoff), "label": "Everstead handoff", "encrypted": True}]


def test_encrypted_mounts_are_read_from_mountinfo(tmp_path):
    info = tmp_path / "mountinfo"
    info.write_text(
        "36 25 8:1 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw\n"
        "90 30 252:1 / /media/sam/Everstead\\040handoff rw,nosuid shared:50 - ext4 /dev/mapper/luks-1234 rw\n"
        "91 30 8:33 / /media/sam/READ\\040ME rw,nosuid shared:51 - exfat /dev/sdc1 rw\n"
        "92 30 252:2 / /media/sam/Other rw shared:52 - ext4 /dev/dm-3 rw\n"
        "broken line\n")
    assert kit.encrypted_mounts(info) == {"/media/sam/Everstead handoff", "/media/sam/Other"}
    assert kit.encrypted_mounts(tmp_path / "missing") == set()


def test_lost_found_and_unreadable_folders_never_crash(stick, tmp_path):
    """a test, Dec 14: an ext4 stick's lost+found (root only) crashed the kit."""
    import os

    media, handoff = stick
    lost = handoff / "lost+found"
    lost.mkdir()
    private = handoff / "Private"
    private.mkdir()
    (private / kit.START_HERE).write_text("x")
    other_drive = media / "Locked drive"
    other_drive.mkdir()
    (other_drive / "Inside").mkdir()
    for folder in (lost, private, other_drive):
        folder.chmod(0o000)
    try:
        if os.access(lost, os.R_OK):
            pytest.skip("running as root: permissions aren't enforced")
        found = paths(kit.candidate_folders([media], encrypted=set()))
        assert found == [str(handoff), str(media / "READ ME")]   # unreadable ones left out
        assert kit.folder_problem(other_drive / "Inside") != ""
    finally:
        for folder in (lost, private, other_drive):
            folder.chmod(0o755)


def test_a_vanished_mount_or_stick_never_crashes(stick, monkeypatch):
    media, handoff = stick
    real_iterdir = Path.iterdir

    def failing(self):
        if self == handoff:
            raise OSError(5, "Input/output error")              # stick pulled out mid-scan
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", failing)
    assert paths(kit.candidate_folders([media], encrypted=set())) == [str(handoff), str(media / "READ ME")]
    monkeypatch.setattr(Path, "iterdir", real_iterdir)
    real_is_dir = Path.is_dir

    def denied(self):
        if self.parent == media:
            raise PermissionError(13, "Permission denied")
        return real_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", denied)
    assert kit.candidate_folders([media], encrypted=set()) == []
    assert kit.folder_problem(handoff) != ""
    monkeypatch.setattr(Path, "is_dir", real_is_dir)
    assert kit.newer_package(media / "gone", "0.5.2", fake_dpkg()) is None
    assert kit.read_answers(media / "gone") == {}


def test_preparing_the_folder_never_overwrites(stick, tmp_path):
    _media, handoff = stick
    source = tmp_path / "START HERE.html"
    source.write_text("from Everstead")
    (handoff / kit.ANSWERS).write_text("Q1: a real answer\n")
    kit.prepare_folder(handoff, source)
    assert sorted(p.name for p in handoff.iterdir()) == sorted(
        [kit.ANSWERS, kit.RESULTS, kit.SCREENSHOTS, kit.NEW_VERSION, kit.START_HERE])
    assert (handoff / kit.ANSWERS).read_text() == "Q1: a real answer\n"
    (handoff / kit.START_HERE).write_text("the developer's own copy")
    kit.prepare_folder(handoff, source)
    assert (handoff / kit.START_HERE).read_text() == "the developer's own copy"


def test_the_template_alone_gives_no_answers(tmp_path):
    """a test, Dec 14: the example line was read as the developer's answer to Q1."""
    kit.prepare_folder(tmp_path)
    assert kit.ANSWERS_DIVIDER in (tmp_path / kit.ANSWERS).read_text()
    assert kit.read_answers(tmp_path) == {}
    old = ("Answers from the developer\n=================\n\nWrite each answer after its question number, like this:\n\n"
           "Q1: Yes, that's expected. Carry on with the next step.\n\nAn answer can go over several lines.\n")
    (tmp_path / kit.ANSWERS).write_text(old)                       # a stick from before the fix
    assert kit.read_answers(tmp_path) == {}
    (tmp_path / kit.ANSWERS).write_text(old + "Q1 Test answer\n")
    assert kit.read_answers(tmp_path) == {1: "Test answer"}


@pytest.mark.parametrize("line, number, answer", [
    ("Q1: Yes, fine.", 1, "Yes, fine."),
    ("Q1 Test answer", 1, "Test answer"),                          # a common style: no colon
    ("Q2 - Carry on", 2, "Carry on"),
    ("q3. lower case", 3, "lower case"),
    ("Q4) bracket", 4, "bracket"),
    ("  Q12:indented, no space", 12, "indented, no space"),
])
def test_mikes_answer_styles(tmp_path, line, number, answer):
    (tmp_path / kit.ANSWERS).write_text(kit.ANSWERS_TEMPLATE + line + "\n")
    assert kit.read_answers(tmp_path) == {number: answer}


def test_answers_over_lines_repeats_and_blanks(tmp_path):
    (tmp_path / kit.ANSWERS).write_text(
        kit.ANSWERS_TEMPLATE + "Q1: first try\nQ2\nTwo lines,\nsecond line.\nQ3:\nQ1: changed my mind\n"
        "Q0: never an answer\nQ12abc is not a number line\n")
    found = kit.read_answers(tmp_path)
    assert found[1] == "changed my mind"                           # the last one counts
    assert found[2] == "Two lines,\nsecond line." and 3 not in found and 0 not in found
    assert sorted(found) == [1, 2]                                 # Q0 and "Q12abc" are never answers
    assert kit.read_answers(tmp_path / "missing") == {}


def test_a_question_has_its_step_and_context_and_an_email_link():
    progress = kit.Progress()
    q = kit.add_question(progress, "4.2", "4. Health and fixes", "Why does sam see this on sams-pc?",
                         "Step 4.2 on /home/sam", CLEAN)
    assert q["number"] == 1 and "sam" not in q["text"].replace("same", "") and "USER" in q["text"]
    assert "/home/USER" in q["context"]
    link = kit.email_link(q)
    assert link.startswith("mailto:support@honeyhenhomestead.com?")
    fields = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
    assert "question 1 (step 4.2)" in fields["subject"][0] and "HOSTNAME" in fields["body"][0]
    assert kit.add_question(progress, "4.3", "x", "Next?", "", CLEAN)["number"] == 2


def test_questions_file_shows_answers_beside_questions():
    progress = kit.Progress()
    kit.add_question(progress, "4.2", "Health", "Is <this> right?", "ctx", CLEAN)
    kit.add_question(progress, "5.1", "History", "And this?", "ctx", CLEAN)
    page = kit.questions_html(progress, {1: "Yes & fine"})
    assert "Is &lt;this&gt; right?" in page and "Yes &amp; fine" in page
    assert page.count("Not answered yet") == 1 and "support@honeyhenhomestead.com" in page


# ----------------------------------------------------------------------
# A newer .deb on the stick
# ----------------------------------------------------------------------


def test_a_newer_deb_is_offered_never_installed(stick):
    _media, handoff = stick
    new = handoff / kit.NEW_VERSION
    new.mkdir()
    for name in ("horizon_0.5.2_amd64.deb", "horizon_0.5.3~test1_amd64.deb", "horizon_0.5.3_amd64.deb",
                 "notes.txt", "other_9.9_amd64.deb"):
        (new / name).write_text("x")
    run = fake_dpkg("0.5.2")
    offer = kit.newer_package(handoff, kit.installed_version(run), run)
    assert offer["version"] == "0.5.3" and offer["path"].endswith("horizon_0.5.3_amd64.deb")
    assert offer["command"] == "sudo apt install '" + offer["path"] + "'"
    assert all(call[0] in ("dpkg-query", "dpkg") and "install" not in call for call in run.calls)
    assert kit.newer_package(handoff, "0.5.3", fake_dpkg("0.5.3")) is None
    assert kit.newer_package(handoff, "", run) is None              # not installed from a .deb


# ----------------------------------------------------------------------
# The service: saving, resuming, and a stick that goes away
# ----------------------------------------------------------------------


@pytest.fixture
def service(tmp_path, stick, qt_app):
    from horizon.tester_service import TesterService

    media, handoff = stick
    history = tmp_path / "history.jsonl"
    write_real_history(history)
    start_here = tmp_path / "START HERE.html"
    start_here.write_text("<html>start</html>")

    def make():
        return TesterService(True, results_dir=tmp_path / "results", roots=[media], history_path=history,
                             clean=CLEAN, run=fake_dpkg("0.5.2"), start_here=start_here)
    yield make, handoff, tmp_path / "results"


def settle(tester, qt_app):
    tester.flush()
    qt_app.processEvents()


def test_inactive_without_tester_flag(qt_app):
    from horizon.tester_service import TesterService

    tester = TesterService(False)
    assert tester.active is False and tester.step == {} and tester.groups == []
    tester.mark("pass", "x")                                       # does nothing
    tester.shutdown()


def test_results_save_after_every_step_and_resume(service, qt_app):
    make, handoff, results = service
    tester = make()
    settle(tester, qt_app)
    assert tester.step["id"] == "1.1" and tester.step["firstInGroup"]
    assert [c["label"] for c in tester.candidates] == ["Everstead handoff", "READ ME"]
    assert tester.useFolder("/somewhere/typed") != ""                # only offered folders
    assert tester.useFolder(str(handoff)) == ""
    tester.mark("pass", "")
    tester.mark("fail", "Window was blank for sam on sams-pc")
    settle(tester, qt_app)
    assert tester.step["id"] == "1.3"
    assert "on this PC and in the hand-off folder" in tester.saveMessage
    saved = json.loads((handoff / kit.RESULTS / kit.REPORT_JSON).read_text())
    assert saved["counts"]["pass"] == 1 and saved["counts"]["fail"] == 1
    note = saved["groups"][0]["steps"][1]["note"]
    assert note == "Window was blank for USER on HOSTNAME"
    assert (handoff / kit.START_HERE).read_text() == "<html>start</html>"
    assert (results / kit.PROGRESS).is_file() and (results / kit.REPORT_HTML).is_file()
    tester.shutdown()
    again = make()                                                 # reboot / VM snapshot restore
    assert again.step["id"] == "1.3" and again.folder == str(handoff)
    assert again.counts["pass"] == 1
    again.shutdown()


def test_saving_still_works_on_this_pc_when_the_stick_is_gone(service, qt_app):
    make, handoff, results = service
    tester = make()
    settle(tester, qt_app)
    tester.useFolder(str(handoff))
    settle(tester, qt_app)
    import shutil
    shutil.rmtree(handoff)                                          # stick pulled out
    tester.mark("pass", "")
    settle(tester, qt_app)
    assert "but not in the hand-off folder" in tester.saveMessage
    assert json.loads((results / kit.REPORT_JSON).read_text())["counts"]["pass"] == 1
    tester.shutdown()


def test_optional_groups_can_be_skipped_but_core_ones_cannot(service, qt_app):
    make, _handoff, _results = service
    tester = make()
    tester.skipGroup("home")                                       # core: refused
    assert tester.counts["skip"] == 0
    tester.goTo("18.1")
    assert tester.step["risky"] and tester.step["optional"]
    tester.skipGroup("shield")
    assert tester.counts["skip"] == 5 and tester.step["id"] == "1.1"   # the last group: back to the first open step
    tester.shutdown()


def test_answers_show_at_their_step(service, qt_app):
    make, handoff, _results = service
    tester = make()
    settle(tester, qt_app)
    tester.useFolder(str(handoff))
    tester.goTo("4.2")
    question = tester.ask("Is the card meant to say Medium?")
    assert question["number"] == 1 and question["email"].startswith("mailto:support@honeyhenhomestead.com")
    settle(tester, qt_app)
    assert "Is the card meant to say Medium?" in (handoff / kit.QUESTIONS).read_text()
    (handoff / kit.ANSWERS).write_text(kit.ANSWERS_TEMPLATE + "Q1: Yes, Medium is right.\n")
    tester.checkFolder()
    settle(tester, qt_app)
    assert tester.answeredCount == 1
    assert tester.step["questions"] == [{"number": 1, "text": "Is the card meant to say Medium?",
                                         "answer": "Yes, Medium is right."}]
    tester.shutdown()


def test_newer_version_on_the_stick_is_offered(service, qt_app):
    make, handoff, _results = service
    (handoff / kit.NEW_VERSION).mkdir()
    (handoff / kit.NEW_VERSION / "horizon_0.5.3_amd64.deb").write_text("x")
    tester = make()
    settle(tester, qt_app)
    tester.useFolder(str(handoff))
    settle(tester, qt_app)
    assert tester.newer["version"] == "0.5.3" and tester.newer["url"].startswith("file:///")
    tester.shutdown()


def test_finish_shows_the_cleaned_log_then_writes_one_bundle(service, qt_app):
    make, handoff, results = service
    tester = make()
    settle(tester, qt_app)
    tester.useFolder(str(handoff))
    tester.mark("pass", "")
    preview = tester.finishPreview()
    assert "Empty the Trash: done. Emptied /home/USER/.local/share/Trash" in preview
    assert "/home/sam" not in preview
    (results / kit.SCREENSHOTS).mkdir(parents=True)
    (results / kit.SCREENSHOTS / "step 1.1 (1).png").write_bytes(b"png")
    tester.finish()
    settle(tester, qt_app)
    settle(tester, qt_app)
    assert "hand-off folder" in tester.finishMessage and tester.finished
    with zipfile.ZipFile(handoff / kit.RESULTS / kit.FINISHED_ZIP) as bundle:
        names = sorted(bundle.namelist())
        log = bundle.read("Results/Everstead log (personal details removed).txt").decode()
    assert names == ["Results/Everstead log (personal details removed).txt", "Results/Everstead test results.html",
                     "Results/Everstead test results.json", "Screenshots/step 1.1 (1).png"]
    assert log == preview
    assert (results / kit.FINISHED_ZIP).is_file()
    tester.shutdown()


def test_start_here_page_leads_with_windows_and_the_format_warning():
    page = (ROOT / "tester" / kit.START_HERE).read_text()
    windows = page.index("Install a virtual machine app on Windows")
    warning = page.index("Never format the stick")
    assert warning < windows < page.index("Create the virtual machine") < page.index("Install Zorin OS 18") \
        < page.index("virtual machine helpers") < page.index("Pass the USB stick through") \
        < page.index("Clean Zorin") < page.index("Install Everstead") < page.index("everstead --tester")
    for needed in ("Click Cancel. Never click Format.", "VMware Workstation Pro", "VirtualBox Extension Pack",
                   "4 cores", "8 GB", "60 GB", "support@honeyhenhomestead.com",
                   "Questions for the developer", "Answers from the developer", "Hyper-V"):
        assert needed in page, needed


def test_the_real_window_with_the_testers_guide(tmp_path_factory, stick):
    """horizon --tester: the guide beside the normal app, clicked like a person.
    Nothing runs by itself and no pop-up window appears."""
    pytest.importorskip("PySide6.QtQuick")
    import subprocess
    import sys

    from tests.page_env import page_env

    media, handoff = stick
    base = tmp_path_factory.mktemp("tester-window")
    (base / "settings").mkdir()
    env = page_env(tmp_path_factory)
    # A real tester's state (Dec 14): real-format history, a newer .deb on the stick.
    write_real_history(Path(env["XDG_DATA_HOME"]) / "everstead" / "history.jsonl")
    (handoff / kit.NEW_VERSION).mkdir()
    (handoff / kit.NEW_VERSION / "horizon_0.5.9_amd64.deb").write_text("x")
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "tester_driver.py"), str(base / "settings"),
                             str(media), str(base / "results")],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("TESTER ")]
    assert lines, result.stdout[-2000:] + result.stderr[-2000:]
    report = json.loads(lines[-1][len("TESTER "):])
    steps = report["steps"]
    assert report["errors"] == [], report
    assert steps["panel shown"] and steps["pages beside the panel"]
    assert steps["first step"].startswith("Step 1.1")
    assert steps["folder buttons"][0] == "Use Everstead handoff"
    assert steps["note preview shown"] is True
    assert steps["after two"].startswith("Step 1.3") and steps["note cleared for new step"] == ""
    assert steps["question saved"].startswith("Saved as Q1") and steps["email button"]
    assert steps["screenshot shown to check"] is True
    assert steps["risky note"] is True and steps["after skipping shield"].startswith("Step 1.3")
    assert "What Everstead changed during the test" in steps["finish preview"]
    assert steps["newer shown"] is True
    # Dec 14: nothing moves under the mouse, and a double click marks one step.
    assert steps["after a double click"].startswith("Step 1.2")
    assert len(set(steps["pass button positions"])) == 1, steps["pass button positions"]
    before, after, still_shown = steps["step text moved"]
    assert not still_shown and abs(before - after) < 1, steps["step text moved"]
    assert steps["finish error"] in (None, "")
    # Dec 14: scrolled to the end, Finish opened its review off screen.
    assert steps["review on screen"] == [True, True]
    # Finish is always on screen and always says Finish (0.6.31).
    assert steps["finish bar"] == "Finish and save the results" and steps["finish bar on screen"] is True
    assert steps["finish after saving"] == ["Finish and save the results"] * 2
    # 0.6.32: after saving, the bar's Finish is still on screen with the same label
    # (also after going back), the review page is solid and its checkbox label wraps.
    assert steps["bar during review"] == [True, "Finish and save the results"]
    assert steps["finish after going back"] == "Finish and save the results"
    assert steps["finish bar on screen after saving"] is True
    assert steps["review alpha"] == 1.0
    truncated, fits, _lines = steps["include label"]
    assert truncated is False and fits is True, steps["include label"]
    assert steps["second save"].startswith("Done. The results are in the hand-off folder"), steps["second save"]
    assert steps["finish message"].startswith("Done. The results are in the hand-off folder")
    assert steps["counts"].startswith("1 passed · 1 failed · 5 skipped")
    assert steps["changes run"] == [] and steps["modal windows"] == []
    saved = json.loads((handoff / kit.RESULTS / kit.REPORT_JSON).read_text())
    assert saved["groups"][0]["steps"][1]["note"] == "Blank, see /home/USER/x"
    assert saved["groups"][0]["steps"][2]["screenshots"] == ["step 1.3 (1).png"]
    assert (handoff / kit.SCREENSHOTS / "step 1.3 (1).png").stat().st_size > 1000
    assert "Is this expected?" in (handoff / kit.QUESTIONS).read_text()
    assert (handoff / kit.RESULTS / kit.FINISHED_ZIP).is_file()


def test_the_kit_starts_even_if_scanning_the_stick_fails(service, qt_app, monkeypatch):
    make, _handoff, _results = service

    def broken(roots, encrypted=None):
        raise PermissionError(13, "Permission denied: lost+found")

    monkeypatch.setattr(kit, "candidate_folders", broken)
    tester = make()                                                # no crash at start
    settle(tester, qt_app)
    assert tester.active and tester.candidates == [] and tester.step["id"] == "1.1"
    tester.shutdown()


def test_start_here_works_on_its_own_from_the_open_part():
    """It's read on Windows from the exFAT "READ ME" part, before Everstead is
    installed: one file, no pictures, scripts or links to other files."""
    page = (ROOT / "tester" / kit.START_HERE).read_text()
    assert not re.search(r"<(script|img|link|iframe)\b", page, re.I)
    assert not re.search(r"(src|href)=", page, re.I)
    assert "READ ME" in page and "Everstead handoff" in page and "encrypted" in page


def test_history_in_horizons_real_format_is_read(tmp_path):
    """a retest, Dec 14: times written as text crashed the Finish log."""
    path = tmp_path / "history.jsonl"
    write_real_history(path)
    text = kit.history_text(path)
    assert "Empty the Trash: done. Emptied /home/sam/.local/share/Trash" in text
    assert "Clear picture previews: done." in text and "2026-12-03" in text
    assert text.index("Empty the Trash") < text.index("Clear picture previews")      # newest first
    assert kit.history_text(tmp_path / "missing") == "(No change history yet.)"


def test_an_error_in_any_action_is_shown_never_silent(service, qt_app, monkeypatch, capsys):
    make, _handoff, _results = service
    tester = make()

    def broken(path, limit=300):
        raise ValueError("could not convert string to float: '2026-12-03T16:04:55-0500'")

    monkeypatch.setattr(kit, "history_text", broken)
    assert tester.finishPreview() == ""
    assert "Something went wrong (finishPreview: ValueError" in tester.errorMessage
    assert "Your results so far are saved" in tester.errorMessage
    tester.finish()                                                # nothing saved, error kept
    settle(tester, qt_app)
    assert tester.finishMessage == "" and "finishPreview" in tester.errorMessage
    err = capsys.readouterr().err
    assert "Everstead tester: Finish clicked" in err and "Traceback" in err and "ValueError" in err
    tester.clearError()
    assert tester.errorMessage == ""
    tester.shutdown()


def test_check_for_answers_puts_back_a_deleted_answers_file(service, qt_app):
    """Dec 14: after deleting Answers from the developer.txt, only the next save made it again."""
    make, handoff, _results = service
    tester = make()
    settle(tester, qt_app)
    tester.useFolder(str(handoff))
    settle(tester, qt_app)
    answers = handoff / kit.ANSWERS
    answers.unlink()
    tester.checkFolder()
    settle(tester, qt_app)
    assert answers.read_text() == kit.ANSWERS_TEMPLATE
    answers.write_text(kit.ANSWERS_TEMPLATE + "Q1 kept\n")
    tester.checkFolder()                                           # never overwritten
    settle(tester, qt_app)
    assert answers.read_text().endswith("Q1 kept\n")
    tester.shutdown()


def test_the_tester_guide_names_everstead_s_files():               # Dec 23 (0.6.12)
    """The package and the data folder are Everstead's since 0.6.0."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    guide = (root / "tester" / "START HERE.html").read_text()
    assert "everstead_…_amd64.deb" in guide and "horizon_" not in guide
    assert "share → everstead" in guide and "share → horizon" not in guide
    plan = json.loads((root / "horizon" / "tester_plan.json").read_text())
    commands = [step.get("terminal", "") for group in plan["groups"] for step in group["steps"]]
    assert "dpkg -s everstead | grep Version" in commands
    assert not any("horizon" in command for command in commands)


def test_finish_page_is_solid_keeps_the_bar_and_wraps_its_checkbox():
    """0.6.32: the guide showed through the Finish page, the page hid the bar's
    Finish button after saving, and the checkbox label was cut off."""
    qml = (ROOT / "qml" / "TesterPanel.qml").read_text()
    start = qml.index('objectName: "testerFinishReview"')
    review = qml[start:qml.index("ColumnLayout", start)]
    assert "color: horizonTheme.overlay" in review and "anchors.bottom: bottomBar.top" in review
    assert "anchors.fill: parent" not in review
    start = qml.index('objectName: "testerIncludeNotUnderstood"')
    checkbox = qml[start:qml.index("onToggled", start)]
    assert "contentItem: Label" in checkbox and "wrapMode: Text.WordWrap" in checkbox
