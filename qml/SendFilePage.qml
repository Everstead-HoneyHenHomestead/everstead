// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Send a big file (Dec 26, 0.6.20). Everstead doesn't send files
// itself: it points to free apps that do (LocalSend, Warp, the system's phone
// link). Installed ones open through applicationLauncher; "Get…" opens Install
// apps on that app's page, with the usual approval card.
Page {
    id: sendPage

    objectName: "sendFilePage"

    property var pageStack
    // Filled by sendFileService.statusReady (checked off the GUI thread). Until
    // then the buttons wait, so they never say "Get…" for an installed app.
    property var st: ({ checked: false, localsend: {}, warp: {}, phoneLink: {}, firewall: false })
    property string where: ""            // "near" or "far"
    // When the page appeared. The second click of a double click on Home's
    // button would land on "Here, on the same Wi-Fi" (0.6.24 retest), so the
    // two choices ignore clicks for a moment after the page opens.
    property double shownAt: 0
    readonly property int settleMs: 700

    function choose(place) {
        if (Date.now() - shownAt < settleMs)
            return
        where = place
    }

    signal softwareRequested(string search, string appId)

    function refresh() {
        sendFileService.refresh()
    }

    function openApp(entry) {
        var problem = sendFileService.open(entry.key || "")
        if (problem)
            notificationManager.show(problem, "error")
    }

    function getApp(entry) {
        softwareRequested(entry.search, entry.installId)
    }

    Connections {
        target: sendFileService
        function onStatusReady(result) { sendPage.st = result }
    }

    // Look again when the page is shown (coming back from Install apps) and
    // when the window comes back into focus (an app installed elsewhere).
    Component.onCompleted: { shownAt = Date.now(); refresh() }
    StackView.onActivated: { shownAt = Date.now(); refresh() }

    Connections {
        target: Qt.application
        function onStateChanged() {
            if (Qt.application.state === Qt.ApplicationActive && sendPage.StackView.status === StackView.Active)
                sendPage.refresh()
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

    component Body: Label {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        font.pixelSize: 15
        color: horizonTheme.muted
        wrapMode: Text.WordWrap
    }

    component Heading: Label {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        font.pixelSize: 20
        font.weight: Font.DemiBold
        color: horizonTheme.textStrong
        wrapMode: Text.WordWrap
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
                visible: sendPage.pageStack && sendPage.pageStack.depth > 2
                onClicked: Navigation.goBack(sendPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(sendPage.pageStack)
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Send a big file"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            text: "Too big for email? Free apps can send files of any size, with no account. "
                + "Everstead helps you pick one and install it."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        ScrollView {
            id: sendScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: sendScroll.availableWidth
                spacing: 16

                Card {
                    Heading { text: "Where is the other person, or device?" }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 8

                        ChipButton {
                            objectName: "sendNear"
                            text: "Here, on the same Wi-Fi"
                            strong: sendPage.where === "near"
                            onClicked: sendPage.choose("near")
                        }

                        ChipButton {
                            objectName: "sendFar"
                            text: "Somewhere else"
                            strong: sendPage.where === "far"
                            onClicked: sendPage.choose("far")
                        }
                    }
                }

                // --- Same Wi-Fi: LocalSend, plus the phone link if there is one.
                Card {
                    objectName: "sendNearCard"
                    visible: sendPage.where === "near"

                    Heading { text: "LocalSend" }

                    Body {
                        text: "Sends files to phones and computers in your home, including Windows, Mac, Android "
                            + "and iPhone. Files stay on your home network: no internet and no account."
                    }

                    Body {
                        text: "Both devices need to be on the same Wi-Fi, with LocalSend open. Install it on the "
                            + "other device too, from its app store or localsend.org."
                    }

                    Body {
                        objectName: "sendFirewall"
                        visible: sendPage.st.firewall === true
                        color: horizonTheme.danger
                        text: "Your firewall is switched on, which can stop LocalSend finding other devices. "
                            + "Everstead doesn't change firewall settings. If devices don't appear, ask the person "
                            + "who looks after this computer to allow LocalSend."
                    }

                    // Only while a VPN is on (read only; the 0.6.21 retest: a VPN's
                    // kill switch hid the phone from Zorin Connect).
                    Body {
                        objectName: "sendVpn"
                        visible: sendPage.st.vpn === true
                        color: horizonTheme.danger
                        text: "A VPN is on. A VPN, or its kill switch, can stop devices on your Wi-Fi finding each "
                            + "other. If they don't appear, allow local network access (sometimes called \"LAN "
                            + "access\") in your VPN's settings. Everstead doesn't change VPN settings."
                    }

                    ChipButton {
                        objectName: "sendLocalSend"
                        strong: true
                        visible: sendPage.st.checked === true
                        text: sendPage.st.localsend.installed ? "Open LocalSend" : "Get LocalSend…"
                        onClicked: sendPage.st.localsend.installed ? sendPage.openApp(sendPage.st.localsend)
                                                                   : sendPage.getApp(sendPage.st.localsend)
                    }

                    // LocalSend can start with no window on some PCs (0.6.22 retest), so
                    // name the other ways. The phone link's own name on other systems.
                    Body {
                        objectName: "sendLocalSendFallback"
                        visible: sendPage.st.checked === true
                        text: sendPage.st.phoneLink.name
                              ? "If LocalSend doesn't open, try " + sendPage.st.phoneLink.name
                                + " (for your phone) or Warp instead."
                              : "If LocalSend doesn't open, try Warp instead."
                    }

                    // The phone link is shown whenever it's installed. Not paired
                    // yet: the button opens its settings, where phones are paired.
                    Body {
                        objectName: "sendPhoneText"
                        visible: !!sendPage.st.phoneLink.name
                        Layout.topMargin: 8
                        text: {
                            var name = sendPage.st.phoneLink.name || ""
                            if (sendPage.st.phoneLink.paired === "no")
                                return "Sending to your own phone? " + name + " can do it, once your phone is paired "
                                    + "with this computer: install its app on your phone, then pair them in " + name
                                    + "'s settings."
                            if (sendPage.st.phoneLink.paired === "yes")
                                return "Sending to your own phone? Your phone is paired with " + name
                                    + ", so you can send files with that instead."
                            return "Sending to your own phone? If it's paired with " + name
                                + ", you can send files with that instead."
                        }
                    }

                    ChipButton {
                        objectName: "sendPhoneLink"
                        visible: !!sendPage.st.phoneLink.name
                        text: sendPage.st.phoneLink.paired === "no" ? "Pair your phone first"
                                                                    : "Open " + (sendPage.st.phoneLink.name || "")
                        onClicked: sendPage.openApp(sendPage.st.phoneLink)
                    }
                }

                // --- Anywhere: Warp, by code phrase.
                Card {
                    objectName: "sendFarCard"
                    visible: sendPage.where === "far"

                    Heading { text: "Warp" }

                    Body {
                        text: "Sends a file with a short code, like “7-crossover-clockwork”, that you read out or "
                            + "text to the other person. They type it to receive the file. It's encrypted all the "
                            + "way, with no account."
                    }

                    Body {
                        objectName: "sendWarpInternet"
                        text: "This uses the internet. Free servers run by the magic-wormhole project help the two "
                            + "computers find each other; they can't read your file."
                    }

                    Body {
                        objectName: "sendWarpRestart"
                        font.weight: Font.DemiBold
                        text: "If the transfer is interrupted, it starts again from the beginning. Keep both "
                            + "computers awake until it finishes."
                    }

                    Body {
                        text: "The other person needs Warp too (Linux), or another app that uses magic-wormhole: "
                            + "for example the wormhole program on Windows or Mac."
                    }

                    ChipButton {
                        objectName: "sendWarp"
                        strong: true
                        visible: sendPage.st.checked === true
                        text: sendPage.st.warp.installed ? "Open Warp" : "Get Warp…"
                        onClicked: sendPage.st.warp.installed ? sendPage.openApp(sendPage.st.warp)
                                                              : sendPage.getApp(sendPage.st.warp)
                    }

                    Body {
                        Layout.topMargin: 8
                        text: "Already use Google Drive, OneDrive or Dropbox? You can also upload the file there "
                            + "in your web browser and send the link."
                    }
                }
            }
        }
    }
}
