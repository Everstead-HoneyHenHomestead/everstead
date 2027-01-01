// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

Page {
    id: settingsPage
    objectName: "settingsPage"

    property var pageStack
    // Open at a section (0.6.54): "health" from the Health page's "What's making my
    // PC work hard?" card. Scrolled there once the page has laid itself out.
    property string initialSection: ""

    function showInitialSection() {
        if (initialSection !== "health")
            return
        var flick = settingsScroll.contentItem
        var y = busyWatchCard.mapToItem(flick.contentItem, 0, 0).y - 16
        flick.contentY = Math.max(0, Math.min(y, flick.contentHeight - flick.height))
    }

    Timer {
        id: initialSectionTimer
        interval: 150
        onTriggered: settingsPage.showInitialSection()
    }

    property string normalizedSearch: settingsSearchField.text.trim().toLowerCase()

    property var nativeSettings: [
        {
            title: "Display",
            description: "Manage monitors, screen resolution, and display layout.",
            keywords: "display monitor monitors screen screens resolution refresh rate multiple displays external monitor",
            panel: "display"
        },
        {
            title: "Network",
            description: "Manage Wi-Fi, Ethernet, and internet connections.",
            keywords: "network wifi wi-fi wireless ethernet internet connection connections router lan",
            panel: "network"
        },
        {
            title: "Sound",
            description: "Manage speakers, headphones, microphones, and volume.",
            keywords: "sound audio volume speaker speakers microphone mic headphones output input playback recording",
            panel: "sound"
        },
        {
            title: "Bluetooth",
            description: "Connect and manage Bluetooth devices.",
            keywords: "bluetooth wireless pairing pair headphones speakers keyboard mouse devices",
            panel: "bluetooth"
        },
        {
            title: "Power",
            description: "Manage power usage, battery, and sleep settings.",
            keywords: "power battery batteries energy charging charge suspend sleep standby laptop lid",
            panel: "power"
        },
        {
            title: "Printers",
            description: "Add a printer and see what's waiting to print.",
            keywords: "printer printers print printing scanner add printer queue paper ink",
            panel: "printers"
        }
    ]

    function matchesSearch(keywords) {
        return normalizedSearch.length === 0
            || keywords.toLowerCase().indexOf(normalizedSearch) !== -1
    }

    function hasNativeSettingsMatch() {
        for (var i = 0; i < nativeSettings.length; i++) {
            if (matchesSearch(nativeSettings[i].keywords))
                return true
        }

        return false
    }

    function openNativeSettings(panelId) {
        var result = applicationLauncher.openSettingsPanel(panelId)

        if (result.indexOf("Opening ") === 0) {
            notificationManager.show(result, "success")
        } else {
            notificationManager.show(result, "error")
        }
    }

    // Settings' own actions (Before you uninstall) go through the normal approval card.
    function requestAction(actionId) {
        var answer = actionRunner.request(actionId)
        if (answer === "busy")
            notificationManager.show("Another change is running. Please wait for it to finish.", "info")
        else if (answer === "card")
            settingsApproval.show(actionRunner.actionInfo(actionId))
    }

    ApprovalCard {
        id: settingsApproval
        objectName: "settingsApproval"
        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
    }

    // What Everstead changed just for this person and puts back before an
    // uninstall (undo_my_horizon_changes), or null while that is still being checked.
    function changesForYou() {
        var st = (typeof autofill !== "undefined" && autofill.status) ? autofill.status : null
        if (!st || st.setUpByHorizon === undefined)
            return null
        // Each change named on the page itself (0.6.20), not just its kind.
        var changes = st.setUpByHorizon === true ? ["KeePassXC autofill is set up for your browser"] : []
        if (typeof ctrlAltDel !== "undefined" && ctrlAltDel.status && ctrlAltDel.status.on === true)
            changes.push("Ctrl+Alt+Del opens Everstead's close-an-app list")
        return changes
    }

    function changesForYouText() {
        var changes = changesForYou()
        if (changes === null)
            return "Checking what Everstead changed just for you…"
        if (changes.length === 0)
            return "Everstead hasn't changed anything else just for you, so there's nothing to undo first."
        return (changes.length === 1
                ? "This change Everstead made just for you stays unless you undo it first:"
                : "These changes Everstead made just for you stay unless you undo them first:")
            + "\n• " + changes.join("\n• ")
    }

    Component.onCompleted: {
        if (initialSection !== "")
            initialSectionTimer.start()
        if (typeof autofill !== "undefined")
            autofill.refresh()
        if (typeof ctrlAltDel !== "undefined")
            ctrlAltDel.refresh()
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    // Home stays at the top while the page scrolls (0.6.49).
    Item {
        id: settingsTopBar

        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: settingsHome.height + 36 + 10

        Button {
            id: settingsHome
            objectName: "homeButton"
            x: (parent.width - Math.min(parent.width - 72, horizonTheme.contentMaxWidth)) / 2
            y: 30
            text: "←  Home"
            font.pixelSize: 15
            onClicked: Navigation.goHome(settingsPage.pageStack)
        }
    }

    ScrollView {
        id: settingsScroll

        anchors.top: settingsTopBar.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        clip: true
        contentWidth: availableWidth

        Item {
            width: settingsScroll.availableWidth
            implicitHeight: settingsContent.implicitHeight + 72

            ColumnLayout {
                id: settingsContent

                // At most horizonTheme.contentMaxWidth wide, centred (0.6.40).
                anchors.top: parent.top
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.topMargin: 6
                width: Math.min(parent.width - 72, horizonTheme.contentMaxWidth)

                spacing: 20

                Label {
                    text: "Settings"
                    font.pixelSize: 34
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }

                Label {
                    text: "Manage your computer and personalize Everstead."
                    font.pixelSize: 15
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 62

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
                            id: settingsSearchField
                            objectName: "settingsSearchField"

                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            placeholderText: "Search settings..."
                            font.pixelSize: 17

                            color: horizonTheme.text
                            placeholderTextColor: horizonTheme.textStrong
                            selectionColor: horizonTheme.selection
                            selectedTextColor: horizonTheme.selectionText

                            background: null

                            ToolTip.text: "Find settings by name or by what they do."
                            ToolTip.visible: hovered
                            ToolTip.delay: 700
                        }

                        Button {
                            visible: settingsSearchField.text.length > 0
                            text: "Clear"

                            onClicked: settingsSearchField.clear()

                            ToolTip.text: "Clear your search and show all settings."
                            ToolTip.visible: hovered
                            ToolTip.delay: 700
                        }
                    }
                }

                Rectangle {
                    id: appearanceCard

                    visible: settingsPage.matchesSearch(
                        "appearance theme light dark color color look wallpaper desktop background picture scenery photo show off fade tiles idle clarity clear blur blurry soft dim window open opens maximized maximized size start"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: appearanceColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: appearanceColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Appearance"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            text: "Choose how Everstead looks."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                        }

                        RowLayout {
                            spacing: 12

                            Button {
                                text: "Light"
                                Layout.preferredWidth: 110
                                Layout.preferredHeight: 44

                                ToolTip.text: "Switch Everstead to its light appearance."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setTheme("Light")

                                background: Rectangle {
                                    radius: 9
                                    color: horizonTheme.themeName === "Light"
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "Light"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.themeName === "Light"
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }

                            Button {
                                text: "Dark"
                                Layout.preferredWidth: 110
                                Layout.preferredHeight: 44

                                ToolTip.text: "Switch Everstead to its dark appearance."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setTheme("Dark")

                                background: Rectangle {
                                    radius: 9
                                    color: horizonTheme.themeName === "Dark"
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "Dark"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.themeName === "Dark"
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }

                            Button {
                                text: "Desktop Background"
                                Layout.preferredWidth: 175
                                Layout.preferredHeight: 44

                                ToolTip.text: "Open your desktop wallpaper and background settings."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: settingsPage.openNativeSettings("background")
                            }
                        }

                        Label {
                            text: "Currently using the " + horizonTheme.themeName + " theme."
                            font.pixelSize: 13
                            color: horizonTheme.muted
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            height: 1
                            color: horizonTheme.divider
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "Background picture"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "Show a picture behind Everstead. It changes with the light or dark theme. Off uses plain colors."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Button {
                                text: "On"
                                Layout.preferredWidth: 90
                                Layout.preferredHeight: 44

                                ToolTip.text: "Show the background picture."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setSceneryEnabled(true)

                                background: Rectangle {
                                    radius: 9
                                    color: horizonTheme.sceneryEnabled
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "On"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.sceneryEnabled
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }

                            Button {
                                text: "Off"
                                Layout.preferredWidth: 90
                                Layout.preferredHeight: 44

                                ToolTip.text: "Use plain colors instead of a picture."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setSceneryEnabled(false)

                                background: Rectangle {
                                    radius: 9
                                    color: !horizonTheme.sceneryEnabled
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "Off"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: !horizonTheme.sceneryEnabled
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            height: 1
                            color: horizonTheme.divider
                        }

                        RowLayout {
                            objectName: "backgroundSourceRow"
                            Layout.fillWidth: true
                            spacing: 12
                            // Only matters while a background picture is on.
                            enabled: horizonTheme.sceneryEnabled
                            opacity: enabled ? 1 : 0.55

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "Background"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "Show your own desktop wallpaper behind Everstead, or Everstead's nature pictures. Everstead never changes your wallpaper."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }

                                Label {
                                    objectName: "wallpaperNote"
                                    Layout.fillWidth: true
                                    visible: text !== ""
                                    text: horizonTheme.wallpaperNote
                                    font.pixelSize: 13
                                    color: horizonTheme.textStrong
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Button {
                                objectName: "backgroundWallpaperButton"
                                text: "My desktop wallpaper"
                                Layout.preferredWidth: 190
                                Layout.preferredHeight: 44

                                ToolTip.text: "Use the picture you chose for your desktop."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setBackgroundSource("wallpaper")

                                background: Rectangle {
                                    radius: 9
                                    color: horizonTheme.backgroundSource === "wallpaper"
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "My desktop wallpaper"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.backgroundSource === "wallpaper"
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }

                            Button {
                                objectName: "backgroundSceneryButton"
                                text: "Everstead scenery"
                                Layout.preferredWidth: 170
                                Layout.preferredHeight: 44

                                ToolTip.text: "Use Everstead's sunrise and twilight pictures."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: horizonTheme.setBackgroundSource("scenery")

                                background: Rectangle {
                                    radius: 9
                                    color: horizonTheme.backgroundSource === "scenery"
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "Everstead scenery"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.backgroundSource === "scenery"
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }
                        }

                        // How softened the wallpaper is behind Home (Dec 26).
                        // Only while the wallpaper is the chosen background.
                        RowLayout {
                            objectName: "wallpaperClarityRow"
                            Layout.fillWidth: true
                            Layout.topMargin: 8
                            spacing: 12
                            visible: horizonTheme.backgroundSource === "wallpaper"
                            enabled: horizonTheme.sceneryEnabled
                            opacity: enabled ? 1 : 0.55

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "Wallpaper clarity"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "Clear shows your wallpaper almost as it is. If a busy picture makes Home hard to read, choose Balanced or Soft to calm it down."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Repeater {
                                model: [
                                    { value: "clear", label: "Clear", tip: "Your wallpaper almost exactly as it is." },
                                    { value: "balanced", label: "Balanced", tip: "Your wallpaper a little softer." },
                                    { value: "soft", label: "Soft", tip: "Your wallpaper blurred and dimmed, for busy pictures." }
                                ]

                                delegate: Button {
                                    required property var modelData
                                    readonly property bool chosen: horizonTheme.wallpaperClarity === modelData.value

                                    objectName: "wallpaperClarity_" + modelData.value
                                    text: modelData.label
                                    Layout.preferredWidth: 104
                                    Layout.preferredHeight: 44

                                    Accessible.name: "Wallpaper clarity: " + modelData.label
                                    ToolTip.text: modelData.tip
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700

                                    onClicked: horizonTheme.setWallpaperClarity(modelData.value)

                                    background: Rectangle {
                                        radius: 9
                                        color: parent.chosen ? horizonTheme.chosen : horizonTheme.subtleAlt
                                        border.width: 1
                                        border.color: horizonTheme.borderStrong
                                    }

                                    contentItem: Label {
                                        text: parent.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: parent.chosen ? horizonTheme.chosenText : horizonTheme.textStrong
                                    }
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            height: 1
                            color: horizonTheme.divider
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "Show off my wallpaper"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "When you leave Everstead alone for 30 seconds, Home's tiles fade so the picture shows. Move the mouse or press a key to bring them back."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Button {
                                objectName: "showOffWallpaperOn"
                                text: "On"
                                Layout.preferredWidth: 90
                                Layout.preferredHeight: 44

                                ToolTip.text: "Fade Home's tiles when Everstead is left alone."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: wallpaperMode.setEnabled(true)

                                background: Rectangle {
                                    radius: 9
                                    color: wallpaperMode.enabled
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "On"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: wallpaperMode.enabled
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }

                            Button {
                                objectName: "showOffWallpaperOff"
                                text: "Off"
                                Layout.preferredWidth: 90
                                Layout.preferredHeight: 44

                                ToolTip.text: "Keep Home's tiles showing all the time."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: wallpaperMode.setEnabled(false)

                                background: Rectangle {
                                    radius: 9
                                    color: !wallpaperMode.enabled
                                        ? horizonTheme.chosen
                                        : horizonTheme.subtleAlt
                                    border.width: 1
                                    border.color: horizonTheme.borderStrong
                                }

                                contentItem: Label {
                                    text: "Off"
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: !wallpaperMode.enabled
                                        ? horizonTheme.chosenText
                                        : horizonTheme.textStrong
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            height: 1
                            color: horizonTheme.divider
                        }

                        // How the window opens (Dec 26, 0.6.16).
                        RowLayout {
                            objectName: "windowOpenRow"
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "When Everstead opens"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: "Open the window maximized every time, or the way you left it: maximized, "
                                        + "or at the size you made it. Your taskbar always stays visible."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Repeater {
                                model: [
                                    { mode: "maximised", label: "Maximized", width: 130,
                                      tip: "Always open filling the screen, with your taskbar still showing." },
                                    { mode: "asLeft", label: "As I left it", width: 130,
                                      tip: "Open maximized or at the size you last used." }
                                ]

                                delegate: Button {
                                    required property var modelData
                                    readonly property bool chosen: windowState.openMode === modelData.mode

                                    objectName: "windowOpen_" + modelData.mode
                                    text: modelData.label
                                    Layout.preferredWidth: modelData.width
                                    Layout.preferredHeight: 44
                                    Accessible.name: "When Everstead opens: " + modelData.label

                                    ToolTip.text: modelData.tip
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700

                                    onClicked: windowState.setOpenMode(modelData.mode)

                                    background: Rectangle {
                                        radius: 9
                                        color: parent.chosen ? horizonTheme.chosen : horizonTheme.subtleAlt
                                        border.width: 1
                                        border.color: horizonTheme.borderStrong
                                    }

                                    contentItem: Label {
                                        text: parent.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: parent.chosen ? horizonTheme.chosenText : horizonTheme.textStrong
                                    }
                                }
                            }
                        }
                    }
                }

                // Settings → Files from an older version (Horizon was renamed Everstead,
                // Dec 19): shown only while an old Horizon file is really on this PC.
                Rectangle {
                    objectName: "oldHorizonFilesSection"
                    visible: renameInfo.present && settingsPage.matchesSearch(
                        "horizon old older version files everstead rename renamed remove delete"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: oldFilesColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: oldFilesColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Files from an older version"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            objectName: "oldFilesExplanation"
                            text: renameInfo.summary
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        ChipButton {
                            objectName: "removeOldHorizonFiles"
                            text: "Remove files from an older version (Horizon)…"
                            onClicked: settingsPage.requestAction("remove_old_horizon_files")
                        }

                        Label {
                            objectName: "oldFilesResult"
                            property var last: actionRunner.lastResult
                            Layout.fillWidth: true
                            visible: !actionRunner.busy && !!last && last.actionId === "remove_old_horizon_files"
                            text: visible ? (last.message || "") : ""
                            onTextChanged: renameInfo.refresh()
                            font.pixelSize: 14
                            color: visible && last.status === "done" ? horizonTheme.text : horizonTheme.danger
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                // Settings → Before you uninstall Everstead (Dec 14). Removing the .deb
                // undoes Everstead's system-wide changes itself; this button puts back what it
                // changed for you, through the normal approval card.
                Rectangle {
                    objectName: "uninstallSettingsSection"
                    visible: settingsPage.matchesSearch(
                        "uninstall remove everstead horizon undo changes before you uninstall delete"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: uninstallColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: uninstallColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Before you uninstall Everstead"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            objectName: "uninstallShieldText"
                            // What uninstalling does depends on Tracker Shield (0.6.49).
                            text: trackerShield.uninstallNote
                                + " Uninstalling (in Software, or \u201csudo apt remove everstead\u201d) never "
                                + "deletes your vault, files or settings."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        // Names only the changes Everstead really made for this person
                        // (Dec 23: it said "one change stays" on a fresh PC).
                        Label {
                            objectName: "uninstallChangesText"
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            text: settingsPage.changesForYouText()
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                objectName: "undoMyChanges"
                                visible: {
                                    var changes = settingsPage.changesForYou()
                                    return changes === null || changes.length > 0
                                }
                                text: "Undo Everstead's changes for you"
                                onClicked: settingsPage.requestAction("undo_my_horizon_changes")
                            }

                            ChipButton {
                                objectName: "uninstallRemoveShield"
                                visible: !!trackerShield.status && trackerShield.status.installed === true
                                         && trackerShield.status.ours === true
                                text: "Remove Tracker Shield completely"
                                onClicked: settingsPage.requestAction("remove_tracker_shield")
                            }
                        }

                        Label {
                            objectName: "uninstallResult"
                            property var last: actionRunner.lastResult
                            Layout.fillWidth: true
                            visible: !actionRunner.busy && !!last && !!last.actionId
                                     && (last.actionId === "undo_my_horizon_changes"
                                         || last.actionId === "remove_tracker_shield")
                            text: visible ? (last.message || "") : ""
                            font.pixelSize: 14
                            color: visible && last.status === "done" ? horizonTheme.text : horizonTheme.danger
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Rectangle {
                    objectName: "welcomeSettingsSection"
                    visible: settingsPage.matchesSearch(
                        "welcome tour getting started first run introduction detail mode"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: welcomeSettingsColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: welcomeSettingsColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Welcome and tour"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            text: "See what Everstead found on your computer and choose how much "
                                + "detail it shows, or take the quick tour again."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                objectName: "showWelcomeAgain"
                                text: "Show the welcome again"
                                onClicked: settingsPage.pageStack.push(welcomeComponent)
                            }

                            ChipButton {
                                objectName: "takeTourAgain"
                                text: "Take the tour again"
                                onClicked: settingsPage.pageStack.push(welcomeComponent, { tourOnly: true })
                            }
                        }
                    }
                }

                Rectangle {
                    id: vaultSettingsCard

                    objectName: "vaultSettingsSection"
                    visible: settingsPage.matchesSearch(
                        "password passwords vault lock auto-lock autolock keepass security minutes"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: vaultSettingsColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: vaultSettingsColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Password vault"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            text: "Lock the vault after not using it for this long. It also locks whenever "
                                + (screenLock.lockDetected ? "your screen locks, the PC sleeps, or you log out."
                                                           : "the PC sleeps or you log out.")
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        // No screen locker Everstead can hear (an unknown desktop,
                        // or a locker that keeps quiet): the timer is the guard.
                        Label {
                            objectName: "settingsScreenLockNote"
                            Layout.fillWidth: true
                            visible: !screenLock.lockDetected
                            text: "Everstead can't tell when your screen locks on this desktop, so locking "
                                + "the screen won't lock the vault. It locks itself after the time you "
                                + "choose here. A shorter time is safer."
                            font.pixelSize: 14
                            color: horizonTheme.textStrong
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            spacing: 12

                            Repeater {
                                model: [5, 15, 60]

                                delegate: ChipButton {
                                    required property int modelData
                                    objectName: "settingsAutoLock" + modelData
                                    text: modelData === 60 ? "1 hour" : modelData + " minutes"
                                    strong: vault.autoLockMinutes === modelData
                                    onClicked: vault.setAutoLockMinutes(modelData)
                                }
                            }

                            ChipButton {
                                text: "Open Passwords"
                                onClicked: settingsPage.pageStack.push(vaultComponent)
                            }
                        }
                    }
                }

                // Health: the background app watch (free; Dec 20).
                Rectangle {
                    id: busyWatchCard

                    objectName: "busyWatchSettingsSection"
                    visible: settingsPage.matchesSearch(
                        "health busy app apps processor cpu slow hot temperature fan browser tab "
                        + "background watch alert sensitivity"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: busyWatchColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: busyWatchColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 10

                        Label {
                            text: "Health"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            // The same words as Health's "What's making my PC work hard?" (0.6.54).
                            text: "Background app watch: Everstead tells you when an app, often a "
                                + "browser tab, stays busy while you're away from the PC, or for "
                                + "15 minutes in a row while you're using it. Everything stays on this PC."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        Repeater {
                            model: busyWatch.sensitivities

                            RadioButton {
                                required property var modelData
                                objectName: "busyWatch_" + modelData.id
                                text: modelData.title + ": " + modelData.detail
                                checked: busyWatch.sensitivity === modelData.id
                                onToggled: if (checked) busyWatch.setSensitivity(modelData.id)
                            }
                        }
                    }
                }

                // Keyboard: Ctrl+Alt+Del like Windows' Task Manager (tester, Dec 27, 0.6.38).
                // Opt-in; both buttons go through the approval card.
                Rectangle {
                    id: keyboardCard

                    objectName: "keyboardSettingsSection"
                    visible: settingsPage.matchesSearch(
                        "keyboard shortcut ctrl alt del delete control task manager frozen close app log out"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: keyboardColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    property var cad: typeof ctrlAltDel !== "undefined" ? ctrlAltDel.status : ({})

                    Component.onCompleted: if (typeof ctrlAltDel !== "undefined") ctrlAltDel.refresh()

                    ColumnLayout {
                        id: keyboardColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 10

                        Label {
                            text: "Keyboard"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            objectName: "ctrlAltDelStatus"
                            Layout.fillWidth: true
                            text: !keyboardCard.cad.loaded ? "Checking Ctrl+Alt+Del…"
                                : !keyboardCard.cad.available ? "Ctrl+Alt+Del: " + keyboardCard.cad.problem
                                : keyboardCard.cad.on
                                    ? "Ctrl+Alt+Del opens Everstead's close-an-app list, like Task Manager on Windows."
                                      + (keyboardCard.cad.before ? " Before, it would " + keyboardCard.cad.before + "." : "")
                                    : "Ctrl+Alt+Del can open Everstead's close-an-app list, like Task Manager on Windows."
                                      + (keyboardCard.cad.before ? " Right now it would " + keyboardCard.cad.before + "." : "")
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        ChipButton {
                            objectName: "ctrlAltDelOn"
                            visible: keyboardCard.cad.available === true && keyboardCard.cad.on !== true
                            enabled: !actionRunner.busy
                            text: "Make Ctrl+Alt+Del open the close-an-app list…"
                            onClicked: settingsPage.requestAction("ctrl_alt_del_on")
                        }

                        ChipButton {
                            objectName: "ctrlAltDelOff"
                            visible: keyboardCard.cad.on === true
                            enabled: !actionRunner.busy
                            text: "Put Ctrl+Alt+Del back…"
                            onClicked: settingsPage.requestAction("ctrl_alt_del_off")
                        }
                    }
                }

                // Everstead in the tray, and starting it at login (off by default).
                Rectangle {
                    id: trayCard

                    objectName: "traySettingsSection"
                    visible: settingsPage.matchesSearch(
                        "tray start login startup autostart boot quit close background icon"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: trayColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: trayColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Starting and closing"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    text: "Start Everstead when I log in"
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: horizonTray.available
                                        ? "Everstead waits quietly in the tray, ready when you need it."
                                        : "Everstead opens its window when you log in."
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            Switch {
                                id: startAtLoginSwitch

                                objectName: "startAtLoginSwitch"
                                checked: horizonTray.startAtLogin
                                onToggled: {
                                    var problem = horizonTray.setStartAtLogin(checked)
                                    if (problem.length > 0)
                                        notificationManager.show(problem, "error")
                                    checked = Qt.binding(function() { return horizonTray.startAtLogin })
                                }

                                ToolTip.text: "Start Everstead automatically when you log in."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 1
                            color: horizonTheme.divider
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            Label {
                                objectName: "trayCloseNote"
                                Layout.fillWidth: true
                                text: horizonTray.available
                                    ? "Closing the window keeps Everstead running in the tray. To stop it "
                                      + "completely, choose Quit Everstead here or in the tray icon's menu."
                                    : "Your desktop doesn't show tray icons, so closing Everstead's window quits Everstead."
                                font.pixelSize: 13
                                color: horizonTheme.muted
                                wrapMode: Text.WordWrap
                            }

                            ChipButton {
                                objectName: "quitHorizonButton"
                                text: "Quit Everstead"
                                onClicked: horizonTray.quit()
                            }
                        }
                    }
                }

                // How much the Home command bar shows (default Simple).
                Rectangle {
                    id: askModeCard

                    visible: settingsPage.matchesSearch(
                        "ask everstead horizon command bar assistant mode simple preview advanced terminal what will run expert"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: askModeColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: askModeColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Asking Everstead"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            text: "Choose how much detail the box on Home shows. "
                                + "In every mode, nothing changes unless you approve it, "
                                + "and nothing you type is ever run as a command."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            spacing: 12

                            Repeater {
                                model: [
                                    // The same names as the welcome and the guide (0.6.54).
                                    { mode: "simple", label: "Explain and ask first",
                                      tip: "Plain-language answers and approval cards." },
                                    { mode: "preview", label: "Explain, and show me the details",
                                      tip: "Also show exactly what each fix will run." },
                                    { mode: "advanced", label: "I know Linux",
                                      tip: "Also offer a button that opens your Terminal." }
                                ]

                                delegate: Button {
                                    required property var modelData
                                    property bool chosen: assistant.mode === modelData.mode

                                    text: modelData.label
                                    Layout.preferredWidth: contentItem.implicitWidth + 36
                                    Layout.preferredHeight: 44

                                    ToolTip.text: modelData.tip
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700

                                    onClicked: assistant.setMode(modelData.mode)

                                    background: Rectangle {
                                        radius: 9
                                        color: parent.chosen
                                            ? horizonTheme.chosen
                                            : horizonTheme.subtleAlt
                                        border.width: 1
                                        border.color: horizonTheme.borderStrong
                                    }

                                    contentItem: Label {
                                        text: parent.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: parent.chosen
                                            ? horizonTheme.chosenText
                                            : horizonTheme.textStrong
                                    }
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            text: assistant.mode === "advanced"
                                ? "I know Linux: answers also show what each fix will run, and an "
                                    + "\"Open in Terminal\" button opens your own Terminal. "
                                    + "Everstead never types or runs anything in it."
                                : assistant.mode === "preview"
                                ? "Explain, and show me the details: answers and approval cards also show exactly "
                                    + "what each fix will run."
                                : "Explain and ask first: plain-language answers and approval cards only."
                            font.pixelSize: 13
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                // Privacy: the web search engine for "Search the web for …" on Home
                // (Dec 26, 0.6.15). Nothing is searched until it's clicked.
                Rectangle {
                    id: privacySettingsCard

                    objectName: "privacySettingsCard"
                    visible: settingsPage.matchesSearch(
                        "privacy web search engine duckduckgo startpage brave google internet search "
                        + "questions not understood list log testers"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: privacySettingsColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: privacySettingsColumn

                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "Privacy"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            text: "Web search engine"
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            Layout.fillWidth: true
                            text: "Home can offer to search the web for what you typed. It only searches when "
                                + "you click, in your web browser. DuckDuckGo and Startpage don't keep a record "
                                + "of your searches."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 12

                            Repeater {
                                model: [
                                    { key: "duckduckgo", label: "DuckDuckGo" },
                                    { key: "startpage", label: "Startpage" },
                                    { key: "brave", label: "Brave Search" },
                                    { key: "google", label: "Google" }
                                ]

                                delegate: Button {
                                    required property var modelData
                                    property bool chosen: assistant.webSearchEngine === modelData.key

                                    objectName: "webSearchEngine_" + modelData.key
                                    text: modelData.label
                                    width: 150
                                    height: 44
                                    Accessible.name: "Web search engine: " + modelData.label

                                    onClicked: assistant.setWebSearchEngine(modelData.key)

                                    background: Rectangle {
                                        radius: 9
                                        color: parent.chosen ? horizonTheme.chosen : horizonTheme.subtleAlt
                                        border.width: 1
                                        border.color: horizonTheme.borderStrong
                                    }

                                    contentItem: Label {
                                        text: parent.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: parent.chosen ? horizonTheme.chosenText : horizonTheme.textStrong
                                    }
                                }
                            }
                        }

                        // Questions Everstead didn't understand (0.6.26): off by
                        // default, kept on this PC only, personal details replaced.
                        Label {
                            Layout.topMargin: 8
                            text: "Questions Everstead didn't understand"
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        CheckBox {
                            objectName: "notUnderstoodSwitch"
                            Layout.fillWidth: true
                            text: "Keep a list of questions Everstead didn't understand, on this PC only"
                            checked: assistant.notUnderstoodOn
                            onToggled: assistant.setNotUnderstood(checked)
                        }

                        Label {
                            Layout.fillWidth: true
                            text: "It helps improve Everstead's answers if you're testing it. Personal details "
                                + "such as your name and folders are removed first. Nothing is sent anywhere: "
                                + "testers can choose to add the list to their results. At most 200 questions, "
                                + "none older than 30 days."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            spacing: 12

                            ChipButton {
                                objectName: "notUnderstoodShow"
                                text: notUnderstoodList.visible ? "Hide the list" : "Show the list"
                                onClicked: {
                                    if (!notUnderstoodList.visible)
                                        notUnderstoodList.text = assistant.notUnderstoodText()
                                            || "No questions yet."
                                    notUnderstoodList.visible = !notUnderstoodList.visible
                                }
                            }

                            ChipButton {
                                objectName: "notUnderstoodClear"
                                text: "Clear the list"
                                onClicked: {
                                    assistant.clearNotUnderstood()
                                    notUnderstoodList.text = "No questions yet."
                                    notificationManager.show("The list is cleared.", "success")
                                }
                            }
                        }

                        TextArea {
                            id: notUnderstoodList
                            objectName: "notUnderstoodList"
                            Layout.fillWidth: true
                            visible: false
                            readOnly: true
                            wrapMode: TextEdit.Wrap
                            font.pixelSize: 13
                            textFormat: TextEdit.PlainText
                        }
                    }
                }

                Repeater {
                    id: nativeSettingsRepeater
                    model: settingsPage.nativeSettings

                    delegate: Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 112

                        visible: settingsPage.matchesSearch(modelData.keywords)

                        radius: 16
                        color: horizonTheme.surface
                        border.color: horizonTheme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 22
                            spacing: 18

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 7

                                Label {
                                    text: modelData.title
                                    font.pixelSize: 20
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    text: modelData.description
                                    font.pixelSize: 14
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }

                            Button {
                                text: "Open Settings"
                                Layout.preferredWidth: 145
                                Layout.preferredHeight: 42

                                ToolTip.text: "Open " + modelData.title + " settings."
                                ToolTip.visible: hovered
                                ToolTip.delay: 700

                                onClicked: settingsPage.openNativeSettings(
                                    modelData.panel
                                )
                            }
                        }
                    }
                }

                Rectangle {
                    id: aboutCard

                    visible: settingsPage.matchesSearch(
                        "about everstead horizon website description development build version information"
                    )

                    Layout.fillWidth: true
                    Layout.preferredHeight: aboutColumn.implicitHeight + 48

                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: aboutColumn
                        anchors.fill: parent
                        anchors.margins: 24
                        spacing: 12

                        Label {
                            text: "About Everstead"
                            font.pixelSize: 21
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            text: "A simpler, more approachable Linux desktop experience."
                            font.pixelSize: 15
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            text: "Everstead is designed to make everyday computing "
                                + "comfortable and accessible without requiring people "
                                + "to learn the complexities of Linux."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        Label {
                            text: "Everstead was called Horizon before version 0.6.0."
                            font.pixelSize: 13
                            color: horizonTheme.muted
                        }

                        // Credits (0.6.26): the plain-language search model and its licence.
                        Label {
                            objectName: "aboutClosestCredit"
                            Layout.fillWidth: true
                            text: "Credits: " + assistant.closestCredit
                                + " Full notices: /usr/share/doc/everstead/THIRD_PARTY_NOTICES.md"
                            font.pixelSize: 13
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            objectName: "aboutClosestStatus"
                            Layout.fillWidth: true
                            text: assistant.closestStatus
                            font.pixelSize: 13
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        // Opens the website in the web browser, only when clicked.
                        ChipButton {
                            objectName: "aboutWebsite"
                            text: "Website: honeyhenhomestead.com/everstead (opens your browser)"
                            onClicked: Qt.openUrlExternally("https://honeyhenhomestead.com/everstead")
                        }

                        Label {
                            text: "Development build"
                            font.pixelSize: 13
                            color: horizonTheme.muted
                        }
                    }
                }

                Label {
                    visible: !appearanceCard.visible
                        && !askModeCard.visible
                        && !settingsPage.hasNativeSettingsMatch()
                        && !aboutCard.visible

                    Layout.fillWidth: true
                    Layout.preferredHeight: 120

                    text: "No settings found. Try another search."
                    font.pixelSize: 16
                    color: horizonTheme.muted
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }
}
