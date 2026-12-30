// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Privacy dashboard (Dec 14): one calm page. Facts come from privacy
// (horizon/privacy_service.py), read-only. Changes are only: the existing
// pages' own cards (Tracker Shield, Passwords), and moving a possible password
// file to the Trash (trash_password_file), each with a card.
Page {
    id: privacyPage

    objectName: "privacyPage"

    property var pageStack
    property var st: privacy.status
    signal pageRequested(string page)

    function request(actionId, whatItDoes) {
        if (!whatItDoes || whatItDoes.length === 0)
            return
        var answer = actionRunner.request(actionId)
        if (answer === "busy") {
            notificationManager.show("Another change is running. Please wait for it to finish.", "info")
            return
        }
        if (answer !== "card")
            return
        var info = actionRunner.actionInfo(actionId)
        info.whatItDoes = whatItDoes
        privacyApproval.show(info)
    }

    function stateColor(state) {
        if (state === "good")
            return horizonTheme.good
        if (state === "problem")
            return horizonTheme.danger
        if (state === "suggest")
            return horizonTheme.accentStrong
        return horizonTheme.muted
    }

    Component.onCompleted: { privacy.refresh(); privacy.watch(true) }
    Component.onDestruction: privacy.watch(false)
    onVisibleChanged: {
        privacy.watch(visible)
        if (visible)
            privacy.refresh()
    }

    ApprovalCard {
        id: privacyApproval
        objectName: "privacyApproval"
        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    component Card: Rectangle {
        default property alias content: cardColumn.data

        Layout.fillWidth: true
        implicitHeight: cardColumn.implicitHeight + 40
        radius: 16
        color: horizonTheme.surface
        border.color: horizonTheme.border

        ColumnLayout {
            id: cardColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 20
            spacing: 8
        }
    }

    component Heading: Label {
        Layout.fillWidth: true
        font.pixelSize: 19
        font.weight: Font.DemiBold
        color: horizonTheme.textStrong
        wrapMode: Text.WordWrap
    }

    component Line: Label {
        property string state: ""
        Layout.fillWidth: true
        font.pixelSize: 14
        color: state === "problem" ? horizonTheme.danger : horizonTheme.text
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
    }

    component Note: Label {
        Layout.fillWidth: true
        font.pixelSize: 13
        color: horizonTheme.muted
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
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
                visible: privacyPage.pageStack && privacyPage.pageStack.depth > 2
                onClicked: Navigation.goBack(privacyPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(privacyPage.pageStack)
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Privacy"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        // The calm overall status.
        Rectangle {
            objectName: "privacySummary"
            Layout.fillWidth: true
            implicitHeight: summaryText.implicitHeight + 28
            radius: 14
            color: horizonTheme.surface
            border.color: privacyPage.stateColor((privacyPage.st.summary || {}).state)
            border.width: 2

            Label {
                id: summaryText
                objectName: "privacySummaryText"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.margins: 16
                text: (privacyPage.st.summary || {}).text || "Checking…"
                font.pixelSize: 16
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
                wrapMode: Text.WordWrap
            }
        }

        ScrollView {
            id: privacyScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: privacyScroll.availableWidth
                spacing: 14

                // ---------------- Tracker Shield and encrypted DNS ----------------
                Card {
                    objectName: "privacyShieldCard"
                    Heading { text: "Tracker Shield" }
                    Line {
                        objectName: "privacyShieldText"
                        state: (privacyPage.st.shield || {}).state || ""
                        text: (privacyPage.st.shield || {}).text || ""
                    }
                    Heading { text: "Encrypted DNS"; font.pixelSize: 16 }
                    Line {
                        objectName: "privacyDnsText"
                        text: (privacyPage.st.shield || {}).dns || ""
                    }
                    Button {
                        objectName: "privacyOpenShield"
                        text: "Open Tracker Shield"
                        onClicked: privacyPage.pageRequested("trackerShield")
                    }
                }

                // ---------------- Passwords ----------------
                Card {
                    objectName: "privacyVaultCard"
                    Heading { text: "Passwords" }
                    Line {
                        state: (privacyPage.st.vault || {}).state || ""
                        text: "Passwords: " + ((privacyPage.st.vault || {}).text || "")
                    }
                    Button {
                        objectName: "privacyOpenVault"
                        text: "Open Passwords"
                        onClicked: privacyPage.pageRequested("vault")
                    }
                }

                // ---------------- Camera and microphone ----------------
                Card {
                    id: cameraCard
                    objectName: "privacyCameraCard"
                    property var cm: privacyPage.st.cameraMic || {}

                    Heading { text: "Camera and microphone" }
                    Line {
                        objectName: "privacyDevicesText"
                        text: ((cameraCard.cm.cameras || []).length > 0
                               ? "Camera: " + cameraCard.cm.cameras.join(", ")
                               : "No camera is connected.")
                            + "  " + ((cameraCard.cm.microphones || []).length > 0
                               ? "Microphone: " + cameraCard.cm.microphones.join(", ")
                               : cameraCard.cm.micsKnown === false
                               ? "Couldn't check for a microphone."
                               : "No microphone is connected.")
                    }
                    Line {
                        objectName: "privacyInUseText"
                        font.weight: Font.DemiBold
                        text: {
                            var cm = cameraCard.cm
                            var cam = cm.cameraInUse || [], mic = cm.micInUse || []
                            if (cam.length === 0 && mic.length === 0)
                                return "Nothing is using the camera or microphone right now."
                            var parts = []
                            if (cam.length > 0)
                                parts.push("Camera in use by " + cam.join(", "))
                            if (mic.length > 0)
                                parts.push("Microphone in use by " + mic.join(", "))
                            return parts.join(". ") + "."
                        }
                    }
                    Note {
                        text: "Flatpak apps that can reach a camera: "
                            + ((cameraCard.cm.cameraApps || []).join(", ") || "none")
                            + ".\nFlatpak apps that can use sound, including the microphone: "
                            + ((cameraCard.cm.micApps || []).join(", ") || "none")
                            + ".\n" + (cameraCard.cm.otherApps || "")
                    }
                }

                // ---------------- Possible password files (names only) ----------------
                Card {
                    objectName: "privacyFilesCard"
                    visible: (privacyPage.st.passwordFiles || []).length > 0

                    Heading { text: "Possible password files" }
                    Note {
                        text: "These names suggest passwords or a password export. Everstead hasn't "
                            + "opened them. Files like these can be read by anyone using this PC: "
                            + "copy any passwords into Passwords, then move the file to the Trash "
                            + "and empty the Trash."
                    }

                    Repeater {
                        model: privacyPage.st.passwordFiles || []

                        delegate: RowLayout {
                            id: fileRow
                            required property var modelData
                            objectName: "privacyFile_" + modelData.name
                            Layout.fillWidth: true
                            spacing: 10

                            Label {
                                Layout.fillWidth: true
                                text: fileRow.modelData.name + "  (in " + fileRow.modelData.folder + ")"
                                    + (fileRow.modelData.fine ? "  You marked this as fine." : "")
                                font.pixelSize: 14
                                color: fileRow.modelData.fine ? horizonTheme.muted : horizonTheme.text
                                wrapMode: Text.WrapAnywhere
                                textFormat: Text.PlainText
                            }

                            Button {
                                text: "Open Passwords"
                                flat: true
                                visible: !fileRow.modelData.fine
                                onClicked: privacyPage.pageRequested("vault")
                            }

                            Button {
                                text: "Move to Trash…"
                                enabled: !actionRunner.busy
                                onClicked: privacyPage.request("trash_password_file",
                                    privacy.prepareTrash(fileRow.modelData.path))
                            }

                            Button {
                                flat: true
                                text: fileRow.modelData.fine ? "Show as a suggestion" : "Mark as fine"
                                onClicked: privacy.markFileFine(fileRow.modelData.path, !fileRow.modelData.fine)
                            }
                        }
                    }
                }

                // ---------------- Flatpak apps ----------------
                Card {
                    objectName: "privacyAppsCard"
                    Heading { text: "What your apps can reach" }
                    Note {
                        text: "Only file and device access is shown. Using the internet, sound and "
                            + "the screen is normal for apps and isn't listed."
                    }

                    Repeater {
                        model: (privacyPage.st.apps || []).filter(function(app) {
                            return app.flags.length > 0
                        })

                        delegate: ColumnLayout {
                            id: appBlock
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 4

                            Label {
                                Layout.topMargin: 8
                                text: modelData.name
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                            }

                            Repeater {
                                model: modelData.flags

                                delegate: RowLayout {
                                    id: flagRow
                                    required property var modelData
                                    property var app: appBlock.modelData
                                    objectName: "privacyFlag_" + (app ? app.id : "") + "_" + modelData.key
                                    Layout.fillWidth: true
                                    spacing: 10

                                    Label {
                                        Layout.fillWidth: true
                                        text: flagRow.modelData.text + "."
                                            + (flagRow.modelData.normal ? "  " + flagRow.modelData.normalText
                                               : flagRow.modelData.fine ? "  You marked this as fine." : "")
                                        font.pixelSize: 14
                                        color: flagRow.modelData.normal || flagRow.modelData.fine
                                            ? horizonTheme.muted : horizonTheme.text
                                        wrapMode: Text.WordWrap
                                    }

                                    Button {
                                        visible: !flagRow.modelData.normal
                                        flat: true
                                        text: flagRow.modelData.fine ? "Show as a suggestion" : "Mark as fine"
                                        onClicked: privacy.markFine(flagRow.app.id, flagRow.modelData.key,
                                                                    !flagRow.modelData.fine)
                                    }
                                }
                            }
                        }
                    }
                }

                // ---------------- What Everstead itself can see (0.6.49) ----------------
                Card {
                    objectName: "privacySelfCard"
                    Heading { text: "What Everstead itself can see" }
                    Line { objectName: "privacySelfIntro"; text: (privacy.selfView || {}).intro || "" }
                    Heading { text: "What it reads, and why"; font.pixelSize: 16 }
                    Repeater {
                        model: (privacy.selfView || {}).reads || []
                        delegate: Line {
                            required property var modelData
                            text: "\u2022 " + modelData.title + ": " + modelData.text
                        }
                    }
                    Note { text: (privacy.selfView || {}).stays || "" }
                    Heading { text: "What uses the internet (only when you click it)"; font.pixelSize: 16 }
                    Repeater {
                        model: (privacy.selfView || {}).internet || []
                        delegate: Line {
                            required property var modelData
                            objectName: "privacySelfInternet"
                            text: "\u2022 " + modelData
                        }
                    }
                }
            }
        }
    }
}
