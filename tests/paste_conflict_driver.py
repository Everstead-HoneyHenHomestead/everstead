# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the real Everstead window off-screen and pastes 4 files into a folder
that already has 3 of them (a test), for tests/test_paste_conflict_dialog.py.

In My Files: folder A has file 1-4, folder C has file 1-3. Select all in A,
Copy, open C, Paste. For each question the driver records the dialog's
title, the buttons it shows (and their widths) and the "Do this for the
rest" box; it answers Replace for file 1, then ticks "Do this for the rest"
and answers Keep both. Uses a temporary home folder and a pretend Trash.
Prints one JSON line.

Usage: python tests/paste_conflict_driver.py <settings folder> [screenshot folder]
"""

import gc
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.getcwd())

from PySide6.QtCore import QObject, QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])
from tests.page_env import welcome_already_done  # noqa: E402

welcome_already_done()
SHOTS = sys.argv[2] if len(sys.argv) > 2 else ""
original_exec = QGuiApplication.exec
report: dict = {"errors": [], "questions": [], "trashed": []}


def drive(app):
    from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression

    import horizon.file_operations as ops

    engine = next(o for o in gc.get_objects() if isinstance(o, QQmlApplicationEngine))
    window = engine.rootObjects()[0]
    window.setProperty("width", int(os.environ.get("DRIVER_WIDTH", "1200")))
    ctx = engine.rootContext()
    files, actions = ctx.contextProperty("horizonFileManager"), ctx.contextProperty("fileActions")
    home = Path(tempfile.mkdtemp()) / "home"
    for folder, numbers, text in (("A", (1, 2, 3, 4), "new"), ("C", (1, 2, 3), "old")):
        (home / folder).mkdir(parents=True)
        for n in numbers:
            (home / folder / f"file{n}.txt").write_text(text)
    files.home = home.resolve()
    actions._home = home.resolve()

    def pretend_trash(paths, roots, **_):
        for path in paths:
            report["trashed"].append(Path(path).name)
            os.remove(path)
        return [Path(p) for p in paths], []

    ops.trash = pretend_trash

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        if expression.hasError():
            report["errors"].append(expression.error().toString())
        return value.toVariant() if hasattr(value, "toVariant") else value

    def named(name):
        return [o for o in window.findChildren(QObject) if o.objectName() == name]

    def items_in(root, name):
        found, todo = [], [root]
        while todo:
            item = todo.pop(0)
            if item is None:
                continue
            if item.objectName() == name:
                found.append(item)
            todo.extend(item.childItems())
        return found

    def page():
        return named("myFilesPage")[0]

    def dialog():
        return named("conflictDialog")[0]

    def look():
        d = dialog()
        root = d.property("contentItem")
        buttons = []
        for name in ("conflictCancel", "conflictReplace", "conflictKeepBoth"):
            for button in items_in(root, name):
                buttons.append({"text": button.property("text"), "visible": bool(button.property("visible")),
                                "width": button.property("width"),
                                "implicitWidth": button.property("implicitWidth"),
                                "x": button.mapToItem(root, 0, 0).x(), "rootWidth": root.property("width")})
        box = items_in(root, "conflictRestBox")
        report["questions"].append({
            "open": bool(d.property("opened")), "title": d.property("title"), "buttons": buttons,
            "rest": box[0].property("text") if box and box[0].property("visible") else None})
        if SHOTS:
            window.grabWindow().save(os.path.join(SHOTS, f"conflict-{len(report['questions'])}.png"))
        return root

    def step1():
        ev(f"stack.push(myFilesComponent, {{initialDirectory: {json.dumps(str(home / 'A'))}}})", window)

    def step2():
        ev("selectAll(); fileMenu.copyEntries(selectedEntries())", page())
        ev(f"loadDirectory({json.dumps(str(home / 'C'))})", page())

    def step3():
        ev("fileMenu.pasteInto(currentPath)", page())

    def step4():
        root = look()
        ev("clicked()", items_in(root, "conflictReplace")[0])

    def step5():
        root = look()
        items_in(root, "conflictRestBox")[0].setProperty("checked", True)
        ev("clicked()", items_in(root, "conflictKeepBoth")[0])

    def step6():
        report["stillOpen"] = bool(dialog().property("opened"))
        report["result"] = {p.name: p.read_text() for p in sorted((home / "C").iterdir())}
        print("CONFLICT " + json.dumps(report, default=str), flush=True)
        QGuiApplication.clipboard().clear()
        app.quit()

    t = 2500
    for delay, step in ((0, step1), (1200, step2), (800, step3), (1200, step4), (900, step5), (1200, step6)):
        t += delay
        QTimer.singleShot(t, step)


def fake_exec(app):
    drive(app)
    return original_exec()


QGuiApplication.exec = fake_exec
QApplication.exec = fake_exec      # main.py uses QApplication (for the tray)
sys.argv = ["main.py"]
runpy.run_path("main.py", run_name="__main__")
