// SPDX-License-Identifier: GPL-3.0-or-later
// Everstead's tick box (Dec 14): a 2 px border with at least 3:1 contrast in
// both themes, a filled box with a clear tick when ticked, and a focus ring for
// the keyboard. Everything else comes from the Fusion style.
import QtQuick
import QtQuick.Controls.Fusion as F

F.CheckBox {
    id: control

    readonly property var theme: typeof horizonTheme !== "undefined" ? horizonTheme : null
    readonly property color borderColor: theme ? theme.controlBorder : control.palette.windowText
    readonly property color fillColor: theme ? theme.controlFill : control.palette.highlight
    readonly property color tickColor: theme ? theme.controlTick : control.palette.highlightedText
    readonly property color ringColor: theme ? theme.focusRing : control.palette.windowText
    readonly property color boxColor: theme ? theme.surface : control.palette.base
    readonly property bool marked: control.checkState !== Qt.Unchecked

    indicator: Rectangle {
        objectName: "horizonCheckIndicator"
        implicitWidth: 20
        implicitHeight: 20
        x: control.text ? (control.mirrored ? control.width - width - control.rightPadding : control.leftPadding)
                        : control.leftPadding + (control.availableWidth - width) / 2
        y: control.topPadding + (control.availableHeight - height) / 2
        radius: 4
        color: control.marked ? control.fillColor : control.boxColor
        border.width: 2
        border.color: control.marked ? control.fillColor : control.borderColor
        opacity: control.enabled ? 1 : 0.5

        // The tick (or a dash when partly ticked).
        Canvas {
            id: tick
            anchors.fill: parent
            visible: control.marked
            property color ink: control.tickColor
            property bool partial: control.checkState === Qt.PartiallyChecked
            onInkChanged: requestPaint()
            onPartialChanged: requestPaint()
            onVisibleChanged: requestPaint()
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                ctx.strokeStyle = ink
                ctx.lineWidth = 2.5
                ctx.lineCap = "round"
                ctx.lineJoin = "round"
                ctx.beginPath()
                if (partial) {
                    ctx.moveTo(5, 10); ctx.lineTo(15, 10)
                } else {
                    ctx.moveTo(5, 10.5); ctx.lineTo(8.5, 14); ctx.lineTo(15, 6.5)
                }
                ctx.stroke()
            }
        }

        // Keyboard focus ring.
        Rectangle {
            objectName: "horizonFocusRing"
            anchors.fill: parent
            anchors.margins: -4
            radius: 7
            color: "transparent"
            border.width: 2
            border.color: control.ringColor
            visible: control.visualFocus
        }
    }
}
