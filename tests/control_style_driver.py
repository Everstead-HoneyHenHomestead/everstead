# SPDX-License-Identifier: GPL-3.0-or-later
"""Renders tick boxes, radio buttons and switches off-screen with Everstead's shared
style (qml/HorizonStyle) in both themes, for tests/test_control_style.py, and
prints what they draw as one JSON line. Usage: control_style_driver.py <settings folder>"""

import json
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, sys.argv[1])

from horizon.theme_manager import ThemeManager  # noqa: E402

QML = b"""
import QtQuick
import QtQuick.Controls
ApplicationWindow {
    width: 400; height: 400; visible: true
    Column {
        CheckBox { objectName: "boxOff"; text: "Off" }
        CheckBox { objectName: "boxOn"; text: "On"; checked: true }
        CheckBox { objectName: "boxFocus"; text: "Focus" }
        RadioButton { objectName: "radioOff"; text: "Off" }
        RadioButton { objectName: "radioOn"; text: "On"; checked: true }
        Switch { objectName: "switchOff"; text: "Off" }
        Switch { objectName: "switchOn"; text: "On"; checked: true }
    }
}
"""


def main():
    app = QGuiApplication([])
    QQuickStyle.setStyle("HorizonStyle")
    theme = ThemeManager(app)
    engine = QQmlApplicationEngine()
    engine.addImportPath(os.path.join(os.getcwd(), "qml"))
    engine.rootContext().setContextProperty("horizonTheme", theme)
    engine.loadData(QML, QUrl.fromLocalFile(os.path.join(os.getcwd(), "qml", "StyleCheck.qml")))
    if not engine.rootObjects():
        print("STYLE " + json.dumps({"error": "QML didn't load"}))
        return
    window = engine.rootObjects()[0]
    from PySide6.QtCore import QObject
    from PySide6.QtQml import QQmlEngine, QQmlExpression

    def ev(code, target):
        expression = QQmlExpression(QQmlEngine.contextForObject(target), target, code)
        value = expression.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        return value.toVariant() if hasattr(value, "toVariant") else value

    def find(name):
        return window.findChild(QObject, name)

    def child(item, name):
        todo = [item]
        while todo:
            current = todo.pop()
            if current.objectName() == name:
                return current
            todo.extend(current.childItems())
        return None

    report = {"style": QQuickStyle.name(), "themes": {}}
    for name in ("Light", "Dark"):
        theme.setTheme(name)
        app.processEvents()
        found = {}
        for control in ("boxOff", "boxOn", "radioOff", "radioOn", "switchOff", "switchOn"):
            target = find(control)
            found[control] = {
                "indicator": ev("indicator.objectName", target),
                "border": ev("String(indicator.border.color)", target),
                "width": ev("indicator.border.width", target),
                "fill": ev("String(indicator.color)", target),
            }
        dot = child(find("radioOn").property("indicator"), "horizonRadioDot")
        found["radioOn"]["dot"] = bool(dot and dot.isVisible())
        focus_box = find("boxFocus")
        ring = child(focus_box.property("indicator"), "horizonFocusRing")
        found["ringBefore"] = ring.isVisible()
        focus_box.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        found["ringOnTab"] = ring.isVisible()
        found["ring"] = ev("String(border.color)", ring)
        found["ringWidth"] = ev("border.width", ring)
        focus_box.setProperty("focus", False)
        report["themes"][name] = found
    print("STYLE " + json.dumps(report), flush=True)


main()
