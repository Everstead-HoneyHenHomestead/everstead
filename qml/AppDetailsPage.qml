// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// One app's details (step I1): what it is, where Everstead would get it from
// (the safest source first), what it can access, and Install. Screenshots
// aren't shown: they'd be downloaded, and this page uses no internet unless
// a button says so.
Page {
    id: detailsPage

    objectName: "appDetailsPage"

    property var pageStack
    property string appId: ""
    // The shared app menu (for Uninstall), from Main.qml.
    property var appMenu: null
    property var app: softwareService.details(appId)
    property string chosen: ""
    // Opened for a reason (0.6.49): pick this source if the app has it, and say why.
    property string preferSource: ""
    property string sourceNote: ""
    property bool preparing: false
    property bool checkingAccess: false
    property bool installing: false
    property string installToken: ""
    property var access: app && app.access ? app.access : ({})

    function reload() {
        app = softwareService.details(appId)
        pickSource()
        checkUninstall()
    }

    // Which source starts chosen: the one asked for (if the app has it), else the safest.
    function pickSource() {
        if (!chosen && app && preferSource.length > 0) {
            var sources = app.sources || []
            for (var i = 0; i < sources.length; i++)
                if (sources[i].key === preferSource)
                    chosen = preferSource
        }
        if (!chosen && app && app.recommended)
            chosen = app.recommended
    }

    function chosenSource() {
        var list = app && app.sources ? app.sources : []
        for (var i = 0; i < list.length; i++)
            if (list[i].key === chosen)
                return list[i]
        return null
    }

    // The Applications entry for this app, if it's installed (for Uninstall).
    function installedEntry() {
        if (!app || !app.installed)
            return null
        for (var i = 0; i < applications.length; i++) {
            var installs = applications[i].installations || []
            for (var j = 0; j < installs.length; j++) {
                var id = installs[j].desktop_id
                if (id === app.id + ".desktop" || id === app.id)
                    return applications[i]
            }
        }
        // The catalog id and the launcher can differ (org.gimp.GIMP / gimp): same name.
        var wanted = (app.name || "").toLowerCase()
        for (var k = 0; k < applications.length; k++)
            if (wanted.length > 0 && (applications[k].name || "").toLowerCase() === wanted)
                return applications[k]
        return null
    }

    property string uninstallState: "checking"
    property string uninstallReason: ""

    function checkUninstall() {
        var entry = installedEntry()
        if (!app || !app.installed)
            return
        if (!entry) {
            uninstallState = "refused"
            uninstallReason = "Everstead can't find this app in Applications, so it can't uninstall it from here. Your Software app can."
            return
        }
        uninstallState = "checking"
        applyUninstallAnswer(softwareService.checkUninstall(entry.installations[0].desktop_id))
    }

    function applyUninstallAnswer(answer) {
        var entry = installedEntry()
        if (!answer || answer.checking || !entry || answer.desktopId !== entry.installations[0].desktop_id)
            return
        uninstallState = answer.ok ? "ok" : "refused"
        uninstallReason = answer.reason || ""
    }

    function install() {
        var source = chosenSource()
        if (!source || !source.canInstall)
            return
        var asked = source.key === "apt" ? softwareService.prepareAptInstall(appId)
                                         : softwareService.prepareInstall(appId)
        if (asked)
            preparing = true
        else
            notificationManager.show("Please wait: Everstead is still busy with another app.", "info")
    }

    Component.onCompleted: reload()

    Connections {
        target: softwareService

        function onResultsChanged() { detailsPage.reload() }

        function onUninstallChecked(answer) {
            detailsPage.applyUninstallAnswer(answer)
        }

        function onAccessReady(result) {
            if (result.id !== detailsPage.appId)
                return
            detailsPage.checkingAccess = false
            if (result.ok)
                detailsPage.reload()
            else
                notificationManager.show(result.message, "error")
        }

        function onInstallReady(card) {
            if (card.id !== detailsPage.appId)
                return
            detailsPage.preparing = false
            if (card.problem && card.problem.length > 0) {
                notificationManager.show(card.problem, "error")
                return
            }
            detailsPage.installToken = card.token
            installApproval.show(card)
        }

        function onInstallFinished(result) {
            if (result.id !== detailsPage.appId)
                return
            detailsPage.installing = false
            notificationManager.show(result.message,
                result.ok ? "success" : result.cancelled ? "info" : "error")
        }
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    // Back and Home stay at the top while the page scrolls (0.6.49).
    RowLayout {
        id: detailsTopBar
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.topMargin: 36
        anchors.leftMargin: 36
        spacing: 8

        Button {
            objectName: "backButton"
            text: "←  Back"
            font.pixelSize: 15
            onClicked: Navigation.goBack(detailsPage.pageStack)
        }

        Button {
            objectName: "homeButton"
            text: "←  Home"
            font.pixelSize: 15
            onClicked: Navigation.goHome(detailsPage.pageStack)
        }
    }

    ScrollView {
        id: scroll

        anchors.top: detailsTopBar.bottom
        anchors.topMargin: 8
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: Math.min(scroll.availableWidth - 72, 850)
            x: 36
            spacing: 14

            Item { Layout.preferredHeight: 6 }

            Label {
                visible: !detailsPage.app || !detailsPage.app.id
                text: "This app isn't in the list any more. Go back and search again."
                font.pixelSize: 15
                color: horizonTheme.text
            }

            RowLayout {
                visible: !!(detailsPage.app && detailsPage.app.id)
                spacing: 18

                Item {
                    Layout.preferredWidth: 80
                    Layout.preferredHeight: 80

                    Image {
                        anchors.fill: parent
                        source: detailsPage.app && detailsPage.app.icon ? detailsPage.app.icon : ""
                        sourceSize.width: 160
                        sourceSize.height: 160
                        fillMode: Image.PreserveAspectFit
                        visible: source.toString().length > 0
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4

                    Label {
                        Layout.fillWidth: true
                        text: detailsPage.app ? (detailsPage.app.name || "") : ""
                        font.pixelSize: 30
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                        wrapMode: Text.Wrap
                    }

                    Label {
                        Layout.fillWidth: true
                        text: detailsPage.app ? (detailsPage.app.summary || "") : ""
                        font.pixelSize: 15
                        color: horizonTheme.text
                        wrapMode: Text.Wrap
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: detailsPage.app ? [
                            detailsPage.app.developer ? "By " + detailsPage.app.developer : "",
                            detailsPage.app.license ? "Licence: " + detailsPage.app.license : "",
                            detailsPage.app.homepage ? detailsPage.app.homepage : ""
                        ].filter(function(t) { return t.length > 0 }).join("  ·  ") : ""
                        font.pixelSize: 12
                        color: horizonTheme.muted
                        wrapMode: Text.Wrap
                    }
                }
            }

            Label {
                visible: !!(detailsPage.app && detailsPage.app.installed)
                text: "✓  " + (detailsPage.app ? detailsPage.app.installedText : "")
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: horizonTheme.good
            }

            // Where to get it: the safest source first (decision 2a).
            Label {
                visible: !!(detailsPage.app && detailsPage.app.id && !detailsPage.app.installed)
                text: "Where to get it"
                font.pixelSize: 18
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            Label {
                objectName: "sourceNote"
                property bool has: {
                    var sources = detailsPage.app && detailsPage.app.sources ? detailsPage.app.sources : []
                    for (var i = 0; i < sources.length; i++)
                        if (sources[i].key === detailsPage.preferSource)
                            return true
                    return false
                }
                visible: detailsPage.sourceNote.length > 0 && !!(detailsPage.app && detailsPage.app.id
                                                                && !detailsPage.app.installed)
                Layout.fillWidth: true
                text: has ? detailsPage.sourceNote
                          : "Your system's software doesn't have this app, so Everstead can't set it up "
                            + "for autofill. You can still install it from another source to open your vault."
                font.pixelSize: 14
                color: horizonTheme.text
                wrapMode: Text.WordWrap
            }

            Repeater {
                model: detailsPage.app && !detailsPage.app.installed ? detailsPage.app.sources : []

                delegate: Button {
                    id: sourceButton

                    required property var modelData

                    Layout.fillWidth: true
                    checkable: true
                    checked: detailsPage.chosen === modelData.key
                    onClicked: detailsPage.chosen = modelData.key
                    Keys.onReturnPressed: detailsPage.chosen = modelData.key
                    Accessible.name: modelData.label + (modelData.recommended ? ", recommended" : "")

                    contentItem: RowLayout {
                        spacing: 10

                        Label {
                            Layout.alignment: Qt.AlignTop
                            Layout.preferredWidth: 20
                            horizontalAlignment: Text.AlignHCenter
                            text: sourceButton.checked ? "◉" : "○"
                            font.pixelSize: 18
                            color: horizonTheme.accentStrong
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2

                            Label {
                                Layout.fillWidth: true
                                text: sourceButton.modelData.label
                                    + (!sourceButton.modelData.recommended ? ""
                                       : sourceButton.modelData.warning.length > 0 ? "  ·  Only choice"
                                       : "  ·  Safest choice")
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                wrapMode: Text.Wrap
                            }

                            Label {
                                Layout.fillWidth: true
                                text: sourceButton.modelData.key === "flathub"
                                    ? "Runs in a sandbox, installed for you only, no password needed."
                                        + (sourceButton.modelData.size ? " Download: about " + sourceButton.modelData.size + "." : "")
                                    : "Comes from your system's own software, kept up to date with your updates. You may be asked for your password."
                                font.pixelSize: 12
                                color: horizonTheme.secondary
                                wrapMode: Text.Wrap
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: text.length > 0
                                text: sourceButton.modelData.warning.length > 0
                                    ? "⚠  " + sourceButton.modelData.warning : sourceButton.modelData.why
                                font.pixelSize: 12
                                color: horizonTheme.warning
                                wrapMode: Text.Wrap
                            }
                        }
                    }

                    background: Rectangle {
                        radius: 9
                        color: sourceButton.checked ? horizonTheme.subtle
                            : sourceButton.hovered ? horizonTheme.surfaceHover : horizonTheme.surface
                        border.color: sourceButton.activeFocus ? horizonTheme.focus
                            : sourceButton.checked ? horizonTheme.accent : horizonTheme.border
                        border.width: sourceButton.activeFocus ? 2 : 1
                    }
                }
            }

            // Install, with progress and Cancel while it downloads.
            RowLayout {
                visible: !!(detailsPage.app && detailsPage.app.id && !detailsPage.app.installed)
                spacing: 10

                ChipButton {
                    objectName: "installButton"
                    strong: true
                    text: !detailsPage.preparing ? "Install…"
                        : detailsPage.chosen === "apt" ? "Checking…" : "Asking Flathub…"
                    enabled: !detailsPage.preparing && !softwareService.working
                        && !!detailsPage.chosenSource() && detailsPage.chosenSource().canInstall
                    onClicked: detailsPage.install()
                }

                Label {
                    Layout.fillWidth: true
                    text: !detailsPage.chosenSource() || !detailsPage.chosenSource().canInstall ? ""
                        : detailsPage.chosen === "apt"
                        ? "Everstead first asks your system's install service what else it needs, then shows you before anything is installed."
                        : "Everstead first asks Flathub what the app can access (this uses the internet), then shows you before anything is installed."
                    font.pixelSize: 12
                    color: horizonTheme.secondary
                    wrapMode: Text.Wrap
                }
            }

            // Progress is shown in the banner above every page (Main.qml).

            // Uninstall, through the shared app menu's card. Shown for every
            // installed app: "Checking…", ready, or greyed with the reason below.
            ColumnLayout {
                objectName: "uninstallBlock"
                Layout.fillWidth: true
                visible: !!(detailsPage.app && detailsPage.app.installed)
                spacing: 6

                ChipButton {
                    objectName: "uninstallButton"
                    text: detailsPage.uninstallState === "checking" ? "Checking…" : "Uninstall…"
                    enabled: detailsPage.uninstallState === "ok" && !softwareService.working && !!detailsPage.appMenu
                    onClicked: detailsPage.appMenu.askUninstall(detailsPage.installedEntry())
                }

                Label {
                    objectName: "uninstallReason"
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: detailsPage.uninstallState === "refused" ? detailsPage.uninstallReason
                        : detailsPage.uninstallState === "ok" && softwareService.working
                        ? "Please wait: Everstead is finishing another change." : ""
                    Layout.maximumWidth: 640
                    font.pixelSize: 13
                    color: horizonTheme.secondary
                    wrapMode: Text.Wrap
                }
            }

            // What it can access (Flatpak): read on the PC when installed,
            // otherwise only when the user asks (uses the internet).
            Label {
                visible: !!(detailsPage.app && detailsPage.app.sources
                    && detailsPage.app.sources.some(function(s) { return s.key === "flathub" }))
                text: "What it can access"
                font.pixelSize: 18
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            RowLayout {
                visible: !!(detailsPage.app && detailsPage.app.sources
                    && detailsPage.app.sources.some(function(s) { return s.key === "flathub" }))
                    && !detailsPage.access.ok
                spacing: 10

                ChipButton {
                    objectName: "checkAccessButton"
                    text: detailsPage.checkingAccess ? "Checking…" : "Check what it can access"
                    enabled: !detailsPage.checkingAccess
                    onClicked: {
                        detailsPage.checkingAccess = true
                        softwareService.checkAccess(detailsPage.appId)
                    }
                }

                Label {
                    Layout.fillWidth: true
                    text: detailsPage.app && detailsPage.app.installed
                        ? "Reads it from this computer."
                        : "Asks Flathub. This uses the internet."
                    font.pixelSize: 12
                    color: horizonTheme.secondary
                    wrapMode: Text.Wrap
                }
            }

            Repeater {
                model: detailsPage.access.ok ? detailsPage.access.warnings : []

                delegate: Label {
                    required property var modelData
                    Layout.fillWidth: true
                    text: "⚠  " + modelData
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: horizonTheme.warning
                    wrapMode: Text.Wrap
                }
            }

            Repeater {
                model: detailsPage.access.ok ? detailsPage.access.items : []

                delegate: Label {
                    required property var modelData
                    Layout.fillWidth: true
                    text: "•  " + modelData
                    font.pixelSize: 14
                    color: horizonTheme.text
                    wrapMode: Text.Wrap
                }
            }

            Label {
                visible: !!(detailsPage.app && detailsPage.app.description && detailsPage.app.description.length > 0)
                text: "About"
                font.pixelSize: 18
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            Repeater {
                model: detailsPage.app && detailsPage.app.description ? detailsPage.app.description : []

                delegate: Label {
                    required property var modelData
                    Layout.fillWidth: true
                    text: modelData
                    textFormat: Text.PlainText
                    font.pixelSize: 14
                    color: horizonTheme.text
                    wrapMode: Text.Wrap
                }
            }

            Item { Layout.preferredHeight: 30 }
        }
    }

    ApprovalCard {
        id: installApproval

        objectName: "installApproval"

        onApproved: function(actionId) {
            var token = detailsPage.installToken
            detailsPage.installToken = ""
            if (softwareService.install(token))
                detailsPage.installing = true
            else
                notificationManager.show("Please wait: Everstead is still busy with another app. Nothing was installed.", "info")
        }
        onCancelled: function(actionId) {
            softwareService.cancelInstallPlan(detailsPage.installToken)
            detailsPage.installToken = ""
            notificationManager.show("Cancelled. Nothing was installed.", "info")
        }
        // "Set up restore points" instead of Approve (no restore point, no change).
        onAlternativeChosen: function(actionId) {
            if (actionRunner.request(actionId) === "card")
                notificationManager.show("Set up restore points first, then try again.", "info")
        }
    }
}
