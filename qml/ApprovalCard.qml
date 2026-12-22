// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The approval card shown before any change. Nothing happens until the
// user presses Approve. Cancel, Esc or clicking outside changes nothing.
Popup {
    id: card

    // Card data from actionRunner.actionInfo(id).
    property var info: ({})
    property bool showOperation: false
    property bool decided: false

    property bool copied: false
    // An optional tick box (info.optionText), e.g. "Also remove its settings
    // and data". Unticked every time the card opens.
    property bool optionChecked: false

    signal approved(string actionId)
    signal cancelled(string actionId)
    // "Set up restore points" instead of Approve (gap G5).
    signal alternativeChosen(string actionId)

    // The setup may change while the card is open (checked in the background).
    function refresh(actionInfo) {
        if (opened && actionInfo && actionInfo.id === info.id)
            info = actionInfo
    }

    function show(actionInfo) {
        info = actionInfo
        // Preview and Advanced modes show the exact operation straight away.
        showOperation = typeof assistant !== "undefined" && assistant.mode !== "simple"
        copied = false
        decided = false
        optionChecked = false
        open()
        cancelButton.forceActiveFocus()
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(520, parent ? parent.width - 48 : 520)
    modal: true
    focus: true
    padding: 24
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    // Closing any way other than Approve counts as Cancel.
    onClosed: {
        if (!decided)
            cancelled(info.id || "")
        decided = false
    }

    Overlay.modal: Rectangle {
        color: "#80000000"
    }

    background: Rectangle {
        radius: 16
        color: horizonTheme.overlay
        border.color: horizonTheme.borderStrong
    }

    contentItem: ColumnLayout {
        spacing: 12

        Label {
            Layout.fillWidth: true
            text: card.info.title || ""
            font.pixelSize: 21
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
            wrapMode: Text.WordWrap
        }

        Label {
            Layout.fillWidth: true
            text: card.info.whatItDoes || ""
            font.pixelSize: 15
            color: horizonTheme.text
            wrapMode: Text.WordWrap
        }

        // Risk, plus restore point / internet / password notes.
        Label {
            Layout.fillWidth: true
            text: (card.info.riskText || "")
                + (card.info.notes && card.info.notes.length > 0
                    ? "  ·  " + card.info.notes.join("  ·  ") : "")
            font.pixelSize: 14
            font.weight: Font.DemiBold
            color: card.info.risk === "medium" || card.info.risk === "high"
                ? horizonTheme.warning : horizonTheme.secondary
            wrapMode: Text.WordWrap
        }

        // Optional: a list (e.g. what an app can access) and warnings.
        Label {
            Layout.fillWidth: true
            visible: (card.info.details || []).length > 0
            text: card.info.detailsTitle || ""
            font.pixelSize: 14
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        // Every item is listed; a long list scrolls inside the card.
        ScrollView {
            id: detailsScroll

            objectName: "approvalDetails"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(detailsColumn.implicitHeight, 200)
            visible: (card.info.details || []).length > 0
            contentWidth: availableWidth
            clip: true

            ColumnLayout {
                id: detailsColumn

                width: detailsScroll.availableWidth
                spacing: 4

                Repeater {
                    model: card.info.details || []

                    delegate: Label {
                        required property var modelData
                        Layout.fillWidth: true
                        text: "•  " + modelData
                        font.pixelSize: 14
                        color: horizonTheme.text
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        Repeater {
            model: card.info.warnings || []

            delegate: Rectangle {
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: warningText.implicitHeight + 14
                radius: 8
                color: horizonTheme.subtle
                border.color: horizonTheme.warning
                border.width: 2

                Label {
                    id: warningText
                    objectName: "approvalWarning"
                    anchors.fill: parent
                    anchors.margins: 7
                    text: "⚠  " + parent.modelData
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: horizonTheme.warning
                    wrapMode: Text.WordWrap
                }
            }
        }

        CheckBox {
            id: optionBox

            objectName: "approvalOption"
            Layout.fillWidth: true
            visible: (card.info.optionText || "").length > 0
            text: card.info.optionText || ""
            checked: card.optionChecked
            onToggled: card.optionChecked = checked

            contentItem: Label {
                leftPadding: optionBox.indicator.width + optionBox.spacing
                text: optionBox.text
                font.pixelSize: 14
                color: horizonTheme.textStrong
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
            }
        }

        Label {
            Layout.fillWidth: true
            visible: card.optionChecked && (card.info.optionHint || "").length > 0
            text: card.info.optionHint || ""
            font.pixelSize: 13
            color: horizonTheme.warning
            wrapMode: Text.WordWrap
        }

        Label {
            Layout.fillWidth: true
            visible: (card.info.undoHint || "").length > 0
            text: "Undo: " + (card.info.undoHint || "")
            font.pixelSize: 13
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        Label {
            Layout.fillWidth: true
            text: "Takes: " + (card.info.estimatedTime || "")
            font.pixelSize: 13
            color: horizonTheme.muted
        }

        // For experts: the exact operation, behind a details control.
        Button {
            id: operationButton

            flat: true
            text: card.showOperation ? "Hide what will run" : "Show what will run"
            onClicked: card.showOperation = !card.showOperation

            contentItem: Label {
                text: (card.showOperation ? "▾  " : "▸  ") + operationButton.text
                font.pixelSize: 13
                font.underline: operationButton.hovered
                color: horizonTheme.accentStrong
            }

            background: Rectangle {
                radius: 6
                color: operationButton.hovered ? horizonTheme.subtle : "transparent"
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: operationLabel.implicitHeight + 16
            visible: card.showOperation
            radius: 8
            color: horizonTheme.surfaceHover

            Label {
                id: operationLabel

                anchors.fill: parent
                anchors.margins: 8
                text: card.optionChecked && card.info.operationWithOption
                    ? card.info.operationWithOption : (card.info.operation || "")
                textFormat: Text.PlainText
                font.family: "monospace"
                font.pixelSize: 13
                color: horizonTheme.secondary
                wrapMode: Text.WrapAnywhere
            }
        }

        // Restore points aren't set up, and this fix makes one first (G5).
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: restoreLabel.implicitHeight + 20
            visible: card.info.restoreBlocked === true
            radius: 10
            color: horizonTheme.subtle
            border.color: horizonTheme.warning

            Label {
                id: restoreLabel

                anchors.fill: parent
                anchors.margins: 10
                text: card.info.restoreText || ""
                font.pixelSize: 14
                color: horizonTheme.text
                wrapMode: Text.WordWrap
            }
        }

        // The root helper isn't installed, or needs updating (G8).
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: setupColumn.implicitHeight + 20
            visible: card.info.needsSetup === true
            radius: 10
            color: horizonTheme.subtle
            border.color: horizonTheme.warning

            ColumnLayout {
                id: setupColumn

                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 10
                spacing: 8

                Label {
                    Layout.fillWidth: true
                    text: card.info.setupText || ""
                    font.pixelSize: 14
                    color: horizonTheme.text
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: commandText.implicitHeight + 14
                        radius: 6
                        color: horizonTheme.surfaceHover

                        TextEdit {
                            id: commandText

                            anchors.fill: parent
                            anchors.margins: 7
                            text: card.info.setupCommand || ""
                            readOnly: true
                            selectByMouse: true
                            wrapMode: TextEdit.WrapAnywhere
                            font.family: "monospace"
                            font.pixelSize: 13
                            color: horizonTheme.textStrong
                            selectionColor: horizonTheme.selection
                            selectedTextColor: horizonTheme.selectionText
                        }
                    }

                    Button {
                        id: copyButton

                        text: card.copied ? "Copied" : "Copy"
                        Layout.preferredHeight: 34
                        onClicked: {
                            commandText.selectAll()
                            commandText.copy()
                            commandText.deselect()
                            card.copied = true
                        }

                        contentItem: Label {
                            text: copyButton.text
                            font.pixelSize: 13
                            color: horizonTheme.textStrong
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            leftPadding: 6
                            rightPadding: 6
                        }

                        background: Rectangle {
                            radius: 7
                            color: copyButton.hovered ? horizonTheme.subtle : horizonTheme.subtleAlt
                            border.color: horizonTheme.borderStrong
                        }
                    }
                }

                Label {
                    Layout.fillWidth: true
                    text: "The command asks for your password once. Nothing was changed."
                    font.pixelSize: 12
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 6
            spacing: 10

            Item {
                Layout.fillWidth: true
            }

            Button {
                id: cancelButton

                text: card.info.canApprove === false ? "Close" : "Cancel"
                Layout.preferredWidth: 110
                Layout.preferredHeight: 42
                onClicked: card.close()

                contentItem: Label {
                    text: cancelButton.text
                    font.pixelSize: 15
                    color: horizonTheme.textStrong
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }

                background: Rectangle {
                    radius: 9
                    color: cancelButton.hovered ? horizonTheme.subtle : horizonTheme.subtleAlt
                    border.color: cancelButton.activeFocus
                        ? horizonTheme.focus : horizonTheme.borderStrong
                    border.width: cancelButton.activeFocus ? 2 : 1
                }
            }

            Button {
                id: alternativeButton

                visible: card.info.restoreBlocked === true
                text: card.info.alternativeLabel || ""
                Layout.preferredHeight: 42

                onClicked: {
                    var actionId = card.info.alternativeId || ""
                    card.close()
                    card.alternativeChosen(actionId)
                }

                contentItem: Label {
                    text: alternativeButton.text
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: horizonTheme.selectionText
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    leftPadding: 8
                    rightPadding: 8
                }

                background: Rectangle {
                    radius: 9
                    color: horizonTheme.selection
                    border.color: alternativeButton.activeFocus
                        ? horizonTheme.focus : horizonTheme.borderStrong
                    border.width: alternativeButton.activeFocus ? 2 : 1
                }
            }

            Button {
                id: approveButton

                objectName: "approveButton"
                visible: card.info.canApprove !== false
                text: "Approve"
                Layout.preferredWidth: 120
                Layout.preferredHeight: 42

                onClicked: {
                    card.decided = true
                    var actionId = card.info.id || ""
                    card.close()
                    card.approved(actionId)
                }

                contentItem: Label {
                    text: approveButton.text
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: horizonTheme.selectionText
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }

                background: Rectangle {
                    radius: 9
                    color: horizonTheme.selection
                    border.color: approveButton.activeFocus
                        ? horizonTheme.focus : horizonTheme.borderStrong
                    border.width: approveButton.activeFocus ? 2 : 1
                }
            }
        }
    }
}
