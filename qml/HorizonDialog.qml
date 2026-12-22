// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A small centred dialog in Everstead's colours. Put the content inside it;
// it goes between the title and the buttons.
Popup {
    id: dialog

    property string title: ""
    default property alias content: body.data
    // Buttons are added by the user of the dialog.
    property alias buttons: buttonRow.data

    parent: Overlay.overlay
    anchors.centerIn: Overlay.overlay
    width: Math.min(480, (Overlay.overlay ? Overlay.overlay.width : 480) - 40)
    modal: true
    focus: true
    padding: 22
    closePolicy: Popup.CloseOnEscape

    background: Rectangle {
        radius: 14
        color: horizonTheme.overlay
        border.color: horizonTheme.borderStrong
    }

    Overlay.modal: Rectangle {
        color: horizonTheme.isDark ? "#99000000" : "#66000000"
    }

    contentItem: ColumnLayout {
        spacing: 14

        Label {
            Layout.fillWidth: true
            text: dialog.title
            font.pixelSize: 19
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
            wrapMode: Text.Wrap
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            spacing: 10
        }

        RowLayout {
            id: buttonRow
            Layout.alignment: Qt.AlignRight
            Layout.topMargin: 4
            spacing: 8
        }
    }
}
