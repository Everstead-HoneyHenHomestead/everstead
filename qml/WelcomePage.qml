// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// First-run welcome (Dec 14): a page, never a dialog. 1) what Everstead
// found (read-only), 2) how much detail to show (the Home bar's modes),
// 3) a 5-step tour. Skip any time. Changes nothing on the system: "Open …"
// buttons go to the pages whose own cards make any change.
Page {
    id: welcomePage

    objectName: "welcomePage"

    property var pageStack
    // Settings / Help "Take the tour again" start straight at the tour.
    property bool tourOnly: false
    // 0 = summary, 1 = detail level, 2.. = tour steps.
    property int step: tourOnly ? 2 : 0
    readonly property int tourCount: (welcome.tour || []).length
    readonly property int lastStep: 1 + tourCount
    signal pageRequested(string page)

    function done() {
        if (!tourOnly)
            welcome.finish()
        Navigation.goHome(pageStack)
    }

    // Finishes the welcome, then opens Help on one guide.
    function openHelp(title) {
        var stack = pageStack
        done()
        stack.push(helpComponent, { initialTopic: title })
    }

    function stateColor(state) {
        if (state === "good")
            return horizonTheme.good
        if (state === "problem")
            return horizonTheme.danger
        if (state === "suggest")
            return horizonTheme.accentStrong
        return horizonTheme.border
    }

    Component.onCompleted: if (!tourOnly) welcome.scan()

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 30
        spacing: 14

        RowLayout {
            Layout.fillWidth: true

            Label {
                Layout.fillWidth: true
                objectName: "welcomeStepLabel"
                text: welcomePage.step === 0 ? "Welcome to Everstead"
                    : welcomePage.step === 1 ? "How much detail would you like?"
                    : "Quick tour " + (welcomePage.step - 1) + " of " + welcomePage.tourCount
                font.pixelSize: 30
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
                wrapMode: Text.WordWrap
                // Clear of the notification button drawn over every page's top right.
                rightPadding: 170
            }
        }

        // ---------------- 1. What Everstead found ----------------
        ColumnLayout {
            visible: welcomePage.step === 0
            Layout.fillWidth: true
            spacing: 12

            Label {
                Layout.fillWidth: true
                text: "Everstead had a quick look at your computer. Nothing was changed. "
                    + "If something needs a look, its page explains and asks before doing anything."
                font.pixelSize: 15
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                rowSpacing: 12
                columnSpacing: 12

                Repeater {
                    model: welcome.cards

                    delegate: Rectangle {
                        required property var modelData
                        objectName: "welcomeCard_" + modelData.id
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: cardColumn.implicitHeight + 32
                        radius: 14
                        color: horizonTheme.surface
                        border.color: welcomePage.stateColor(modelData.state)
                        border.width: 2

                        ColumnLayout {
                            id: cardColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 16
                            spacing: 6

                            Label {
                                text: modelData.title
                                font.pixelSize: 18
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                            }

                            Label {
                                objectName: "welcomeCardOptional"
                                visible: !!modelData.optional
                                Layout.fillWidth: true
                                text: modelData.optional || ""
                                font.pixelSize: 13
                                font.italic: true
                                color: horizonTheme.muted
                                wrapMode: Text.WordWrap
                            }

                            Label {
                                objectName: "welcomeCardText"
                                Layout.fillWidth: true
                                text: modelData.text
                                font.pixelSize: 14
                                color: horizonTheme.text
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                            }

                            Button {
                                text: modelData.button
                                flat: true
                                onClicked: welcomePage.pageRequested(modelData.page)
                            }
                        }
                    }
                }
            }
        }

        // ---------------- 2. How much detail ----------------
        ColumnLayout {
            visible: welcomePage.step === 1
            Layout.fillWidth: true
            spacing: 10

            Label {
                Layout.fillWidth: true
                text: "Whatever you pick, Everstead never changes anything without a card you approve. "
                    + "You can change this later in Settings."
                font.pixelSize: 15
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }

            ButtonGroup { id: modeGroup }

            Repeater {
                model: welcome.modes

                delegate: RadioButton {
                    required property var modelData
                    objectName: "welcomeMode_" + modelData.id
                    Layout.fillWidth: true
                    ButtonGroup.group: modeGroup
                    checked: assistant.mode === modelData.id
                    text: modelData.title + " — " + modelData.text
                    font.pixelSize: 15
                    onClicked: assistant.setMode(modelData.id)
                }
            }

            // Dec 14: off unless picked. Ticking it adds the login entry
            // straight away; you can change it later in Settings.
            CheckBox {
                objectName: "welcomeStartAtLogin"
                Layout.fillWidth: true
                Layout.topMargin: 10
                visible: horizonTray.available
                text: "Start Everstead's tray icon when you log in"
                font.pixelSize: 15
                checked: horizonTray.startAtLogin
                onToggled: {
                    var problem = horizonTray.setStartAtLogin(checked)
                    if (problem.length > 0)
                        notificationManager.show(problem, "error")
                    checked = Qt.binding(function() { return horizonTray.startAtLogin })
                }
            }
        }

        // ---------------- 3. Quick tour ----------------
        Rectangle {
            id: tourCard
            visible: welcomePage.step >= 2
            objectName: "welcomeTourCard"
            Layout.fillWidth: true
            implicitHeight: tourColumn.implicitHeight + 48
            radius: 16
            color: horizonTheme.surface
            border.color: horizonTheme.border
            property var tourStep: (welcome.tour || [])[welcomePage.step - 2] || {}

            ColumnLayout {
                id: tourColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 24
                spacing: 10

                Label {
                    text: tourCard.tourStep.symbol || ""
                    font.pixelSize: 40
                    color: horizonTheme.accentStrong
                }

                Label {
                    objectName: "welcomeTourTitle"
                    Layout.fillWidth: true
                    text: tourCard.tourStep.title || ""
                    font.pixelSize: 21
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.WordWrap
                }

                Label {
                    Layout.fillWidth: true
                    text: tourCard.tourStep.text || ""
                    font.pixelSize: 15
                    color: horizonTheme.text
                    wrapMode: Text.WordWrap
                }
            }
        }

        // The end of the welcome: the setup guide and the FAQ, in Help (Dec 30).
        RowLayout {
            objectName: "welcomeGuides"
            visible: welcomePage.step === welcomePage.lastStep
            Layout.fillWidth: true
            spacing: 10

            Label {
                Layout.fillWidth: true
                text: "Want to know more? The getting started guide and the FAQ are in Help any time."
                font.pixelSize: 15
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }

            ChipButton {
                objectName: "welcomeGettingStarted"
                text: "Getting started guide"
                onClicked: welcomePage.openHelp("Getting started with Everstead")
            }

            ChipButton {
                objectName: "welcomeFaq"
                text: "FAQ"
                onClicked: welcomePage.openHelp("Everstead FAQ")
            }
        }

        Item { Layout.fillHeight: true }

        // Skip / Close lives down here with Back and Next: the top right of every
        // page is covered by Everstead's notification button (Dec 14: hidden there).
        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Button {
                objectName: "welcomeSkip"
                text: welcomePage.tourOnly ? "Close the tour" : "Skip for now"
                onClicked: welcomePage.done()
            }

            Button {
                objectName: "welcomeBack"
                text: "Back"
                visible: welcomePage.step > (welcomePage.tourOnly ? 2 : 0)
                onClicked: welcomePage.step -= 1
            }

            Item { Layout.fillWidth: true }

            Button {
                objectName: "welcomeNext"
                text: welcomePage.step === welcomePage.lastStep ? "Start using Everstead" : "Next"
                highlighted: true
                onClicked: {
                    if (welcomePage.step === welcomePage.lastStep)
                        welcomePage.done()
                    else
                        welcomePage.step += 1
                }
            }
        }
    }
}
