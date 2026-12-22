# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared clipboard and multi-select in My Files.

- The clipboard formats file managers use (Files, Nemo, Caja, Dolphin):
  written and read back, plain text ignored, anything that isn't a local
  file refused.
- Paste through a pretend system clipboard: files copied "in Files" paste
  in Everstead, files outside home are left out, cut files are moved and
  taken off the clipboard.
- Several clashing names, answered one by one or "for the rest".
- The selection rules (qml/Selection.js), run in a JavaScript engine.
- Several items: the Trash question and count, and Properties.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QMimeData, QObject, Signal
from PySide6.QtQml import QJSEngine

from horizon import file_actions as fa
from horizon import file_operations as ops
from horizon.file_actions import FileActions
from horizon.system import file_clipboard as fc

ROOT = Path(__file__).resolve().parent.parent

# ----------------------------------------------------------------------
# Formats
# ----------------------------------------------------------------------


def test_formats_round_trip_with_awkward_names(tmp_path):
    names = [tmp_path / "My report.pdf", tmp_path / "Café & 100%.txt", tmp_path / "#hash?.txt",
             Path(os.fsdecode(bytes(tmp_path) + b"/bad-\xff-name"))]
    for mode in (fc.COPY, fc.CUT):
        formats = fc.encode(names, mode)
        back = fc.decode(formats)
        assert back.mode == mode and back.paths == names and back.refused == 0 and back.has_files
        # Without the GNOME format, text/uri-list alone gives the same files.
        uri_only = {fc.URI_LIST: formats[fc.URI_LIST], fc.KDE_CUT: formats[fc.KDE_CUT]}
        assert fc.decode(uri_only).paths == names and fc.decode(uri_only).mode == mode


def test_written_exactly_as_file_managers_expect():
    formats = fc.encode(["/home/u/My file.txt", "/home/u/b"], fc.CUT)
    assert formats[fc.GNOME_FILES] == b"cut\nfile:///home/u/My%20file.txt\nfile:///home/u/b"
    assert formats[fc.URI_LIST] == b"file:///home/u/My%20file.txt\r\nfile:///home/u/b\r\n"
    assert formats[fc.KDE_CUT] == b"1"
    assert formats[fc.PLAIN_TEXT] == (b"x-special/nautilus-clipboard\ncut\nfile:///home/u/My%20file.txt\n"
                                      b"file:///home/u/b\n")
    assert formats[fc.PLAIN_TEXT_UTF8] == formats[fc.PLAIN_TEXT]
    # Files on Zorin 18 (Nautilus 46) refuses its format with empty lines in it.
    assert b"\n\n" not in formats[fc.GNOME_FILES] and not formats[fc.GNOME_FILES].endswith(b"\n")
    # A copy keeps the paths as plain text, for pasting into a text editor.
    copied = fc.encode(["/home/u/My file.txt"], fc.COPY)
    assert copied[fc.PLAIN_TEXT] == b"/home/u/My file.txt" and copied[fc.KDE_CUT] == b"0"
    with pytest.raises(ValueError):
        fc.encode(["/a"], "move")


def test_reads_what_files_nemo_and_dolphin_write():
    nautilus = {fc.GNOME_FILES: b"copy\nfile:///home/u/Pictures/beach%201.jpg\n",
                fc.URI_LIST: b"file:///home/u/Pictures/beach%201.jpg\r\n",
                fc.PLAIN_TEXT: b"/home/u/Pictures/beach 1.jpg"}
    got = fc.decode(nautilus)
    assert got.mode == fc.COPY and got.paths == [Path("/home/u/Pictures/beach 1.jpg")]
    nemo = {fc.GNOME_FILES: b"cut\nfile:///home/u/a.txt\nfile:///home/u/b.txt"}
    assert fc.decode(nemo).mode == fc.CUT and len(fc.decode(nemo).paths) == 2
    dolphin = {fc.URI_LIST: b"# a comment\r\nfile:///home/u/a.txt\r\n", fc.KDE_CUT: b"1"}
    assert fc.decode(dolphin).mode == fc.CUT and fc.decode(dolphin).paths == [Path("/home/u/a.txt")]


