// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Application recovery, shown under the Home command bar ("app won't open").
// First: pick a running app. Then: "Restore existing window" first, and
// "Force close and restart" only after a second, explicit click.
// QML only asks appRecovery; nothing here runs anything itself.
ColumnLayout {
    id: recovery

    property var card: appRecovery.card
    property bool open: card && card.state !== undefined && card.state !== ""
    property bool technical: false
    property bool showDetails: false

    spacing: 8

    // ---- No app chosen yet: the "Running apps" list ----------------------
    Label {
        visible: !recovery.open
        Layout.fillWidth: true
        text: appRecovery.runningApps.length > 0
            ? "Which app isn't opening? These are running now:"
            : "Everstead didn't find any of your apps running. If an app won't open, try it once more, then come back here."
        wrapMode: Text.WordWrap
        font.pixelSize: 14
        color: horizonTheme.secondary
    }

    Flow {
        visible: !recovery.open
        Layout.fillWidth: true
        spacing: 8

        Repeater {
            model: recovery.open ? [] : appRecovery.runningApps

            delegate: ChipButton {
                required property var modelData
                text: modelData.name
                icon.source: modelData.iconUrl || ""
                icon.color: "transparent"
                onClicked: appRecovery.open(modelData.desktopId)
            }
        }

        ChipButton {
            text: "Look again"
            onClicked: appRecovery.refreshRunning()
        }
    }

    // ---- The card ---------------------------------------------------------
    Rectangle {
        visible: recovery.open
        Layout.fillWidth: true
        Layout.preferredHeight: cardColumn.implicitHeight + 28
        radius: 12
        color: horizonTheme.subtleAlt
        border.color: recovery.card.state === "confirmForce" ? horizonTheme.warning : horizonTheme.accent

        ColumnLayout {
            id: cardColumn

            anchors.fill: parent
            anchors.margins: 14
            spacing: 8

            RowLayout {
                spacing: 10

                Image {
                    visible: (recovery.card.iconUrl || "") !== ""
                    source: recovery.card.iconUrl || ""
                    sourceSize.width: 32
                    sourceSize.height: 32
                    Layout.preferredWidth: 32
                    Layout.preferredHeight: 32
                }

                Label {
                    Layout.fillWidth: true
                    text: recovery.card.state === "confirmForce"
                        ? "Force close and restart " + (recovery.card.name || "") + "?"
                        : "Application recovery"
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.WordWrap
                }
            }

            Label {
                visible: (recovery.card.lead || "") !== ""
                Layout.fillWidth: true
                text: recovery.card.lead || ""
                font.pixelSize: 14
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
                wrapMode: Text.WordWrap
            }

            Label {
                Layout.fillWidth: true
                text: recovery.card.message || ""
                font.pixelSize: 14
                color: recovery.card.state === "done" && !recovery.card.ok
                    ? horizonTheme.danger : horizonTheme.secondary
                wrapMode: Text.WordWrap
            }

            // On Wayland GNOME may refuse to raise the window and show a notice instead.
            Label {
                visible: (recovery.card.state === "waiting" || recovery.card.state === "check")
                    && (recovery.card.hint || "") !== ""
                Layout.fillWidth: true
                text: recovery.card.hint || ""
                font.pixelSize: 14
                color: horizonTheme.textStrong
                wrapMode: Text.WordWrap
            }

            BusyIndicator {
                visible: ["loading", "restoring", "forcing", "waiting"].indexOf(recovery.card.state) >= 0
                running: visible
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
            }

            // Choose: Restore first, then Force close.
            Label {
                visible: recovery.card.state === "choose" && recovery.card.running === true
                text: "What would you like Everstead to do?"
                font.pixelSize: 14
                color: horizonTheme.textStrong
            }

            ColumnLayout {
                visible: recovery.card.state === "choose"
                Layout.fillWidth: true
                spacing: 2

                ChipButton {
                    strong: true
                    text: recovery.card.running ? recovery.card.restoreTitle : "Open " + recovery.card.name
                    onClicked: appRecovery.restore()
                }
                Label {
                    visible: recovery.card.running === true
                    Layout.leftMargin: 6
                    text: recovery.card.restoreText || ""
                    font.pixelSize: 13
                    color: horizonTheme.muted
                }
                Label {
                    visible: recovery.technical
                    Layout.fillWidth: true
                    Layout.leftMargin: 6
                    text: "What will run: " + (recovery.card.restoreOperation || "")
                    textFormat: Text.PlainText
                    font.family: "monospace"
                    font.pixelSize: 12
                    color: horizonTheme.muted
                    wrapMode: Text.WrapAnywhere
                }
            }

            ColumnLayout {
                visible: recovery.card.state === "choose" && recovery.card.running === true
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 2

                ChipButton {
                    text: recovery.card.forceTitle || ""
                    onClicked: appRecovery.askForceClose()
                }
                Label {
                    Layout.leftMargin: 6
                    text: recovery.card.forceText || ""
                    font.pixelSize: 13
                    color: horizonTheme.muted
                }
            }

            // Second click: the real Force close, with the warning above it.
            ColumnLayout {
                visible: recovery.card.state === "confirmForce"
                Layout.fillWidth: true
                spacing: 4

                Label {
                    text: recovery.card.forceRisk || ""
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: horizonTheme.warning
                }
                Label {
                    visible: recovery.technical
                    Layout.fillWidth: true
                    text: "What will run: " + (recovery.card.forceOperation || "")
                    textFormat: Text.PlainText
                    font.family: "monospace"
                    font.pixelSize: 12
                    color: horizonTheme.muted
                    wrapMode: Text.WrapAnywhere
                }
                ChipButton {
                    strong: true
                    text: recovery.card.forceTitle || ""
                    onClicked: appRecovery.forceClose()
                }
            }

            // Wayland can't tell Everstead whether a window appeared: ask.
            RowLayout {
                visible: recovery.card.state === "waiting" || recovery.card.state === "check"
                spacing: 8

                ChipButton {
                    strong: recovery.card.state === "check"
                    text: "Yes, it's back"
                    onClicked: appRecovery.answerWindowBack(true)
                }
                ChipButton {
                    text: "No, still nothing"
                    onClicked: appRecovery.answerWindowBack(false)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                ChipButton {
                    text: recovery.card.state === "done" ? "Close" : "Cancel"
                    enabled: recovery.card.state !== "forcing"
                    onClicked: appRecovery.close()
                }

                Item { Layout.fillWidth: true }

                ChipButton {
                    visible: (recovery.card.details || []).length > 0
                    text: recovery.showDetails ? "Hide details" : "Show details"
                    onClicked: recovery.showDetails = !recovery.showDetails
                }
            }

            Label {
                visible: recovery.showDetails && (recovery.card.details || []).length > 0
                Layout.fillWidth: true
                text: (recovery.card.details || []).join("\n")
                textFormat: Text.PlainText
                font.family: "monospace"
                font.pixelSize: 12
                color: horizonTheme.muted
                wrapMode: Text.WrapAnywhere
            }

            Label {
                visible: recovery.card.state !== "done"
                Layout.fillWidth: true
                text: "No application will be closed without your permission."
                font.pixelSize: 12
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }
        }
    }
}
