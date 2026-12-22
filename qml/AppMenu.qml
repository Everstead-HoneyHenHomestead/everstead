// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The right-click menu for apps: Open, Add to desktop, Show details, and
// Uninstall for Flatpak, Snap and apt apps (through the approval card, with
// "Also remove its settings and data" unticked). Python refuses apps the
// system needs, with the reason. ("Add to Home favourites" comes later.)
// Steam games open through Steam (no Add to desktop). Windows programs'
// shortcuts can carry a note (app.note): the program is missing, or the
// launcher "Works best through Steam", with Open Steam and its Steam entry.
Item {
    id: appMenu

    property var app: null

    function openFor(anApp, anchorItem, x, y) {
        app = anApp
        checkUninstall(anApp)
        menu.popup(anchorItem, x, y)
    }

    // Notes on the app (from horizon/games.py), safe when the app has none.
    function noteOf(anApp) { return anApp && anApp.note ? anApp.note : "" }
    function steamHint(anApp) { return !!anApp && anApp.noteKind === "steam" }
    function isSteamGame(anApp) { return !!anApp && !!anApp.steam }

    function openSteam(anApp) {
        var result = applicationLauncher.openSteam(anApp && anApp.steamKind ? anApp.steamKind : "")
        notificationManager.show(result, result.indexOf("Launch request sent:") === 0 ? "success" : "error")
    }

    function openSteamEntry(anApp) {
        if (!anApp || !anApp.steamEntryId)
            return
        var result = applicationLauncher.launch(anApp.steamEntryId)
        notificationManager.show(result, result.indexOf("Launch request sent:") === 0 ? "success" : "error")
    }

    function launch(anApp) {
        if (!anApp || !anApp.installations || anApp.installations.length === 0)
            return
        var result = applicationLauncher.launch(anApp.installations[0].desktop_id)
        notificationManager.show(result,
            result.indexOf("Launch request sent:") === 0 ? "success" : "error")
    }

    // Uninstall is never hidden or greyed out silently: every installed app
    // gets the item. A quick check runs when the menu opens ("Checking…"),
    // then it's either ready or greyed with the reason as a second line.
    function canUninstall(anApp) {
        return !!(anApp && anApp.installations && anApp.installations.length > 0)
    }

    function desktopIdOf(anApp) {
        return canUninstall(anApp) ? anApp.installations[0].desktop_id : ""
    }

    property string uninstallToken: ""
    // "checking", "ok" or "refused" for the app the menu is open for.
    property string uninstallState: "checking"
    property string uninstallReason: ""

    function checkUninstall(anApp) {
        uninstallState = "checking"
        uninstallReason = ""
        if (!canUninstall(anApp)) {
            uninstallState = "refused"
            uninstallReason = "Everstead doesn't know how this app was installed, so it can't uninstall it."
            return
        }
        applyAnswer(softwareService.checkUninstall(desktopIdOf(anApp)))
    }

    function applyAnswer(answer) {
        if (!answer || answer.desktopId !== desktopIdOf(app) || answer.checking)
            return
        uninstallState = answer.ok ? "ok" : "refused"
        uninstallReason = answer.reason || ""
    }

    // The words under "Uninstall…": the reason, or why it has to wait.
    function uninstallDetail() {
        if (uninstallState === "refused")
            return uninstallReason
        if (uninstallState === "ok" && softwareService.working)
            return "Please wait: Everstead is finishing another change."
        return ""
    }

    // Python decides whether this app may be uninstalled (never the default
    // browser, Everstead or apps the system needs) and makes the card.
    function askUninstall(anApp) {
        if (!canUninstall(anApp)) {
            notificationManager.show("Everstead doesn't know how this app was installed, so it can't uninstall it.", "info")
            return
        }
        app = anApp
        if (!softwareService.prepareUninstall(anApp.installations[0].desktop_id))
            notificationManager.show("Everstead doesn't know that app any more.", "error")
    }

    // Asks Main.qml to open the full details page (Install apps) for a catalog id.
    signal detailsPageRequested(string appId)
    property bool findingDetails: false

    function showDetails(anApp) {
        app = anApp
        checkUninstall(anApp)
        detailsDialog.open()
    }

    // "More details…": find this installed app in the catalogs on the PC.
    function openDetailsPage(anApp) {
        if (!canUninstall(anApp))
            return
        findingDetails = true
        softwareService.findInstalled(desktopIdOf(anApp), anApp.name || "")
    }

    ThemedMenu {
        id: menu

        // Wide enough for Uninstall's reason line.
        menuWidth: 340

        ThemedMenuItem {
            objectName: "openItem"
            text: "Open"
            detailText: appMenu.noteOf(appMenu.app)
            onTriggered: appMenu.launch(appMenu.app)
        }
        ThemedMenuItem {
            objectName: "openSteamEntryItem"
            visible: appMenu.steamHint(appMenu.app) && !!appMenu.app.steamEntryId
            text: visible ? "Open “" + appMenu.app.steamEntryName + "” in Steam" : ""
            onTriggered: appMenu.openSteamEntry(appMenu.app)
        }
        ThemedMenuItem {
            objectName: "openSteamItem"
            visible: appMenu.steamHint(appMenu.app) && !!appMenu.app.steamKind
            text: "Open Steam"
            onTriggered: appMenu.openSteam(appMenu.app)
        }
        ThemedMenuItem {
            visible: !appMenu.isSteamGame(appMenu.app)
            text: "Add to desktop"
            onTriggered: applicationActions.addToDesktop(appMenu.app.installations[0].desktop_id)
        }
        ThemedMenuItem {
            text: "Show details"
            onTriggered: appMenu.showDetails(appMenu.app)
        }
        ThemedMenuItem {
            objectName: "uninstallItem"
            text: appMenu.uninstallState === "checking" ? "Checking…" : "Uninstall…"
            detailText: appMenu.uninstallDetail()
            enabled: appMenu.uninstallState === "ok" && !softwareService.working
            onTriggered: appMenu.askUninstall(appMenu.app)
        }
    }

    ApprovalCard {
        id: uninstallApproval

        objectName: "uninstallApproval"

        onApproved: function(actionId) {
            var token = appMenu.uninstallToken
            appMenu.uninstallToken = ""
            if (softwareService.uninstall(token, uninstallApproval.optionChecked))
                notificationManager.show("Uninstalling " + (appMenu.app ? appMenu.app.name : "the app") + "…", "info")
            else
                notificationManager.show("Please wait: Everstead is still busy with another app. Nothing was changed.", "info")
        }
        onCancelled: function(actionId) {
            softwareService.cancelUninstallPlan(appMenu.uninstallToken)
            appMenu.uninstallToken = ""
        }
        // "Set up restore points" instead of Approve (no restore point, no change).
        onAlternativeChosen: function(actionId) {
            actionRunner.request(actionId)
        }
    }

    Connections {
        target: softwareService

        function onUninstallChecked(answer) {
            appMenu.applyAnswer(answer)
        }

        function onAppsChanged() {
            if (menu.opened)
                appMenu.checkUninstall(appMenu.app)
        }

        function onUninstallReady(card) {
            if (card.problem && card.problem.length > 0) {
                notificationManager.show(card.problem, "info")
                return
            }
            appMenu.uninstallToken = card.token
            uninstallApproval.show(card)
        }

        function onUninstallFinished(result) {
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }

        function onDetailsReady(answer) {
            if (!appMenu.findingDetails || answer.desktopId !== appMenu.desktopIdOf(appMenu.app))
                return
            appMenu.findingDetails = false
            if (answer.ok) {
                detailsDialog.close()
                appMenu.detailsPageRequested(answer.id)
            } else {
                notificationManager.show(answer.message, "info")
            }
        }
    }

    HorizonDialog {
        id: detailsDialog

        title: appMenu.app ? appMenu.app.name : ""

        Label {
            Layout.fillWidth: true
            visible: text.length > 0
            text: appMenu.app ? (appMenu.app.description || appMenu.app.generic_name || "") : ""
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        // The note on a Windows program's shortcut, and why.
        Rectangle {
            objectName: "dialogNote"
            Layout.fillWidth: true
            visible: appMenu.noteOf(appMenu.app).length > 0
            implicitHeight: noteColumn.implicitHeight + 18
            radius: 10
            color: horizonTheme.subtle
            border.color: horizonTheme.border

            ColumnLayout {
                id: noteColumn

                anchors.fill: parent
                anchors.margins: 9
                anchors.leftMargin: 12
                spacing: 4

                Label {
                    Layout.fillWidth: true
                    text: (appMenu.app && appMenu.app.noteKind === "missing" ? "⚠  " : "")
                        + appMenu.noteOf(appMenu.app)
                    color: horizonTheme.textStrong
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
                Label {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: appMenu.app && appMenu.app.noteDetail ? appMenu.app.noteDetail : ""
                    color: horizonTheme.secondary
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
                Flow {
                    Layout.fillWidth: true
                    visible: appMenu.steamHint(appMenu.app)
                    spacing: 8

                    ChipButton {
                        objectName: "dialogOpenSteamEntry"
                        visible: appMenu.steamHint(appMenu.app) && !!appMenu.app.steamEntryId
                        text: visible ? "Open “" + appMenu.app.steamEntryName + "” in Steam" : ""
                        onClicked: {
                            detailsDialog.close()
                            appMenu.openSteamEntry(appMenu.app)
                        }
                    }
                    ChipButton {
                        objectName: "dialogOpenSteam"
                        visible: appMenu.steamHint(appMenu.app) && !!appMenu.app.steamKind
                        text: "Open Steam"
                        onClicked: {
                            detailsDialog.close()
                            appMenu.openSteam(appMenu.app)
                        }
                    }
                }
            }
        }

        Repeater {
            model: appMenu.app ? [
                ["Group", appMenu.app.group_label || "Other"],
                ["Came from", appMenu.app.installations[0].source_text || "Not known"],
                ["Installed", appMenu.app.installations.length > 1
                    ? appMenu.app.installations.length + " times (for example as a Flatpak and from apt). Everstead opens the first."
                    : ""]
            ] : []

            delegate: RowLayout {
                required property var modelData
                Layout.fillWidth: true
                visible: modelData[1].length > 0
                spacing: 12

                Label {
                    Layout.preferredWidth: 90
                    Layout.alignment: Qt.AlignTop
                    text: modelData[0]
                    color: horizonTheme.muted
                    font.pixelSize: 14
                }
                Label {
                    Layout.fillWidth: true
                    text: modelData[1]
                    color: horizonTheme.text
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }
        }

        // Why it can't be uninstalled (or why it has to wait), always visible.
        Label {
            objectName: "dialogUninstallReason"
            Layout.fillWidth: true
            visible: text.length > 0
            text: appMenu.uninstallDetail()
            color: horizonTheme.secondary
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        buttons: [
            ChipButton {
                text: "Open"
                onClicked: {
                    detailsDialog.close()
                    appMenu.launch(appMenu.app)
                }
            },
            ChipButton {
                objectName: "dialogMoreDetails"
                visible: !appMenu.isSteamGame(appMenu.app)
                text: appMenu.findingDetails ? "Looking it up…" : "More details…"
                enabled: !appMenu.findingDetails
                onClicked: appMenu.openDetailsPage(appMenu.app)
            },
            ChipButton {
                objectName: "dialogUninstall"
                text: appMenu.uninstallState === "checking" ? "Checking…" : "Uninstall…"
                enabled: appMenu.uninstallState === "ok" && !softwareService.working
                onClicked: {
                    detailsDialog.close()
                    appMenu.askUninstall(appMenu.app)
                }
            },
            ChipButton {
                id: detailsClose
                text: "Close"
                strong: true
                onClicked: detailsDialog.close()
            }
        ]

        onOpened: detailsClose.forceActiveFocus()
    }

    Connections {
        target: applicationActions

        function onAddToDesktopFinished(ok, message) {
            notificationManager.show(message, ok ? "success" : "error")
        }
    }
}
