// SPDX-License-Identifier: GPL-3.0-or-later
import QtCore
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Passwords: the password vault (docs/design/VAULT.md, steps V1 and V2).
// Everything comes from `vault` (horizon/vault/service.py); this page only
// shows it. Typed passwords are passed straight on and the fields cleared.
Page {
    id: vaultPage

    objectName: "vaultPage"

    property var pageStack
    property string screen: vault.screen
    property bool showRecovery: false
    property bool showChangePassword: false
    // The printer picked in the kit's "Choose a printer" list.
    property string chosenPrinter: ""
    property string backupNote: ""
    // The login editor (V2): open, and the id of the login being changed ("" = new).
    property bool editorOpen: false
    // Bringing in logins from another KeePass vault: the chosen files (URLs).
    property bool showImport: false
    property string importFile: ""
    property string importKeyFile: ""
    property string editId: ""
    // Browser autofill: connections KeePassXC saved in the vault (-1: locked, can't look).
    property int autofillConnections: -1
    readonly property var autofillActions: ["set_up_browser_autofill", "turn_off_browser_autofill",
                                           "open_autofill_extension_page"]

    function refreshAutofill() {
        autofill.refresh()
        autofillConnections = vault.browserConnectionCount()
    }

    // Autofill changes are registered actions: the runner decides on the card.
    function requestAutofill(actionId) {
        if (actionRunner.request(actionId) === "card")
            autofillApproval.show(actionRunner.actionInfo(actionId))
    }

    // "Get KeePassXC…": Main searches Software and opens the app's page if found.
    signal softwareRequested(string search, string appId, string source, string note)
    // Brave autofill works only with KeePassXC from the system's software (0.6.49).
    readonly property string keepassxcAptNote: "Choose \u201cYour system's software (apt)\u201d: it's the "
        + "version that can fill in passwords in Brave. The Flathub and Snap versions are sealed off "
        + "from your browser, so Everstead can't set them up for autofill."

    // Any use of the page restarts the auto-lock countdown.
    function used() { vault.touch() }

    function clearFields() {
        var fields = [createPassword, createRepeat, unlockPassword, recoveryWords,
                      recoveryPassword, recoveryRepeat, confirmFirst, confirmSecond,
                      finishPassword, currentPassword, newPassword, newRepeat,
                      editTitle, editUsername, editPassword, editUrl, editNotes, importPassword]
        for (var i = 0; i < fields.length; i++)
            fields[i].text = ""
    }

    function openEditor(loginId) {
        vault.clearMessage()
        var details = loginId.length > 0 ? vault.loginDetails(loginId) : ({})
        if (loginId.length > 0 && !details.id)
            return
        editId = loginId
        editTitle.text = details.title || ""
        editUsername.text = details.username || ""
        editPassword.revealed = false
        editPassword.text = loginId.length > 0 ? vault.passwordFor(loginId) : ""
        editUrl.text = details.url || ""
        editNotes.text = details.notes || ""
        editorOpen = true
        vaultScroll.ScrollBar.vertical.position = 0
        editTitle.forceActiveFocus()
    }

    function closeImport() {
        importPassword.text = ""
        importFile = ""
        importKeyFile = ""
        showImport = false
    }

    function fileName(url) {
        var text = decodeURIComponent(url.toString())
        return text.substring(text.lastIndexOf("/") + 1)
    }

    // Close the editor and forget what was typed. A save keeps its "is saved" note.
    function closeEditor(keepNote) {
        var fields = [editTitle, editUsername, editPassword, editUrl, editNotes]
        for (var i = 0; i < fields.length; i++)
            fields[i].text = ""
        editPassword.revealed = false
        editorOpen = false
        editId = ""
        if (!keepNote)
            vault.clearMessage()
    }

    Component.onCompleted: {
        vault.refresh()
        vault.clearMessage()
        refreshAutofill()
    }

    Component.onDestruction: {
        clearFields()
        vault.clearMessage()
    }

    // When the printer list arrives, pick the usual printer.
    Connections {
        target: vault

        function onPrintChanged() {
            var list = vault.printers
            var keep = false
            for (var i = 0; i < list.length; i++)
                if (list[i].name === vaultPage.chosenPrinter)
                    keep = true
            if (!keep)
                vaultPage.chosenPrinter = list.length > 0 ? list[0].name : ""
        }

        function onLoginsChanged() {
            // A finished import (its Undo appears): forget the other vault's password.
            if (vaultPage.showImport && vault.importUndoName.length > 0)
                vaultPage.closeImport()
        }

        function onLoginSaved(loginId) {
            vaultPage.closeEditor(true)
        }
    }

    // The extension and KeePassXC change outside Everstead: look again now and then.
    Timer {
        interval: 5000
        repeat: true
        running: vaultPage.visible && autofillCard.visible
        onTriggered: vaultPage.refreshAutofill()
    }

    Connections {
        target: actionRunner
        function onResultChanged() { vaultPage.refreshAutofill() }
    }

    ApprovalCard {
        id: autofillApproval
        objectName: "autofillApproval"
        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
    }

    onScreenChanged: {
        refreshAutofill()
        clearFields()
        closeEditor(true)
        closeImport()
        showChangePassword = false
        if (screen !== "locked")
            showRecovery = false
    }

    HoverHandler {
        onPointChanged: vaultPage.used()
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    // A password box: hidden while typing, with Show/Hide. Nothing in it is
    // remembered by input methods.
    component SecretField: TextField {
        id: secret

        property bool revealed: false

        Layout.fillWidth: true
        Layout.maximumWidth: 460
        echoMode: revealed ? TextInput.Normal : TextInput.Password
        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
        font.pixelSize: 16
        color: horizonTheme.text
        placeholderTextColor: horizonTheme.muted
        selectionColor: horizonTheme.selection
        selectedTextColor: horizonTheme.selectionText
        rightPadding: showButton.width + 14
        onTextEdited: vaultPage.used()

        background: Rectangle {
            implicitHeight: 42
            radius: 9
            color: horizonTheme.subtleAlt
            border.color: secret.activeFocus ? horizonTheme.accent : horizonTheme.border
        }

        Button {
            id: showButton
            anchors.right: parent.right
            anchors.rightMargin: 4
            anchors.verticalCenter: parent.verticalCenter
            flat: true
            text: secret.revealed ? "Hide" : "Show"
            font.pixelSize: 13
            focusPolicy: Qt.NoFocus
            onClicked: secret.revealed = !secret.revealed
        }
    }

    component PlainField: TextField {
        id: plain

        Layout.fillWidth: true
        Layout.maximumWidth: 460
        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
        font.pixelSize: 16
        color: horizonTheme.text
        placeholderTextColor: horizonTheme.muted
        selectionColor: horizonTheme.selection
        selectedTextColor: horizonTheme.selectionText
        onTextEdited: vaultPage.used()

        background: Rectangle {
            implicitHeight: 42
            radius: 9
            color: horizonTheme.subtleAlt
            border.color: plain.activeFocus ? horizonTheme.accent : horizonTheme.border
        }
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

    component Problem: Label {
        Layout.fillWidth: true
        visible: text.length > 0
        font.pixelSize: 14
        font.weight: Font.DemiBold
        color: horizonTheme.danger
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
    }

    component StepLabel: Label {
        font.pixelSize: 13
        font.weight: Font.DemiBold
        color: horizonTheme.accentStrong
    }

    // ------------------------------------------------------------------
    // Dialogs
    // ------------------------------------------------------------------

    HorizonDialog {
        id: saveKitWarning

        objectName: "saveKitWarning"
        title: "Save your Recovery Kit as a file?"

        Body {
            text: "Anyone who finds this file can open your vault. A USB stick kept in a drawer is "
                + "fine. Your Desktop, Documents or an online folder is not."
        }

        buttons: [
            ChipButton {
                text: "Cancel"
                Layout.minimumWidth: implicitWidth
                onClicked: saveKitWarning.close()
            },
            ChipButton {
                objectName: "saveKitChooseButton"
                text: "Choose where to save…"
                strong: true
                Layout.minimumWidth: implicitWidth
                onClicked: {
                    saveKitWarning.close()
                    saveKitDialog.open()
                }
            }
        ]
    }

    FileDialog {
        id: saveKitDialog

        title: "Save your Recovery Kit"
        fileMode: FileDialog.SaveFile
        nameFilters: ["PDF files (*.pdf)"]
        defaultSuffix: "pdf"
        // The note shows on the kit card (vault.kitNote).
        onAccepted: vault.saveKitAsFile(selectedFile.toString())
    }

    FileDialog {
        id: importFileDialog

        title: "Choose the KeePass vault to bring in"
        fileMode: FileDialog.OpenFile
        // File patterns, not file types: without KeePassXC installed the PC
        // doesn't know what a .kdbx file is. Capitals are allowed (.KDBX).
        nameFilters: ["KeePass vaults (*.[kK][dD][bB][xX])", "All files (*)"]
        currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
        onAccepted: vaultPage.importFile = selectedFile.toString()
    }

    FileDialog {
        id: importKeyDialog

        title: "Choose the vault's key file"
        fileMode: FileDialog.OpenFile
        // Key files can be called anything (.key, .keyx or no extension): All files first.
        nameFilters: ["All files (*)", "Key files (*.[kK][eE][yY] *.[kK][eE][yY][xX])"]
        currentFolder: StandardPaths.writableLocation(StandardPaths.HomeLocation)
        onAccepted: vaultPage.importKeyFile = selectedFile.toString()
    }

    FolderDialog {
        id: backupFolderDialog

        title: "Choose a folder for vault backups"
        onAccepted: {
            vaultPage.backupNote = vault.setBackupFolder(selectedFolder.toString())
        }
    }

    HorizonDialog {
        id: newKeyDialog

        objectName: "newKeyDialog"
        title: "Make a new Recovery Kit?"

        Body {
            text: "Do this if someone may have seen your kit. Everstead shows a new kit first; once "
                + "you've printed it and typed 2 words back, the old kit stops opening your vault."
        }

        buttons: [
            ChipButton {
                text: "Cancel"
                Layout.minimumWidth: implicitWidth
                onClicked: newKeyDialog.close()
            },
            ChipButton {
                objectName: "newKeyContinue"
                text: "Make a new kit"
                strong: true
                Layout.minimumWidth: implicitWidth
                onClicked: {
                    newKeyDialog.close()
                    vault.startKeyChange()
                }
            }
        ]
    }

    HorizonDialog {
        id: startOverDialog

        title: "Start a new vault?"

        Body {
            text: "Your old vault file can't be found, so its unlock file is no use on its own. "
                + "Everstead moves it to the Trash and you can set up a new vault. Any backups you "
                + "have still open with your old Recovery Kit."
        }

        buttons: [
            ChipButton {
                text: "Cancel"
                Layout.minimumWidth: implicitWidth
                onClicked: startOverDialog.close()
            },
            ChipButton {
                text: "Start a new vault"
                strong: true
                Layout.minimumWidth: implicitWidth
                onClicked: {
                    startOverDialog.close()
                    var problem = vault.startOver()
                    if (problem.length > 0)
                        notificationManager.show(problem, "error")
                }
            }
        ]
    }

    // ------------------------------------------------------------------
    // The page
    // ------------------------------------------------------------------

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 30
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Button {
                text: "←  Back"
                font.pixelSize: 15
                visible: vaultPage.pageStack && vaultPage.pageStack.depth > 2
                onClicked: Navigation.goBack(vaultPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(vaultPage.pageStack)
            }

        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Label {
                Layout.fillWidth: true
                text: "Passwords"
                font.pixelSize: 34
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            ChipButton {
                objectName: "lockNowButton"
                visible: ["unlocked", "kit", "confirm", "backupFolder", "finishChange"]
                    .indexOf(vaultPage.screen) !== -1
                text: "Lock now"
                onClicked: vault.lock()
            }
        }

        Label {
            Layout.fillWidth: true
            text: "Your logins, locked in a standard KeePass vault that only your password or your "
                + "Recovery Kit can open. Nothing is sent anywhere."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        Rectangle {
            Layout.fillWidth: true
            visible: vault.doneMessage.length > 0
            implicitHeight: doneLabel.implicitHeight + 20
            radius: 10
            color: horizonTheme.surface
            border.color: horizonTheme.good

            Label {
                id: doneLabel
                objectName: "vaultDoneMessage"
                anchors.fill: parent
                anchors.margins: 10
                anchors.leftMargin: 14
                text: vault.doneMessage
                font.pixelSize: 14
                color: horizonTheme.text
                wrapMode: Text.WordWrap
            }
        }

        ScrollView {
            id: vaultScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: vaultScroll.availableWidth
                spacing: 16

                // ---------------- Setup ----------------
                Card {
                    objectName: "setupCard"
                    visible: vaultPage.screen === "setup"

                    StepLabel { text: "Step 1 of 4" }
                    Heading { text: "Set up your password vault" }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: ruleLabel.implicitHeight + 24
                        radius: 10
                        color: horizonTheme.subtleAlt
                        border.color: horizonTheme.warning

                        Label {
                            id: ruleLabel
                            anchors.fill: parent
                            anchors.margins: 12
                            text: "The one rule: if you lose both your everyday password and your "
                                + "Recovery Kit, nobody can open your vault. Not you, not Everstead, "
                                + "not anyone. That's what keeps it safe, so Everstead helps you make "
                                + "a paper kit next."
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            wrapMode: Text.WordWrap
                        }
                    }

                    Body {
                        text: "1. Choose an everyday password (you'll type it to open your vault on this PC).\n"
                            + "2. Print your Recovery Kit: 8 words that open the vault if you forget it.\n"
                            + "3. Type 2 of the words back, to be sure the kit is right.\n"
                            + "4. Choose where backups go."
                    }

                    SecretField {
                        id: createPassword
                        objectName: "createPassword"
                        placeholderText: "Everyday password"
                    }

                    SecretField {
                        id: createRepeat
                        objectName: "createRepeat"
                        placeholderText: "Type it again"
                        onAccepted: createButton.clicked()
                    }

                    Note {
                        text: "Use at least 8 characters. A short sentence you'll remember works well, "
                            + "like “our dog sleeps on the green sofa”."
                    }

                    Problem { text: vaultPage.screen === "setup" ? vault.message : "" }

                    Note {
                        text: "Already use KeePassXC or a KeePass phone app? Once your vault is ready, "
                            + "you can bring those logins in."
                    }

                    ChipButton {
                        id: createButton
                        objectName: "createVaultButton"
                        text: vault.busy ? "Creating your vault…" : "Create my vault"
                        strong: true
                        enabled: !vault.busy && createPassword.text.length > 0
                        onClicked: {
                            if (vault.create(createPassword.text, createRepeat.text))
                                vaultPage.clearFields()
                        }
                    }
                }

                // ---------------- The Recovery Kit ----------------
                Card {
                    objectName: "kitCard"
                    visible: vaultPage.screen === "kit"

                    StepLabel {
                        text: vault.kitPurpose === "change" ? "New Recovery Key" : "Step 2 of 4"
                    }
                    Heading { text: "Your Recovery Kit" }

                    Body {
                        text: vault.kitPurpose === "change"
                            ? "These 8 new words will replace your old kit. Print them, or write them "
                              + "down carefully, before you go on."
                            : "These 8 words open your vault if you forget your everyday password or "
                              + "this PC stops working. Print them, or write them down carefully."
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: wordGrid.implicitHeight + 36
                        radius: 12
                        color: horizonTheme.subtleAlt
                        border.color: horizonTheme.borderStrong

                        GridLayout {
                            id: wordGrid
                            objectName: "kitWordGrid"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 18
                            columns: 2
                            rowSpacing: 10
                            columnSpacing: 30
                            flow: GridLayout.TopToBottom
                            rows: 4

                            Repeater {
                                model: vault.kitWords

                                delegate: RowLayout {
                                    required property string modelData
                                    required property int index
                                    spacing: 10

                                    Label {
                                        text: (index + 1) + "."
                                        Layout.preferredWidth: 28
                                        horizontalAlignment: Text.AlignRight
                                        font.pixelSize: 18
                                        color: horizonTheme.muted
                                    }

                                    Label {
                                        objectName: "kitWord"
                                        text: modelData
                                        textFormat: Text.PlainText
                                        font.pixelSize: 26
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                    }
                                }
                            }
                        }
                    }

                    Note {
                        text: "Typed together (for KeePassXC): " + vault.kitTyped
                            + "\nMade on " + vault.kitDate
                            + ". Keep it with your important papers, not on your computer."
                    }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            objectName: "printKitButton"
                            text: "Print…"
                            strong: true
                            enabled: vault.printState === ""
                            onClicked: vault.choosePrinter()
                        }

                        ChipButton {
                            objectName: "saveKitButton"
                            text: "Save as a file…"
                            enabled: vault.printState === ""
                            onClicked: saveKitWarning.open()
                        }
                    }

                    // Choose a printer: part of the page, never a separate
                    // window, so it can't hide anywhere or block Everstead.
                    Rectangle {
                        objectName: "printerChooser"
                        Layout.fillWidth: true
                        visible: vault.printState !== ""
                        implicitHeight: chooserColumn.implicitHeight + 32
                        radius: 12
                        color: horizonTheme.subtleAlt
                        border.color: horizonTheme.borderStrong

                        ColumnLayout {
                            id: chooserColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 16
                            spacing: 8

                            Label {
                                Layout.fillWidth: true
                                text: vault.printState === "looking" ? "Looking for printers…"
                                    : vault.printState === "printing" ? "Sending the page to the printer…"
                                    : "Choose a printer"
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                wrapMode: Text.WordWrap
                            }

                            Repeater {
                                model: vault.printers

                                delegate: RadioButton {
                                    required property var modelData
                                    objectName: "printerChoice"
                                    enabled: vault.printState === "choose"
                                    checked: vaultPage.chosenPrinter === modelData.name
                                    text: modelData.label
                                        + (modelData.isDefault ? " (your usual printer)" : "")
                                        + (modelData.ready ? "" : " (paused)")
                                    font.pixelSize: 15
                                    onClicked: vaultPage.chosenPrinter = modelData.name
                                }
                            }

                            RowLayout {
                                spacing: 10

                                ChipButton {
                                    objectName: "printKitNowButton"
                                    text: vault.printState === "printing" ? "Printing…" : "Print"
                                    strong: true
                                    enabled: vault.printState === "choose" && vaultPage.chosenPrinter !== ""
                                    onClicked: vault.printKitOn(vaultPage.chosenPrinter)
                                }

                                ChipButton {
                                    objectName: "printCancelButton"
                                    text: "Cancel"
                                    enabled: vault.printState === "looking" || vault.printState === "choose"
                                    onClicked: vault.cancelPrint()
                                }
                            }
                        }
                    }

                    Note {
                        objectName: "kitNote"
                        visible: text.length > 0
                        text: vault.kitNote
                        color: horizonTheme.text
                    }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            objectName: "kitDoneButton"
                            text: "I've printed it or written it down"
                            onClicked: vault.continueToConfirm()
                        }

                        ChipButton {
                            visible: vault.kitPurpose === "change"
                            text: "Cancel"
                            onClicked: vault.cancelKeyChange()
                        }
                    }
                }

                // ---------------- Confirm 2 words ----------------
                Card {
                    objectName: "confirmCard"
                    visible: vaultPage.screen === "confirm"

                    StepLabel {
                        text: vault.kitPurpose === "change" ? "New Recovery Key" : "Step 3 of 4"
                    }
                    Heading { text: "Check your kit" }

                    Body {
                        text: "Look at your paper and type two of the words, so Everstead knows the kit is "
                            + "right. Your vault can't be used until this is done."
                    }

                    Label {
                        text: vault.confirmPositions.length === 2
                            ? "Word " + vault.confirmPositions[0] : ""
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    PlainField {
                        id: confirmFirst
                        objectName: "confirmFirst"
                        placeholderText: vault.confirmPositions.length === 2
                            ? "Word " + vault.confirmPositions[0] + " on your kit" : ""
                    }

                    Label {
                        text: vault.confirmPositions.length === 2
                            ? "Word " + vault.confirmPositions[1] : ""
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    PlainField {
                        id: confirmSecond
                        objectName: "confirmSecond"
                        placeholderText: vault.confirmPositions.length === 2
                            ? "Word " + vault.confirmPositions[1] + " on your kit" : ""
                        onAccepted: confirmButton.clicked()
                    }

                    Problem { text: vaultPage.screen === "confirm" ? vault.message : "" }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            id: confirmButton
                            objectName: "confirmKitButton"
                            text: "Check"
                            strong: true
                            enabled: !vault.busy
                            onClicked: vault.confirmKit(confirmFirst.text, confirmSecond.text)
                        }

                        ChipButton {
                            text: "Show my kit again"
                            onClicked: vault.showKitAgain()
                        }

                        ChipButton {
                            visible: vault.kitPurpose === "change"
                            text: "Cancel"
                            onClicked: vault.cancelKeyChange()
                        }
                    }
                }

                // ---------------- Backup folder (setup) ----------------
                Card {
                    objectName: "backupFolderCard"
                    visible: vaultPage.screen === "backupFolder"

                    StepLabel { text: "Step 4 of 4" }
                    Heading { text: "Where should backups go?" }

                    Body {
                        text: "After every change Everstead saves an encrypted copy of your vault to a folder "
                            + "you choose, and keeps the last 10. A USB stick or another drive is best: "
                            + "if this PC's drive fails, your passwords are still safe. Your Recovery Kit "
                            + "opens a backup on any computer."
                    }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            objectName: "chooseBackupButton"
                            text: "Choose a folder…"
                            strong: true
                            onClicked: backupFolderDialog.open()
                        }

                        ChipButton {
                            objectName: "backupLaterButton"
                            text: "Later"
                            onClicked: vault.skipBackupFolder()
                        }
                    }
                }

                // ---------------- Locked ----------------
                Card {
                    objectName: "lockedCard"
                    visible: vaultPage.screen === "locked"

                    Heading { text: "Your vault is locked" }

                    Body {
                        objectName: "setupUnfinishedNote"
                        visible: vault.setupUnfinished
                        text: "Setting up your vault isn't finished yet. Unlock it with your everyday "
                            + "password to carry on where you stopped."
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: vault.canUseEverydayPassword && !vaultPage.showRecovery
                        spacing: 12

                        SecretField {
                            id: unlockPassword
                            objectName: "unlockPassword"
                            placeholderText: "Everyday password"
                            onAccepted: unlockButton.clicked()
                        }

                        Problem { text: vaultPage.screen === "locked" && !vaultPage.showRecovery ? vault.message : "" }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                id: unlockButton
                                objectName: "unlockButton"
                                text: vault.busy ? "Unlocking…" : "Unlock"
                                strong: true
                                enabled: !vault.busy && unlockPassword.text.length > 0
                                onClicked: {
                                    vault.unlock(unlockPassword.text)
                                    unlockPassword.text = ""
                                }
                            }

                            ChipButton {
                                objectName: "useRecoveryKeyButton"
                                text: "Forgot it? Use my Recovery Key"
                                onClicked: {
                                    vault.clearMessage()
                                    vaultPage.showRecovery = true
                                }
                            }
                        }

                        Note {
                            text: "It locks by itself after " + vault.autoLockMinutes
                                + (screenLock.lockDetected
                                   ? " minutes without use, and whenever your screen locks or the PC sleeps."
                                   : " minutes without use, and when the PC sleeps. (Everstead can't tell "
                                     + "when the screen locks on this desktop.)")
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: !vault.canUseEverydayPassword || vaultPage.showRecovery
                        spacing: 12

                        Body {
                            text: vault.canUseEverydayPassword
                                ? "Type the 8 words from your Recovery Kit. Capitals and spaces don't matter. "
                                  + "Then choose a new everyday password."
                                : "This PC's unlock file is missing, so your everyday password can't open the "
                                  + "vault. Type the 8 words from your Recovery Kit and choose a new everyday password."
                        }

                        PlainField {
                            id: recoveryWords
                            objectName: "recoveryWords"
                            Layout.maximumWidth: 760
                            placeholderText: "The 8 words from your kit"
                        }

                        SecretField {
                            id: recoveryPassword
                            objectName: "recoveryPassword"
                            placeholderText: "New everyday password"
                        }

                        SecretField {
                            id: recoveryRepeat
                            objectName: "recoveryRepeat"
                            placeholderText: "Type it again"
                            onAccepted: recoverButton.clicked()
                        }

                        Problem { text: vaultPage.screen === "locked" && (vaultPage.showRecovery || !vault.canUseEverydayPassword) ? vault.message : "" }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                id: recoverButton
                                objectName: "recoverButton"
                                text: vault.busy ? "Opening…" : "Open and set new password"
                                strong: true
                                enabled: !vault.busy && recoveryWords.text.length > 0
                                onClicked: {
                                    if (vault.recover(recoveryWords.text, recoveryPassword.text,
                                                      recoveryRepeat.text))
                                        vaultPage.clearFields()
                                }
                            }

                            ChipButton {
                                visible: vault.canUseEverydayPassword
                                text: "Back"
                                onClicked: {
                                    vault.clearMessage()
                                    vaultPage.showRecovery = false
                                    vaultPage.clearFields()
                                }
                            }
                        }
                    }
                }

                // ---------------- Finish changing the Recovery Key ----------------
                Card {
                    objectName: "finishChangeCard"
                    visible: vaultPage.screen === "finishChange"

                    StepLabel { text: "New Recovery Key" }
                    Heading { text: "Last step: type your everyday password" }

                    Body {
                        text: "Everstead now locks your vault with the new key. After this, the old kit "
                            + "no longer opens it."
                    }

                    SecretField {
                        id: finishPassword
                        objectName: "finishPassword"
                        placeholderText: "Everyday password"
                        onAccepted: finishButton.clicked()
                    }

                    Problem { text: vaultPage.screen === "finishChange" ? vault.message : "" }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            id: finishButton
                            objectName: "finishChangeButton"
                            text: vault.busy ? "Changing…" : "Change my Recovery Key"
                            strong: true
                            enabled: !vault.busy && finishPassword.text.length > 0
                            onClicked: {
                                vault.finishKeyChange(finishPassword.text)
                                finishPassword.text = ""
                            }
                        }

                        ChipButton {
                            text: "Cancel"
                            onClicked: vault.cancelKeyChange()
                        }
                    }
                }

                // ---------------- Missing vault file ----------------
                Card {
                    objectName: "missingCard"
                    visible: vaultPage.screen === "missing"

                    Heading { text: "Everstead can't find your vault file" }

                    Body {
                        text: "The vault file in Everstead's folder is gone, so there's nothing to unlock. "
                            + "If you have a backup, your Recovery Kit still opens it in KeePassXC."
                    }

                    ChipButton {
                        text: "Start a new vault…"
                        onClicked: startOverDialog.open()
                    }
                }

                // ---------------- Unlocked: the logins ----------------
                Card {
                    objectName: "loginsCard"
                    visible: vaultPage.screen === "unlocked" && !vaultPage.editorOpen

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Heading {
                            text: vault.loginTotal === 1 ? "1 login" : vault.loginTotal + " logins"
                        }

                        ChipButton {
                            objectName: "addLoginButton"
                            strong: true
                            enabled: !vault.busy
                            text: "Add a login"
                            onClicked: vaultPage.openEditor("")
                        }
                    }

                    PlainField {
                        id: loginSearch

                        objectName: "loginSearch"
                        visible: vault.loginTotal > 0
                        placeholderText: "Search by name, username or website"
                        onTextChanged: vault.setSearch(text)
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: vault.undoTitle.length > 0
                        spacing: 10

                        Body {
                            objectName: "undoNote"
                            text: "“" + vault.undoTitle + "” is in the vault's Recycle Bin."
                        }

                        ChipButton {
                            objectName: "undoDeleteButton"
                            enabled: !vault.busy
                            text: "Undo"
                            onClicked: vault.undoDelete()
                        }
                    }

                    Problem {
                        objectName: "loginsProblem"
                        text: vaultPage.screen === "unlocked" && !vaultPage.editorOpen && !vaultPage.showImport
                              ? vault.message : ""
                    }

                    Body {
                        visible: vault.loginTotal === 0
                        text: "Your vault is empty. Choose “Add a login” to save your first one."
                    }

                    Body {
                        visible: vault.loginTotal > 0 && vault.logins.length === 0
                        text: "No logins match “" + vault.search + "”."
                    }

                    Repeater {
                        model: vault.logins

                        delegate: ColumnLayout {
                            required property var modelData
                            required property int index

                            Layout.fillWidth: true
                            spacing: 4

                            Rectangle {
                                Layout.fillWidth: true
                                visible: index > 0
                                height: 1
                                color: horizonTheme.divider
                            }

                            Label {
                                objectName: "loginTitle"
                                Layout.fillWidth: true
                                text: modelData.title
                                textFormat: Text.PlainText
                                font.pixelSize: 16
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                elide: Text.ElideRight
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: text.length > 0
                                text: [modelData.username, modelData.url, modelData.folder]
                                    .filter(function(part) { return part.length > 0 }).join("  ·  ")
                                textFormat: Text.PlainText
                                font.pixelSize: 13
                                color: horizonTheme.muted
                                elide: Text.ElideRight
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 8

                                ChipButton {
                                    objectName: "copyPasswordButton"
                                    enabled: !vault.busy
                                    text: "Copy password"
                                    onClicked: vault.copyPassword(modelData.id)
                                }

                                ChipButton {
                                    objectName: "copyUsernameButton"
                                    visible: modelData.username.length > 0
                                    enabled: !vault.busy
                                    text: "Copy username"
                                    onClicked: vault.copyUsername(modelData.id)
                                }

                                ChipButton {
                                    objectName: "editLoginButton"
                                    enabled: !vault.busy
                                    text: "Edit"
                                    onClicked: vaultPage.openEditor(modelData.id)
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: horizonTheme.divider }

                    Label {
                        text: "KeePassXC"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    Note {
                        objectName: "keepassxcNote"
                        text: vault.keepassxc === "snap"
                            ? "The Snap version of KeePassXC can't open your vault, because it can't "
                              + "read hidden folders. Remove it in Software, then get KeePassXC from "
                              + "your system's software (apt): that version opens your vault and also "
                              + "works with Brave autofill."
                            : vault.keepassxc.length > 0
                            ? "Opens your vault in KeePassXC, a free password app with more features, "
                              + "without typing your Recovery Key. Everstead locks its own copy while you "
                              + "use it, so changes aren't lost."
                            : "KeePassXC is a free password app that opens this same vault, with more "
                              + "features. It isn't installed on this PC."
                    }

                    ChipButton {
                        objectName: "openKeePassXCButton"
                        visible: vault.keepassxc === "system" || vault.keepassxc === "flatpak"
                        enabled: !vault.busy
                        text: "Open in KeePassXC"
                        onClicked: vault.openInKeePassXC()
                    }

                    ChipButton {
                        objectName: "getKeePassXCButton"
                        visible: vault.keepassxc === "" || vault.keepassxc === "snap"
                        text: "Get KeePassXC…"
                        onClicked: vaultPage.softwareRequested("KeePassXC", "org.keepassxc.KeePassXC",
                            vault.keepassxc === "snap" ? "apt" : "",
                            vault.keepassxc === "snap" ? vaultPage.keepassxcAptNote : "")
                    }
                }

                // ---------------- Unlocked: bring in another KeePass vault ----------------
                Card {
                    objectName: "importCard"
                    visible: vaultPage.screen === "unlocked" && !vaultPage.editorOpen

                    Heading { text: "Bring in logins from another vault" }

                    Note {
                        text: "Already use KeePassXC or a KeePass phone app? Everstead can copy those logins "
                            + "into this vault, where your Recovery Kit protects them. Your old file is "
                            + "only read, never changed."
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: vault.importUndoName.length > 0
                        spacing: 10

                        Body {
                            objectName: "importUndoNote"
                            text: "Just brought in: the folder “" + vault.importUndoName + "”."
                        }

                        ChipButton {
                            objectName: "undoImportButton"
                            enabled: !vault.busy
                            text: "Undo"
                            onClicked: vault.undoImport()
                        }
                    }

                    ChipButton {
                        objectName: "showImportButton"
                        visible: !vaultPage.showImport
                        text: "Choose a vault file…"
                        onClicked: {
                            vault.clearMessage()
                            vaultPage.showImport = true
                            importFileDialog.open()
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: vaultPage.showImport
                        spacing: 10

                        RowLayout {
                            spacing: 10

                            Body {
                                objectName: "importFileName"
                                Layout.fillWidth: false
                                text: vaultPage.importFile.length > 0 ? vaultPage.fileName(vaultPage.importFile)
                                                                      : "No file chosen yet."
                            }

                            ChipButton {
                                text: vaultPage.importFile.length > 0 ? "Choose another…" : "Choose a file…"
                                onClicked: importFileDialog.open()
                            }
                        }

                        StepLabel { text: "That vault's master password" }

                        SecretField {
                            id: importPassword

                            objectName: "importPassword"
                        }

                        RowLayout {
                            spacing: 10

                            Note {
                                Layout.fillWidth: false
                                text: vaultPage.importKeyFile.length > 0
                                    ? "Key file: " + vaultPage.fileName(vaultPage.importKeyFile)
                                    : "Only if that vault also needs a key file:"
                            }

                            ChipButton {
                                objectName: "chooseKeyFileButton"
                                text: vaultPage.importKeyFile.length > 0 ? "Choose another…" : "Choose key file…"
                                onClicked: importKeyDialog.open()
                            }

                            ChipButton {
                                visible: vaultPage.importKeyFile.length > 0
                                text: "No key file"
                                onClicked: vaultPage.importKeyFile = ""
                            }
                        }

                        Problem {
                            objectName: "importProblem"
                            text: vaultPage.screen === "unlocked" && vaultPage.showImport ? vault.message : ""
                        }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                objectName: "importButton"
                                strong: true
                                enabled: !vault.busy && vaultPage.importFile.length > 0
                                text: vault.busy ? "Bringing them in…" : "Bring in logins"
                                onClicked: {
                                    // Like Unlock: the box empties after each try, so typing
                                    // again never adds to a hidden wrong password (Dec 11).
                                    if (vault.importVault(vaultPage.importFile, importPassword.text,
                                                          vaultPage.importKeyFile)) {
                                        importPassword.text = ""
                                        importPassword.forceActiveFocus()
                                    }
                                }
                            }

                            ChipButton {
                                objectName: "cancelImportButton"
                                text: "Cancel"
                                onClicked: {
                                    vaultPage.closeImport()
                                    vault.clearMessage()
                                }
                            }
                        }
                    }
                }

                // ---------------- Browser autofill (through KeePassXC) ----------------
                Card {
                    id: autofillCard
                    objectName: "autofillCard"
                    visible: (vaultPage.screen === "unlocked" || vaultPage.screen === "locked")
                             && !vaultPage.editorOpen

                    property var st: autofill.status
                    property bool hasKeePassXC: st.keepassxc === "system"
                    property bool ready: hasKeePassXC && st.brave === true && st.keepassxcReady === true
                                         && st.extensionAdded === true
                    property var result: actionRunner.lastResult
                    property bool ours: result && vaultPage.autofillActions.indexOf(result.actionId) >= 0

                    Heading { text: "Fill in passwords in Brave (optional)" }

                    Note {
                        objectName: "autofillIntro"
                        text: "Optional. Autofill works through KeePassXC: the KeePassXC-Browser extension in "
                            + "Brave fills in your logins while your vault is open in KeePassXC. Setting it up "
                            + "only changes KeePassXC's and Brave's settings for you: it doesn't change any "
                            + "network or internet settings."
                    }

                    Body {
                        objectName: "autofillState"
                        font.weight: Font.DemiBold
                        text: autofillCard.st.brave === false
                            ? "Autofill needs Brave for now. Firefox is next."
                            : autofillCard.ready && autofillCard.st.keepassxcOpen === true
                            ? "Autofill is on: KeePassXC is open."
                            : autofillCard.ready
                            ? "Autofill is set up. It works while your vault is open in KeePassXC: "
                              + "unlock it here and click Open in KeePassXC."
                            : "Follow these steps once."
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        visible: autofillCard.st.brave === true

                        StepLabel {
                            objectName: "autofillStep1"
                            text: (autofillCard.hasKeePassXC ? "✓ " : "1. ") + "Get KeePassXC"
                        }
                        Note {
                            visible: !autofillCard.hasKeePassXC
                            text: autofillCard.st.keepassxc === "flatpak"
                                ? "You have the Flatpak version of KeePassXC. Everstead can't set it up "
                                  + "for Brave yet: in KeePassXC open Settings, then Browser Integration, "
                                  + "and tick Brave."
                                : "KeePassXC is a free password app that opens this same vault."
                        }
                        ChipButton {
                            objectName: "autofillGetKeePassXC"
                            visible: autofillCard.st.keepassxc === "" || autofillCard.st.keepassxc === "snap"
                            text: "Get KeePassXC…"
                            onClicked: vaultPage.softwareRequested("KeePassXC", "org.keepassxc.KeePassXC",
                                                                   "apt", vaultPage.keepassxcAptNote)
                        }

                        StepLabel {
                            objectName: "autofillStep2"
                            text: (autofillCard.st.keepassxcReady === true ? "✓ " : "2. ")
                                  + "Set up KeePassXC for Brave"
                        }
                        Note {
                            visible: !autofillCard.hasKeePassXC
                            text: "You can do this once KeePassXC is installed."
                        }
                        ChipButton {
                            objectName: "setUpAutofillButton"
                            visible: autofillCard.hasKeePassXC && autofillCard.st.keepassxcReady !== true
                            enabled: !actionRunner.busy
                            text: "Set up KeePassXC for Brave…"
                            onClicked: vaultPage.requestAutofill("set_up_browser_autofill")
                        }

                        StepLabel {
                            objectName: "autofillStep3"
                            text: (autofillCard.st.extensionAdded === true ? "✓ " : "3. ")
                                  + "Add KeePassXC-Browser to Brave"
                        }
                        Note {
                            visible: autofillCard.st.extensionAdded !== true
                            text: "Opens the extension's page in the Chrome Web Store (uses the internet). "
                                + "Click “Add to Brave”, then “Add extension”."
                        }
                        ChipButton {
                            objectName: "openExtensionPageButton"
                            visible: autofillCard.st.extensionAdded !== true
                            enabled: !actionRunner.busy
                            text: "Open the extension page in Brave"
                            onClicked: vaultPage.requestAutofill("open_autofill_extension_page")
                        }

                        StepLabel {
                            objectName: "autofillStep4"
                            text: (vaultPage.autofillConnections > 0 ? "✓ " : "4. ") + "Connect Brave to your vault"
                        }
                        Note {
                            objectName: "autofillConnectNote"
                            visible: vaultPage.autofillConnections <= 0
                            font.weight: Font.DemiBold
                            color: horizonTheme.text
                            // Dec 11: Connect fails ("Message encryption failed") unless
                            // KeePassXC is open with the vault unlocked.
                            text: "Before you click Connect, KeePassXC must be open with your vault "
                                + "unlocked. Otherwise the extension says “Message encryption failed”."
                        }
                        Note {
                            visible: vaultPage.autofillConnections <= 0
                            text: (autofillCard.st.keepassxcOpen === true
                                   ? "KeePassXC is open: check your vault is unlocked in it. "
                                   : vaultPage.screen === "unlocked"
                                   ? "Click Open in KeePassXC below (Everstead locks its own copy). "
                                   : "Unlock your vault here first, then click Open in KeePassXC. ")
                                + "Then in Brave, click the KeePassXC-Browser icon (under the puzzle "
                                + "piece if you don't see it), then Connect. KeePassXC asks for a name: "
                                + "type Brave and click Save. You only do this once."
                        }
                        ChipButton {
                            objectName: "autofillOpenKeePassXCButton"
                            visible: vaultPage.screen === "unlocked" && autofillCard.hasKeePassXC
                                     && autofillCard.st.keepassxcOpen !== true
                                     && vaultPage.autofillConnections <= 0
                            enabled: !vault.busy
                            text: "Open in KeePassXC"
                            onClicked: vault.openInKeePassXC()
                        }
                    }

                    Note {
                        objectName: "autofillNotYet"
                        visible: (autofillCard.st.notYet || []).length > 0
                        text: "Not supported yet: " + (autofillCard.st.notYet || []).join(", ")
                            + ". Flatpak and Snap browsers are sealed off from other apps and need extra "
                            + "setup. Firefox is next."
                    }

                    Body {
                        objectName: "autofillResult"
                        visible: autofillCard.ours && text.length > 0
                        color: autofillCard.ours && autofillCard.result.status === "done"
                               ? horizonTheme.text : horizonTheme.danger
                        text: autofillCard.ours ? autofillCard.result.message : ""
                    }

                    ChipButton {
                        objectName: "turnOffAutofillButton"
                        visible: autofillCard.st.setUpByHorizon === true
                        enabled: !actionRunner.busy
                        text: "Turn off autofill setup…"
                        onClicked: vaultPage.requestAutofill("turn_off_browser_autofill")
                    }
                }

                // ---------------- Unlocked: add or edit a login ----------------
                Card {
                    objectName: "loginEditor"
                    visible: vaultPage.screen === "unlocked" && vaultPage.editorOpen

                    Heading { text: vaultPage.editId.length > 0 ? "Edit login" : "Add a login" }

                    StepLabel { text: "Name" }

                    PlainField {
                        id: editTitle

                        objectName: "editTitle"
                        placeholderText: "For example: My bank"
                    }

                    StepLabel { text: "Username or email" }

                    PlainField {
                        id: editUsername

                        objectName: "editUsername"
                    }

                    StepLabel { text: "Password" }

                    SecretField {
                        id: editPassword

                        objectName: "editPassword"
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 10

                        ChipButton {
                            objectName: "generateButton"
                            text: "Make a strong password"
                            onClicked: {
                                editPassword.text = vault.generatePassword(lengthSlider.value,
                                                                           !noSymbols.checked)
                                editPassword.revealed = true
                            }
                        }

                        Label {
                            height: 38
                            verticalAlignment: Text.AlignVCenter
                            text: lengthSlider.value + " characters"
                            font.pixelSize: 14
                            color: horizonTheme.text
                        }

                        Slider {
                            id: lengthSlider

                            objectName: "lengthSlider"
                            height: 38
                            width: 160
                            from: 12
                            to: 40
                            stepSize: 1
                            snapMode: Slider.SnapAlways
                            value: vault.generatorDefault
                        }

                        CheckBox {
                            id: noSymbols

                            objectName: "noSymbols"
                            text: "Letters and numbers only"

                            contentItem: Label {
                                leftPadding: noSymbols.indicator.width + noSymbols.spacing
                                text: noSymbols.text
                                font.pixelSize: 14
                                color: horizonTheme.text
                                verticalAlignment: Text.AlignVCenter
                            }
                        }
                    }

                    StepLabel { text: "Website" }

                    PlainField {
                        id: editUrl

                        objectName: "editUrl"
                        placeholderText: "For example: https://mybank.com"
                    }

                    StepLabel { text: "Notes" }

                    TextArea {
                        id: editNotes

                        objectName: "editNotes"
                        Layout.fillWidth: true
                        Layout.maximumWidth: 460
                        Layout.preferredHeight: Math.max(84, implicitHeight)
                        wrapMode: TextEdit.Wrap
                        textFormat: TextEdit.PlainText
                        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                        font.pixelSize: 15
                        color: horizonTheme.text
                        selectionColor: horizonTheme.selection
                        selectedTextColor: horizonTheme.selectionText
                        onTextChanged: vaultPage.used()

                        background: Rectangle {
                            radius: 9
                            color: horizonTheme.subtleAlt
                            border.color: editNotes.activeFocus ? horizonTheme.accent : horizonTheme.border
                        }
                    }

                    Problem {
                        objectName: "editorProblem"
                        text: vaultPage.screen === "unlocked" && vaultPage.editorOpen ? vault.message : ""
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        ChipButton {
                            objectName: "saveLoginButton"
                            strong: true
                            enabled: !vault.busy
                            text: vault.busy ? "Saving…" : "Save"
                            onClicked: vault.saveLogin(vaultPage.editId, editTitle.text, editUsername.text,
                                                       editPassword.text, editUrl.text, editNotes.text)
                        }

                        ChipButton {
                            objectName: "cancelEditButton"
                            text: "Cancel"
                            onClicked: vaultPage.closeEditor()
                        }

                        Item { Layout.fillWidth: true }

                        ChipButton {
                            objectName: "deleteLoginButton"
                            visible: vaultPage.editId.length > 0
                            enabled: !vault.busy
                            text: "Delete"
                            onClicked: {
                                if (vault.deleteLogin(vaultPage.editId))
                                    vaultPage.closeEditor(true)
                            }
                        }
                    }
                }

                // ---------------- Vault settings ----------------
                Card {
                    objectName: "vaultSettingsCard"
                    visible: vaultPage.screen === "unlocked"

                    Heading { text: "Vault settings" }

                    Label {
                        text: "Lock after not using it for"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    RowLayout {
                        spacing: 10

                        Repeater {
                            model: [5, 15, 60]

                            delegate: ChipButton {
                                required property int modelData
                                objectName: "autoLock" + modelData
                                text: modelData === 60 ? "1 hour" : modelData + " minutes"
                                strong: vault.autoLockMinutes === modelData
                                onClicked: vault.setAutoLockMinutes(modelData)
                            }
                        }
                    }

                    Note {
                        text: "It also locks whenever your screen locks, the PC sleeps, or you log out."
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: horizonTheme.divider }

                    Label {
                        text: "Backups"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    Body {
                        objectName: "backupStatus"
                        text: vault.backupStatus
                    }

                    Note {
                        visible: vault.backupFolder.length > 0
                        text: "Folder: " + vault.backupFolder
                            + (vault.backupSameDrive
                               ? "\nThis folder is on the same drive as Everstead. A USB stick or another drive would be safer."
                               : "")
                    }

                    Note {
                        visible: vaultPage.backupNote.length > 0
                        text: vaultPage.backupNote
                        color: horizonTheme.text
                    }

                    RowLayout {
                        spacing: 10

                        ChipButton {
                            objectName: "changeBackupFolderButton"
                            text: vault.backupFolder.length > 0 ? "Choose another folder…" : "Choose a folder…"
                            onClicked: backupFolderDialog.open()
                        }

                        ChipButton {
                            objectName: "backupNowButton"
                            visible: vault.backupFolder.length > 0
                            enabled: !vault.busy
                            text: "Back up now"
                            onClicked: vault.backupNow()
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: vault.oldBackupCount > 0
                        spacing: 8

                        Note {
                            text: vault.oldBackupCount + (vault.oldBackupCount === 1 ? " backup was" : " backups were")
                                + " made with your old Recovery Key, so the old kit still opens "
                                + (vault.oldBackupCount === 1 ? "it." : "them.")
                        }

                        ChipButton {
                            objectName: "trashOldBackupsButton"
                            text: "Move them to the Trash"
                            onClicked: notificationManager.show(vault.moveOldBackupsToTrash(), "info")
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: horizonTheme.divider }

                    Label {
                        text: "Everyday password"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    ChipButton {
                        objectName: "changePasswordButton"
                        visible: !vaultPage.showChangePassword
                        text: "Change my everyday password…"
                        onClicked: {
                            vault.clearMessage()
                            vaultPage.showChangePassword = true
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: vaultPage.showChangePassword
                        spacing: 10

                        SecretField {
                            id: currentPassword
                            objectName: "currentPassword"
                            placeholderText: "Current everyday password"
                        }

                        SecretField {
                            id: newPassword
                            objectName: "newPassword"
                            placeholderText: "New everyday password"
                        }

                        SecretField {
                            id: newRepeat
                            objectName: "newRepeat"
                            placeholderText: "Type the new one again"
                            onAccepted: changePasswordSave.clicked()
                        }

                        Problem { text: vaultPage.showChangePassword ? vault.message : "" }

                        RowLayout {
                            spacing: 10

                            ChipButton {
                                id: changePasswordSave
                                objectName: "changePasswordSave"
                                text: vault.busy ? "Changing…" : "Change password"
                                strong: true
                                enabled: !vault.busy && currentPassword.text.length > 0
                                onClicked: {
                                    if (vault.changePassword(currentPassword.text, newPassword.text,
                                                             newRepeat.text)) {
                                        vaultPage.clearFields()
                                        vaultPage.showChangePassword = false
                                    }
                                }
                            }

                            ChipButton {
                                text: "Cancel"
                                onClicked: {
                                    vaultPage.clearFields()
                                    vault.clearMessage()
                                    vaultPage.showChangePassword = false
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: horizonTheme.divider }

                    Label {
                        text: "Recovery Kit"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    Note {
                        text: "If someone may have seen your kit, make a new one. The old one then stops "
                            + "opening your vault."
                    }

                    ChipButton {
                        objectName: "newKeyButton"
                        text: "Make a new Recovery Kit…"
                        onClicked: newKeyDialog.open()
                    }
                }

                RowLayout {
                    visible: vault.busy
                    spacing: 10

                    BusyIndicator {
                        running: vault.busy
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                    }

                    Label {
                        text: "Working… this takes a moment on purpose, to slow down anyone guessing."
                        font.pixelSize: 14
                        color: horizonTheme.text
                    }
                }
            }
        }
    }
}
