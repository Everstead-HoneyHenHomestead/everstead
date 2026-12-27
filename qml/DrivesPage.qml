// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Drives: every drive and USB stick in plain words, with Open, Safely
// remove and (right-click or "More") Rename and Format. All the work is done
// by driveService in the background; this page only shows and asks.
// Format: the Format dialog (choices, name, type the drive's name), then the
// normal approval card, then a progress box. driveService checks it all
// again in Python before anything is erased.
Page {
    id: drivesPage
    objectName: "drivesPage"

    property var pageStack
    // The My Files page (a Component), for Open.
    property var myFilesPage: null

    // A drive that couldn't be removed or renamed because an app is using it.
    property string problemDrive: ""
    property string problemText: ""
    property var retry: null

    // The drive the menu and the Rename dialog are about.
    property var menuCard: null
    property var menuPart: null

    function openPart(path) {
        problemDrive = ""
        if (!driveService.open(path))
            notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
    }

    // Open on a drive's card. The main drive opens your home folder.
    function openCard(card) {
        if (card.openHome) {
            problemDrive = ""
            if (myFilesPage)
                pageStack.push(myFilesPage)
            return
        }
        openPart(card.openPart)
    }

    function safelyRemove(card) {
        problemDrive = ""
        // 0.6.37: an earlier "safe to unplug" popup must never be on screen
        // while this drive is being checked or turns out to be in use.
        notificationManager.dismissContaining("safe to unplug")
        retry = function() { drivesPage.safelyRemove(card) }
        if (driveService.safelyRemove(card.path))
            pendingDrive = card.path
        else
            notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
    }

    property string pendingDrive: ""

    // Format: the drive being looked at or formatted, and what was found.
    property string lookingDrive: ""
    property var formatCheck: ({})
    // After "Install it" in the Format dialog: the choice to come back to.
    property string resumeChoice: ""
    property string formatToken: ""
    property bool formatting: false
    property string formattingName: ""

    function askFormat(card) {
        problemDrive = ""
        menuCard = card
        retry = function() { drivesPage.askFormat(card) }
        if (driveService.prepareFormat(card.path))
            lookingDrive = card.path
        else
            notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
    }

    function showMenu(card, part, item, x, y) {
        menuCard = card
        menuPart = part
        driveMenu.popup(item, x, y)
    }

    function askRename(card, part) {
        menuCard = card
        menuPart = part
        renameField.text = part ? part.label : card.label
        renameDialog.open()
    }

    function renamePath() {
        if (menuPart)
            return menuPart.canRename ? menuPart.path : ""
        return menuCard ? menuCard.renamePart : ""
    }

    function renameFsType() {
        if (menuPart)
            return menuPart.fsType
        return menuCard ? menuCard.fsType : ""
    }

    Connections {
        target: driveService

        function onOpenFinished(result) {
            if (result.ok && drivesPage.myFilesPage) {
                drivesPage.pageStack.push(drivesPage.myFilesPage, { initialDirectory: result.folder })
            } else if (!result.ok) {
                notificationManager.show(result.message, "error")
            }
        }

        function onRemoveFinished(result) {
            if (result.ok) {
                notificationManager.show(result.message, "success")
            } else {
                notificationManager.dismissContaining("safe to unplug")
                drivesPage.problemDrive = drivesPage.pendingDrive
                drivesPage.problemText = result.message
                if (!result.busy)
                    notificationManager.show(result.message, "error")
            }
            drivesPage.pendingDrive = ""
        }

        function onFormatReady(result) {
            var drive = drivesPage.lookingDrive
            drivesPage.lookingDrive = ""
            // Back from "Install it": keep what was typed, pick the new choice.
            if (result.ok && drivesPage.resumeChoice.length > 0) {
                var wanted = drivesPage.resumeChoice
                drivesPage.resumeChoice = ""
                drivesPage.formatCheck = result
                var list = result.choices || []
                for (var i = 0; i < list.length; i++)
                    if (list[i].key === wanted && list[i].available)
                        formatDialog.chosen = wanted
                if (!formatDialog.opened)
                    formatDialog.open()
                return
            }
            drivesPage.resumeChoice = ""
            if (result.ok) {
                drivesPage.formatCheck = result
                formatDialog.start()
            } else if (result.busy) {
                drivesPage.problemDrive = drive
                drivesPage.problemText = result.message
            } else {
                notificationManager.show(result.message, "error")
            }
        }

        function onFormatFinished(result) {
            drivesPage.formatting = false
            if (result.ok) {
                notificationManager.show(result.message, "success")
            } else if (result.busy) {
                drivesPage.problemDrive = drivesPage.formatCheck.drivePath || ""
                drivesPage.problemText = result.message
            } else {
                notificationManager.show(result.message, "error")
            }
        }

        function onRenameFinished(result) {
            if (result.ok) {
                notificationManager.show(result.message, "success")
            } else if (result.busy) {
                drivesPage.problemDrive = drivesPage.menuCard ? drivesPage.menuCard.path : ""
                drivesPage.problemText = result.message
            } else {
                notificationManager.show(result.message, "error")
            }
        }
    }

    // Look again every few seconds while the page is shown, so a USB stick
    // that's plugged in appears by itself. (The list is only redrawn when
    // something really changed, so keyboard focus isn't lost.)
    Timer {
        interval: 4000
        repeat: true
        running: drivesPage.StackView.status === StackView.Active
        onTriggered: driveService.refresh()
    }

    Component.onCompleted: {
        driveService.refresh()
        Qt.callLater(startFormatOnOpen)
    }

    // Home's "format usb" (0.6.33): start the usual Format checks for that drive
    // once it's found. Format itself still shows everything and asks first.
    // 0.6.34: only once the page has finished loading (started while it was still
    // being built, the check's answer was missed and the Format window never opened).
    property string formatOnOpen: ""
    // Devices → Storage's Safely remove (0.6.38): the drive's device name ("sdb").
    property string removeOnOpen: ""
    property bool pageReady: false
    function startFormatOnOpen() {
        pageReady = true
        var cards = driveService.cards || []
        if (removeOnOpen) {
            for (var r = 0; r < cards.length; r++) {
                if (cards[r].device === removeOnOpen && cards[r].canRemove) {
                    removeOnOpen = ""
                    safelyRemove(cards[r])
                    return
                }
            }
        }
        if (!formatOnOpen)
            return
        for (var i = 0; i < cards.length; i++) {
            if (cards[i].path === formatOnOpen && cards[i].canFormat) {
                formatOnOpen = ""
                askFormat(cards[i])
                return
            }
        }
    }
    Connections {
        target: driveService
        function onCardsChanged() {
            if (drivesPage.pageReady)
                drivesPage.startFormatOnOpen()
        }
    }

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
                objectName: "backButton"
                text: "←  Back"
                font.pixelSize: 15
                ToolTip.text: "Go back one page."
                ToolTip.visible: hovered
                ToolTip.delay: 700
                onClicked: Navigation.goBack(drivesPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                ToolTip.text: "Return to the Everstead Home screen."
                ToolTip.visible: hovered
                ToolTip.delay: 700
                onClicked: Navigation.goHome(drivesPage.pageStack)
            }
        }

        Label {
            text: "Drives"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        RowLayout {
            Layout.fillWidth: true

            Label {
                Layout.fillWidth: true
                text: "Your drives and USB sticks. Open them, or remove them safely before unplugging."
                font.pixelSize: 15
                color: horizonTheme.muted
                wrapMode: Text.Wrap
            }

            Label {
                text: driveService.busy && driveService.cards.length === 0
                    ? "Checking drives..." : driveService.message
                visible: text.length > 0
                font.pixelSize: 14
                color: horizonTheme.accentStrong
            }

            Button {
                text: driveService.working ? "Working..." : "↻  Refresh"
                font.pixelSize: 14
                    ToolTip.text: "Look for drives again."
                ToolTip.visible: hovered
                ToolTip.delay: 700
                onClicked: driveService.refresh()
            }
        }

        ScrollView {
            id: driveScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            GridLayout {
                width: driveScroll.availableWidth
                columns: width >= 850 ? 2 : 1
                columnSpacing: 16
                rowSpacing: 16

                Repeater {
                    model: driveService.cards

                    delegate: Rectangle {
                        id: card

                        required property var modelData

                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignTop
                        Layout.preferredHeight: cardColumn.implicitHeight + 32
                        radius: 16
                        color: horizonTheme.surface
                        border.color: horizonTheme.border

                        Accessible.name: modelData.title + ". " + modelData.summary + ". " + modelData.status

                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            onTapped: function(point) {
                                drivesPage.showMenu(card.modelData, null, card, point.position.x, point.position.y)
                            }
                        }

                        ColumnLayout {
                            id: cardColumn

                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 16
                            spacing: 8

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 12

                                Label {
                                    text: card.modelData.removable ? "⏏" : card.modelData.backup ? "⟲" : "▤"
                                    font.pixelSize: 26
                                    color: horizonTheme.accent
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2

                                    Label {
                                        Layout.fillWidth: true
                                        text: card.modelData.title
                                        font.pixelSize: 18
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        Layout.fillWidth: true
                                        text: card.modelData.summary
                                            + (card.modelData.partsText.length > 0
                                               ? " · " + card.modelData.partsText : "")
                                        font.pixelSize: 13
                                        color: horizonTheme.muted
                                        wrapMode: Text.Wrap
                                    }
                                }

                                Label {
                                    text: card.modelData.status
                                    font.pixelSize: 12
                                    color: horizonTheme.accentStrong
                                }
                            }

                            // Parts, only when there is more than one.
                            Repeater {
                                model: card.modelData.parts

                                delegate: Rectangle {
                                    id: partRow

                                    required property var modelData

                                    Layout.fillWidth: true
                                    implicitHeight: partLine.implicitHeight + 14
                                    radius: 9
                                    color: horizonTheme.surfaceHover

                                    TapHandler {
                                        acceptedButtons: Qt.RightButton
                                        onTapped: function(point) {
                                            drivesPage.showMenu(card.modelData, partRow.modelData, partRow,
                                                                point.position.x, point.position.y)
                                        }
                                    }

                                    RowLayout {
                                        id: partLine

                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        anchors.leftMargin: 10
                                        anchors.rightMargin: 8
                                        spacing: 8

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 1

                                            Label {
                                                text: partRow.modelData.name
                                                font.pixelSize: 13
                                                font.weight: Font.DemiBold
                                                color: horizonTheme.textStrong
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                text: partRow.modelData.detail
                                                font.pixelSize: 11
                                                color: horizonTheme.muted
                                                wrapMode: Text.Wrap
                                            }
                                        }

                                        ChipButton {
                                            id: partOpenButton
                                            visible: partRow.modelData.canOpen
                                            implicitHeight: 30
                                            text: "Open"
                                            Accessible.name: "Open " + partRow.modelData.name
                                            onClicked: drivesPage.openPart(partRow.modelData.path)
                                            onMenuRequested: function(x, y) {
                                                drivesPage.showMenu(card.modelData, partRow.modelData, partOpenButton, x, y)
                                            }
                                        }
                                    }
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: drivesPage.lookingDrive === card.modelData.path
                                text: "Looking at what's on this drive…"
                                font.pixelSize: 13
                                color: horizonTheme.accentStrong
                                wrapMode: Text.Wrap
                            }

                            // "An app is still using this drive", with Try again.
                            Rectangle {
                                Layout.fillWidth: true
                                visible: drivesPage.problemDrive === card.modelData.path
                                implicitHeight: problemRow.implicitHeight + 16
                                radius: 9
                                color: horizonTheme.subtle
                                border.color: horizonTheme.borderStrong

                                RowLayout {
                                    id: problemRow

                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.margins: 10
                                    spacing: 8

                                    Label {
                                        Layout.fillWidth: true
                                        text: drivesPage.problemText
                                        font.pixelSize: 13
                                        color: horizonTheme.textStrong
                                        wrapMode: Text.Wrap
                                    }

                                    ChipButton {
                                        implicitHeight: 32
                                        text: "Try again"
                                        enabled: !driveService.working && drivesPage.retry !== null
                                        onClicked: drivesPage.retry()
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                ChipButton {
                                    id: openButton
                                    visible: card.modelData.canOpen
                                    strong: true
                                    text: "Open"
                                    Accessible.name: "Open " + card.modelData.title
                                    ToolTip.text: "Show this drive's files in My Files."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700
                                    onClicked: drivesPage.openCard(card.modelData)
                                    onMenuRequested: function(x, y) {
                                        drivesPage.showMenu(card.modelData, null, openButton, x, y)
                                    }
                                }

                                ChipButton {
                                    id: removeButton
                                    visible: card.modelData.canRemove
                                    text: "Safely remove"
                                    Accessible.name: "Safely remove " + card.modelData.title
                                    ToolTip.text: "Finish writing and close the drive, so you can unplug it."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700
                                    onClicked: drivesPage.safelyRemove(card.modelData)
                                    onMenuRequested: function(x, y) {
                                        drivesPage.showMenu(card.modelData, null, removeButton, x, y)
                                    }
                                }

                                Item { Layout.fillWidth: true }

                                ChipButton {
                                    id: moreButton
                                    text: "More…"
                                    Accessible.name: "More for " + card.modelData.title
                                    ToolTip.text: "More things you can do with this drive (or right-click it)."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700
                                    onClicked: drivesPage.showMenu(card.modelData, null, moreButton, 0, moreButton.height)
                                    onMenuRequested: function(x, y) {
                                        drivesPage.showMenu(card.modelData, null, moreButton, x, y)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    ThemedMenu {
        id: driveMenu

        ThemedMenuItem {
            text: "Open"
            visible: drivesPage.menuPart ? drivesPage.menuPart.canOpen
                : !!(drivesPage.menuCard && drivesPage.menuCard.canOpen)
            onTriggered: drivesPage.menuPart ? drivesPage.openPart(drivesPage.menuPart.path)
                                             : drivesPage.openCard(drivesPage.menuCard)
        }

        ThemedMenuItem {
            text: "Safely remove"
            visible: !!(drivesPage.menuCard && drivesPage.menuCard.canRemove)
            onTriggered: drivesPage.safelyRemove(drivesPage.menuCard)
        }

        ThemedMenuItem {
            text: "Rename…"
            enabled: drivesPage.renamePath().length > 0
            visible: drivesPage.renamePath().length > 0
            onTriggered: drivesPage.askRename(drivesPage.menuCard, drivesPage.menuPart)
        }

        ThemedMenuItem {
            text: "Format…"
            // Only USB drives and memory cards (Python checks this again).
            visible: !drivesPage.menuPart && !!(drivesPage.menuCard && drivesPage.menuCard.canFormat)
            enabled: visible
            onTriggered: drivesPage.askFormat(drivesPage.menuCard)
        }

        ThemedMenuItem {
            // Says why when nothing else can be done.
            text: drivesPage.menuCard && drivesPage.menuCard.system
                ? "This drive runs your computer" : "Nothing else to do here"
            enabled: false
            visible: drivesPage.renamePath().length === 0
                && !(drivesPage.menuCard && drivesPage.menuCard.canRemove)
                && !(drivesPage.menuCard && drivesPage.menuCard.canFormat)
        }
    }

    HorizonDialog {
        id: renameDialog

        title: "Rename drive"

        property var check: driveService.checkName(renameField.text, drivesPage.renameFsType())

        // Focus the name box once the dialog is really open.
        onOpened: {
            renameField.selectAll()
            renameField.forceActiveFocus()
        }

        Label {
            Layout.fillWidth: true
            text: drivesPage.menuCard
                ? "New name for “" + (drivesPage.menuPart ? drivesPage.menuPart.name
                                                                 : drivesPage.menuCard.title) + "”:"
                : ""
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        TextField {
            id: renameField

            objectName: "driveRenameField"
            Layout.fillWidth: true
            Layout.preferredHeight: 42
            font.pixelSize: 15
            color: horizonTheme.text
            selectionColor: horizonTheme.selection
            selectedTextColor: horizonTheme.selectionText
            background: Rectangle {
                radius: 8
                color: horizonTheme.input
                border.width: 2
                border.color: renameField.activeFocus ? horizonTheme.focus : horizonTheme.borderStrong
            }
            onAccepted: renameDialog.accept()
        }

        Label {
            Layout.fillWidth: true
            text: driveService.nameHint(drivesPage.renameFsType())
            visible: text.length > 0
            color: horizonTheme.secondary
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }

        Label {
            objectName: "driveRenameProblem"
            Layout.fillWidth: true
            text: renameDialog.check.problem.length > 0 ? renameDialog.check.problem
                : renameDialog.check.name !== renameField.text
                    ? "It will be shown as “" + renameDialog.check.name + "”." : ""
            visible: text.length > 0 && renameField.text.length > 0
            color: renameDialog.check.problem.length > 0 ? horizonTheme.danger : horizonTheme.secondary
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        function accept() {
            if (check.problem.length > 0)
                return
            var path = drivesPage.renamePath()
            if (path.length === 0)
                return
            close()
            drivesPage.problemDrive = ""
            var card = drivesPage.menuCard
            var part = drivesPage.menuPart
            var name = renameField.text
            drivesPage.retry = function() {
                drivesPage.menuCard = card
                drivesPage.menuPart = part
                drivesPage.problemDrive = ""
                driveService.rename(path, name)
            }
            if (!driveService.rename(path, name))
                notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
        }

        buttons: [
            ChipButton { text: "Cancel"; onClicked: renameDialog.close() },
            ChipButton {
                text: "Rename"
                strong: true
                enabled: renameDialog.check.problem.length === 0
                onClicked: renameDialog.accept()
            }
        ]
    }

    // ------------------------------------------------------------------
    // Format (step D2)
    // ------------------------------------------------------------------

    HorizonDialog {
        id: formatDialog

        objectName: "formatDialog"
        title: "Format “" + (drivesPage.formatCheck.title || "") + "”"
        width: Math.min(560, (Overlay.overlay ? Overlay.overlay.width : 560) - 40)

        property string chosen: ""
        property string problem: ""
        property var check: driveService.checkName(nameField.text, chosen)
        property var chosenInfo: {
            var list = drivesPage.formatCheck.choices || []
            for (var i = 0; i < list.length; i++)
                if (list[i].key === chosen)
                    return list[i]
            return ({})
        }
        property bool ready: chosenInfo.available === true
            && check.problem.length === 0
            && confirmField.text === (drivesPage.formatCheck.confirmName || "")

        function start() {
            chosen = drivesPage.formatCheck.defaultChoice || ""
            nameField.text = drivesPage.formatCheck.suggestedName || ""
            confirmField.text = ""
            problem = ""
            open()
        }

        onOpened: confirmField.forceActiveFocus()

        function accept() {
            if (!ready)
                return
            var info = driveService.formatCard(drivesPage.formatCheck.drivePath, chosen,
                                               nameField.text, confirmField.text)
            if (info.problem && info.problem.length > 0) {
                problem = info.problem
                return
            }
            drivesPage.formatToken = info.token
            drivesPage.formattingName = drivesPage.formatCheck.title || ""
            close()
            formatApproval.show(info)
        }

        // What's on the drive now.
        Label {
            objectName: "formatContents"
            Layout.fillWidth: true
            text: (drivesPage.formatCheck.sizeText || "") + " · "
                + (drivesPage.formatCheck.contentsText || "")
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        Rectangle {
            Layout.fillWidth: true
            visible: (drivesPage.formatCheck.backupWarning || "").length > 0
            implicitHeight: backupLabel.implicitHeight + 16
            radius: 9
            color: horizonTheme.subtle
            border.color: horizonTheme.warning
            border.width: 2

            Label {
                id: backupLabel

                objectName: "formatBackupWarning"
                anchors.fill: parent
                anchors.margins: 8
                text: "⚠  " + (drivesPage.formatCheck.backupWarning || "")
                font.pixelSize: 14
                font.weight: Font.DemiBold
                color: horizonTheme.warning
                wrapMode: Text.Wrap
            }
        }

        Label {
            text: "How will you use it?"
            color: horizonTheme.textStrong
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }

        Repeater {
            model: drivesPage.formatCheck.choices || []

            delegate: Button {
                id: choiceButton

                required property var modelData

                Layout.fillWidth: true
                enabled: modelData.available
                checkable: true
                checked: formatDialog.chosen === modelData.key
                focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.title + ". " + modelData.explanation
                    + (modelData.why.length > 0 ? " " + modelData.why : "")
                onClicked: formatDialog.chosen = modelData.key
                Keys.onReturnPressed: formatDialog.chosen = modelData.key
                Keys.onEnterPressed: formatDialog.chosen = modelData.key

                contentItem: RowLayout {
                    spacing: 10

                    Label {
                        Layout.alignment: Qt.AlignTop
                        Layout.preferredWidth: 20
                        horizontalAlignment: Text.AlignHCenter
                        text: choiceButton.checked ? "◉" : "○"
                        font.pixelSize: 18
                        color: choiceButton.enabled ? horizonTheme.accentStrong : horizonTheme.muted
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2

                        Label {
                            Layout.fillWidth: true
                            text: choiceButton.modelData.title
                                + (choiceButton.modelData.key === "exfat" ? "  ·  Recommended" : "")
                            font.pixelSize: 14
                            font.weight: Font.DemiBold
                            color: choiceButton.enabled ? horizonTheme.textStrong : horizonTheme.muted
                            wrapMode: Text.Wrap
                        }

                        Label {
                            Layout.fillWidth: true
                            text: choiceButton.modelData.why.length > 0
                                ? choiceButton.modelData.why : choiceButton.modelData.explanation
                            font.pixelSize: 12
                            color: choiceButton.modelData.why.length > 0
                                ? horizonTheme.warning : horizonTheme.secondary
                            wrapMode: Text.Wrap
                        }
                    }
                }

                background: Rectangle {
                    radius: 9
                    color: choiceButton.checked ? horizonTheme.subtle
                        : choiceButton.hovered ? horizonTheme.surfaceHover : "transparent"
                    border.color: choiceButton.activeFocus ? horizonTheme.focus
                        : choiceButton.checked ? horizonTheme.accent : horizonTheme.border
                    border.width: choiceButton.activeFocus ? 2 : 1
                }
            }
        }

        // "Install missing tools": a choice that needs a free package gets a button.
        Repeater {
            model: (drivesPage.formatCheck.choices || []).filter(function(c) {
                return !c.available && (c.package || "").length > 0 })

            delegate: RowLayout {
                required property var modelData

                Layout.fillWidth: true
                spacing: 10

                Label {
                    Layout.fillWidth: true
                    text: modelData.title + " needs the free “" + modelData.package + "” package."
                    font.pixelSize: 13
                    color: horizonTheme.text
                    wrapMode: Text.Wrap
                }

                ToolInstallButton {
                    packageName: modelData.package
                    onInstalled: {
                        drivesPage.resumeChoice = modelData.key
                        driveService.prepareFormat(drivesPage.formatCheck.drivePath)
                    }
                }
            }
        }

        Label {
            text: "New name"
            color: horizonTheme.textStrong
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }

        TextField {
            id: nameField

            objectName: "formatNameField"
            Layout.fillWidth: true
            Layout.preferredHeight: 40
            font.pixelSize: 15
            color: horizonTheme.text
            selectionColor: horizonTheme.selection
            selectedTextColor: horizonTheme.selectionText
            Accessible.name: "New name for the drive"
            background: Rectangle {
                radius: 8
                color: horizonTheme.input
                border.width: 2
                border.color: nameField.activeFocus ? horizonTheme.focus : horizonTheme.borderStrong
            }
        }

        Label {
            objectName: "formatNameProblem"
            Layout.fillWidth: true
            text: formatDialog.check.problem.length > 0 ? formatDialog.check.problem
                : formatDialog.check.name !== nameField.text
                    ? "It will be shown as “" + formatDialog.check.name + "”."
                    : (formatDialog.chosenInfo.hint || "")
            visible: text.length > 0
            color: formatDialog.check.problem.length > 0 ? horizonTheme.danger : horizonTheme.secondary
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }

        Label {
            Layout.fillWidth: true
            text: "To confirm, type the drive's name exactly: “"
                + (drivesPage.formatCheck.confirmName || "") + "”"
            color: horizonTheme.textStrong
            font.pixelSize: 14
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
        }

        TextField {
            id: confirmField

            objectName: "formatConfirmField"
            Layout.fillWidth: true
            Layout.preferredHeight: 40
            font.pixelSize: 15
            color: horizonTheme.text
            selectionColor: horizonTheme.selection
            selectedTextColor: horizonTheme.selectionText
            Accessible.name: "Type " + (drivesPage.formatCheck.confirmName || "") + " to confirm"
            background: Rectangle {
                radius: 8
                color: horizonTheme.input
                border.width: 2
                border.color: confirmField.activeFocus ? horizonTheme.focus : horizonTheme.borderStrong
            }
            onAccepted: formatDialog.accept()
        }

        Label {
            objectName: "formatProblem"
            Layout.fillWidth: true
            text: formatDialog.problem
            visible: text.length > 0
            color: horizonTheme.danger
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        buttons: [
            ChipButton { text: "Cancel"; onClicked: formatDialog.close() },
            ChipButton {
                objectName: "formatButton"
                text: "Format…"
                strong: true
                enabled: formatDialog.ready && !driveService.working
                onClicked: formatDialog.accept()
            }
        ]
    }

    // The normal approval card: nothing is erased until Approve.
    ApprovalCard {
        id: formatApproval

        objectName: "formatApproval"

        onApproved: function(actionId) {
            var token = drivesPage.formatToken
            drivesPage.formatToken = ""
            if (driveService.format(token))
                drivesPage.formatting = true
            else
                notificationManager.show("Please wait: Everstead is still busy with a drive. Nothing was changed.", "info")
        }
        onCancelled: function(actionId) {
            driveService.cancelFormat(drivesPage.formatToken)
            drivesPage.formatToken = ""
            notificationManager.show("Cancelled. Nothing was changed.", "info")
        }
    }

    // Progress. There's no Cancel: a format can't be stopped halfway safely.
    Popup {
        id: formatProgress

        objectName: "formatProgress"
        parent: Overlay.overlay
        anchors.centerIn: Overlay.overlay
        width: Math.min(440, (Overlay.overlay ? Overlay.overlay.width : 440) - 40)
        visible: drivesPage.formatting
        modal: true
        closePolicy: Popup.NoAutoClose
        padding: 24

        background: Rectangle {
            radius: 14
            color: horizonTheme.overlay
            border.color: horizonTheme.borderStrong
        }

        Overlay.modal: Rectangle {
            color: horizonTheme.isDark ? "#99000000" : "#66000000"
        }

        contentItem: ColumnLayout {
            spacing: 12

            RowLayout {
                spacing: 12

                BusyIndicator {
                    running: formatProgress.visible
                    implicitWidth: 36
                    implicitHeight: 36
                }

                Label {
                    Layout.fillWidth: true
                    text: "Formatting “" + drivesPage.formattingName + "”"
                    font.pixelSize: 18
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.Wrap
                }
            }

            Label {
                Layout.fillWidth: true
                text: driveService.formatStep.length > 0 ? driveService.formatStep : "Checking the drive again…"
                font.pixelSize: 14
                color: horizonTheme.text
                wrapMode: Text.Wrap
            }

            Label {
                Layout.fillWidth: true
                text: "Please don't unplug the drive until this is done."
                font.pixelSize: 13
                color: horizonTheme.muted
                wrapMode: Text.Wrap
            }
        }
    }
}
