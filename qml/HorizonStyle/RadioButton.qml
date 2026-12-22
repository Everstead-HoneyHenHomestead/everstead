// SPDX-License-Identifier: GPL-3.0-or-later
// Everstead's radio button: same contrast rules as the tick box (Dec 14).
import QtQuick
import QtQuick.Controls.Fusion as F

F.RadioButton {
    id: control

    readonly property var theme: typeof horizonTheme !== "undefined" ? horizonTheme : null
    readonly property color borderColor: theme ? theme.controlBorder : control.palette.windowText
    readonly property color fillColor: theme ? theme.controlFill : control.palette.highlight
    readonly property color ringColor: theme ? theme.focusRing : control.palette.windowText
    readonly property color boxColor: theme ? theme.surface : control.palette.base

    indicator: Rectangle {
        objectName: "horizonRadioIndicator"
        implicitWidth: 20
        implicitHeight: 20
        x: control.text ? (control.mirrored ? control.width - width - control.rightPadding : control.leftPadding)
                        : control.leftPadding + (control.availableWidth - width) / 2
        y: control.topPadding + (control.availableHeight - height) / 2
        radius: width / 2
        color: control.boxColor
        border.width: 2
        border.color: control.checked ? control.fillColor : control.borderColor
        opacity: control.enabled ? 1 : 0.5

        Rectangle {
            objectName: "horizonRadioDot"
            anchors.centerIn: parent
            width: 10
            height: 10
            radius: 5
            color: control.fillColor
            visible: control.checked
        }

        Rectangle {
            objectName: "horizonFocusRing"
            anchors.fill: parent
            anchors.margins: -4
            radius: width / 2
            color: "transparent"
            border.width: 2
            border.color: control.ringColor
            visible: control.visualFocus
        }
    }
}
