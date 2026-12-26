// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Drivers (Dec 26, 0.6.18; firmware joins it in 0.6.19). The check is
// driversService (horizon/drivers_service.py, read-only); installing is the
// registered admin action "install_recommended_drivers" (approval card,
// restore point first) run by actionRunner.
Page {
    id: driversPage

    objectName: "driversPage"

    property var pageStack
    property var st: driversService.status
    property var result: actionRunner.lastResult
    property bool ours: result && result.actionId === "install_recommended_drivers"

    Component.onCompleted: driversService.check()

    function install() {
        if (actionRunner.request("install_recommended_drivers") !== "card")
            return
        var info = actionRunner.actionInfo("install_recommended_drivers")
        var names = []
        for (var i = 0; i < (st.needed || []).length; i++)
            names.push(st.needed[i].label)
        if (names.length > 0)
            info.whatItDoes = "Makes a restore point first, then downloads and installs the driver your system "
                + "recommends for " + names.join(" and ").replace(/^Your /, "your ")
                + ". You'll need to restart afterwards."
        driversApproval.show(info)
    }

    function openTool() {
        var said = driversService.openDriversTool()
        notificationManager.show(said, said.indexOf("Opening") === 0 ? "info" : "error")
    }

    Connections {
        target: actionRunner
        function onActionFinished(result) {
            if (result && result.actionId === "install_recommended_drivers")
                driversService.check()
        }
    }

    ApprovalCard {
        id: driversApproval
        objectName: "driversApproval"
        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
        onAlternativeChosen: function(actionId) {
            if (actionRunner.request(actionId) === "card")
                driversApproval.show(actionRunner.actionInfo(actionId))
        }
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    component Card: Rectangle {
        default property alias content: cardColumn.data

        Layout.fillWidth: true
        implicitHeight: cardColumn.implicitHeight + 48
        radius: 16
        color: horizonTheme.surface
        border.color: horizonTheme.border

        ColumnLayout {
            id: cardColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 24
            spacing: 10
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 30
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Button {
                text: "←  Back"
                font.pixelSize: 15
                visible: driversPage.pageStack && driversPage.pageStack.depth > 2
                onClicked: Navigation.goBack(driversPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(driversPage.pageStack)
            }

            Button {
                objectName: "driversCheckAgain"
                text: "Check again"
                font.pixelSize: 15
                enabled: !driversService.checking && !actionRunner.busy
                onClicked: driversService.check()
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Drivers"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            text: "Most drivers are part of Linux and update with your normal updates. A few devices, like "
                + "NVIDIA graphics cards or some Wi-Fi cards, work better with an extra driver."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        ScrollView {
            id: driversScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: driversScroll.availableWidth
                spacing: 16

                Card {
                    objectName: "driversChecking"
                    visible: driversService.checking

                    RowLayout {
                        spacing: 12
                        BusyIndicator { running: parent.visible; implicitWidth: 32; implicitHeight: 32 }
                        Label {
                            text: "Checking your drivers…"
                            font.pixelSize: 17
                            color: horizonTheme.textStrong
                        }
                    }
                }

                Label {
                    objectName: "driversResult"
                    Layout.fillWidth: true
                    visible: driversPage.ours && !actionRunner.busy
                    text: driversPage.ours ? (driversPage.result.message || "") : ""
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: driversPage.ours && driversPage.result.status === "done"
                        ? horizonTheme.textStrong : horizonTheme.danger
                    wrapMode: Text.WordWrap
                }

                Card {
                    objectName: "driversStatus"
                    visible: !driversService.checking && !!driversPage.st.state

                    Label {
                        objectName: "driversTitle"
                        Layout.fillWidth: true
                        text: (driversPage.st.state === "ok" ? "✓  " : "") + (driversPage.st.title || "")
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        objectName: "driversText"
                        Layout.fillWidth: true
                        text: driversPage.st.text || ""
                        textFormat: Text.PlainText
                        font.pixelSize: 15
                        color: horizonTheme.muted
                        wrapMode: Text.WordWrap
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 8

                        ChipButton {
                            objectName: "driversInstall"
                            visible: driversPage.st.canInstall === true
                            enabled: !actionRunner.busy
                            strong: true
                            text: "Install the recommended driver…"
                            onClicked: driversPage.install()
                        }

                        ChipButton {
                            objectName: "driversOpenTool"
                            visible: driversService.canOpenTool
                                && (driversPage.st.state === "secure_boot" || driversPage.st.state === "no_tool"
                                    || driversPage.st.state === "error" || driversPage.st.state === "needed")
                            strong: driversPage.st.state === "secure_boot"
                            text: "Open " + driversService.toolName.split(" → ")[0]
                            onClicked: driversPage.openTool()
                        }
                    }

                    Repeater {
                        model: driversPage.st.devices || []

                        delegate: Label {
                            required property var modelData
                            Layout.fillWidth: true
                            text: modelData.label + ": " + modelData.state + "."
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }
        }
    }
}
