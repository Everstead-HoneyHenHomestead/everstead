// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The card shown instead of running a Windows program (.exe, .msi), from
// anywhere in Everstead: a Linux app instead (when the program is on the
// list), Run it with Bottles (its own separate space), Open with Steam (added
// as a non-Steam game, after the approval card, only while Steam is closed),
// or Cancel. The card comes from windowsPrograms.cardReady; nothing here runs
// the program.
HorizonDialog {
    id: card

    objectName: "windowsProgramCard"

    property var info: ({})
    property bool showDetails: false
    property string resultText: ""
    property bool resultOk: true
    // An app id waiting for softwareService.detailsReady.
    property string pendingId: ""
    property string pendingName: ""
    // "Open with Steam": the card's Steam part (updated by Try again), the
    // approval token, and the result.
    property var steamPart: ({})
    property bool steamChecking: false
    property string steamToken: ""
    property string steamResult: ""
    property bool steamOk: true

    signal appDetailsRequested(string appId)
    signal installSearchRequested(string text)
    signal pageRequested(string page)

    function show(anInfo) {
        info = anInfo || ({})
        showDetails = false
        resultText = ""
        pendingId = ""
        steamPart = info.steam || ({})
        steamChecking = false
        steamToken = ""
        steamResult = ""
        open()
    }

    // Open an app's details page in Install apps (found in the catalogs on
    // this computer; no internet). If it isn't there, search for it.
    function openApp(appId, name) {
        pendingId = appId
        pendingName = name
        softwareService.findInstalled(appId, name)
    }

    readonly property var match: info.match || null
    readonly property var bottles: info.bottles || ({})

    width: Math.min(600, (Overlay.overlay ? Overlay.overlay.width : 600) - 40)
    title: info.ok === false ? "Everstead couldn't look at this file" : (info.title || "")

    Connections {
        target: softwareService

        function onDetailsReady(result) {
            if (!card.pendingId || result.desktopId !== card.pendingId)
                return
            var name = card.pendingName
            card.pendingId = ""
            card.close()
            if (result.ok)
                card.appDetailsRequested(result.id)
            else
                card.installSearchRequested(name)
        }
    }

    // Section numbers: the Linux app (if any), Bottles, then Steam.
    readonly property int bottlesNumber: card.match !== null || (card.info.search || "").length > 0 ? 2 : 1

    function openSteam() {
        var result = applicationLauncher.openSteam(card.steamPart.kind || "")
        notificationManager.show(result, result.indexOf("Launch request sent:") === 0 ? "success" : "error")
    }

    function askSteam() {
        steamChecking = true
        steamResult = ""
        windowsPrograms.prepareSteam(card.info.path)
    }

    Connections {
        target: windowsPrograms

        function onSteamReady(answer) {
            if (answer.path !== card.info.path || !card.steamChecking)
                return
            card.steamChecking = false
            if (answer.steam)
                card.steamPart = answer.steam
            if (answer.token) {
                card.steamToken = answer.token
                steamApproval.show(answer)
            } else if (!answer.steam) {
                card.steamOk = false
                card.steamResult = answer.problem || "Everstead couldn't check Steam. Nothing was changed."
            }
        }

        function onSteamFinished(result) {
            if (result.path !== card.info.path)
                return
            card.steamOk = result.ok
            card.steamResult = result.message
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }

        function onBottlesFinished(result) {
            if (result.path !== card.info.path)
                return
            card.resultOk = result.ok
            card.resultText = result.message
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }
    }

    Flickable {
        id: scroller

        Layout.fillWidth: true
        Layout.preferredHeight: Math.min(contentHeight,
            (Overlay.overlay ? Overlay.overlay.height : 700) - 200)
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: scroller.contentHeight > scroller.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }

        ColumnLayout {
            id: column

            width: scroller.width - 12
            spacing: 12

            Label {
                Layout.fillWidth: true
                visible: card.info.ok === false
                text: card.info.message || ""
                wrapMode: Text.Wrap
                color: horizonTheme.text
                font.pixelSize: 15
            }

            Label {
                objectName: "windowsIntro"
                Layout.fillWidth: true
                visible: card.info.ok === true
                text: (card.info.intro || "") + (card.info.about ? "\n" + card.info.about : "")
                wrapMode: Text.Wrap
                color: horizonTheme.text
                font.pixelSize: 15
            }

            // Where it came from, and the plain caution.
            Rectangle {
                Layout.fillWidth: true
                visible: card.info.ok === true
                implicitHeight: originColumn.implicitHeight + 18
                radius: 10
                color: horizonTheme.subtle
                border.color: horizonTheme.border

                ColumnLayout {
                    id: originColumn

                    anchors.fill: parent
                    anchors.margins: 9
                    anchors.leftMargin: 12
                    spacing: 3

                    Label {
                        objectName: "windowsOrigin"
                        Layout.fillWidth: true
                        visible: (card.info.origin || "").length > 0
                        text: card.info.origin || ""
                        wrapMode: Text.Wrap
                        color: horizonTheme.textStrong
                        font.pixelSize: 14
                    }
                    Label {
                        objectName: "windowsCaution"
                        Layout.fillWidth: true
                        text: "⚠  " + (card.info.caution || "")
                        wrapMode: Text.Wrap
                        color: horizonTheme.text
                        font.pixelSize: 14
                    }
                }
            }

            // 1. A Linux app instead (or the same app for Linux, or Everstead itself).
            ColumnLayout {
                objectName: "windowsAlternatives"
                Layout.fillWidth: true
                visible: card.match !== null
                spacing: 6

                Label {
                    Layout.fillWidth: true
                    text: "1.  " + (card.match ? card.match.heading : "")
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.Wrap
                }
                Label {
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    text: card.match ? card.match.reason : ""
                    wrapMode: Text.Wrap
                    color: horizonTheme.text
                    font.pixelSize: 14
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    spacing: 8

                    ChipButton {
                        visible: card.match !== null && (card.match.page || "").length > 0
                        text: card.match && card.match.page === "applications" ? "Open Applications"
                            : "Open Health"
                        onClicked: {
                            card.close()
                            card.pageRequested(card.match.page)
                        }
                    }

                    Repeater {
                        model: card.match ? card.match.alternatives : []

                        delegate: ChipButton {
                            required property var modelData
                            objectName: "alternativeButton"
                            text: (card.pendingId === modelData.id ? "Looking it up…" : modelData.name + " ›")
                            enabled: card.pendingId.length === 0
                            Accessible.description: modelData.sameFiles
                                ? "Opens the same files. Shows it in Install apps." : "Shows it in Install apps."
                            onClicked: card.openApp(modelData.id, modelData.name)
                        }
                    }
                }
                Label {
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    visible: card.match !== null && card.match.alternatives.some(function(a) { return a.sameFiles })
                    text: "Opens the same kind of files."
                    color: horizonTheme.secondary
                    font.pixelSize: 13
                }
            }

            // Not on the list, but it has a name: look for it in Install apps.
            ColumnLayout {
                Layout.fillWidth: true
                visible: card.info.ok === true && card.match === null && (card.info.search || "").length > 0
                spacing: 6

                Label {
                    Layout.fillWidth: true
                    text: "1.  Look for a Linux version"
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }
                ChipButton {
                    Layout.leftMargin: 24
                    text: "Search Install apps for “" + (card.info.search || "") + "”"
                    onClicked: {
                        card.close()
                        card.installSearchRequested(card.info.search)
                    }
                }
            }

            // 2. Run it with Bottles.
            ColumnLayout {
                objectName: "windowsBottles"
                Layout.fillWidth: true
                visible: card.info.ok === true
                spacing: 6

                Label {
                    Layout.fillWidth: true
                    text: card.bottlesNumber + ".  Run it with Bottles"
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }
                Label {
                    objectName: "bottlesText"
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    text: card.bottles.text || ""
                    wrapMode: Text.Wrap
                    color: horizonTheme.text
                    font.pixelSize: 14
                }
                ChipButton {
                    objectName: "installBottlesButton"
                    Layout.leftMargin: 24
                    visible: card.bottles.state === "missing"
                    text: card.pendingId === "com.usebottles.bottles" ? "Looking it up…" : "Install Bottles…"
                    enabled: card.pendingId.length === 0
                    onClicked: card.openApp("com.usebottles.bottles", "Bottles")
                }
                ChipButton {
                    objectName: "runBottlesButton"
                    Layout.leftMargin: 24
                    visible: card.bottles.state === "ready" && card.resultText.length === 0
                    enabled: !windowsPrograms.busy
                    text: windowsPrograms.busy ? "Please wait…"
                        : card.bottles.needsCopy ? "Copy it and run it with Bottles" : "Run it with Bottles"
                    onClicked: windowsPrograms.runWithBottles(card.info.path, card.bottles.bottleName,
                                                              card.bottles.needsCopy === true)
                }
                RowLayout {
                    Layout.leftMargin: 24
                    Layout.fillWidth: true
                    visible: windowsPrograms.busy
                    spacing: 10

                    BusyIndicator { running: windowsPrograms.busy; Layout.preferredWidth: 28; Layout.preferredHeight: 28 }
                    Label {
                        objectName: "bottlesProgress"
                        Layout.fillWidth: true
                        text: windowsPrograms.progress
                        wrapMode: Text.Wrap
                        color: horizonTheme.text
                        font.pixelSize: 14
                    }
                }
                Label {
                    objectName: "bottlesResult"
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    visible: card.resultText.length > 0
                    text: (card.resultOk ? "✓  " : "⚠  ") + card.resultText
                    wrapMode: Text.Wrap
                    color: card.resultOk ? horizonTheme.good : horizonTheme.warning
                    font.pixelSize: 14
                }
            }

            // 3. Open with Steam (only when Steam is installed).
            ColumnLayout {
                objectName: "windowsSteam"
                Layout.fillWidth: true
                visible: card.info.ok === true && (card.steamPart.state || "none") !== "none"
                spacing: 6

                Label {
                    Layout.fillWidth: true
                    text: (card.bottlesNumber + 1) + ".  Open with Steam"
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }
                Label {
                    objectName: "steamText"
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    visible: !(card.steamOk && card.steamResult.length > 0)
                    text: card.steamPart.text || ""
                    wrapMode: Text.Wrap
                    color: horizonTheme.text
                    font.pixelSize: 14
                }
                Label {
                    objectName: "steamSteps"
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    visible: card.steamPart.state === "explain"
                    text: (card.steamPart.steps || []).map(function(step, i) { return (i + 1) + ".  " + step }).join("\n")
                        + "\n\n" + (card.steamPart.tip || "")
                    wrapMode: Text.Wrap
                    color: horizonTheme.text
                    font.pixelSize: 14
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    spacing: 8

                    ChipButton {
                        objectName: "addToSteamButton"
                        visible: card.steamPart.state === "ready" && !(card.steamOk && card.steamResult.length > 0)
                        enabled: !card.steamChecking && !windowsPrograms.busy
                        text: card.steamChecking ? "Checking…" : "Add to Steam…"
                        onClicked: card.askSteam()
                    }
                    ChipButton {
                        objectName: "steamRetryButton"
                        visible: card.steamPart.state === "explain" && card.steamPart.canRetry === true
                        enabled: !card.steamChecking
                        text: card.steamChecking ? "Checking…" : "Try again"
                        onClicked: card.askSteam()
                    }
                    ChipButton {
                        objectName: "openSteamButton"
                        visible: card.steamPart.state === "explain" || card.steamPart.state === "added"
                            || (card.steamOk && card.steamResult.length > 0)
                        text: "Open Steam"
                        onClicked: card.openSteam()
                    }
                }
                Label {
                    objectName: "steamResult"
                    Layout.fillWidth: true
                    Layout.leftMargin: 24
                    visible: card.steamResult.length > 0
                    text: (card.steamOk ? "✓  " : "⚠  ") + card.steamResult
                        + (card.steamOk ? "\n\n" + (card.steamPart.tip || "") : "")
                    wrapMode: Text.Wrap
                    color: card.steamOk ? horizonTheme.good : horizonTheme.warning
                    font.pixelSize: 14
                }
            }

            // Technical details, for experts.
            Label {
                Layout.fillWidth: true
                visible: card.info.ok === true
                text: (card.showDetails ? "▾ " : "▸ ") + "Show details"
                color: horizonTheme.accent
                font.pixelSize: 13
                Accessible.role: Accessible.Button
                Accessible.name: card.showDetails ? "Hide details" : "Show details"
                activeFocusOnTab: true
                Keys.onReturnPressed: card.showDetails = !card.showDetails
                Keys.onSpacePressed: card.showDetails = !card.showDetails

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: card.showDetails = !card.showDetails
                }
            }
            Label {
                objectName: "windowsDetails"
                Layout.fillWidth: true
                visible: card.showDetails
                text: (card.info.details || []).join("\n")
                wrapMode: Text.WrapAnywhere
                color: horizonTheme.secondary
                font.pixelSize: 12
            }
        }
    }

    ApprovalCard {
        id: steamApproval

        objectName: "steamApproval"

        onApproved: function(actionId) {
            var token = card.steamToken
            card.steamToken = ""
            if (!windowsPrograms.addToSteam(token)) {
                card.steamOk = false
                card.steamResult = "Please wait: Everstead is busy with something else. Nothing was changed."
            }
        }
        onCancelled: function(actionId) {
            windowsPrograms.cancelSteam(card.steamToken)
            card.steamToken = ""
        }
    }

    buttons: [
        ChipButton {
            objectName: "windowsCancel"
            text: card.resultText.length > 0 ? "Close" : "Cancel"
            onClicked: card.close()
        }
    ]
}
