# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for right-click file actions: path safety, rename rules, paste
conflicts, Trash, Open with, Add to desktop and where apps came from."""

from __future__ import annotations

import os
import stat
import threading
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication

from horizon import file_operations as ops
from horizon.file_actions import FileActions
from horizon.system import app_sources, desktop_launcher, open_with


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def roots(home):
    return ops.allowed_roots(home)


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "secret.txt").write_text("not yours")
    return folder


def make(path: Path, text: str = "hello") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


class FakeTrash:
    """Records what would go to the Trash and moves it to a fake Trash folder."""

    def __init__(self, folder: Path, fail: bool = False):
        self.folder = folder
        self.folder.mkdir(exist_ok=True)
        self.fail = fail
        self.calls = []

    def __call__(self, paths):
        self.calls.append(list(paths))
        if self.fail:
            return [], ["couldn't"]
        moved = []
        for path in paths:
            target = self.folder / f"{len(os.listdir(self.folder))}-{Path(path).name}"
            os.rename(path, target)
            moved.append(Path(path))
        return moved, []


# ----------------------------------------------------------------------
# Path safety
# ----------------------------------------------------------------------


def test_items_inside_home_are_allowed(home, roots):
    item = make(home / "Documents" / "a.txt")
    assert ops.safe_existing(str(item), roots) == item


def test_items_outside_home_are_refused(roots, outside):
    with pytest.raises(ops.Refused, match="home folder"):
        ops.safe_existing(str(outside / "secret.txt"), roots)


def test_symlink_leading_out_of_home_is_refused(home, roots, outside):
    (home / "link").symlink_to(outside / "secret.txt")
    (home / "folderlink").symlink_to(outside)
    with pytest.raises(ops.Refused):
        ops.safe_existing(str(home / "link"), roots)
    with pytest.raises(ops.Refused):
        ops.safe_folder(str(home / "folderlink"), roots)


def test_dot_dot_cannot_escape(home, roots, outside):
    with pytest.raises(ops.Refused):
        ops.safe_existing(str(home / ".." / "outside" / "secret.txt"), roots)


def test_home_itself_cannot_be_renamed_or_trashed(home, roots):
    with pytest.raises(ops.Refused):
        ops.safe_existing(str(home), roots)
    assert ops.safe_folder(str(home), roots) == home        # but you can paste into it


def test_missing_items_and_files_as_folders(home, roots):
    with pytest.raises(ops.Refused):
        ops.safe_existing(str(home / "gone.txt"), roots)
    with pytest.raises(ops.Refused, match="isn't a folder"):
        ops.safe_folder(str(make(home / "a.txt")), roots)


def test_similar_folder_name_is_not_inside_home(tmp_path, roots):
    lookalike = tmp_path / "home2"
    lookalike.mkdir()
    make(lookalike / "x.txt")
    with pytest.raises(ops.Refused):
        ops.safe_existing(str(lookalike / "x.txt"), roots)


# ----------------------------------------------------------------------
# Rename rules
# ----------------------------------------------------------------------


@pytest.mark.parametrize("name,problem", [
    ("", "Please type a name."),
    ("   ", "Please type a name."),
    (" report", "start or end with a space"),
    ("a/b", '"/"'),
    (".", "isn't allowed"),
    ("..", "isn't allowed"),
    ("bad\0name", "isn't allowed"),
    ("x" * 256, "too long"),
    ("é" * 128, "too long"),                # 256 bytes
])
def test_bad_names_are_refused(home, name, problem):
    assert problem in ops.check_new_name(name, home)


def test_existing_names_are_refused(home):
    make(home / "taken.txt")
    (home / "dangling").symlink_to(home / "nowhere")
    assert "already" in ops.check_new_name("taken.txt", home)
    assert "already" in ops.check_new_name("dangling", home)
    assert ops.check_new_name("Taken.txt", home) == ""      # different name on Linux
    assert ops.check_new_name("taken.txt", home, current="taken.txt") == ""


def test_rename_a_file_and_a_folder(home, roots):
    item = make(home / "old.txt", "keep me")
    renamed = ops.rename(str(item), "new.txt", roots)
    assert renamed == home / "new.txt" and renamed.read_text() == "keep me"
    assert not item.exists()

    folder = home / "Old folder"
    make(folder / "inside.txt")
    assert ops.rename(str(folder), "New folder", roots) == home / "New folder"
    assert (home / "New folder" / "inside.txt").exists()


def test_rename_never_replaces(home, roots):
    make(home / "a.txt", "a")
    make(home / "b.txt", "b")
    with pytest.raises(ops.Refused, match="already"):
        ops.rename(str(home / "a.txt"), "b.txt", roots)
    assert (home / "b.txt").read_text() == "b"
    assert (home / "a.txt").read_text() == "a"


def test_rename_refuses_bad_names_and_outside_items(home, roots, outside):
    item = make(home / "a.txt")
    for bad in ("", "x/y", ".."):
        with pytest.raises(ops.Refused):
            ops.rename(str(item), bad, roots)
    with pytest.raises(ops.Refused):
        ops.rename(str(outside / "secret.txt"), "mine.txt", roots)
    assert (outside / "secret.txt").exists()


def test_rename_to_same_name_does_nothing(home, roots):
    item = make(home / "same.txt")
    assert ops.rename(str(item), "same.txt", roots) == item


# ----------------------------------------------------------------------
# Free names for "Keep both"
# ----------------------------------------------------------------------


def test_free_names(home):
    assert ops.free_name(home, "report.pdf", False) == "report.pdf"
    make(home / "report.pdf")
    assert ops.free_name(home, "report.pdf", False) == "report (2).pdf"
    make(home / "report (2).pdf")
    assert ops.free_name(home, "report.pdf", False) == "report (3).pdf"
    make(home / "photos.tar.gz")
    assert ops.free_name(home, "photos.tar.gz", False) == "photos (2).tar.gz"
    (home / "My.Folder").mkdir()
    assert ops.free_name(home, "My.Folder", True) == "My.Folder (2)"
    make(home / ".bashrc")
    assert ops.free_name(home, ".bashrc", False) == ".bashrc (2)"


# ----------------------------------------------------------------------
# Paste and conflicts
# ----------------------------------------------------------------------


def test_conflicts_are_found_before_pasting(home, roots):
    source = make(home / "A" / "notes.txt")
    make(home / "A" / "other.txt")
    make(home / "B" / "notes.txt")
    sources = [str(source), str(home / "A" / "other.txt")]
    assert ops.find_conflicts(sources, home / "B", roots) == ["notes.txt"]
    # Pasting into its own folder isn't a clash: it makes a copy.
    assert ops.find_conflicts(sources, home / "A", roots) == []


def test_keep_both_never_overwrites(home, roots):
    make(home / "A" / "notes.txt", "new")
    make(home / "B" / "notes.txt", "old")
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "B"), ops.COPY, roots, ops.KEEP_BOTH)
    assert result.pasted == [home / "B" / "notes (2).txt"]
    assert (home / "B" / "notes.txt").read_text() == "old"
    assert (home / "B" / "notes (2).txt").read_text() == "new"


def test_replace_sends_the_old_one_to_the_trash(home, roots, tmp_path):
    make(home / "A" / "notes.txt", "new")
    make(home / "B" / "notes.txt", "old")
    fake_trash = FakeTrash(tmp_path / "trash")
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "B"), ops.COPY, roots,
                       ops.REPLACE, trash_fn=fake_trash)
    assert result.pasted == [home / "B" / "notes.txt"]
    assert (home / "B" / "notes.txt").read_text() == "new"
    assert fake_trash.calls == [[str(home / "B" / "notes.txt")]]
    # The old one is in the Trash, not gone.
    assert [p.read_text() for p in fake_trash.folder.iterdir()] == ["old"]


def test_replace_skips_if_the_old_one_cannot_go_to_the_trash(home, roots, tmp_path):
    make(home / "A" / "notes.txt", "new")
    make(home / "B" / "notes.txt", "old")
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "B"), ops.COPY, roots,
                       ops.REPLACE, trash_fn=FakeTrash(tmp_path / "trash", fail=True))
    assert result.pasted == []
    assert "skipped" in result.problems[0]
    assert (home / "B" / "notes.txt").read_text() == "old"


def test_copy_into_its_own_folder_keeps_both(home, roots, tmp_path):
    make(home / "A" / "notes.txt", "x")
    fake_trash = FakeTrash(tmp_path / "trash")
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "A"), ops.COPY, roots,
                       ops.REPLACE, trash_fn=fake_trash)
    assert result.pasted == [home / "A" / "notes (2).txt"]
    assert fake_trash.calls == []                         # never trashes the original


def test_cut_moves_and_cut_into_same_folder_does_nothing(home, roots):
    make(home / "A" / "notes.txt", "x")
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "A"), ops.CUT, roots)
    assert result.pasted == [] and (home / "A" / "notes.txt").exists()
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "B_folder"), ops.CUT, roots)
    assert result.problems                                # folder doesn't exist
    (home / "B").mkdir()
    result = ops.paste([str(home / "A" / "notes.txt")], str(home / "B"), ops.CUT, roots)
    assert result.pasted == [home / "B" / "notes.txt"]
    assert not (home / "A" / "notes.txt").exists()


def test_folder_cannot_be_pasted_inside_itself(home, roots):
    make(home / "A" / "sub" / "x.txt")
    for mode in (ops.COPY, ops.CUT):
        result = ops.paste([str(home / "A")], str(home / "A" / "sub"), mode, roots)
        assert "inside itself" in result.problems[0]
    assert (home / "A" / "sub" / "x.txt").exists()


def test_copy_folder_keeps_links_as_links(home, roots, outside):
    make(home / "A" / "x.txt", "x")
    (home / "A" / "escape").symlink_to(outside)
    (home / "B").mkdir()
    result = ops.paste([str(home / "A")], str(home / "B"), ops.COPY, roots)
    copied = home / "B" / "A"
    assert result.pasted == [copied]
    assert (copied / "x.txt").read_text() == "x"
    assert (copied / "escape").is_symlink()               # not a copy of what's outside
    assert os.readlink(copied / "escape") == str(outside)


def test_sources_outside_home_are_refused(home, roots, outside):
    result = ops.paste([str(outside / "secret.txt")], str(home), ops.COPY, roots)
    assert result.pasted == [] and result.problems
    assert not (home / "secret.txt").exists()
    result = ops.paste([str(make(home / "a.txt"))], str(outside), ops.COPY, roots)
    assert result.pasted == [] and "home folder" in result.problems[0]


def test_cancel_removes_only_the_unfinished_copy(home, roots, monkeypatch):
    monkeypatch.setattr(ops, "CHUNK", 1024)
    make(home / "A" / "first.txt", "1")
    (home / "A" / "big.bin").write_bytes(b"x" * 50_000)
    (home / "B").mkdir()
    cancel = threading.Event()
    seen = []

    def report(progress):
        seen.append(progress.done)
        if progress.current == "big.bin" and progress.done > 10_000:
            cancel.set()

    result = ops.paste([str(home / "A" / "first.txt"), str(home / "A" / "big.bin")],
                       str(home / "B"), ops.COPY, roots, report=report, cancel=cancel)
    assert result.cancelled
    assert result.pasted == [home / "B" / "first.txt"]
    assert not (home / "B" / "big.bin").exists()           # the half-finished copy is gone
    assert (home / "A" / "big.bin").stat().st_size == 50_000   # the original is untouched
    assert seen and seen[-1] > 10_000


def test_progress_counts_bytes(home, roots):
    (home / "A").mkdir()
    (home / "A" / "a.bin").write_bytes(b"x" * 3000)
    (home / "B").mkdir()
    last = {}
    ops.paste([str(home / "A" / "a.bin")], str(home / "B"), ops.COPY, roots,
              report=lambda p: last.update(total=p.total, done=p.done))
    assert last == {"total": 3000, "done": 3000}


def test_bad_mode_or_policy(home, roots):
    item = make(home / "a.txt")
    assert ops.paste([str(item)], str(home), "delete", roots).problems
    assert ops.paste([str(item)], str(home), ops.COPY, roots, policy="overwrite").problems


# ----------------------------------------------------------------------
# Trash
# ----------------------------------------------------------------------


def test_trash_uses_gio_with_an_argument_list(home, roots):
    item = make(home / "-looks-like-an-option.txt")
    calls = []

    def run(argv):
        calls.append(list(argv))
        os.unlink(argv[-1])                                # what gio trash would do
        return 0

    done, problems = ops.trash([str(item)], roots, which=lambda name: "/usr/bin/gio", run=run)
    assert done == [item] and problems == []
    assert calls == [["/usr/bin/gio", "trash", "--", str(item)]]


def test_trash_refuses_outside_home_and_home_itself(home, roots, outside):
    calls = []
    done, problems = ops.trash([str(outside / "secret.txt"), str(home)], roots,
                               which=lambda name: "/usr/bin/gio", run=lambda argv: calls.append(argv) or 0)
    assert done == [] and len(problems) == 2 and calls == []
    assert (outside / "secret.txt").exists()


def test_trash_without_gio_does_nothing(home, roots):
    item = make(home / "a.txt")
    done, problems = ops.trash([str(item)], roots, which=lambda name: None, run=lambda argv: 0)
    assert done == [] and "isn't installed" in problems[0]
    assert item.exists()


def test_trash_failure_is_reported(home, roots):
    item = make(home / "a.txt")
    done, problems = ops.trash([str(item)], roots, which=lambda name: "/usr/bin/gio", run=lambda argv: 1)
    assert done == [] and "couldn't be moved" in problems[0]
    assert item.exists()


def test_trash_is_the_only_way_things_are_deleted():
    """Nothing in the module deletes user files except the trash() path,
    _remove_partial (Everstead's own unfinished copy) and _move (after a
    complete copy across drives)."""
    source = Path(ops.__file__).read_text()
    for call in ("shutil.rmtree", ".unlink(", "os.unlink", "os.remove"):
        lines = [line.strip() for line in source.splitlines() if call in line]
        for line in lines:
            assert line.startswith(("shutil.rmtree(target)", "shutil.rmtree(item)",
                                    "target.unlink()", "item.unlink()", "os.unlink(item)")), line


# ----------------------------------------------------------------------
# Properties
# ----------------------------------------------------------------------


def test_folder_contents_do_not_follow_links(home, outside):
    make(home / "A" / "a.txt", "12345")
    make(home / "A" / "sub" / "b.txt", "123")
    (home / "A" / "out").symlink_to(outside)
    items, size, complete = ops.folder_contents(home / "A")
    assert (items, size, complete) == (4, 8, True)


# ----------------------------------------------------------------------
# The Qt object (no display needed)
# ----------------------------------------------------------------------


class NowPool:
    """Runs background jobs straight away, so tests can check the signals."""

    def start(self, job):
        job.run()


@pytest.fixture
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


APPS = [{
    "name": "Text Editor",
    "installations": [{"desktop_id": "org.gnome.TextEditor",
                       "source_file": "/usr/share/applications/org.gnome.TextEditor.desktop",
                       "mime_types": ["text/plain"]}],
}]


def test_file_actions_paste_asks_when_names_clash(qt_app, home):
    actions = FileActions(APPS, home=home, pool=NowPool())
    make(home / "A" / "n.txt", "new")
    make(home / "B" / "n.txt", "old")
    asked, finished = [], []
    actions.pasteNeedsChoice.connect(lambda folder, names: asked.append((folder, names)))
    actions.pasteFinished.connect(finished.append)

    actions.setClipboard([str(home / "A" / "n.txt")], "copy")
    actions.paste(str(home / "B"))
    assert asked == [(str(home / "B"), ["n.txt"])] and finished == []

    actions.pasteWithChoice(str(home / "B"), "keep_both")
    assert finished[-1]["ok"] and (home / "B" / "n (2).txt").read_text() == "new"
    assert (home / "B" / "n.txt").read_text() == "old"


def test_file_actions_cut_empties_the_clipboard(qt_app, home):
    actions = FileActions(APPS, home=home, pool=NowPool())
    make(home / "A" / "n.txt")
    (home / "B").mkdir()
    actions.setClipboard([str(home / "A" / "n.txt")], "cut")
    actions.paste(str(home / "B"))
    assert (home / "B" / "n.txt").exists() and actions.clipboardCount == 0


def test_file_actions_rename_reports_problems(qt_app, home):
    actions = FileActions(APPS, home=home, pool=NowPool())
    make(home / "a.txt")
    make(home / "b.txt")
    results = []
    actions.renameFinished.connect(results.append)
    actions.rename(str(home / "a.txt"), "b.txt")
    actions.rename(str(home / "a.txt"), "c.txt")
    assert [r["ok"] for r in results] == [False, True]
    assert "already" in results[0]["message"]
    assert actions.nameProblem("") and actions.nameProblem("a/b") and not actions.nameProblem("ok.txt")


def test_file_actions_trash(qt_app, home, monkeypatch):
    actions = FileActions(APPS, home=home, pool=NowPool())
    item = make(home / "a.txt")
    monkeypatch.setattr(ops, "trash", lambda paths, roots: ([Path(p) for p in paths], []))
    results = []
    actions.trashFinished.connect(results.append)
    actions.moveToTrash([str(item)])
    assert results[0]["ok"] and "get it back" in results[0]["message"]


def test_file_actions_open_with_only_known_apps_and_home_files(qt_app, home, outside, monkeypatch):
    actions = FileActions(APPS, home=home, pool=NowPool())
    item = make(home / "a.txt")
    started = []
    monkeypatch.setattr(open_with, "open_with", lambda source, path, which=None: started.append((source, path)) or True)
    assert "isn't in Everstead's list" in actions.openWith(str(item), "evil")
    assert "home folder" in actions.openWith(str(outside / "secret.txt"), "org.gnome.TextEditor")
    assert actions.openWith(str(item), "org.gnome.TextEditor").startswith("Opening")
    assert started == [(APPS[0]["installations"][0]["source_file"], str(item))]


def test_file_actions_properties(qt_app, home):
    actions = FileActions(APPS, home=home, pool=NowPool())
    make(home / "Docs" / "a.txt", "12345")
    got = []
    actions.propertiesReady.connect(got.append)
    actions.properties(str(home / "Docs" / "a.txt"))
    actions.properties(str(home / "Docs"))
    assert got[0]["size"] == "5 bytes" and got[0]["location"] == str(home / "Docs")
    assert got[0]["type"]                                  # e.g. "Plain text document"
    assert got[1]["type"] == "Folder" and got[1]["size"] == "1 item, 5 bytes"


# ----------------------------------------------------------------------
# Open with
# ----------------------------------------------------------------------


def _app(name, desktop_id, mimes):
    return {"name": name, "installations": [{"desktop_id": desktop_id, "source_file": f"/x/{desktop_id}.desktop", "mime_types": mimes}]}


def test_apps_for_a_file_kind_best_match_first():
    apps = [
        _app("Text Editor", "te", ["text/plain"]),
        _app("Python IDE", "ide", ["text/x-python"]),
        _app("Hex viewer", "hex", ["application/octet-stream"]),
        _app("Photos", "ph", ["image/png"]),
    ]
    kinds = ["text/x-python", "text/plain", "application/octet-stream"]
    assert [a["name"] for a in open_with.apps_for(kinds, apps)] == ["Python IDE", "Text Editor"]


def test_file_kinds_include_general_kinds(tmp_path):
    script = tmp_path / "x.py"
    script.write_text("print(1)\n")
    kinds = open_with.file_kinds(script)
    assert kinds[0] == "text/x-python" and "text/plain" in kinds


def test_open_with_command_is_an_argument_list():
    assert open_with.launch_command("/usr/share/applications/te.desktop", "/home/u/a b.txt",
                                    which=lambda n: "/usr/bin/gio") == [
        "/usr/bin/gio", "launch", "/usr/share/applications/te.desktop", "/home/u/a b.txt"]
    assert open_with.launch_command("x", "y", which=lambda n: None) is None


# ----------------------------------------------------------------------
# Add to desktop
# ----------------------------------------------------------------------


def test_desktop_folder_from_user_dirs(tmp_path, home):
    config = tmp_path / "config"
    config.mkdir()
    (home / "Bureau").mkdir()
    (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Bureau"\n')
    assert desktop_launcher.desktop_folder(home, config) == home / "Bureau"


def test_desktop_folder_default_missing_and_outside(tmp_path, home, outside):
    config = tmp_path / "config"
    config.mkdir()
    assert desktop_launcher.desktop_folder(home, config) is None      # no ~/Desktop
    (home / "Desktop").mkdir()
    assert desktop_launcher.desktop_folder(home, config) == home / "Desktop"
    (config / "user-dirs.dirs").write_text(f'XDG_DESKTOP_DIR="{outside}"\n')
    assert desktop_launcher.desktop_folder(home, config) is None
    (config / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/"\n')
    assert desktop_launcher.desktop_folder(home, config) is None      # home itself


def test_add_to_desktop_copies_and_trusts(tmp_path, home):
    source = make(tmp_path / "apps" / "org.gnome.TextEditor.desktop", "[Desktop Entry]\nName=Text Editor\n")
    desk = home / "Desktop"
    desk.mkdir()
    calls = []
    result = desktop_launcher.add_to_desktop(
        str(source), "org.gnome.TextEditor", "Text Editor", desk, "zorin:GNOME",
        which=lambda n: "/usr/bin/gio", run=lambda argv: calls.append(list(argv)) or 0)
    target = desk / "org.gnome.TextEditor.desktop"
    assert result.ok and result.message == "Text Editor was added to your desktop."
    assert target.read_text() == source.read_text()
    assert stat.S_IMODE(target.stat().st_mode) == 0o755
    assert calls == [["/usr/bin/gio", "set", "-t", "string", str(target), "metadata::trusted", "true"]]

    again = desktop_launcher.add_to_desktop(str(source), "org.gnome.TextEditor", "Text Editor", desk,
                                            which=lambda n: "/usr/bin/gio", run=lambda argv: 0)
    assert again.ok and "already" in again.message


def test_add_to_desktop_plain_english_failures(tmp_path, home):
    source = make(tmp_path / "apps" / "a.desktop", "[Desktop Entry]\n")
    desk = home / "Desktop"
    desk.mkdir()
    assert not desktop_launcher.add_to_desktop(str(source), "a", "A", None).ok
    assert not desktop_launcher.add_to_desktop(str(source), "../a", "A", desk).ok
    no_gio = desktop_launcher.add_to_desktop(str(source), "a", "A", desk, "X-Cinnamon",
                                             which=lambda n: None, run=lambda argv: 0)
    assert no_gio.ok and "Allow Launching" in no_gio.message
    cosmic = desktop_launcher.add_to_desktop(str(source), "b", "B", desk, "pop:COSMIC",
                                             which=lambda n: "/usr/bin/gio", run=lambda argv: 0)
    assert cosmic.ok and "doesn't show icons" in cosmic.message


@pytest.mark.parametrize("desktop,expected", [
    ("zorin:GNOME", True), ("ubuntu:GNOME", True), ("X-Cinnamon", True),
    ("pop:COSMIC", False), ("COSMIC", False), ("", None), ("Hyprland", None),
])
def test_which_desktops_show_icons(desktop, expected):
    assert desktop_launcher.shows_desktop_icons(desktop) is expected


# ----------------------------------------------------------------------
# Where an app came from
# ----------------------------------------------------------------------


@pytest.mark.parametrize("source_file,windows,expected", [
    ("/usr/share/applications/firefox.desktop", False, app_sources.APT),
    ("/usr/share/zorin/applications/com.usebottles.bottles.desktop", True, app_sources.APT),
    ("/var/lib/flatpak/exports/share/applications/org.gimp.GIMP.desktop", False, app_sources.FLATPAK),
    ("/home/u/.local/share/flatpak/exports/share/applications/x.desktop", False, app_sources.FLATPAK),
    ("/var/lib/snapd/desktop/applications/firefox_firefox.desktop", False, app_sources.SNAP),
    ("/home/u/.local/share/applications/wine/Programs/Battle.net/Battle.net.desktop", False, app_sources.WINE),
    ("/home/u/.local/share/applications/game.desktop", True, app_sources.WINE),
    ("/home/u/.local/share/applications/steam.desktop", False, app_sources.USER),
    ("/opt/weird/app.desktop", False, app_sources.UNKNOWN),
])
def test_app_sources(source_file, windows, expected):
    assert app_sources.app_source(source_file, windows, home=Path("/home/u")) == expected
    assert app_sources.SOURCE_TEXT[expected]
