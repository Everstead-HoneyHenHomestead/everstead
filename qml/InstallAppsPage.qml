// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Install apps (step I1): search the app lists already on this computer
// (apt and Flathub), one result per app, with the safest source picked.
// Searching never uses the internet; "Check for new apps" does, and says so.
Page {
    id: installPage

    objectName: "installAppsPage"

    property var pageStack
    // The details page (a Component) and the shared app menu, from Main.qml.
    property var detailsPage: null
    property var appMenu: null
    property string initialSearch: ""
    // Open this app's page when the first search finds it (e.g. the vault's
    // "Get KeePassXC…"); if it isn't found, the search results stay showing.
    property string openAppId: ""
    // Which source to pick on that app's page, and why (0.6.49: KeePassXC for Brave autofill).
    property string openSource: ""
    property string openNote: ""
    property string lastSearch: ""

    function runSearch(text) {
        lastSearch = text
        softwareService.search(text)
    }

    function openDetails(result) {
        if (detailsPage)
            pageStack.push(detailsPage, { appId: result.id, appMenu: installPage.appMenu,
                                          preferSource: result.source || "", sourceNote: result.note || "" })
    }

    Component.onCompleted: {
        if (initialSearch.length > 0) {
            searchField.text = initialSearch
            runSearch(initialSearch)
        }
        searchField.forceActiveFocus()
    }

    // Installing or uninstalling changes what's installed: search again.
    Connections {
        target: softwareService

        function onResultsChanged() {
            if (installPage.openAppId.length === 0 || softwareService.searching)
                return
            var found = softwareService.resultIdFor(installPage.openAppId)
            installPage.openAppId = ""
            var source = installPage.openSource, note = installPage.openNote
            installPage.openSource = ""
            installPage.openNote = ""
            if (found.length > 0)
                installPage.openDetails({ id: found, source: source, note: note })
        }

        function onAppsChanged() {
            if (installPage.lastSearch.length > 0)
                softwareService.search(installPage.lastSearch)
        }

        function onRefreshFinished(result) {
            notificationManager.show(result.message, result.ok ? "success" : "error")
            if (result.ok && installPage.lastSearch.length > 0)
                softwareService.search(installPage.lastSearch)
        }
    }

    // Search as you type, after a short pause.
    Timer {
        id: typingTimer
        interval: 450
        onTriggered: installPage.runSearch(searchField.text)
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 36
        spacing: 16

        RowLayout {
            Layout.fillWidth: true

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                ToolTip.text: "Return to the Everstead Home screen."
                ToolTip.visible: hovered
                ToolTip.delay: 700
                onClicked: Navigation.goHome(installPage.pageStack)
            }
        }

        Label {
            text: "Install apps"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Label {
                Layout.fillWidth: true
                text: "Search by name or by what you need, like “photo editor” or “open PDFs”. "
                    + "Searching uses only the app lists already on this computer: nothing is sent to the internet."
                font.pixelSize: 14
                color: horizonTheme.muted
                wrapMode: Text.Wrap
            }

            ChipButton {
                objectName: "checkForNewApps"
                text: softwareService.working && softwareService.progressText.indexOf("Checking") === 0
                    ? "Checking…" : "Check for new apps"
                enabled: !softwareService.working
                ToolTip.text: "Download Flathub's newest list of apps. This uses the internet."
                ToolTip.visible: hovered
                ToolTip.delay: 500
                onClicked: softwareService.refreshCatalogs()
            }
        }

        Label {
            Layout.fillWidth: true
            text: "“Check for new apps” uses the internet to download Flathub's newest app list."
            font.pixelSize: 12
            color: horizonTheme.secondary
            wrapMode: Text.Wrap
        }

        TextField {
            id: searchField

            objectName: "installSearchField"
            Layout.fillWidth: true
            Layout.maximumWidth: 850
            Layout.preferredHeight: 46
            placeholderText: "What app are you looking for?"
            placeholderTextColor: horizonTheme.muted
            font.pixelSize: 16
            color: horizonTheme.text
            selectionColor: horizonTheme.selection
            selectedTextColor: horizonTheme.selectionText
            Accessible.name: "Search for apps to install"
            background: Rectangle {
                radius: 10
                color: horizonTheme.input
                border.width: 2
                border.color: searchField.activeFocus ? horizonTheme.focus : horizonTheme.borderStrong
            }
            onTextEdited: typingTimer.restart()
            onAccepted: {
                typingTimer.stop()
                installPage.runSearch(text)
            }
            Keys.onDownPressed: if (resultList.count > 0) resultList.forceActiveFocus()
        }

        // "Searching…", a message, or "Install it". Hidden as a whole when
        // there's nothing to say (otherwise it kept space above the results).
        RowLayout {
            objectName: "installMessageRow"
            Layout.fillWidth: true
            Layout.maximumWidth: 850
            visible: messageLabel.text.length > 0 || toolInstall.wanted
            spacing: 12

            Label {
                id: messageLabel
                Layout.fillWidth: true
                visible: text.length > 0
                text: softwareService.searching ? "Searching…" : softwareService.message
                font.pixelSize: 14
                color: horizonTheme.accentStrong
                wrapMode: Text.Wrap
            }

            // "Install missing tools": e.g. the free "appstream" package for searching.
            ToolInstallButton {
                id: toolInstall
                readonly property bool wanted: !softwareService.searching && softwareService.missingPackage.length > 0
                visible: wanted
                packageName: softwareService.missingPackage
                onInstalled: installPage.runSearch(searchField.text)
            }
        }

        ListView {
            id: resultList

            objectName: "installResults"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.maximumWidth: 850
            clip: true
            spacing: 8
            model: installPage.lastSearch.length > 0 ? softwareService.results : []
            activeFocusOnTab: true
            keyNavigationEnabled: true
            Keys.onReturnPressed: if (currentIndex >= 0) installPage.openDetails(model[currentIndex])
            Keys.onEnterPressed: if (currentIndex >= 0) installPage.openDetails(model[currentIndex])

            delegate: Rectangle {
                id: row

                required property var modelData
                required property int index

                width: resultList.width
                implicitHeight: rowLayout.implicitHeight + 20
                radius: 12
                color: rowMouse.containsMouse ? horizonTheme.surfaceHover : horizonTheme.surface
                border.color: resultList.activeFocus && resultList.currentIndex === index
                    ? horizonTheme.focus : horizonTheme.border
                border.width: resultList.activeFocus && resultList.currentIndex === index ? 2 : 1

                Accessible.role: Accessible.Button
                Accessible.name: modelData.name + ". " + modelData.summary

                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        resultList.currentIndex = row.index
                        installPage.openDetails(row.modelData)
                    }
                }

                RowLayout {
                    id: rowLayout

                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.margins: 12
                    spacing: 14

                    Item {
                        Layout.preferredWidth: 48
                        Layout.preferredHeight: 48

                        Image {
                            anchors.fill: parent
                            source: row.modelData.icon
                            sourceSize.width: 96
                            sourceSize.height: 96
                            fillMode: Image.PreserveAspectFit
                            visible: row.modelData.icon.length > 0
                            asynchronous: true
                        }

                        Label {
                            anchors.centerIn: parent
                            visible: row.modelData.icon.length === 0
                            text: "▦"
                            font.pixelSize: 30
                            color: horizonTheme.accent
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2

                        Label {
                            Layout.fillWidth: true
                            text: row.modelData.name
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            elide: Text.ElideRight
                        }

                        Label {
                            Layout.fillWidth: true
                            text: row.modelData.summary
                            font.pixelSize: 13
                            color: horizonTheme.text
                            elide: Text.ElideRight
                        }

                        Label {
                            Layout.fillWidth: true
                            text: row.modelData.recommendedText
                            font.pixelSize: 12
                            color: horizonTheme.secondary
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: row.modelData.warning.length > 0
                            text: "⚠  " + row.modelData.warning
                            font.pixelSize: 12
                            color: horizonTheme.warning
                            wrapMode: Text.Wrap
                        }
                    }

                    Label {
                        visible: row.modelData.installed
                        text: "✓ Installed"
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                        color: horizonTheme.good
                    }

                    // The visible way in (the whole row opens it too).
                    ChipButton {
                        objectName: "resultDetailsButton"
                        text: "Details ›"
                        Accessible.name: "Details for " + row.modelData.name
                        onClicked: {
                            resultList.currentIndex = row.index
                            installPage.openDetails(row.modelData)
                        }
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: installPage.lastSearch.length === 0
            text: "Type what you're looking for above."
            font.pixelSize: 15
            color: horizonTheme.muted
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignTop
        }
    }
}
