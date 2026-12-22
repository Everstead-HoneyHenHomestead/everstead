// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The right-click menu for files and folders, with its dialogs.
// One copy lives in Main.qml; My Files and Home search use it.
// Everything that changes files goes through fileActions (Python), which
// only works inside the home folder and only ever moves things to the Trash.
// With several items selected (My Files), the menu acts on all of them:
// Open (asks first for more than 5), Cut, Copy, Move to Trash (one approval
// line) and Properties (count and total size). Rename and Open with are for
// one item only.
Item {
    id: fileMenu

    // The item the menu was opened for: {path, name, is_dir}, or null for
    // a folder's empty space (then only Paste is offered).
    property var entry: null
    // Every item the menu acts on (the selection), [entry] for one item.
    property var entries: []
    readonly property int count: entries.length
    readonly property bool several: entries.length > 1
    // Where Paste puts things.
    property string pasteFolder: ""
    property bool fromMyFiles: false

    // The page decides how to open things and show folders.
    signal openRequested(var entry)
    // Several items at once (My Files only).
    signal openManyRequested(var entries)
    signal showInFolderRequested(string path)

    function parentFolder(path) {
        return path.substring(0, path.lastIndexOf("/"))
    }

    // Open the menu for an entry, at a point inside anchorItem.
    function openFor(anEntry, anchorItem, x, y, options) {
        entry = anEntry
        entries = options && options.entries && options.entries.length > 0 ? options.entries
            : (anEntry ? [anEntry] : [])
        fromMyFiles = !!(options && options.fromMyFiles)
        // A folder: paste into it. A file: paste next to it. Empty space: the page's folder.
        if (anEntry)
            pasteFolder = anEntry.is_dir ? anEntry.path : parentFolder(anEntry.path)
        else
            pasteFolder = options && options.pasteFolder ? options.pasteFolder : ""
        menu.popup(anchorItem, x, y)
    }

    function pathsOf(list) {
        return list.map(function(e) { return e.path })
    }

    // Keyboard shortcuts in My Files use these directly.
    function copyEntries(list) {
        if (!list || list.length === 0)
            return
        fileActions.setClipboard(pathsOf(list), "copy")
        notificationManager.show(list.length === 1
            ? "Copied \"" + list[0].name + "\". Paste it here or in your Files app."
            : "Copied " + list.length + " items. Paste them here or in your Files app.", "info")
    }

    function cutEntries(list) {
        if (!list || list.length === 0)
            return
        fileActions.setClipboard(pathsOf(list), "cut")
        notificationManager.show(list.length === 1
            ? "Cut \"" + list[0].name + "\". Paste it where you want to move it."
            : "Cut " + list.length + " items. Paste them where you want to move them.", "info")
    }

    function copy(anEntry) { copyEntries([anEntry]) }
    function cut(anEntry) { cutEntries([anEntry]) }

    // Open: one item as before; several open together, asking first above 5.
    function openEntries(list) {
        if (!list || list.length === 0)
            return
        if (list.length === 1) {
            openRequested(list[0])
            return
        }
        if (list.length > 5) {
            entries = list
            openManyDialog.open()
            return
        }
        openManyRequested(list)
    }

    // Move to Trash: one item at once; several after one approval line.
    function trashEntries(list) {
        if (!list || list.length === 0)
            return
        if (list.length === 1) {
            fileActions.moveToTrash([list[0].path])
            return
        }
        entries = list
        trashDialog.open()
    }

    function showPropertiesOf(list) {
        if (!list || list.length === 0)
            return
        if (list.length === 1) {
            showProperties(list[0])
            return
        }
        entries = list
        entry = null
        propertiesDialog.details = ({ name: list.length + " items", loading: true, several: true })
        propertiesDialog.open()
        fileActions.propertiesOf(pathsOf(list))
    }

    // Python says so if there are no files on the clipboard (text is never pasted as files).
    function pasteInto(folder) {
        if (fileActions.busy)
            return
        fileActions.paste(folder)
    }

    function rename(anEntry) {
        entry = anEntry
        renameField.text = anEntry.name
        renameError.text = ""
        renameDialog.open()
        renameField.forceActiveFocus()
        // Select the name without its extension, as file managers do.
        var dot = anEntry.is_dir ? -1 : anEntry.name.lastIndexOf(".")
        renameField.select(0, dot > 0 ? dot : anEntry.name.length)
    }

    function moveToTrash(anEntry) {
        trashEntries([anEntry])
    }

    function showProperties(anEntry) {
        entry = anEntry
        propertiesDialog.details = ({ name: anEntry.name, loading: true })
        propertiesDialog.open()
        fileActions.properties(anEntry.path)
    }

    function chooseApp(anEntry) {
        // A Windows program is never opened with an app: show its card instead.
        if (!anEntry.is_dir && windowsPrograms.isWindowsProgram(anEntry.path)) {
            windowsPrograms.open(anEntry.path)
            return
        }
        entry = anEntry
        openWithDialog.apps = []
        openWithDialog.loading = true
        openWithDialog.open()
        fileActions.openWithChoices(anEntry.path)
    }

    ThemedMenu {
        id: menu

        // A line saying how many items the menu acts on.
        ThemedMenuItem {
            objectName: "selectionCountItem"
            visible: fileMenu.several
            enabled: false
            text: fileMenu.count + " items selected"
        }
        ThemedMenuItem {
            objectName: "openItem"
            text: fileMenu.several ? "Open " + fileMenu.count + " items"
                : fileMenu.entry && fileMenu.entry.is_dir ? "Open folder" : "Open"
            shortcutText: fileMenu.fromMyFiles ? "Enter" : ""
            visible: fileMenu.entry !== null
            onTriggered: fileMenu.openEntries(fileMenu.entries)
        }
        ThemedMenuItem {
            text: "Open with…"
            visible: fileMenu.entry !== null && !fileMenu.entry.is_dir && !fileMenu.several
            onTriggered: fileMenu.chooseApp(fileMenu.entry)
        }
        MenuSeparator { visible: fileMenu.entry !== null }
        ThemedMenuItem {
            text: "Cut"
            shortcutText: fileMenu.fromMyFiles ? "Ctrl+X" : ""
            visible: fileMenu.entry !== null
            onTriggered: fileMenu.cutEntries(fileMenu.entries)
        }
        ThemedMenuItem {
            text: "Copy"
            shortcutText: fileMenu.fromMyFiles ? "Ctrl+C" : ""
            visible: fileMenu.entry !== null
            onTriggered: fileMenu.copyEntries(fileMenu.entries)
        }
        ThemedMenuItem {
            text: fileMenu.entry && fileMenu.entry.is_dir && !fileMenu.several ? "Paste into this folder" : "Paste here"
            shortcutText: fileMenu.fromMyFiles ? "Ctrl+V" : ""
            enabled: fileActions.clipboardCount > 0 && !fileActions.busy
                && fileMenu.pasteFolder.length > 0
            onTriggered: fileMenu.pasteInto(fileMenu.pasteFolder)
        }
        MenuSeparator { visible: fileMenu.entry !== null }
        ThemedMenuItem {
            text: "Rename…"
            shortcutText: fileMenu.fromMyFiles ? "F2" : ""
            visible: fileMenu.entry !== null && !fileMenu.several
            onTriggered: fileMenu.rename(fileMenu.entry)
        }
        ThemedMenuItem {
            text: "Move to Trash"
            shortcutText: fileMenu.fromMyFiles ? "Delete" : ""
            visible: fileMenu.entry !== null
            onTriggered: fileMenu.trashEntries(fileMenu.entries)
        }
        MenuSeparator { visible: fileMenu.entry !== null }
        ThemedMenuItem {
            text: "Show in folder"
            visible: fileMenu.entry !== null && !fileMenu.several
            onTriggered: fileMenu.showInFolderRequested(fileMenu.entry.path)
        }
        ThemedMenuItem {
            text: "Properties"
            visible: fileMenu.entry !== null
            onTriggered: fileMenu.showPropertiesOf(fileMenu.entries)
        }
    }

    // Rename -----------------------------------------------------------

    HorizonDialog {
        id: renameDialog

        title: "Rename"

        Label {
            text: fileMenu.entry ? "New name for \"" + fileMenu.entry.name + "\":" : ""
            color: horizonTheme.text
            font.pixelSize: 14
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }

        TextField {
            id: renameField

            objectName: "renameField"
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
            onTextChanged: renameError.text = fileActions.nameProblem(text)
            onAccepted: renameDialog.accept()
        }

        Label {
            id: renameError
            objectName: "renameError"
            visible: text.length > 0
            Layout.fillWidth: true
            color: horizonTheme.danger
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        function accept() {
            var problem = fileActions.nameProblem(renameField.text)
            if (problem.length > 0) {
                renameError.text = problem
                return
            }
            if (renameField.text === fileMenu.entry.name) {
                renameDialog.close()
                return
            }
            fileActions.rename(fileMenu.entry.path, renameField.text)
        }

        buttons: [
            ChipButton { text: "Cancel"; onClicked: renameDialog.close() },
            ChipButton {
                text: "Rename"
                strong: true
                enabled: renameError.text.length === 0
                onClicked: renameDialog.accept()
            }
        ]
    }

    // Paste: names that already exist ----------------------------------
    // Asked one name at a time; "Do this for the rest" answers every name
    // still to come, so twenty clashes aren't twenty questions.

    HorizonDialog {
        id: conflictDialog

        objectName: "conflictDialog"

        property string folder: ""
        property var names: []
        property int index: 0
        property var choices: ({})
        readonly property int remaining: names.length - index - 1

        function start(aFolder, someNames) {
            folder = aFolder
            names = someNames
            index = 0
            choices = ({})
            restBox.checked = false
            open()
        }

        // "replace" or "keep_both" for this name (and the rest, if ticked).
        function choose(policy) {
            var updated = choices
            var last = restBox.checked ? names.length - 1 : index
            for (var i = index; i <= last; i++)
                updated[names[i]] = policy
            choices = updated
            if (last >= names.length - 1) {
                decided = true
                close()
                fileActions.pasteWithChoices(folder, choices)
            } else {
                index = last + 1
                restBox.checked = false
                keepBothButton.forceActiveFocus()
            }
        }

        property bool decided: false
        onAboutToShow: decided = false
        onClosed: {
            if (!decided)
                fileActions.cancelPendingPaste()
        }

        title: names.length > 0 ? "\"" + names[index] + "\" is already here" : ""

        Label {
            Layout.fillWidth: true
            visible: conflictDialog.names.length > 1
            text: (conflictDialog.index + 1) + " of " + conflictDialog.names.length + " names that are already here."
            color: horizonTheme.text
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        Label {
            Layout.fillWidth: true
            text: "Replace moves the old one to the Trash, so you can still get it back. "
                + "Keep both gives the new one a different name, like \"name (2)\". "
                + "Cancel pastes nothing."
            color: horizonTheme.secondary
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }

        CheckBox {
            id: restBox

            objectName: "conflictRestBox"
            Layout.fillWidth: true
            visible: conflictDialog.remaining > 0
            text: "Do this for the rest (" + conflictDialog.remaining
                + (conflictDialog.remaining === 1 ? " more)" : " more)")

            contentItem: Label {
                leftPadding: restBox.indicator.width + restBox.spacing
                text: restBox.text
                font.pixelSize: 14
                color: horizonTheme.textStrong
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.Wrap
            }
        }

        // All three always show at full width (never squeezed out of view).
        buttons: [
            ChipButton {
                objectName: "conflictCancel"
                text: "Cancel"
                Layout.minimumWidth: implicitWidth
                onClicked: conflictDialog.close()
            },
            ChipButton {
                objectName: "conflictReplace"
                text: "Replace"
                Layout.minimumWidth: implicitWidth
                onClicked: conflictDialog.choose("replace")
            },
            ChipButton {
                id: keepBothButton
                objectName: "conflictKeepBoth"
                text: "Keep both"
                strong: true
                Layout.minimumWidth: implicitWidth
                onClicked: conflictDialog.choose("keep_both")
            }
        ]

        onOpened: keepBothButton.forceActiveFocus()
    }

    // Several items: Open (more than 5) and Move to Trash ask first ------

    HorizonDialog {
        id: openManyDialog

        objectName: "openManyDialog"
        title: "Open " + fileMenu.count + " items?"

        Label {
            Layout.fillWidth: true
            text: "Each file opens in its own app, so this may open a lot of windows."
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        buttons: [
            ChipButton { text: "Cancel"; onClicked: openManyDialog.close() },
            ChipButton {
                id: openManyButton
                text: "Open " + fileMenu.count + " items"
                strong: true
                onClicked: {
                    openManyDialog.close()
                    fileMenu.openManyRequested(fileMenu.entries)
                }
            }
        ]

        onOpened: openManyButton.forceActiveFocus()
    }

    HorizonDialog {
        id: trashDialog

        objectName: "trashDialog"
        title: fileActions.trashQuestion(fileMenu.count)

        Label {
            Layout.fillWidth: true
            text: "You can get them back from the Trash."
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        buttons: [
            ChipButton {
                id: trashCancel
                text: "Cancel"
                onClicked: trashDialog.close()
            },
            ChipButton {
                objectName: "trashConfirm"
                text: "Move to Trash"
                strong: true
                onClicked: {
                    trashDialog.close()
                    fileActions.moveToTrash(fileMenu.pathsOf(fileMenu.entries))
                }
            }
        ]

        onOpened: trashCancel.forceActiveFocus()
    }

    // Properties --------------------------------------------------------

    HorizonDialog {
        id: propertiesDialog

        property var details: ({})

        title: details.name || "Properties"

        Repeater {
            model: [
                ["Type", propertiesDialog.details.count > 1 ? "" : propertiesDialog.details.type],
                ["Size", propertiesDialog.details.loading ? "Working it out…" : propertiesDialog.details.size],
                ["Contains", propertiesDialog.details.several || propertiesDialog.details.count > 1
                    ? propertiesDialog.details.type : ""],
                ["Location", propertiesDialog.details.location],
                ["Changed", propertiesDialog.details.modified]
            ]

            delegate: RowLayout {
                required property var modelData
                Layout.fillWidth: true
                visible: !!(modelData[1] || propertiesDialog.details.loading)
                spacing: 12

                Label {
                    Layout.preferredWidth: 80
                    Layout.alignment: Qt.AlignTop
                    text: modelData[0]
                    color: horizonTheme.muted
                    font.pixelSize: 14
                }
                Label {
                    Layout.fillWidth: true
                    text: modelData[1] || ""
                    color: horizonTheme.text
                    font.pixelSize: 14
                    wrapMode: Text.WrapAnywhere
                }
            }
        }

        Label {
            visible: propertiesDialog.details.ok === false
            text: propertiesDialog.details.message || ""
            color: horizonTheme.danger
            font.pixelSize: 13
        }

        buttons: [
            ChipButton {
                id: propertiesClose
                text: "Close"
                strong: true
                onClicked: propertiesDialog.close()
            }
        ]

        onOpened: propertiesClose.forceActiveFocus()
    }

    // Open with ---------------------------------------------------------

    HorizonDialog {
        id: openWithDialog

        property var apps: []
        property bool loading: false

        title: fileMenu.entry ? "Open \"" + fileMenu.entry.name + "\" with…" : "Open with…"

        Label {
            visible: openWithDialog.loading || openWithDialog.apps.length === 0
            text: openWithDialog.loading ? "Looking for apps…"
                : "None of your apps say they can open this kind of file."
            color: horizonTheme.secondary
            font.pixelSize: 14
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }

        ListView {
            id: appList

            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, 300)
            clip: true
            spacing: 4
            model: openWithDialog.apps
            keyNavigationEnabled: true
            activeFocusOnTab: true

            delegate: ChipButton {
                required property var modelData
                width: appList.width
                text: modelData.name
                onClicked: {
                    var message = fileActions.openWith(fileMenu.entry.path, modelData.desktop_id)
                    if (message.indexOf("Windows program:") !== 0)
                        notificationManager.show(message, message.indexOf("Opening") === 0 ? "success" : "error")
                    openWithDialog.close()
                }
            }
        }

        buttons: [
            ChipButton { text: "Cancel"; onClicked: openWithDialog.close() }
        ]
    }

    // Copy progress ----------------------------------------------------

    Popup {
        id: progressPopup

        objectName: "pasteProgress"
        parent: Overlay.overlay
        x: (Overlay.overlay ? Overlay.overlay.width : 800) / 2 - width / 2
        y: (Overlay.overlay ? Overlay.overlay.height : 600) - height - 30
        width: 460
        padding: 16
        closePolicy: Popup.NoAutoClose
        visible: fileActions.busy

        property real fraction: 0
        property string text: "Working…"

        background: Rectangle {
            radius: 12
            color: horizonTheme.overlay
            border.color: horizonTheme.borderStrong
        }

        contentItem: ColumnLayout {
            spacing: 8

            Label {
                Layout.fillWidth: true
                text: progressPopup.text
                color: horizonTheme.text
                font.pixelSize: 13
                elide: Text.ElideMiddle
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                Rectangle {
                    Layout.fillWidth: true
                    height: 8
                    radius: 4
                    color: horizonTheme.subtle

                    Rectangle {
                        width: parent.width * progressPopup.fraction
                        height: parent.height
                        radius: 4
                        color: horizonTheme.accent
                    }
                }

                ChipButton {
                    text: "Cancel"
                    onClicked: fileActions.cancelPaste()
                }
            }
        }
    }

    // Results from Python ----------------------------------------------

    Connections {
        target: fileActions

        function onPasteNeedsChoice(folder, names) {
            conflictDialog.start(folder, names)
        }

        function onPasteProgress(fraction, text) {
            progressPopup.fraction = fraction
            progressPopup.text = text
        }

        function onPasteFinished(result) {
            progressPopup.fraction = 0
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }

        function onRenameFinished(result) {
            if (result.ok) {
                renameDialog.close()
                notificationManager.show(result.message, "success")
            } else {
                renameError.text = result.message
            }
        }

        function onTrashFinished(result) {
            notificationManager.show(result.message, result.ok ? "success" : "error")
        }

        function onPropertiesReady(details) {
            if (fileMenu.entry && details.path === fileMenu.entry.path || details.ok === false
                    || (propertiesDialog.details.several && details.count > 0))
                propertiesDialog.details = details
        }

        function onOpenWithReady(path, apps) {
            openWithDialog.apps = apps
            openWithDialog.loading = false
        }
    }
}