def test_reads_older_files_plain_text_form():
    for name in (fc.PLAIN_TEXT, fc.PLAIN_TEXT_UTF8):
        cut = fc.decode({name: b"x-special/nautilus-clipboard\ncut\nfile:///home/u/a%20b.txt\nfile:///home/u/c\n",
                         fc.URI_LIST: b"file:///home/u/a%20b.txt\r\nfile:///home/u/c\r\n"})
        assert cut.mode == fc.CUT and cut.paths == [Path("/home/u/a b.txt"), Path("/home/u/c")]
        copy = fc.decode({name: b"x-special/nautilus-clipboard\ncopy\nfile:///home/u/a.txt"})
        assert copy.mode == fc.COPY and copy.paths == [Path("/home/u/a.txt")] and copy.has_files
    # The file:// rules still apply inside it.
    odd = fc.decode({fc.PLAIN_TEXT: b"x-special/nautilus-clipboard\ncut\nhttp://example.com/a\n/home/u/plain\n"
                                    b"file:///home/u/ok"})
    assert odd.paths == [Path("/home/u/ok")] and odd.refused == 2
    # Everstead's own cut reads back as a cut from the plain text alone.
    mine = fc.encode(["/home/u/a b.txt"], fc.CUT)
    assert fc.decode({fc.PLAIN_TEXT: mine[fc.PLAIN_TEXT]}).paths == [Path("/home/u/a b.txt")]


@pytest.mark.parametrize("text", [
    b" x-special/nautilus-clipboard\ncut\nfile:///home/u/a",      # not exactly at the start
    b"X-SPECIAL/NAUTILUS-CLIPBOARD\ncut\nfile:///home/u/a",
    b"x-special/nautilus-clipboard cut file:///home/u/a",
    b"x-special/nautilus-clipboard\nmove\nfile:///home/u/a",
    b"x-special/nautilus-clipboard\n\ncut\nfile:///home/u/a",
    b"x-special/nautilus-clipboardX\ncut\nfile:///home/u/a",
    b"Look: x-special/nautilus-clipboard\ncut\nfile:///home/u/a",
    b"x-special/gnome-copied-files\ncut\nfile:///home/u/a",
])
def test_other_plain_text_is_still_ignored(text):
    got = fc.decode({fc.PLAIN_TEXT: text, fc.PLAIN_TEXT_UTF8: text})
    assert not got.has_files and got.paths == [] and fc.nautilus_text(text) is None


def test_plain_text_is_never_turned_into_paths():
    for text in (b"/home/u/secret.txt", b"file:///home/u/a.txt", b"copy\nfile:///home/u/a.txt"):
        got = fc.decode({fc.PLAIN_TEXT: text})
        assert not got.has_files and got.paths == []


@pytest.mark.parametrize("uri", [
    "http://example.com/a.txt", "https://example.com/file", "smb://server/share/a", "sftp://host/a",
    "file://otherpc/home/u/a.txt", "file:relative/a.txt", "file:///home/u/a.txt?x=1",
    "file:///home/u/a%00b", "trash:///a.txt", "javascript:alert(1)", "", "a" * 9000,
])
def test_refused_addresses(uri):
    assert fc.uri_to_path(uri) is None
    got = fc.decode({fc.URI_LIST: (uri + "\r\n").encode()})
    assert got.paths == [] and got.refused == (1 if uri else 0)


def test_localhost_and_odd_gnome_data():
    assert fc.uri_to_path("file://localhost/home/u/a.txt") == Path("/home/u/a.txt")
    # A GNOME format without copy/cut falls back to text/uri-list.
    got = fc.decode({fc.GNOME_FILES: b"move\nfile:///x", fc.URI_LIST: b"file:///y\r\n"})
    assert got.paths == [Path("/y")] and got.mode == fc.COPY
    assert fc.decode({fc.URI_LIST: b"x" * (fc.MAX_BYTES + 1)}).paths == []


# ----------------------------------------------------------------------
# FileActions with a pretend system clipboard
# ----------------------------------------------------------------------


class NowPool:
    def start(self, job):
        job.run()


