// SPDX-License-Identifier: GPL-3.0-or-later
// Everstead's switch: a bordered track that fills when on, so off and on are both
// clearly visible in either theme, plus a keyboard focus ring (Dec 14).
import QtQuick
import QtQuick.Controls.Fusion as F

F.Switch {
    id: control

    readonly property var theme: typeof horizonTheme !== "undefined" ? horizonTheme : null
    readonly property color borderColor: theme ? theme.controlBorder : control.palette.windowText
    readonly property color fillColor: theme ? theme.controlFill : control.palette.highlight
    readonly property color knobOnColor: theme ? theme.controlTick : control.palette.highlightedText
    readonly property color ringColor: theme ? theme.focusRing : control.palette.windowText
    readonly property color trackColor: theme ? theme.surface : control.palette.base

    indicator: Rectangle {
        objectName: "horizonSwitchIndicator"
        implicitWidth: 44
        implicitHeight: 24
        x: control.text ? (control.mirrored ? control.width - width - control.rightPadding : control.leftPadding)
                        : control.leftPadding + (control.availableWidth - width) / 2
        y: control.topPadding + (control.availableHeight - height) / 2
        radius: height / 2
        color: control.checked ? control.fillColor : control.trackColor
        border.width: 2
        border.color: control.checked ? control.fillColor : control.borderColor
        opacity: control.enabled ? 1 : 0.5

        Rectangle {
            objectName: "horizonSwitchKnob"
            width: 16
            height: 16
            radius: 8
            anchors.verticalCenter: parent.verticalCenter
            x: control.checked ? parent.width - width - 4 : 4
            color: control.checked ? control.knobOnColor : control.borderColor

            Behavior on x { NumberAnimation { duration: 120 } }
        }

        Rectangle {
            objectName: "horizonFocusRing"
            anchors.fill: parent
            anchors.margins: -4
            radius: height / 2
            color: "transparent"
            border.width: 2
            border.color: control.ringColor
            visible: control.visualFocus
        }
    }
}
