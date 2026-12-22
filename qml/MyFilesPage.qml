// SPDX-License-Identifier: GPL-3.0-or-later

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation
import "Selection.js" as Selection

Page {
    id: filesPage

    objectName: "myFilesPage"

    property var pageStack
    property var fileManager
    // The shared right-click menu (FileMenu.qml in Main.qml).
    property var fileMenu
    property string initialDirectory: ""
    // Select this item once the folder has loaded ("Show in folder").
    property string initialSelection: ""

    property string homePath: ""
    property string currentPath: ""
    // The top folder for Up: the home folder, or the drive being shown.
    property string rootPath: ""
    // The Drives page (a Component), when My Files can link to it.
    property var drivesPage: null
    property string statusMessage: ""

    property var shortcuts: []
    property var entries: []
    property var searchResults: []
    property var visibleEntries: []

    property string sortMode: "Name"
    property bool sortDescending: false
    property bool searchMode: false
    property bool searching: false
    property int searchRequestId: -1
    property string lastSearchQuery: ""

    // Selection: click selects one, Ctrl+click toggles, Shift+click selects a
    // range, Ctrl+A all, Esc none. selectedPaths is {path: true}, replaced
    // (never changed in place) so the rows update. selectedPath is the one
    // whose details show (the last one clicked).
    property var selectedPaths: ({})
    property int selectionCount: 0
    property int anchorIndex: -1
    property string selectedPath: ""
    property var selectedDetails: ({})
    property bool hasSelection: false

    function isSelected(path) {
        return selectedPaths[path] === true
    }

    function selectedEntries() {
        return visibleEntries.filter(function(e) { return selectedPaths[e.path] === true })
    }

    function setSelection(paths, currentIndex) {
        var map = {}
        for (var i = 0; i < paths.length; i++)
            map[paths[i]] = true
        selectedPaths = map
        selectionCount = paths.length
        if (currentIndex >= 0 && currentIndex < visibleEntries.length)
            fileList.currentIndex = currentIndex
        if (paths.length === 1) {
            showDetails(paths[0])
        } else {
            selectedPath = currentIndex >= 0 && currentIndex < visibleEntries.length
                && map[visibleEntries[currentIndex].path] ? visibleEntries[currentIndex].path : ""
            selectedDetails = ({})
            hasSelection = false
        }
    }

    function visiblePaths() {
        return visibleEntries.map(function(e) { return e.path })
    }

    function selectedList() {
        return selectedEntries().map(function(e) { return e.path })
    }

    // Use a new state from Selection.js: {selected, anchor, current}.
    function applySelection(state) {
        anchorIndex = state.anchor
        setSelection(state.selected, state.current)
        if (state.current >= 0)
            fileList.positionViewAtIndex(state.current, ListView.Contain)
    }

    function selectOnly(index) {
        if (index >= 0 && index < visibleEntries.length)
            applySelection(Selection.only(visiblePaths(), index))
    }

    function toggleAt(index) {
        applySelection(Selection.toggle(visiblePaths(), selectedList(), index))
    }

    function selectAll() {
        if (visibleEntries.length > 0)
            applySelection(Selection.all(visiblePaths(), fileList.currentIndex))
    }

    // A click on a row, with the keyboard modifiers held.
    function clickRow(index, modifiers) {
        applySelection(Selection.click(visiblePaths(), selectedList(), anchorIndex, index,
            !!(modifiers & Qt.ShiftModifier), !!(modifiers & Qt.ControlModifier)))
    }

    function rightClickRow(index) {
        applySelection(Selection.rightClick(visiblePaths(), selectedList(), anchorIndex, index))
    }

    // Open several items (from the menu or Enter): files open in their apps.
    function openEntries(list) {
        var files = list.filter(function(e) { return !e.is_dir })
        var folders = list.length - files.length
        var problems = 0
        for (var i = 0; i < files.length; i++) {
            var result = fileManager.open_file(files[i].path)
            if (result.indexOf("Opening:") !== 0 && result.indexOf("Windows program:") !== 0)
                problems++
        }
        var message = files.length > 0
            ? "Opening " + files.length + (files.length === 1 ? " file." : " files.") : ""
        if (problems > 0)
            message += " " + problems + (problems === 1 ? " file" : " files") + " couldn't be opened."
        if (folders > 0)
            message += (folders === 1 ? " The folder was" : " The " + folders + " folders were")
                + " left out: open folders one at a time."
        notificationManager.show(message.trim(), problems > 0 || files.length === 0 ? "info" : "success")
    }

    function openFile(path) {
        var result = fileManager.open_file(path)
        statusMessage = result

        if (result.indexOf("Windows program:") === 0) {
            statusMessage = ""          // the Windows-program card opens instead
        } else if (result.indexOf("Opening:") === 0) {
            notificationManager.show(result, "success")
        } else {
            notificationManager.show(result, "error")
        }
    }

    // Open a file, or go into a folder.
    function openEntry(entry) {
        if (entry.is_dir)
            loadDirectory(entry.path)
        else
            openFile(entry.path)
    }

    function selectedEntry() {
        for (var i = 0; i < visibleEntries.length; i++)
            if (visibleEntries[i].path === selectedPath)
                return visibleEntries[i]
        return null
    }

    function selectPath(path) {
        for (var i = 0; i < visibleEntries.length; i++) {
            if (visibleEntries[i].path === path) {
                selectOnly(i)
                return
            }
        }
    }

    // "Show in folder": open the item's folder with the item selected.
    function showInFolder(path) {
        loadDirectory(path.substring(0, path.lastIndexOf("/")))
        selectPath(path)
        fileList.forceActiveFocus()
    }

    // Load the folder again after a change, keeping the selection if it's still there.
    function reloadKeeping(path) {
        if (searchMode) {
            performSearch()
            return
        }
        var keepAll = path ? [path] : selectedEntries().map(function(e) { return e.path })
        loadDirectory(currentPath)
        if (keepAll.length === 1) {
            selectPath(keepAll[0])
        } else if (keepAll.length > 1) {
            var still = keepAll.filter(function(p) {
                return visibleEntries.some(function(e) { return e.path === p })
            })
            setSelection(still, -1)
        }
    }

    // Open the menu for the selected item (keyboard: Menu key or Shift+F10).
    function openMenuForSelection() {
        var chosen = selectedEntries()
        var entry = selectedEntry() || (chosen.length > 0 ? chosen[0] : null)
        var item = fileList.currentItem
        if (entry && item)
            fileMenu.openFor(entry, item, 40, item.height,
                { fromMyFiles: true, entries: chosen, pasteFolder: searchMode ? "" : currentPath })
        else if (!searchMode)
            fileMenu.openFor(null, fileList, 40, 20, { fromMyFiles: true, pasteFolder: currentPath })
    }

    // Arrow keys move; with Shift they extend the selection, with Ctrl they
    // move without changing it (then Space toggles the item).
    function moveCurrent(index, modifiers) {
        if (visibleEntries.length === 0)
            return
        applySelection(Selection.move(visiblePaths(), selectedList(), anchorIndex, fileList.currentIndex, index,
            !!(modifiers & Qt.ShiftModifier), !!(modifiers & Qt.ControlModifier)))
    }

    function handleListKey(event) {
        var chosen = selectedEntries()
        var entry = chosen.length === 1 ? chosen[0] : null
        var ctrl = event.modifiers & Qt.ControlModifier
        var current = fileList.currentIndex

        if (event.key === Qt.Key_Menu
                || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
            openMenuForSelection()
        } else if (event.key === Qt.Key_Down) {
            moveCurrent(current < 0 ? 0 : current + 1, event.modifiers)
        } else if (event.key === Qt.Key_Up) {
            moveCurrent(current < 0 ? 0 : current - 1, event.modifiers)
        } else if (event.key === Qt.Key_Home) {
            moveCurrent(0, event.modifiers)
        } else if (event.key === Qt.Key_End) {
            moveCurrent(visibleEntries.length - 1, event.modifiers)
        } else if (event.key === Qt.Key_Space && current >= 0) {
            toggleAt(current)
        } else if (ctrl && event.key === Qt.Key_A) {
            selectAll()
        } else if (event.key === Qt.Key_Escape && selectionCount > 0) {
            clearSelection()
        } else if (ctrl && event.key === Qt.Key_C && chosen.length > 0) {
            fileMenu.copyEntries(chosen)
        } else if (ctrl && event.key === Qt.Key_X && chosen.length > 0) {
            fileMenu.cutEntries(chosen)
        } else if (ctrl && event.key === Qt.Key_V && !searchMode) {
            fileMenu.pasteInto(currentPath)
        } else if (event.key === Qt.Key_F2 && entry) {
            fileMenu.rename(entry)
        } else if (event.key === Qt.Key_Delete && chosen.length > 0) {
            fileMenu.trashEntries(chosen)
        } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && chosen.length > 0) {
            if (chosen.length === 1)
                openEntry(chosen[0])
            else
                fileMenu.openEntries(chosen)
        } else if (event.key === Qt.Key_Backspace && !searchMode) {
            goUp()
        } else {
            return
        }
        event.accepted = true
    }

    Connections {
        target: fileActions

        function onRenameFinished(result) {
            if (result.ok)
                filesPage.reloadKeeping(result.path)
        }

        function onTrashFinished(result) {
            if (result.ok || result.paths.length > 0) {
                filesPage.clearSelection()
                filesPage.reloadKeeping("")
            }
        }

        function onPasteFinished(result) {
            if (result.folder === filesPage.currentPath || filesPage.searchMode)
                filesPage.reloadKeeping(result.paths.length > 0 ? result.paths[0] : "")
        }
    }

    function refreshVisibleEntries() {
        var source = searchMode ? searchResults : entries
        var sorted = source.slice(0)

        sorted.sort(function(a, b) {
            var comparison = 0

            if (sortMode === "Name") {
                if (a.is_dir !== b.is_dir)
                    comparison = a.is_dir ? -1 : 1
                else
                    comparison = a.name.toLowerCase().localeCompare(
                        b.name.toLowerCase()
                    )
            } else if (sortMode === "Type") {
                comparison = a.type.toLowerCase().localeCompare(
                    b.type.toLowerCase()
                )
            } else if (sortMode === "Size") {
                comparison = Number(a.size) - Number(b.size)
            } else if (sortMode === "Date modified") {
                comparison = Date.parse(a.modified) -
                    Date.parse(b.modified)
            }

            if (comparison === 0) {
                comparison = a.name.toLowerCase().localeCompare(
                    b.name.toLowerCase()
                )
            }

            return sortDescending ? -comparison : comparison
        })

        visibleEntries = sorted
    }

    function clearSelection() {
        selectedPaths = ({})
        selectionCount = 0
        anchorIndex = -1
        selectedPath = ""
        selectedDetails = ({})
        hasSelection = false
    }

    function showDetails(path) {
        var result = fileManager.get_file_details(path)

        if (result.ok) {
            selectedPath = path
            selectedDetails = result.details
            hasSelection = true
            statusMessage = ""
        } else {
            clearSelection()
            statusMessage = result.message
        }
    }

    function cancelPendingSearch() {
        if (searchRequestId !== -1)
            fileManager.cancel_search(searchRequestId)

        searchRequestId = -1
        searching = false
    }

    function loadDirectory(path) {
        var result = fileManager.list_directory(path)

        if (result.ok) {
            currentPath = result.path
            rootPath = fileManager.root_for(result.path)
            entries = result.entries

            cancelPendingSearch()
            searchField.text = ""
            searchResults = []
            searchMode = false

            clearSelection()
            statusMessage = ""

            refreshVisibleEntries()
        } else {
            statusMessage = result.message
        }
    }

    function performSearch() {
        var query = searchField.text.trim()

        if (query.length === 0) {
            clearSearch()
            return
        }

        cancelPendingSearch()

        searchMode = true
        searching = true
        searchResults = []
        lastSearchQuery = query
        statusMessage = "Searching..."

        clearSelection()
        refreshVisibleEntries()

        // Runs on a background thread; results arrive in onSearchFinished.
        searchRequestId = fileManager.start_search(query)
    }

    function handleSearchFinished(requestId, result) {
        if (requestId !== searchRequestId)
            return

        searchRequestId = -1
        searching = false

        if (result.ok) {
            searchResults = result.results
            refreshVisibleEntries()
        }

        statusMessage = result.message
    }

    Connections {
        target: filesPage.fileManager

        function onSearchFinished(requestId, result) {
            filesPage.handleSearchFinished(requestId, result)
        }
    }

    Component.onDestruction: cancelPendingSearch()

    function clearSearch() {
        cancelPendingSearch()
        searchField.text = ""
        searchResults = []
        searchMode = false

        clearSelection()
        statusMessage = ""

        refreshVisibleEntries()
    }

    function goUp() {
        var top = rootPath.length > 0 ? rootPath : homePath

        if (currentPath === top)
            return

        var separator = currentPath.lastIndexOf("/")
        var parentPath = currentPath.substring(0, separator)

        if (parentPath.length < top.length)
            parentPath = top

        loadDirectory(parentPath)
    }

    Component.onCompleted: {
        homePath = fileManager.home_directory()
        shortcuts = fileManager.get_shortcuts()

        if (initialDirectory.length > 0)
            loadDirectory(initialDirectory)
        else
            loadDirectory(homePath)

        if (initialSelection.length > 0) {
            selectPath(initialSelection)
            fileList.forceActiveFocus()
        }
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 30
        spacing: 12

        RowLayout {
            Layout.fillWidth: true

            Button {
                objectName: "homeButton"
                text: "←  Home"
                onClicked: Navigation.goHome(pageStack)
            }

            Button {
                visible: !!filesPage.drivesPage
                text: "▤  Drives"

                ToolTip.text: "See your drives and USB sticks, open them or remove them safely."
                ToolTip.visible: hovered
                ToolTip.delay: 700

                onClicked: pageStack.push(filesPage.drivesPage, { pageStack: pageStack })
            }

        }

        Column {
            Layout.fillWidth: true
            spacing: 4

            Label {
                text: "My Files"
                font.pixelSize: 32
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            // The count sits here, clear of the Notifications button.
            RowLayout {
                width: parent.width

                Label {
                    Layout.fillWidth: true
                    text: "Your files, organized and easy to find."
                    font.pixelSize: 14
                    color: horizonTheme.muted
                }

                Label {
                    text: visibleEntries.length + " items"
                    color: horizonTheme.muted
                    font.pixelSize: 14
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            TextField {
                id: searchField

                Layout.fillWidth: true
                Layout.preferredHeight: 44

                placeholderText: "Search files and folders..."
                font.pixelSize: 14
                color: horizonTheme.text
                placeholderTextColor: horizonTheme.textStrong
                selectionColor: horizonTheme.selection
                selectedTextColor: horizonTheme.text

                background: Rectangle {
                    radius: 10
                    color: horizonTheme.subtleAlt
                    border.width: 2
                    border.color: searchField.activeFocus
                        ? horizonTheme.focus
                        : horizonTheme.borderStrong
                }

                onAccepted: filesPage.performSearch()
            }

            Button {
                text: "Search"
                onClicked: filesPage.performSearch()
            }

            Button {
                text: "Clear"
                enabled: searchMode || searchField.text.length > 0
                onClicked: filesPage.clearSearch()
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 3
            rowSpacing: 9
            columnSpacing: 9

            Repeater {
                model: shortcuts

                delegate: Rectangle {
                    required property var modelData

                    Layout.fillWidth: true
                    Layout.preferredHeight: 62

                    radius: 11
                    color: shortcutMouse.containsMouse
                        ? horizonTheme.surfaceHover : horizonTheme.surface

                    border.color: shortcutMouse.containsMouse
                        ? horizonTheme.focus : horizonTheme.border

                    Row {
                        anchors.centerIn: parent
                        spacing: 12

                        Label {
                            text: modelData.symbol
                            font.pixelSize: 24
                            color: horizonTheme.accent
                            anchors.verticalCenter: parent.verticalCenter
                        }

                        Label {
                            text: modelData.name
                            font.pixelSize: 14
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }

                    MouseArea {
                        id: shortcutMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor

                        onClicked: {
                            filesPage.loadDirectory(modelData.path)
                        }
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 48

            radius: 10
            color: horizonTheme.subtle

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 8

                Button {
                    text: "↑"
                    enabled: !searchMode && currentPath !== (rootPath.length > 0 ? rootPath : homePath)
                    onClicked: filesPage.goUp()
                }

                Label {
                    Layout.fillWidth: true

                    text: searchMode
                        ? "Search results across your home folder"
                        : currentPath

                    color: horizonTheme.secondary
                    font.pixelSize: 12
                    elide: Text.ElideMiddle
                }

                ComboBox {
                    id: sortSelector

                    Layout.preferredWidth: 135

                    model: [
                        "Name",
                        "Type",
                        "Size",
                        "Date modified"
                    ]

                    onActivated: {
                        sortMode = currentText
                        refreshVisibleEntries()
                    }
                }

                Button {
                    text: sortDescending ? "↓" : "↑"
                    onClicked: {
                        sortDescending = !sortDescending
                        refreshVisibleEntries()
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true

            radius: 14
            color: horizonTheme.surface
            border.color: horizonTheme.border

            RowLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 12

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 5

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 32
                        spacing: 6

                        Label {
                            Layout.fillWidth: true
                            text: "Name"
                            font.weight: Font.DemiBold
                            color: horizonTheme.muted
                        }

                        Label {
                            Layout.preferredWidth: 85
                            text: "Type"
                            font.weight: Font.DemiBold
                            color: horizonTheme.muted
                        }

                        Label {
                            Layout.preferredWidth: 75
                            text: "Size"
                            font.weight: Font.DemiBold
                            color: horizonTheme.muted
                        }

                        Label {
                            Layout.preferredWidth: 95
                            text: "Modified"
                            font.weight: Font.DemiBold
                            color: horizonTheme.muted
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: horizonTheme.divider
                    }

                    // The empty message sits on top of the list, not inside
                    // it, so it stays centred when there are no rows.
                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        // Right-click on empty space: Paste into this folder.
                        // A click there selects nothing.
                        MouseArea {
                            id: emptySpace
                            anchors.fill: parent
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onClicked: function(mouse) {
                                if (mouse.button === Qt.LeftButton) {
                                    filesPage.clearSelection()
                                    return
                                }
                                if (!filesPage.searchMode)
                                    filesPage.fileMenu.openFor(null, emptySpace, mouse.x, mouse.y,
                                        { fromMyFiles: true, pasteFolder: filesPage.currentPath })
                            }
                        }

                        ListView {
                            id: fileList

                            objectName: "fileList"
                            anchors.fill: parent

                            clip: true
                            spacing: 3
                            model: visibleEntries

                            // Arrow keys move through the list; shortcuts act on the selection.
                            // (Arrows are handled in handleListKey, for Shift and Ctrl.)
                            activeFocusOnTab: true
                            keyNavigationEnabled: false
                            currentIndex: -1
                            Keys.onPressed: function(event) { filesPage.handleListKey(event) }

                            delegate: Rectangle {
                                id: fileRow

                                required property var modelData
                                required property int index

                                width: fileList.width
                                height: 46
                                radius: 8
                                // Keyboard focus ring on the current row.
                                border.width: fileList.activeFocus && fileList.currentIndex === index ? 2 : 0
                                border.color: horizonTheme.focus

                                readonly property bool selected: filesPage.selectedPaths[modelData.path] === true

                                color: selected
                                    ? horizonTheme.rowSelected
                                    : fileMouse.containsMouse
                                        ? horizonTheme.rowHover : horizonTheme.surface

                                // Selected rows: a bar in the accent colour on the left
                                // and a tick, so they stand out in both themes.
                                Rectangle {
                                    objectName: "selectedBar"
                                    visible: fileRow.selected
                                    width: 4
                                    radius: 2
                                    anchors.left: parent.left
                                    anchors.top: parent.top
                                    anchors.bottom: parent.bottom
                                    anchors.topMargin: 6
                                    anchors.bottomMargin: 6
                                    color: horizonTheme.accent
                                }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 7
                                    anchors.rightMargin: 7
                                    spacing: 6

                                    Label {
                                        Layout.preferredWidth: 14
                                        text: fileRow.selected ? "✓" : ""
                                        font.pixelSize: 13
                                        font.weight: Font.Bold
                                        color: horizonTheme.accentStrong
                                        horizontalAlignment: Text.AlignHCenter
                                    }

                                    Label {
                                        text: modelData.is_dir ? "📁" : "📄"
                                        font.pixelSize: 18
                                    }

                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.name
                                        font.pixelSize: 12
                                        font.weight: fileRow.selected ? Font.DemiBold : Font.Normal
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        Layout.preferredWidth: 85
                                        text: modelData.type
                                        font.pixelSize: 10
                                        color: horizonTheme.muted
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        Layout.preferredWidth: 75
                                        text: modelData.size_text
                                        font.pixelSize: 10
                                        color: horizonTheme.muted
                                    }

                                    Label {
                                        Layout.preferredWidth: 95
                                        text: modelData.modified
                                        font.pixelSize: 10
                                        color: horizonTheme.muted
                                    }
                                }

                                MouseArea {
                                    id: fileMouse

                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor

                                    acceptedButtons: Qt.LeftButton | Qt.RightButton

                                    onClicked: function(mouse) {
                                        fileList.forceActiveFocus()
                                        if (mouse.button === Qt.RightButton) {
                                            // Right-click inside the selection acts on all of it;
                                            // outside it, on this item only.
                                            filesPage.rightClickRow(fileRow.index)
                                            filesPage.fileMenu.openFor(modelData, fileRow, mouse.x, mouse.y, {
                                                fromMyFiles: true,
                                                entries: filesPage.selectedEntries(),
                                                pasteFolder: filesPage.searchMode ? "" : filesPage.currentPath
                                            })
                                        } else {
                                            filesPage.clickRow(fileRow.index, mouse.modifiers)
                                        }
                                    }

                                    onDoubleClicked: function(mouse) {
                                        if (mouse.button !== Qt.LeftButton)
                                            return
                                        if (modelData.is_dir) {
                                            filesPage.loadDirectory(
                                                modelData.path
                                            )
                                        } else {
                                            filesPage.openFile(modelData.path)
                                        }
                                    }
                                }
                            }
                        }

                        Label {
                            anchors.centerIn: parent
                            width: Math.min(implicitWidth, parent.width - 40)

                            visible: visibleEntries.length === 0

                            text: searching
                                ? "Searching..."
                                : searchMode
                                ? "No files found for '" + lastSearchQuery
                                    + "'. Try a different word."
                                : "This folder is empty."

                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            color: horizonTheme.muted
                            font.pixelSize: 14
                        }
                    }
                }

                Rectangle {
                    Layout.preferredWidth: 235
                    Layout.fillHeight: true

                    radius: 12
                    color: horizonTheme.panel
                    border.color: horizonTheme.panelBorder

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 13
                        spacing: 10

                        Label {
                            text: "File details"
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 1
                            color: horizonTheme.border
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: selectedDetails.is_dir ? "📁" : "📄"
                            font.pixelSize: 32
                            horizontalAlignment: Text.AlignHCenter
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: selectedDetails.name || ""
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            wrapMode: Text.Wrap
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: "Type: " + (selectedDetails.type || "")
                            font.pixelSize: 11
                            color: horizonTheme.muted
                            wrapMode: Text.Wrap
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: "Size: " +
                                (selectedDetails.size_text || "")

                            font.pixelSize: 11
                            color: horizonTheme.muted
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: "Modified: " +
                                (selectedDetails.modified || "")

                            font.pixelSize: 11
                            color: horizonTheme.muted
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: "Location: " +
                                (selectedDetails.location || "")

                            font.pixelSize: 10
                            color: horizonTheme.muted
                            wrapMode: Text.WrapAnywhere
                        }

                        Label {
                            objectName: "selectionSummary"
                            Layout.fillWidth: true
                            visible: selectionCount > 1
                            text: selectionCount + " items selected.\nRight-click one of them to act on all of them."
                            font.pixelSize: 13
                            color: horizonTheme.textStrong
                            wrapMode: Text.Wrap
                        }

                        Item {
                            Layout.fillHeight: true
                        }

                        Button {
                            Layout.fillWidth: true
                            visible: selectionCount > 1
                            text: "Open " + selectionCount + " items"
                            onClicked: filesPage.fileMenu.openEntries(filesPage.selectedEntries())
                        }

                        Button {
                            Layout.fillWidth: true
                            visible: hasSelection

                            text: selectedDetails.is_dir
                                ? "Open folder" : "Open file"

                            onClicked: {
                                if (selectedDetails.is_dir) {
                                    filesPage.loadDirectory(selectedPath)
                                } else {
                                    openFile(selectedPath)
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: !hasSelection && selectionCount < 2

                            text: "Select a file or folder to see its details. "
                                + "Ctrl+click or Shift+click selects several."

                            font.pixelSize: 12
                            color: horizonTheme.muted
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true

            text: statusMessage
            color: horizonTheme.accent
            font.pixelSize: 12
            visible: statusMessage.length > 0
            wrapMode: Text.Wrap
        }
    }
}