class FakeClipboard(QObject):
    """Like QClipboard: mimeData(), setMimeData(), clear() and dataChanged."""

    dataChanged = Signal()

    def __init__(self):
        super().__init__()
        self._data = QMimeData()

    def mimeData(self):
        return self._data

    def setMimeData(self, data):
        self._data = data
        self.dataChanged.emit()

    def clear(self):
        self._data = QMimeData()
        self.dataChanged.emit()

    def put(self, formats: dict[str, bytes]):
        data = QMimeData()
        for name, value in formats.items():
            data.setData(name, value)
        self.setMimeData(data)


@pytest.fixture
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


def make(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def actions_with(home, clipboard):
    actions = FileActions([], home=home, pool=NowPool(), clipboard=clipboard)
    finished, asked = [], []
    actions.pasteFinished.connect(finished.append)
    actions.pasteNeedsChoice.connect(lambda folder, names: asked.append((folder, list(names))))
    return actions, finished, asked


def test_copy_in_horizon_goes_on_the_system_clipboard(qt_app, home):
    board = FakeClipboard()
    actions, _f, _a = actions_with(home, board)
    a, b = make(home / "a b.txt"), make(home / "c.txt")
    actions.setClipboard([str(a), str(b)], "cut")
    data = board.mimeData()
    assert bytes(data.data(fc.GNOME_FILES)) == fc.encode([a, b], fc.CUT)[fc.GNOME_FILES]
    assert bytes(data.data(fc.URI_LIST)).count(b"\r\n") == 2
    assert actions.clipboardCount == 2 and actions.clipboardMode == "cut"


def test_files_copied_in_the_files_app_paste_in_horizon(qt_app, home):
    board = FakeClipboard()
    actions, finished, _a = actions_with(home, board)
    a = make(home / "Pictures" / "beach 1.jpg", "sand")
    (home / "Desktop").mkdir()
    board.put({fc.GNOME_FILES: b"copy\n" + fc.path_to_uri(a).encode(), fc.PLAIN_TEXT: str(a).encode()})
    assert actions.clipboardCount == 1
    actions.paste(str(home / "Desktop"))
    assert finished[-1]["ok"] and (home / "Desktop" / "beach 1.jpg").read_text() == "sand"
    assert a.exists()


def test_plain_text_on_the_clipboard_pastes_nothing(qt_app, home):
    board = FakeClipboard()
    actions, finished, _a = actions_with(home, board)
    secret = make(home / "a.txt")
    board.put({fc.PLAIN_TEXT: str(secret).encode()})
    assert actions.clipboardCount == 0
    actions.paste(str(home))
    assert not finished[-1]["ok"] and "no files on the clipboard" in finished[-1]["message"]
    assert sorted(p.name for p in home.iterdir()) == ["a.txt"]


def test_files_outside_home_are_refused(qt_app, home, tmp_path):
    board = FakeClipboard()
    actions, finished, _a = actions_with(home, board)
    outside = make(tmp_path / "elsewhere" / "secret.txt")
    inside = make(home / "Docs" / "ok.txt")
    (home / "Desktop").mkdir()
    board.put(fc.encode([outside], fc.COPY))
    actions.paste(str(home / "Desktop"))
    assert not finished[-1]["ok"] and "only pastes files from your home folder" in finished[-1]["message"]
    board.put({fc.URI_LIST: (fc.path_to_uri(inside) + "\r\n" + fc.path_to_uri(outside) + "\r\n"
                             + "http://example.com/x\r\n").encode()})
    actions.paste(str(home / "Desktop"))
    result = finished[-1]
    assert not result["ok"] and "Copied 1 item." in result["message"] and "2 items were left out" in result["message"]
    assert sorted(p.name for p in (home / "Desktop").iterdir()) == ["ok.txt"]


def test_cut_in_another_app_is_moved_and_taken_off_the_clipboard(qt_app, home):
    board = FakeClipboard()
    actions, finished, _a = actions_with(home, board)
    a = make(home / "a.txt")
    (home / "B").mkdir()
    board.put({fc.GNOME_FILES: b"cut\n" + fc.path_to_uri(a).encode()})
    actions.paste(str(home / "B"))
    QCoreApplication.processEvents()
    assert finished[-1]["ok"] and (home / "B" / "a.txt").exists() and not a.exists()
    assert not board.mimeData().hasFormat(fc.GNOME_FILES) and actions.clipboardCount == 0


def test_horizon_cut_pasted_elsewhere_deletes_nothing(qt_app, home):
    board = FakeClipboard()
    actions, _f, _a = actions_with(home, board)
    a = make(home / "a.txt")
    actions.setClipboard([str(a)], "cut")
    board.put({fc.PLAIN_TEXT: b"something else"})        # another app took over the clipboard
    assert a.exists() and actions.clipboardCount == 0


def test_without_a_system_clipboard_horizons_own_list_is_used(qt_app, home):
    actions, finished, _a = actions_with(home, None)
    a = make(home / "A" / "a.txt")
    (home / "B").mkdir()
    actions.setClipboard([str(a)], "copy")
    assert actions.clipboardCount == 1
    actions.paste(str(home / "B"))
    assert finished[-1]["ok"] and (home / "B" / "a.txt").exists()


# ----------------------------------------------------------------------
# Several clashing names
# ----------------------------------------------------------------------


def test_choices_name_by_name(qt_app, home, monkeypatch):
    trashed = []

    def fake_trash(paths, roots):
        for path in paths:
            trashed.append(Path(path).name)
            Path(path).unlink()
        return [Path(p) for p in paths], []

    monkeypatch.setattr(ops, "trash", fake_trash)
    board = FakeClipboard()
    actions, finished, asked = actions_with(home, board)
    sources = [make(home / "new" / f"{n}.txt", "new") for n in ("a", "b", "c", "d")]
    for n in ("a", "b", "c"):
        make(home / "old" / f"{n}.txt", "old")
    actions.setClipboard([str(p) for p in sources], "copy")
    actions.paste(str(home / "old"))
    assert asked == [(str(home / "old"), ["a.txt", "b.txt", "c.txt"])] and finished == []
    # "a": Replace; then Keep both, ticking "Do this for the rest".
    actions.pasteWithChoices(str(home / "old"), {"a.txt": "replace", "b.txt": "keep_both", "c.txt": "keep_both"})
    assert finished[-1]["ok"] and trashed == ["a.txt"]
    names = sorted(p.name for p in (home / "old").iterdir())
    assert names == ["a.txt", "b (2).txt", "b.txt", "c (2).txt", "c.txt", "d.txt"]
    assert (home / "old" / "a.txt").read_text() == "new" and (home / "old" / "b.txt").read_text() == "old"


def test_cancel_pastes_nothing_and_bad_choices_are_refused(qt_app, home):
    actions, finished, asked = actions_with(home, FakeClipboard())
    source = make(home / "new" / "a.txt", "new")
    make(home / "old" / "a.txt", "old")
    actions.setClipboard([str(source)], "copy")
    actions.paste(str(home / "old"))
    actions.cancelPendingPaste()
    actions.pasteWithChoices(str(home / "old"), {"a.txt": "replace"})
    assert finished == [] and (home / "old" / "a.txt").read_text() == "old"
    actions.paste(str(home / "old"))
    actions.pasteWithChoices(str(home / "old"), {"a.txt": "delete"})
    assert finished == []


def test_paste_with_a_choice_map_never_overwrites_unanswered_names(home):
    make(home / "new" / "a.txt", "new")
    make(home / "old" / "a.txt", "old")
    roots = [home.resolve()]
    result = ops.paste([str(home / "new" / "a.txt")], str(home / "old"), ops.COPY, roots, {})
    assert (home / "old" / "a.txt").read_text() == "old" and (home / "old" / "a (2).txt").exists()
    bad = ops.paste([str(home / "new" / "a.txt")], str(home / "old"), ops.COPY, roots, {"a.txt": "zap"})
    assert bad.problems and not bad.pasted
    assert result.pasted


# ----------------------------------------------------------------------
# Several items: Trash and Properties
# ----------------------------------------------------------------------


@pytest.mark.parametrize("count, text", [(1, "Move 1 item to the Trash?"), (12, "Move 12 items to the Trash?"),
                                         (1500, "Move 1,500 items to the Trash?")])
def test_trash_question(count, text):
    assert fa.trash_question(count) == text


def test_trash_twelve_items_reports_the_count(qt_app, home, monkeypatch):
    items = [make(home / f"f{n}.txt") for n in range(12)]
    monkeypatch.setattr(ops, "trash", lambda paths, roots: ([Path(p) for p in paths], []))
    actions, _f, _a = actions_with(home, None)
    results = []
    actions.trashFinished.connect(results.append)
    actions.moveToTrash([str(p) for p in items])
    assert results[0]["ok"] and results[0]["message"].startswith("Moved 12 items to the Trash.")
    assert actions.trashQuestion(12) == "Move 12 items to the Trash?"


def test_properties_of_several(qt_app, home, tmp_path):
    make(home / "Docs" / "a.txt", "12345")
    make(home / "Docs" / "Inner" / "b.txt", "1234567890")
    make(home / "c.txt", "123")
    outside = make(tmp_path / "x.txt")
    actions, _f, _a = actions_with(home, None)
    got = []
    actions.propertiesReady.connect(got.append)
    actions.propertiesOf([str(home / "Docs"), str(home / "c.txt"), str(outside)])
    details = got[0]
    assert details["ok"] and details["count"] == 2 and details["name"] == "2 items"
    assert details["type"] == "1 folder, 1 file" and details["size"] == "18 bytes in total"
    assert details["location"] == str(home.resolve())
    actions.propertiesOf([str(outside)])
    assert got[1]["ok"] is False


# ----------------------------------------------------------------------
# Selection rules (qml/Selection.js)
# ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def selection():
    app = QCoreApplication.instance() or QCoreApplication([])
    engine = QJSEngine()
    source = (ROOT / "qml" / "Selection.js").read_text().replace(".pragma library", "")
    result = engine.evaluate(source)
    assert not result.isError(), result.toString()
    engine._app = app
    return engine


PATHS = ["a", "b", "c", "d", "e", "f"]


def call(engine, name, *args):
    import json

    code = f"JSON.stringify({name}(" + ", ".join(json.dumps(a) for a in args) + "))"
    value = engine.evaluate(code)
    assert not value.isError(), value.toString()
    return json.loads(value.toString())


def test_click_ctrl_click_and_shift_click(selection):
    state = call(selection, "click", PATHS, [], -1, 1, False, False)
    assert state == {"selected": ["b"], "anchor": 1, "current": 1}
    state = call(selection, "click", PATHS, state["selected"], state["anchor"], 4, False, True)
    assert state["selected"] == ["b", "e"] and state["anchor"] == 4
    state = call(selection, "click", PATHS, state["selected"], state["anchor"], 2, True, False)
    assert state["selected"] == ["c", "d", "e"] and state["anchor"] == 4 and state["current"] == 2
    state = call(selection, "click", PATHS, state["selected"], state["anchor"], 3, False, True)
    assert state["selected"] == ["c", "e"]                    # Ctrl+click takes one away
    assert call(selection, "click", PATHS, ["a", "b"], 0, 5, False, False)["selected"] == ["f"]


def test_shift_click_without_an_anchor_selects_one(selection):
    assert call(selection, "click", PATHS, [], -1, 3, True, False)["selected"] == ["d"]


def test_select_all_and_none(selection):
    assert call(selection, "all", PATHS, 2) == {"selected": PATHS, "anchor": 0, "current": 2}
    assert call(selection, "all", [], -1)["selected"] == []
    assert call(selection, "none") == {"selected": [], "anchor": -1, "current": -1}


def test_keyboard_moves(selection):
    state = call(selection, "move", PATHS, ["b"], 1, 1, 2, False, False)
    assert state["selected"] == ["c"]
    state = call(selection, "move", PATHS, ["b"], 1, 1, 3, True, False)
    assert state["selected"] == ["b", "c", "d"] and state["anchor"] == 1
    state = call(selection, "move", PATHS, ["b", "c", "d"], 1, 3, 0, True, False)
    assert state["selected"] == ["a", "b"]
    state = call(selection, "move", PATHS, ["b"], 1, 1, 4, False, True)       # Ctrl+arrow: moves only
    assert state["selected"] == ["b"] and state["current"] == 4
    state = call(selection, "toggle", PATHS, state["selected"], state["current"])   # then Space
    assert state["selected"] == ["b", "e"]
    assert call(selection, "move", PATHS, [], -1, 5, 99, False, False)["current"] == 5


def test_right_click_keeps_a_selection_it_is_inside(selection):
    inside = call(selection, "rightClick", PATHS, ["b", "d"], 1, 3)
    assert inside["selected"] == ["b", "d"] and inside["current"] == 3
    outside = call(selection, "rightClick", PATHS, ["b", "d"], 1, 5)
    assert outside["selected"] == ["f"]


def test_selection_stays_in_list_order(selection):
    state = call(selection, "toggle", PATHS, ["e", "a"], 2)
    assert state["selected"] == ["a", "c", "e"]


# ----------------------------------------------------------------------
# Help
# ----------------------------------------------------------------------


def test_keyboard_shortcuts_help_topic_is_found_from_home():
    from horizon.assistant.assistant import load_help_topics, search_help
    from horizon.assistant.matcher import Matcher

    topics = load_help_topics()
    shortcuts = next(t for t in topics if t["title"] == "Keyboard shortcuts")
    for key in ("Alt+Left", "Shift+F10", "Ctrl+C", "Ctrl+X", "Ctrl+V", "Ctrl+A", "Ctrl+click",
                "Shift+click", "F2", "Delete", "Esc", "Tab", "Enter", "Menu key", "Space"):
        assert key in shortcuts["details"], key
    assert search_help(topics, "keyboard shortcuts")[0]["title"] == "Keyboard shortcuts"
    matcher = Matcher()
    for question in ("keyboard shortcuts", "what are the shortcuts", "shortcut keys"):
        intent = matcher.match(question).intent
        assert intent is not None and intent.help_topic == "Keyboard shortcuts"
    assert matcher.match("select several files").intent.id == "copy_paste_files"


def test_horizon_takes_its_files_off_the_clipboard_when_it_quits(qt_app, home):
    board = FakeClipboard()
    actions, _f, _a = actions_with(home, board)
    actions.setClipboard([str(make(home / "a.txt"))], "copy")
    actions.releaseClipboard()
    assert not board.mimeData().hasFormat(fc.GNOME_FILES)
    # Something another app copied is left alone.
    board.put({fc.PLAIN_TEXT: b"theirs"})
    actions.releaseClipboard()
    assert board.mimeData().hasFormat(fc.PLAIN_TEXT)


def test_cut_in_older_files_is_moved_by_horizon(qt_app, home, tmp_path):
    board = FakeClipboard()
    actions, finished, _a = actions_with(home, board)
    a = make(home / "A" / "a.txt", "moved")
    outside = make(tmp_path / "elsewhere" / "secret.txt")
    (home / "B").mkdir()
    board.put({fc.PLAIN_TEXT: b"x-special/nautilus-clipboard\ncut\n" + fc.path_to_uri(a).encode() + b"\n"
                              + fc.path_to_uri(outside).encode() + b"\n"})
    assert actions.clipboardMode == "cut" and actions.clipboardCount == 2
    actions.paste(str(home / "B"))
    QCoreApplication.processEvents()
    result = finished[-1]
    assert (home / "B" / "a.txt").read_text() == "moved" and not a.exists() and outside.exists()
    assert "1 item was left out" in result["message"]
    assert not (home / "B" / "secret.txt").exists()


def test_horizon_cut_offers_every_form(qt_app, home):
    board = FakeClipboard()
    actions, _f, _a = actions_with(home, board)
    a = make(home / "a.txt")
    actions.setClipboard([str(a)], "cut")
    data = board.mimeData()
    uri = fc.path_to_uri(a).encode()
    assert bytes(data.data(fc.GNOME_FILES)) == b"cut\n" + uri
    assert bytes(data.data(fc.PLAIN_TEXT)) == b"x-special/nautilus-clipboard\ncut\n" + uri + b"\n"
    assert bytes(data.data(fc.URI_LIST)) == uri + b"\r\n"
