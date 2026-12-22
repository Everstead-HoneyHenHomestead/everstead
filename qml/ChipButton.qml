// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls

// A rounded, readable button used for suggestion chips and answer links.
Button {
    id: chip

    // Stronger look for the main action in a group.
    property bool strong: false

    implicitHeight: 38
    hoverEnabled: true
    // Clearly greyed out when it can't be pressed yet.
    opacity: enabled ? 1 : 0.5
    focusPolicy: Qt.StrongFocus

    // Space already presses a button; Enter does too.
    Keys.onReturnPressed: chip.clicked()
    Keys.onEnterPressed: chip.clicked()

    // Right-click, the Menu key or Shift+F10: the page may show a menu.
    signal menuRequested(real x, real y)

    Keys.onMenuPressed: chip.menuRequested(chip.width / 2, chip.height)
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
            chip.menuRequested(chip.width / 2, chip.height)
            event.accepted = true
        }
    }

    TapHandler {
        acceptedButtons: Qt.RightButton
        onTapped: function(eventPoint) {
            chip.menuRequested(eventPoint.position.x, eventPoint.position.y)
        }
    }

    contentItem: Label {
        text: chip.text
        font.pixelSize: 14
        font.weight: chip.strong ? Font.DemiBold : Font.Normal
        color: !chip.enabled ? horizonTheme.muted
            : chip.strong ? horizonTheme.selectionText : horizonTheme.textStrong
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        leftPadding: 8
        rightPadding: 8
        elide: Text.ElideRight
    }

    background: Rectangle {
        radius: height / 2
        color: !chip.enabled ? horizonTheme.subtleAlt
            : chip.strong ? horizonTheme.selection
            : chip.hovered ? horizonTheme.subtle : horizonTheme.surface
        border.color: chip.activeFocus ? horizonTheme.focus
            : chip.strong ? horizonTheme.borderStrong : horizonTheme.border
        border.width: chip.activeFocus ? 2 : 1
    }
}
