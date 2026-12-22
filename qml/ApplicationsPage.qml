// SPDX-License-Identifier: GPL-3.0-or-later

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

Page {
    id: applicationsPage

    objectName: "applicationsPage"

    property var pageStack
    // The shared right-click menu (AppMenu.qml in Main.qml).
    property var appMenu
    // The Install apps page (a Component), from Main.qml.
    property var installAppsPage: null
    property string launchMessage: ""

    function launchApp(app) {
        var installation = app.installations[0]
        var launchResult = applicationLauncher.launch(installation.desktop_id)
        launchMessage = launchResult
        notificationManager.show(launchResult,
            launchResult.indexOf("Launch request sent:") === 0 ? "success" : "error")
    }
    property string searchTerm: ""

    function performSearch() {
        searchTerm = searchField.text.trim().toLowerCase()
        searchField.focus = false
    }

    function clearSearch() {
        searchField.text = ""
        searchTerm = ""
        launchMessage = ""
        searchField.forceActiveFocus()
    }

    // Search always covers every app; otherwise only the chosen group shows.
    property var filteredApplications: applications.filter(function(app) {
        if (searchTerm.length > 0)
            return app.name.toLowerCase().includes(searchTerm)
                || app.description.toLowerCase().includes(searchTerm)
        return applicationGroups.selectedGroup === "all"
            || app.group === applicationGroups.selectedGroup
    })

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 36
        spacing: 20

        RowLayout {
            Layout.fillWidth: true

            Button {
                objectName: "homeButton"
                text: "←  Home"
                onClicked: Navigation.goHome(pageStack)
            }

            Button {
                objectName: "installAppsButton"
                visible: !!applicationsPage.installAppsPage
                text: "＋  Install apps"
                ToolTip.text: "Find and install new apps."
                ToolTip.visible: hovered
                ToolTip.delay: 700
                onClicked: applicationsPage.pageStack.push(applicationsPage.installAppsPage)
            }

        }

        Label {
            text: "Applications"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        // The count sits here, clear of the Notifications button.
        RowLayout {
            Layout.fillWidth: true

            Label {
                Layout.fillWidth: true
                text: "Everything you need, ready when you are."
                font.pixelSize: 15
                color: horizonTheme.muted
            }

            Label {
                text: applicationsPage.filteredApplications.length === applications.length
                    ? applications.length + " applications"
                    : applicationsPage.filteredApplications.length + " of "
                        + applications.length + " applications"
                color: horizonTheme.muted
                font.pixelSize: 14
            }
        }

        // Group buttons. Tab reaches them; Space or Enter picks one.
        Flow {
            id: groupRow

            objectName: "applicationGroupRow"
            Layout.fillWidth: true
            spacing: 8

            Repeater {
                model: applicationGroups.groups

                delegate: ChipButton {
                    required property var modelData

                    text: modelData.label + "  " + modelData.count
                    strong: applicationGroups.selectedGroup === modelData.id
                    Accessible.name: modelData.label + ", " + modelData.count
                        + " applications" + (strong ? ", selected" : "")
                    onClicked: applicationGroups.select(modelData.id)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.maximumWidth: 850
            spacing: 8

            TextField {
                id: searchField

                Layout.fillWidth: true
                Layout.preferredHeight: 48

                placeholderText: "Find an application..."
                font.pixelSize: 16
                leftPadding: 14

                color: horizonTheme.text
                placeholderTextColor: horizonTheme.muted
                selectionColor: horizonTheme.selection
                selectedTextColor: horizonTheme.selectionText

                background: Rectangle {
                    radius: 10
                    color: horizonTheme.subtleAlt
                    border.width: 2
                    border.color: searchField.activeFocus
                        ? horizonTheme.focus
                        : horizonTheme.borderStrong
                }

                onAccepted: applicationsPage.performSearch()

                onTextChanged: {
                    applicationsPage.launchMessage = ""
                }
            }

            Button {
                text: "Search"
                onClicked: applicationsPage.performSearch()
            }

            Button {
                text: "Clear"
                enabled: searchField.text.length > 0
                    || applicationsPage.searchTerm.length > 0
                onClicked: applicationsPage.clearSearch()
            }
        }

        Label {
            visible: applicationsPage.searchTerm.length > 0
                && applicationGroups.selectedGroup !== "all"
            text: "Searching all applications, not just this group."
            font.pixelSize: 13
            color: horizonTheme.muted
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.maximumWidth: 850
            Layout.preferredHeight: 42

            radius: 10
            color: horizonTheme.subtle
            visible: applicationsPage.launchMessage.length > 0

            Label {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 14
                text: applicationsPage.launchMessage
                color: horizonTheme.accentStrong
                font.pixelSize: 13
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            GridView {
                id: applicationGrid

                anchors.fill: parent
                cellWidth: 220
                cellHeight: 155
                clip: true

                visible: applicationsPage.filteredApplications.length > 0
                model: applicationsPage.filteredApplications

                // Tab into the grid, arrows to move, Enter to open,
                // Menu key or Shift+F10 for the right-click menu.
                activeFocusOnTab: true
                keyNavigationEnabled: true
                Keys.onPressed: function(event) {
                    var app = currentIndex >= 0 ? applicationsPage.filteredApplications[currentIndex] : null
                    if (!app)
                        return
                    if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                        applicationsPage.launchApp(app)
                        event.accepted = true
                    } else if (event.key === Qt.Key_Menu
                               || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                        applicationsPage.appMenu.openFor(app, currentItem, 30, currentItem.height - 10)
                        event.accepted = true
                    }
                }

                delegate: Rectangle {
                    id: appTile

                    required property var modelData
                    required property int index

                    width: 204
                    height: 139
                    radius: 16

                    scale: tileMouseArea.containsMouse ? 1.025 : 1.0
                    transformOrigin: Item.TopLeft

                    color: tileMouseArea.containsMouse
                        ? horizonTheme.surfaceHover
                        : horizonTheme.surface

                    border.color: tileMouseArea.containsMouse || keyboardCurrent
                        ? horizonTheme.focus
                        : horizonTheme.border
                    border.width: keyboardCurrent ? 2 : 1

                    readonly property bool keyboardCurrent:
                        applicationGrid.activeFocus && applicationGrid.currentIndex === index

                    Behavior on color {
                        ColorAnimation { duration: 140 }
                    }

                    Behavior on border.color {
                        ColorAnimation { duration: 140 }
                    }

                    Behavior on scale {
                        NumberAnimation {
                            duration: 140
                            easing.type: Easing.OutCubic
                        }
                    }

                    Column {
                        anchors.centerIn: parent
                        spacing: 9

                        Item {
                            width: 48
                            height: 48
                            anchors.horizontalCenter: parent.horizontalCenter

                            Image {
                                id: applicationIcon
                                anchors.fill: parent
                                source: modelData.icon_url
                                fillMode: Image.PreserveAspectFit
                                sourceSize.width: 48
                                sourceSize.height: 48
                                asynchronous: true
                            }

                            Label {
                                anchors.centerIn: parent
                                text: "▦"
                                font.pixelSize: 30
                                color: horizonTheme.accent
                                visible: applicationIcon.status === Image.Error
                                    || applicationIcon.status === Image.Null
                            }
                        }

                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.name
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            elide: Text.ElideRight
                            width: 180
                            horizontalAlignment: Text.AlignHCenter
                        }

                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.subtitle ? modelData.subtitle
                                : modelData.installations.length > 1
                                ? modelData.installations.length + " installations"
                                : "Application"
                            font.pixelSize: 12
                            color: modelData.noteKind === "missing" ? horizonTheme.warning : horizonTheme.muted
                            elide: Text.ElideRight
                            width: 180
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }

                    MouseArea {
                        id: tileMouseArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        acceptedButtons: Qt.LeftButton | Qt.RightButton

                        onClicked: function(mouse) {
                            applicationGrid.currentIndex = appTile.index
                            if (mouse.button === Qt.RightButton)
                                applicationsPage.appMenu.openFor(modelData, appTile, mouse.x, mouse.y)
                            else
                                applicationsPage.launchApp(modelData)
                        }
                    }
                }
            }

            Column {
                anchors.centerIn: parent
                spacing: 10

                visible: applicationsPage.filteredApplications.length === 0

                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "No applications found"
                    font.pixelSize: 21
                    font.weight: Font.DemiBold
                    color: horizonTheme.secondary
                }

                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "Try another name or search term."
                    font.pixelSize: 14
                    color: horizonTheme.muted
                }
            }
        }
    }
}
