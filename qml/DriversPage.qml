// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Drivers & firmware (Dec 26: drivers 0.6.18, firmware 0.6.19).
// Drivers: driversService (read-only); installing is the registered admin
// action "install_recommended_drivers" run by actionRunner.
// Firmware: firmwareService. One device at a time, each after its own
// approval card, never automatic, no "Update all".
Page {
    id: driversPage

    objectName: "driversPage"

    property var pageStack
    property var st: driversService.status
    property var result: actionRunner.lastResult
    property bool ours: result && result.actionId === "install_recommended_drivers"

    property var fw: firmwareService.status
    property var fwResult: firmwareService.lastResult

    Component.onCompleted: {
        driversService.check()
        firmwareService.check()
    }

    function updateFirmware(index) {
        var info = firmwareService.prepareUpdate(index)
        if (info && info.id)
            firmwareApproval.show(info)
    }

    function install() {
        if (actionRunner.request("install_recommended_drivers") !== "card")
            return
        var info = actionRunner.actionInfo("install_recommended_drivers")
        // The exact packages and versions (0.6.49): the helper installs this list
        // or stops and says why. No list, no card.
        if (!st.planText || !actionRunner.setCardList("install_recommended_drivers", st.planText)) {
            actionRunner.cancel("install_recommended_drivers")
            notificationManager.show("Everstead couldn't tell which driver version would be installed, so "
                                     + "nothing was changed. Press “Check again”.", "error")
            return
        }
        var names = []
        for (var i = 0; i < (st.needed || []).length; i++)
            names.push(st.needed[i].label)
        if (names.length > 0)
            info.whatItDoes = "Makes a restore point first, then downloads and installs the driver your system "
                + "recommends for " + names.join(" and ").replace(/^Your /, "your ")
                + ". You'll need to restart afterwards.\n\n" + st.cardText
        info.operation = info.operation + " " + st.planText.trim().split("\n").join(" ")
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

    ApprovalCard {
        id: firmwareApproval
        objectName: "firmwareApproval"
        onApproved: function(actionId) { firmwareService.approveUpdate(actionId) }
        onCancelled: function(actionId) { firmwareService.cancelUpdate(actionId) }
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
        // At most horizonTheme.contentMaxWidth wide, centred (0.6.40).
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 30
        anchors.bottomMargin: 30
        width: Math.min(parent.width - 60, horizonTheme.contentMaxWidth)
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
                enabled: !driversService.checking && !actionRunner.busy && !firmwareService.busy
                    && !firmwareService.checking
                onClicked: {
                    driversService.check()
                    firmwareService.check()
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Drivers & firmware"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            text: "Drivers let your computer use its devices; firmware is the small program built into a "
                + "device. Most of both update with your normal updates."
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
                            objectName: "driverDevice"
                            text: modelData.label + ": " + modelData.state + ". " + (modelData.inUse || "") + "."
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Label {
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    text: "Firmware"
                    font.pixelSize: 24
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }

                Label {
                    objectName: "firmwareResult"
                    Layout.fillWidth: true
                    visible: !!(driversPage.fwResult && driversPage.fwResult.message)
                    text: visible ? driversPage.fwResult.message : ""
                    textFormat: Text.PlainText
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: visible && driversPage.fwResult.ok ? horizonTheme.textStrong : horizonTheme.danger
                    wrapMode: Text.WordWrap
                }

                Card {
                    objectName: "firmwareBusy"
                    visible: firmwareService.checking || firmwareService.busy

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        BusyIndicator { running: parent.visible; implicitWidth: 32; implicitHeight: 32 }
                        Label {
                            Layout.fillWidth: true
                            text: firmwareService.busy ? firmwareService.progress : "Checking your firmware…"
                            font.pixelSize: 17
                            color: horizonTheme.textStrong
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Card {
                    objectName: "firmwareStatus"
                    visible: !firmwareService.checking && !firmwareService.busy && !!driversPage.fw.state

                    Label {
                        objectName: "firmwareTitle"
                        Layout.fillWidth: true
                        text: (driversPage.fw.state === "ok" ? "✓  " : "") + (driversPage.fw.title || "")
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        objectName: "firmwareText"
                        Layout.fillWidth: true
                        text: driversPage.fw.text || ""
                        textFormat: Text.PlainText
                        font.pixelSize: 15
                        color: horizonTheme.muted
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: driversPage.fw.updates || []

                        delegate: Rectangle {
                            required property var modelData
                            required property int index

                            Layout.fillWidth: true
                            implicitHeight: updateColumn.implicitHeight + 28
                            radius: 12
                            color: horizonTheme.pageBackground
                            border.color: horizonTheme.border

                            ColumnLayout {
                                id: updateColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 14
                                spacing: 6

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.label
                                    textFormat: Text.PlainText
                                    font.pixelSize: 17
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                    wrapMode: Text.WordWrap
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "Version " + modelData.from + " → " + modelData.to
                                        + (modelData.summary ? " · " + modelData.summary : "")
                                    textFormat: Text.PlainText
                                    font.pixelSize: 14
                                    color: horizonTheme.secondary
                                    wrapMode: Text.WordWrap
                                }

                                Label {
                                    Layout.fillWidth: true
                                    visible: text.length > 0
                                    text: modelData.notes
                                    textFormat: Text.PlainText
                                    font.pixelSize: 14
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.restart
                                    textFormat: Text.PlainText
                                    font.pixelSize: 14
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }

                                ChipButton {
                                    objectName: "firmwareUpdate_" + index
                                    strong: true
                                    enabled: !firmwareService.busy && !actionRunner.busy
                                    text: "Update this device…"
                                    onClicked: driversPage.updateFirmware(index)
                                }
                            }
                        }
                    }

                    Repeater {
                        model: driversPage.fw.state === "ok" ? (driversPage.fw.devices || []) : []

                        delegate: Label {
                            required property var modelData
                            Layout.fillWidth: true
                            text: modelData.label + ": version " + modelData.version + ", up to date."
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }

                    ChipButton {
                        objectName: "firmwareCheckOnline"
                        visible: driversPage.fw.state !== "no_tool"
                        enabled: !firmwareService.busy && !firmwareService.checking
                        text: "Check online for firmware updates"
                        onClicked: firmwareService.checkOnline()
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: driversPage.fw.state !== "no_tool"
                        text: "Checking online uses the internet: it downloads the latest list from fwupd.org, "
                            + "the Linux firmware service."
                        font.pixelSize: 13
                        color: horizonTheme.muted
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
