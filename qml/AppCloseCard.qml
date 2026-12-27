import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Close a frozen or stuck app (0.6.29), shown under the Home command bar for
// "close Firefox", "kill zoom", "app frozen". No app named: the apps running
// now, each with a Close button. Then the approval card; Force close only after
// a second, explicit click. QML only asks appCloser; nothing here runs anything.
ColumnLayout {
    id: closer

    property var card: appCloser.card
    property bool open: card && card.state !== undefined && card.state !== ""
    property bool technical: false

    spacing: 8

    // ---- No app named: the apps running now ------------------------------
    Label {
        objectName: "appCloseListLead"
        visible: !closer.open
        Layout.fillWidth: true
        text: appCloser.runningApps.length > 0
            ? "These apps are running now. Which one do you want to close?"
            : "Everstead didn't find any of your apps running."
        wrapMode: Text.WordWrap
        font.pixelSize: 14
        color: horizonTheme.secondary
    }

    Repeater {
        model: closer.open ? [] : appCloser.runningApps

        delegate: RowLayout {
            required property var modelData
            Layout.fillWidth: true
            spacing: 10

            Image {
                visible: (modelData.iconUrl || "") !== ""
                source: modelData.iconUrl || ""
                sourceSize.width: 24
                sourceSize.height: 24
                Layout.preferredWidth: 24
                Layout.preferredHeight: 24
            }
            Label {
                Layout.fillWidth: true
                text: modelData.name + (modelData.copies > 1 ? " (" + modelData.copies + " copies)" : "")
                textFormat: Text.PlainText
                font.pixelSize: 14
                color: horizonTheme.textStrong
                elide: Text.ElideRight
            }
            ChipButton {
                objectName: "appCloseListButton"
                text: "Close"
                onClicked: appCloser.open(modelData.desktopId)
            }
        }
    }

    ChipButton {
        visible: !closer.open
        text: "Look again"
        onClicked: appCloser.refreshRunning()
    }

    // ---- The card ---------------------------------------------------------
    Rectangle {
        objectName: "appCloseCard"
        visible: closer.open
        Layout.fillWidth: true
        Layout.preferredHeight: cardColumn.implicitHeight + 28
        radius: 12
        color: horizonTheme.subtleAlt
        border.color: closer.card.state === "stillRunning" ? horizonTheme.warning : horizonTheme.accent

        ColumnLayout {
            id: cardColumn

            anchors.fill: parent
            anchors.margins: 14
            spacing: 8

            RowLayout {
                spacing: 10

                Image {
                    visible: (closer.card.iconUrl || "") !== ""
                    source: closer.card.iconUrl || ""
                    sourceSize.width: 32
                    sourceSize.height: 32
                    Layout.preferredWidth: 32
                    Layout.preferredHeight: 32
                }
                Label {
                    Layout.fillWidth: true
                    text: closer.card.state === "stillRunning" ? "Force close " + (closer.card.name || "") + "?"
                        : closer.card.state === "protected" ? "Everstead won't close this"
                        : "Close " + (closer.card.name || "") + "?"
                    textFormat: Text.PlainText
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.WordWrap
                }
            }

            Label {
                objectName: "appCloseMessage"
                Layout.fillWidth: true
                text: closer.card.message || ""
                textFormat: Text.PlainText
                font.pixelSize: 14
                color: closer.card.state === "done" && !closer.card.ok ? horizonTheme.danger : horizonTheme.secondary
                wrapMode: Text.WordWrap
            }

            Label {
                visible: (closer.card.state === "confirm" || closer.card.state === "stillRunning")
                    && (closer.card.warning || "") !== ""
                Layout.fillWidth: true
                text: (closer.card.state === "confirm" ? closer.card.closeRisk : closer.card.forceRisk)
                    + ". " + (closer.card.warning || "")
                font.pixelSize: 13
                font.weight: Font.DemiBold
                color: horizonTheme.warning
                wrapMode: Text.WordWrap
            }

            Label {
                visible: closer.technical && (closer.card.state === "confirm" || closer.card.state === "stillRunning")
                Layout.fillWidth: true
                text: "What will run: " + (closer.card.state === "confirm" ? closer.card.closeOperation
                                                                          : closer.card.forceOperation)
                textFormat: Text.PlainText
                font.family: "monospace"
                font.pixelSize: 12
                color: horizonTheme.muted
                wrapMode: Text.WrapAnywhere
            }

            BusyIndicator {
                visible: ["loading", "closing", "forcing"].indexOf(closer.card.state) >= 0
                running: visible
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                ChipButton {
                    objectName: "appCloseApprove"
                    visible: closer.card.state === "confirm"
                    strong: true
                    text: closer.card.closeTitle || "Close"
                    onClicked: appCloser.approve()
                }
                // The second, explicit click.
                ChipButton {
                    objectName: "appCloseForce"
                    visible: closer.card.state === "stillRunning"
                    strong: true
                    text: closer.card.forceTitle || "Force close"
                    onClicked: appCloser.forceClose()
                }
                ChipButton {
                    objectName: "appCloseCancel"
                    text: ["done", "protected", "notRunning"].indexOf(closer.card.state) >= 0 ? "OK" : "Cancel"
                    enabled: closer.card.state !== "closing" && closer.card.state !== "forcing"
                    onClicked: {
                        appCloser.close()
                        appCloser.refreshRunning()
                    }
                }
            }

            Label {
                visible: closer.card.state === "confirm" || closer.card.state === "stillRunning"
                Layout.fillWidth: true
                text: "Nothing is closed without your permission."
                font.pixelSize: 12
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }
        }
    }
}
