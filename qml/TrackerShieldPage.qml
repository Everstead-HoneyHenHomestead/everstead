// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Tracker Shield: one switch for ad and tracker blocking in apps and browsers.
// Status comes from trackerShield (horizon/tracker_shield_service.py); every
// change is a registered action with an approval card (actionRunner).
Page {
    id: shieldPage

    objectName: "trackerShieldPage"

    property var pageStack
    property var st: trackerShield.status
    property bool on: st.on === true
    property bool vpnAnswers: on && (st.vpnLinks || []).length > 0
    property bool ready: st.ours === true
    property var result: actionRunner.lastResult
    readonly property var shieldActions: [
        "turn_on_tracker_shield", "turn_off_tracker_shield", "remove_tracker_shield",
        "update_tracker_blocklist",
        "shield_use_quad9", "shield_use_mullvad", "shield_use_adguard"
    ]
    property bool ours: result && shieldActions.indexOf(result.actionId) >= 0

    function request(actionId, whatItDoes) {
        if (actionRunner.request(actionId) !== "card")
            return
        var info = actionRunner.actionInfo(actionId)
        if (whatItDoes)
            info.whatItDoes = whatItDoes
        shieldApproval.show(info)
    }

    function chooseProvider(id) {
        if (id === st.provider)
            return
        if (ready)
            request("shield_use_" + id)
        else
            trackerShield.chooseProvider(id)
    }

    Component.onCompleted: trackerShield.refresh()

    onVisibleChanged: {
        if (visible)
            trackerShield.refresh()
    }

    ApprovalCard {
        id: shieldApproval
        objectName: "shieldApproval"
        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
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
            spacing: 12
        }
    }

    component Heading: Label {
        Layout.fillWidth: true
        font.pixelSize: 21
        font.weight: Font.DemiBold
        color: horizonTheme.textStrong
        wrapMode: Text.WordWrap
    }

    component Body: Label {
        Layout.fillWidth: true
        font.pixelSize: 15
        color: horizonTheme.text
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
                visible: shieldPage.pageStack && shieldPage.pageStack.depth > 2
                onClicked: Navigation.goBack(shieldPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(shieldPage.pageStack)
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Tracker Shield"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            objectName: "shieldSubtitle"
            Layout.fillWidth: true
            // While a VPN answers lookups too, some ads get through: don't claim they're
            // all blocked (Dec 31; the VPN note below explains).
            text: shieldPage.vpnAnswers
                ? "Blocks ads and trackers in the lookups it answers, before they load."
                : "Blocks ads and trackers in your apps and browsers, before they load."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        ScrollView {
            id: shieldScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: shieldScroll.availableWidth
                spacing: 16

                // ---------------- Everstead turned it off by itself ----------------
                Rectangle {
                    objectName: "shieldFallbackBanner"
                    Layout.fillWidth: true
                    visible: (shieldPage.st.fellBack || "").length > 0 && !shieldPage.on
                    implicitHeight: fallbackColumn.implicitHeight + 28
                    radius: 12
                    color: horizonTheme.surface
                    border.color: horizonTheme.warning

                    ColumnLayout {
                        id: fallbackColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8

                        Body { text: shieldPage.st.fellBackText || trackerShield.fallbackText }

                        RowLayout {
                            spacing: 8
                            ChipButton {
                                text: "Turn it back on…"
                                enabled: !actionRunner.busy
                                onClicked: shieldPage.request("turn_on_tracker_shield")
                            }
                            ChipButton {
                                text: "OK"
                                onClicked: trackerShield.dismissFallback()
                            }
                        }
                    }
                }

                // ---------------- Monthly blocklist reminder ----------------
                Rectangle {
                    objectName: "shieldReminder"
                    Layout.fillWidth: true
                    visible: shieldPage.st.reminder === true
                    implicitHeight: reminderColumn.implicitHeight + 28
                    radius: 12
                    color: horizonTheme.surface
                    border.color: horizonTheme.accent

                    ColumnLayout {
                        id: reminderColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8

                        Body { text: trackerShield.reminderText }

                        RowLayout {
                            spacing: 8
                            ChipButton {
                                objectName: "reminderUpdateButton"
                                text: "Update now…"
                                enabled: !actionRunner.busy
                                onClicked: shieldPage.request("update_tracker_blocklist")
                            }
                            ChipButton {
                                objectName: "reminderLaterButton"
                                text: "Not now"
                                onClicked: trackerShield.snoozeReminder()
                            }
                        }
                    }
                }

                // ---------------- The switch ----------------
                Card {
                    id: shieldCard
                    objectName: "shieldCard"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 16

                        Heading {
                            objectName: "shieldState"
                            text: shieldPage.on ? "Tracker Shield is on" : "Tracker Shield is off"
                        }

                        Switch {
                            id: shieldSwitch
                            objectName: "shieldSwitch"
                            checked: shieldPage.on
                            enabled: !actionRunner.busy && shieldPage.st.foreign !== true
                            onToggled: {
                                // The switch follows the real state, not the click.
                                checked = Qt.binding(function() { return shieldPage.on })
                                shieldPage.request(shieldPage.on ? "turn_off_tracker_shield"
                                                                 : "turn_on_tracker_shield")
                            }
                        }
                    }

                    Note {
                        visible: !shieldPage.on && shieldPage.st.foreign !== true
                        text: "Turn it on to block ads and trackers in your apps and browsers. Everstead installs a "
                            + "small blocker the first time and downloads a list of "
                            + "known ad and tracker sites. Turn it off at any time: your PC's DNS goes back "
                            + "to exactly how it was."
                    }

                    // A browser's own secure DNS skips the shield (Dec 30: the page said
                    // "every app and browser"). This version never changes browser settings.
                    Note {
                        objectName: "shieldBrowserNote"
                        visible: shieldPage.on
                        text: "A browser with its own \u201csecure DNS\u201d turned on looks up websites by itself "
                            + "and goes around the shield. Help \u2192 Tracker Shield shows how to check a "
                            + "browser, step by step, and how to turn its secure DNS off."
                    }

                    Note {
                        objectName: "shieldForeign"
                        visible: shieldPage.st.foreign === true
                        color: horizonTheme.danger
                        text: trackerShield.foreignText
                    }

                    Note {
                        visible: shieldPage.on && shieldPage.st.running === false
                        color: horizonTheme.danger
                        text: "The blocker isn't running right now. If websites stop loading, Everstead "
                            + "turns the shield off by itself."
                    }

                    Note {
                        objectName: "shieldVpnNote"
                        visible: shieldPage.vpnAnswers
                        color: horizonTheme.warning
                        text: trackerShield.vpnNote
                    }

                    Label {
                        objectName: "shieldResult"
                        Layout.fillWidth: true
                        visible: shieldPage.ours && text.length > 0
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                        color: shieldPage.ours && shieldPage.result.status === "done"
                               ? horizonTheme.text : horizonTheme.danger
                        text: shieldPage.ours ? shieldPage.result.message : ""
                    }

                    Note {
                        visible: actionRunner.busy && shieldPage.shieldActions.indexOf(actionRunner.currentActionId) >= 0
                        text: actionRunner.progress
                    }
                }

                // ---------------- Provider ----------------
                Card {
                    objectName: "providerCard"

                    Heading { text: "Where other lookups go" }
                    Note {
                        text: "Lookups that aren't blocked go encrypted to one of these providers. "
                            + "They're free and need no account."
                    }

                    Repeater {
                        model: trackerShield.providers

                        RadioButton {
                            required property var modelData
                            Layout.fillWidth: true
                            checked: shieldPage.st.provider === modelData.id
                            enabled: !actionRunner.busy
                            text: modelData.name + "  —  " + modelData.detail
                            font.pixelSize: 14
                            onClicked: {
                                checked = Qt.binding(function() { return shieldPage.st.provider === modelData.id })
                                shieldPage.chooseProvider(modelData.id)
                            }
                        }
                    }
                }

                // ---------------- More ----------------
                Card {
                    objectName: "shieldMoreCard"
                    visible: shieldPage.ready

                    Heading { text: "More" }
                    Note {
                        text: "The blocklist is " + trackerShield.blocklistName
                            + (shieldPage.st.blocklistSize > 0
                               ? ", with " + shieldPage.st.blocklistSize.toLocaleString(Qt.locale(), "f", 0) + " sites."
                               : ".")
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 8

                        ChipButton {
                            objectName: "updateBlocklistButton"
                            visible: shieldPage.on
                            enabled: !actionRunner.busy
                            text: "Update the blocklist…"
                            onClicked: shieldPage.request("update_tracker_blocklist")
                        }
                        ChipButton {
                            objectName: "removeShieldButton"
                            enabled: !actionRunner.busy
                            text: "Remove Tracker Shield completely…"
                            onClicked: shieldPage.request("remove_tracker_shield")
                        }
                    }
                }
            }
        }
    }
}
