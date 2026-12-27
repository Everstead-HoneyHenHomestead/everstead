// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Fix my printer (Dec 26, 0.6.17). The check and the fixes are in
// printerService (horizon/printer_service.py); every fix shows an approval
// card first. Starting a stopped print service is a registered admin action
// (actionRunner, "start_print_service").
Page {
    id: printerPage

    objectName: "printerFixPage"

    property var pageStack
    property string lastResult: ""
    property bool lastOk: true

    Component.onCompleted: printerService.check()

    function fix(index, finding) {
        if (finding.fix === "test_page") {
            var sent = printerService.printTestPage(index)
            notificationManager.show(sent, sent.indexOf("Test page sent") === 0 ? "success" : "error")
            return
        }
        if (finding.fix === "start_service") {
            if (actionRunner.request("start_print_service") === "card")
                printerApproval.show(actionRunner.actionInfo("start_print_service"))
            return
        }
        var info = printerService.prepareFix(index)
        if (info && info.id)
            printerApproval.show(info)
    }

    function openPrinters() {
        var result = applicationLauncher.openSettingsPanel("printers")
        notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
    }

    Connections {
        target: printerService
        function onFixFinished(result) {
            printerPage.lastOk = result.ok
            printerPage.lastResult = result.message
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }
    }

    Connections {
        target: actionRunner
        function onActionFinished(result) {
            if (result && result.actionId === "start_print_service") {
                printerPage.lastOk = result.status === "done"
                printerPage.lastResult = result.message || ""
                printerService.check()
            }
        }
    }

    ApprovalCard {
        id: printerApproval
        objectName: "printerApproval"
        onApproved: function(actionId) {
            if (actionId === "start_print_service")
                actionRunner.approve(actionId)
            else
                printerService.approveFix(actionId)
        }
        onCancelled: function(actionId) {
            if (actionId === "start_print_service")
                actionRunner.cancel(actionId)
            else
                printerService.cancelFix(actionId)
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
                visible: printerPage.pageStack && printerPage.pageStack.depth > 2
                onClicked: Navigation.goBack(printerPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(printerPage.pageStack)
            }

            Button {
                objectName: "printerCheckAgain"
                text: "Check again"
                font.pixelSize: 15
                enabled: !printerService.checking && !printerService.fixing
                onClicked: {
                    printerPage.lastResult = ""
                    printerService.check()
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Fix my printer"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            text: "Everstead checks your print service, your printers and their print jobs, and fixes the "
                + "usual problems. Nothing changes until you approve it."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        ScrollView {
            id: printerScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: printerScroll.availableWidth
                spacing: 16

                Card {
                    objectName: "printerChecking"
                    visible: printerService.checking || printerService.fixing

                    RowLayout {
                        spacing: 12
                        BusyIndicator { running: parent.visible; implicitWidth: 32; implicitHeight: 32 }
                        Label {
                            text: printerService.fixing ? "Fixing your printer…" : "Checking your printer…"
                            font.pixelSize: 17
                            color: horizonTheme.textStrong
                        }
                    }
                }

                Label {
                    objectName: "printerLastResult"
                    Layout.fillWidth: true
                    visible: printerPage.lastResult.length > 0 && !printerService.fixing
                    text: printerPage.lastResult
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: printerPage.lastOk ? horizonTheme.textStrong : horizonTheme.danger
                    wrapMode: Text.WordWrap
                }

                Repeater {
                    model: printerService.checking ? [] : printerService.findings

                    delegate: Card {
                        required property var modelData
                        required property int index

                        objectName: "printerFinding_" + modelData.id

                        Label {
                            Layout.fillWidth: true
                            text: (modelData.severity === "ok" ? "✓  " : "") + modelData.title
                            font.pixelSize: 20
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            Layout.fillWidth: true
                            text: modelData.text
                            textFormat: Text.PlainText
                            font.pixelSize: 15
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: modelData.fix.length > 0 || modelData.settings

                            // A printer driver package: the usual install card (PackageKit).
                            ToolInstallButton {
                                objectName: "printerInstallDriver"
                                visible: modelData.fix === "install_driver"
                                packageName: modelData.fix === "install_driver" ? modelData.package : ""
                                idleText: modelData.fixLabel + "…"
                                onInstalled: {
                                    printerService.check()
                                    printerPage.openPrinters()
                                }
                            }

                            ChipButton {
                                objectName: "printerFix_" + modelData.fix
                                visible: modelData.fix.length > 0 && modelData.fix !== "install_driver"
                                enabled: !printerService.fixing && !actionRunner.busy
                                strong: modelData.severity === "problem"
                                text: modelData.fixLabel + (modelData.fix === "test_page" ? "" : "…")
                                onClicked: printerPage.fix(index, modelData)
                            }

                            ChipButton {
                                visible: modelData.settings
                                text: "Open Printers settings"
                                onClicked: printerPage.openPrinters()
                            }
                        }
                    }
                }

                Card {
                    objectName: "printerList"
                    visible: !printerService.checking && printerService.printers.length > 0

                    Label {
                        text: "Your printers"
                        font.pixelSize: 18
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    Repeater {
                        model: printerService.printers

                        delegate: Label {
                            required property var modelData
                            Layout.fillWidth: true
                            text: modelData.label + (modelData.main ? " (main printer)" : "") + ": "
                                + modelData.state + (modelData.how ? ". " + modelData.how + "." : ".")
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }

                    ChipButton {
                        text: "Open Printers settings"
                        onClicked: printerPage.openPrinters()
                    }
                }
            }
        }
    }
}
