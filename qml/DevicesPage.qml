// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

Page {
    id: devicesPage
    objectName: "devicesPage"

    property var pageStack
    // Everstead's own Drives page (a Component), for the Storage Settings buttons.
    property var drivesPage: null
    property var deviceData: ({
        categories: [],
        total: 0,
        message: "Checking devices..."
    })
    property var deviceCategories: deviceData.categories
    property string refreshMessage: ""
    property bool checking: true
    property bool manualRefresh: false
    property string normalizedSearch: deviceSearchField.text.trim().toLowerCase()

    // Open a settings page in the system's settings app. It runs in the
    // background; a failure arrives later as a notification.
    function openSettings(panelId) {
        // Everstead's own pages open inside Everstead.
        if (panelId === "horizon:drives") {
            if (drivesPage)
                pageStack.push(drivesPage)
            return
        }

        var result = applicationLauncher.openSettingsPanel(panelId)
        notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
    }

    // Safely remove from the Storage list (0.6.38): the Drives page does it,
    // so its usual checks and messages apply.
    function safelyRemove(device) {
        if (drivesPage)
            pageStack.push(drivesPage, { removeOnOpen: device })
    }

    // Keyboard users: scroll so the focused button is on screen.
    function ensureVisible(item) {
        var flick = deviceScroll.contentItem
        var point = item.mapToItem(flick.contentItem, 0, 0)
        if (point.y < flick.contentY)
            flick.contentY = Math.max(0, point.y - 20)
        else if (point.y + item.height > flick.contentY + flick.height)
            flick.contentY = point.y + item.height - flick.height + 20
    }

    function matchesSearch(value) {
        return normalizedSearch.length === 0
            || String(value).toLowerCase().indexOf(normalizedSearch) !== -1
    }

    function buildVisibleCategories() {
        var results = []

        for (var i = 0; i < deviceCategories.length; i++) {
            var category = deviceCategories[i]
            var categoryMatches = matchesSearch(
                category.name + " " + category.description
            )

            var matchingDevices = []

            for (var j = 0; j < category.devices.length; j++) {
                var device = category.devices[j]

                var deviceMatches = matchesSearch(
                    device.name + " "
                    + device.description + " "
                    + device.status
                )

                if (categoryMatches || deviceMatches) {
                    matchingDevices.push(device)
                }
            }

            if (categoryMatches || matchingDevices.length > 0) {
                results.push({
                    name: category.name,
                    description: category.description,
                    symbol: category.symbol,
                    devices: matchingDevices
                })
            }
        }

        return results
    }

    property var visibleDeviceCategories: buildVisibleCategories()

    function refreshDevices() {
        checking = true
        manualRefresh = true
        refreshMessage = "Checking devices..."
        deviceDiscovery.refresh()
    }

    Connections {
        target: deviceDiscovery

        function onDevicesDiscovered(result) {
            devicesPage.deviceData = result
            devicesPage.deviceCategories = result.categories
            devicesPage.refreshMessage = devicesPage.manualRefresh
                ? "Updated just now" : ""
            devicesPage.manualRefresh = false
            devicesPage.checking = false
        }
    }

    // Scan after the page is shown, so opening it never blocks.
    Component.onCompleted: deviceDiscovery.refresh()

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        // At most horizonTheme.contentMaxWidth wide, centred (0.6.40).
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 30
        anchors.bottomMargin: 30
        width: Math.min(parent.width - 60, horizonTheme.contentMaxWidth)
        spacing: 14

        RowLayout {
            Layout.fillWidth: true

            Button {
                text: "←  Home"
                font.pixelSize: 15

                objectName: "homeButton"
                ToolTip.text: "Return to the Everstead Home screen."
                ToolTip.visible: hovered
                ToolTip.delay: 700

                onClicked: Navigation.goHome(pageStack)
            }

        }

        Label {
            text: "Devices"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        RowLayout {
            Layout.fillWidth: true

            Label {
                Layout.fillWidth: true
                text: "Connected equipment and its current status."
                font.pixelSize: 15
                color: horizonTheme.muted
            }

            Label {
                text: devicesPage.deviceData.message
                    + (devicesPage.refreshMessage.length > 0
                        ? " · " + devicesPage.refreshMessage : "")
                font.pixelSize: 14
                color: horizonTheme.accentStrong
            }

            // Kept out of the top-right corner, where the Notifications
            // button sits on top of every page.
            Button {
                text: devicesPage.checking ? "Checking..." : "↻  Refresh"
                font.pixelSize: 14
                enabled: !devicesPage.checking

                ToolTip.text: "Scan again for connected devices."
                ToolTip.visible: hovered
                ToolTip.delay: 700

                onClicked: devicesPage.refreshDevices()
            }

            // Drivers (0.6.18).
            Button {
                objectName: "devicesDrivers"
                text: "Drivers & firmware"
                font.pixelSize: 14

                ToolTip.text: "Check for extra drivers and firmware updates."
                ToolTip.visible: hovered
                ToolTip.delay: 700

                onClicked: devicesPage.pageStack.push(driversComponent)
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 58

            radius: 12
            color: horizonTheme.subtleAlt
            border.width: 2
            border.color: horizonTheme.borderStrong

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 18
                anchors.rightMargin: 12
                spacing: 8

                TextField {
                    id: deviceSearchField

                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    placeholderText: "Search connected devices..."
                    font.pixelSize: 17

                    color: horizonTheme.text
                    placeholderTextColor: horizonTheme.textStrong
                    selectionColor: horizonTheme.selection
                    selectedTextColor: horizonTheme.selectionText

                    background: null

                    ToolTip.text: "Find devices by name, category, description, or status."
                    ToolTip.visible: hovered
                    ToolTip.delay: 700
                }

                Button {
                    visible: deviceSearchField.text.length > 0
                    text: "Clear"

                    onClicked: deviceSearchField.clear()

                    ToolTip.text: "Clear your search and show all devices."
                    ToolTip.visible: hovered
                    ToolTip.delay: 700
                }
            }
        }

        Label {
            Layout.fillWidth: true
            Layout.preferredHeight: 100

            visible: devicesPage.visibleDeviceCategories.length === 0

            text: devicesPage.checking
                ? "Checking devices..."
                : "No matching devices found. Try another search."
            font.pixelSize: 16
            color: horizonTheme.muted
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        ScrollView {
            id: deviceScroll
            visible: devicesPage.visibleDeviceCategories.length > 0

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: deviceScroll.availableWidth
                spacing: 16

                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 850 ? 2 : 1
                    columnSpacing: 16
                    rowSpacing: 16

                    Repeater {
                        model: devicesPage.visibleDeviceCategories

                        delegate: Rectangle {
                            id: categoryCard

                            required property var modelData

                            Layout.fillWidth: true
                            Layout.preferredHeight: categoryColumn.implicitHeight + 32

                            radius: 16
                            color: horizonTheme.surface
                            border.color: horizonTheme.border

                            ColumnLayout {
                                id: categoryColumn

                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 16
                                spacing: 10

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 12

                                    Label {
                                        text: categoryCard.modelData.symbol
                                        font.pixelSize: 25
                                        color: horizonTheme.accent
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 2

                                        Label {
                                            text: categoryCard.modelData.name
                                            font.pixelSize: 18
                                            font.weight: Font.DemiBold
                                            color: horizonTheme.textStrong
                                        }

                                        Label {
                                            text: categoryCard.modelData.description
                                            font.pixelSize: 12
                                            color: horizonTheme.muted
                                        }
                                    }

                                    // Fix my printer (0.6.17), on the Printers card.
                                    ChipButton {
                                        objectName: "devicesFixPrinter"
                                        visible: categoryCard.modelData.name === "Printers"
                                        text: "Fix my printer"
                                        onClicked: devicesPage.pageStack.push(printerFixComponent)
                                    }

                                    Label {
                                        text: categoryCard.modelData.devices.length
                                        font.pixelSize: 14
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.accentStrong
                                    }
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    height: 1
                                    color: horizonTheme.subtleAlt
                                }

                                Repeater {
                                    model: categoryCard.modelData.devices

                                    delegate: Rectangle {
                                        required property var modelData

                                        Layout.fillWidth: true
                                        implicitHeight: deviceDetails.implicitHeight + 14

                                        radius: 9
                                        color: horizonTheme.surfaceHover

                                        ColumnLayout {
                                            id: deviceDetails

                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.margins: 9
                                            spacing: 3

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 8

                                                Label {
                                                    Layout.fillWidth: true
                                                    text: modelData.name
                                                    font.pixelSize: 13
                                                    font.weight: Font.DemiBold
                                                    color: horizonTheme.textStrong
                                                    wrapMode: Text.Wrap
                                                }

                                                Label {
                                                    text: modelData.status
                                                    font.pixelSize: 11
                                                    color: horizonTheme.accentStrong
                                                    horizontalAlignment: Text.AlignRight
                                                    wrapMode: Text.Wrap
                                                }

                                                // Opens this device's page in the system's
                                                // settings app. Only shown when that page
                                                // exists on this desktop.
                                                ChipButton {
                                                    id: deviceSettingsButton
                                                    visible: !!modelData.settings
                                                        && (modelData.settings !== "horizon:drives" || !!devicesPage.drivesPage)
                                                    onActiveFocusChanged: {
                                                        if (activeFocus)
                                                            devicesPage.ensureVisible(deviceSettingsButton)
                                                    }
                                                    implicitHeight: 30
                                                    text: "Settings"
                                                    font.pixelSize: 12
                                                    Accessible.name: "Open " + modelData.settingsName
                                                        + " settings for " + modelData.name

                                                    ToolTip.text: modelData.settings === "horizon:drives"
                                                        ? "Open Everstead's Drives page."
                                                        : "Open " + modelData.settingsName + " settings."
                                                    ToolTip.visible: hovered
                                                    ToolTip.delay: 700

                                                    onClicked: devicesPage.openSettings(modelData.settings)
                                                }

                                                // A USB stick or memory card: Safely remove right here
                                                // (0.6.38). It opens Drives, which checks nothing is
                                                // using the drive first and says how it went.
                                                ChipButton {
                                                    id: deviceRemoveButton
                                                    objectName: "deviceSafelyRemove"
                                                    visible: !!modelData.removable && !!modelData.device
                                                        && !!devicesPage.drivesPage
                                                    onActiveFocusChanged: {
                                                        if (activeFocus)
                                                            devicesPage.ensureVisible(deviceRemoveButton)
                                                    }
                                                    implicitHeight: 30
                                                    text: "Safely remove"
                                                    font.pixelSize: 12
                                                    Accessible.name: "Safely remove " + modelData.name
                                                    ToolTip.text: "Finish writing and close the drive, so you can unplug it."
                                                    ToolTip.visible: hovered
                                                    ToolTip.delay: 700
                                                    onClicked: devicesPage.safelyRemove(modelData.device)
                                                }
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                text: modelData.description
                                                font.pixelSize: 11
                                                color: horizonTheme.muted
                                                wrapMode: Text.Wrap
                                            }
                                        }
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true
                                    visible: categoryCard.modelData.devices.length === 0
                                    text: "Nothing detected in this category."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                }
                            }
                        }
                    }
                }

            }
        }
    }
}
