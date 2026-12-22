// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

MenuItem {
    id: item

    // A short hint on the right, e.g. the keyboard shortcut.
    property string shortcutText: ""
    // An optional second line, always visible (e.g. why it can't be used).
    property string detailText: ""
    readonly property bool hasDetail: detailText.length > 0

    // The height always follows the content: one line, or both lines laid
    // out one under the other (no anchors that switch when the text arrives).
    topPadding: hasDetail ? 7 : 6
    bottomPadding: hasDetail ? 7 : 6
    leftPadding: 12
    rightPadding: 12
    implicitHeight: visible ? Math.max(36, column.implicitHeight + topPadding + bottomPadding) : 0
    height: visible ? implicitHeight : 0

    contentItem: ColumnLayout {
        id: column

        spacing: 2

        RowLayout {
            Layout.fillWidth: true
            Layout.minimumHeight: 24
            spacing: 12

            Label {
                id: label
                objectName: "menuItemTitle"
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                text: item.text
                font.pixelSize: 14
                elide: Text.ElideRight
                color: !item.enabled ? horizonTheme.muted
                    : item.highlighted ? horizonTheme.selectionText : horizonTheme.textStrong
            }

            Label {
                id: hint
                Layout.alignment: Qt.AlignVCenter
                visible: text.length > 0
                text: item.shortcutText
                font.pixelSize: 12
                color: item.highlighted ? horizonTheme.selectionText : horizonTheme.muted
            }
        }

        Label {
            id: detail
            objectName: "menuItemDetail"
            visible: item.hasDetail
            // Wraps at the item's width, which the menu fixes (it never
            // changes while the text arrives), so the height is stable.
            Layout.fillWidth: true
            text: item.detailText
            font.pixelSize: 12
            color: item.highlighted && item.enabled ? horizonTheme.selectionText : horizonTheme.secondary
            wrapMode: Text.Wrap
        }
    }

    background: Rectangle {
        radius: 6
        color: item.highlighted && item.enabled ? horizonTheme.selection : "transparent"
    }
}
