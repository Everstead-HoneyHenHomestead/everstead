// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

// Explain an error: paste a message, or pick one of the PC's recent
// problems, and Everstead explains it in plain language. Everything comes from
// errorExplainer (horizon/error_explainer.py). Pasted text is only matched
// against Everstead's built-in list: it is never run, opened or sent anywhere,
// and it's forgotten when you leave this page.
Page {
    id: explainerPage

    objectName: "errorExplainerPage"

    property var pageStack
    // From the Home bar: text to explain straight away.
    property string initialText: ""
    // From Health or "what went wrong?": start at Recent problems.
    property bool showRecent: false
    // From Health: explain this recent problem straight away.
    property string initialProblem: ""

    property var result: errorExplainer.result
    property bool hasResult: result && result.title !== undefined && !errorExplainer.busy

    function seriousnessColor(level) {
        if (level === "attention")
            return horizonTheme.danger
        if (level === "look")
            return horizonTheme.warning
        if (level === "fine" || level === "info")
            return horizonTheme.good
        return horizonTheme.muted
    }

    function explainPasted() {
        if (pasteArea.text.trim().length === 0) {
            notificationManager.show("Paste an error message first.", "info")
            return
        }
        errorExplainer.explain(pasteArea.text)
        pageScroll.contentItem.contentY = 0
    }

    function explainProblem(key) {
        pasteArea.text = ""
        errorExplainer.explainProblem(key)
        pageScroll.contentItem.contentY = 0
    }

    function handleFix(actionId) {
        var answer = actionRunner.request(actionId)
        actionRunner.checkSetup()
        if (answer === "card")
            approvalCard.show(actionRunner.actionInfo(actionId))
        else if (answer === "busy")
            notificationManager.show("Another fix is running. Please wait for it to finish.", "info")
    }

    function openPage(page) {
        if (page === "health")
            pageStack.push(healthComponent)
        else if (page === "drives")
            pageStack.push(drivesComponent)
        else if (page === "devices")
            pageStack.push(devicesComponent)
        else if (page === "installApps")
            pageStack.push(installAppsComponent)
        else if (page === "settings")
            pageStack.push(settingsComponent)
        else if (page === "myFiles")
            pageStack.push(myFilesComponent)
    }

    function openPanel(panelId) {
        var message = applicationLauncher.openSettingsPanel(panelId)
        notificationManager.show(message, message.indexOf("Opening ") === 0 ? "success" : "error")
    }

    Component.onCompleted: {
        errorExplainer.clear()
        errorExplainer.refreshRecentIfStale()
        if (initialText.length > 0) {
            pasteArea.text = initialText
            errorExplainer.explain(initialText)
        } else if (initialProblem.length > 0) {
            errorExplainer.explainProblem(initialProblem)
        } else if (showRecent) {
            Qt.callLater(scrollToRecent)
        } else {
            pasteArea.forceActiveFocus()
        }
    }

    function scrollToRecent() {
        var flick = pageScroll.contentItem
        if (flick && flick.contentHeight > flick.height)
            flick.contentY = Math.min(recentHeader.y, flick.contentHeight - flick.height)
    }

    // Nothing pasted is kept after the page closes.
    Component.onDestruction: errorExplainer.clear()

    Connections {
        target: errorExplainer

        // Opened on a Recent problem before the list had loaded.
        function onRecentChanged() {
            if (explainerPage.initialProblem.length > 0 && !explainerPage.hasResult
                    && errorExplainer.recentLoaded)
                errorExplainer.explainProblem(explainerPage.initialProblem)
        }
    }

    ApprovalCard {
        id: approvalCard
        objectName: "explainerApprovalCard"

        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
        onAlternativeChosen: function(actionId) { explainerPage.handleFix(actionId) }
    }

    Connections {
        target: actionRunner

        function onSetupChanged() {
            approvalCard.refresh(actionRunner.actionInfo(approvalCard.info.id || ""))
        }
    }

    // "Copy for a help forum": shows exactly what will be copied first.
    HorizonDialog {
        id: forumDialog

        objectName: "forumDialog"
        property string preview: ""
        width: Math.min(720, (Overlay.overlay ? Overlay.overlay.width : 720) - 40)
        title: "Copy for a help forum"

        function start() {
            preview = errorExplainer.forumPreview()
            open()
        }

        Label {
            Layout.fillWidth: true
            text: "This is exactly what will be copied. Your username, computer name, home folder, "
                + "email and network addresses and long ids have been replaced."
            color: horizonTheme.text
            font.pixelSize: 14
            wrapMode: Text.Wrap
        }

        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(320, previewText.implicitHeight + 20)
            clip: true

            TextArea {
                id: previewText

                objectName: "forumPreviewText"
                readOnly: true
                selectByMouse: true
                text: forumDialog.preview
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.WrapAnywhere
                font.family: "monospace"
                font.pixelSize: 12
                color: horizonTheme.text
                background: Rectangle {
                    radius: 8
                    color: horizonTheme.subtleAlt
                    border.color: horizonTheme.border
                }
            }
        }

        buttons: [
            ChipButton {
                text: "Cancel"
                Layout.minimumWidth: implicitWidth
                onClicked: forumDialog.close()
            },
            ChipButton {
                objectName: "forumCopyButton"
                text: "Copy"
                strong: true
                Layout.minimumWidth: implicitWidth
                onClicked: {
                    var message = errorExplainer.copyForForum()
                    notificationManager.show(message,
                        message.indexOf("Copied") === 0 ? "success" : "error")
                    forumDialog.close()
                }
            }
        ]

        onClosed: preview = ""
    }

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 30
        spacing: 12

        RowLayout {
            spacing: 8

            Button {
                text: "←  Back"
                font.pixelSize: 15
                visible: explainerPage.pageStack && explainerPage.pageStack.depth > 2
                onClicked: Navigation.goBack(explainerPage.pageStack)
            }

            Button {
                objectName: "homeButton"
                text: "←  Home"
                font.pixelSize: 15
                onClicked: Navigation.goHome(explainerPage.pageStack)

                ToolTip.text: "Return to the Everstead Home screen."
                ToolTip.visible: hovered
                ToolTip.delay: 700
            }
        }

        Label {
            text: "Explain an error"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            objectName: "explainerPrivacyNote"
            text: "Paste an error message and Everstead explains it in plain language. "
                + "Nothing is sent anywhere, and nothing you paste is saved."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        ScrollView {
            id: pageScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: pageScroll.availableWidth
                spacing: 14

                // ---- Paste box ------------------------------------------------
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 150
                    radius: 12
                    color: horizonTheme.subtleAlt
                    border.width: pasteArea.activeFocus ? 2 : 1
                    border.color: pasteArea.activeFocus ? horizonTheme.focus : horizonTheme.borderStrong

                    ScrollView {
                        anchors.fill: parent
                        anchors.margins: 4
                        clip: true

                        TextArea {
                            id: pasteArea

                            objectName: "errorPasteArea"
                            placeholderText: "Paste the error message here (Ctrl+V)…"
                            placeholderTextColor: horizonTheme.muted
                            textFormat: TextEdit.PlainText
                            wrapMode: TextEdit.WrapAnywhere
                            selectByMouse: true
                            font.family: "monospace"
                            font.pixelSize: 13
                            color: horizonTheme.text
                            selectionColor: horizonTheme.selection
                            selectedTextColor: horizonTheme.selectionText
                            background: null

                            // Ctrl+Enter explains (plain Enter adds a line).
                            Keys.onPressed: function(event) {
                                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                                        && (event.modifiers & Qt.ControlModifier)) {
                                    explainerPage.explainPasted()
                                    event.accepted = true
                                }
                            }
                        }
                    }
                }

                RowLayout {
                    spacing: 8

                    ChipButton {
                        objectName: "explainButton"
                        text: errorExplainer.busy ? "Looking…" : "Explain"
                        strong: true
                        enabled: !errorExplainer.busy && pasteArea.text.trim().length > 0
                        onClicked: explainerPage.explainPasted()

                        ToolTip.text: "Ctrl+Enter also explains it"
                        ToolTip.visible: hovered
                        ToolTip.delay: 600
                    }

                    ChipButton {
                        text: "Paste"
                        onClicked: {
                            pasteArea.selectAll()
                            pasteArea.paste()
                            pasteArea.forceActiveFocus()
                        }
                    }

                    ChipButton {
                        text: "Clear"
                        visible: pasteArea.text.length > 0 || explainerPage.hasResult
                        onClicked: {
                            pasteArea.text = ""
                            errorExplainer.clear()
                            pasteArea.forceActiveFocus()
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        objectName: "explainerMatchNote"
                        text: "Matched against Everstead's built-in list of "
                            + errorExplainer.patternCount + " common messages. Never run. Never sent."
                        font.pixelSize: 12
                        color: horizonTheme.muted
                        wrapMode: Text.WordWrap
                    }
                }

                // ---- Everstead's reading ----------------------------------------
                Rectangle {
                    id: resultCard

                    objectName: "explanationCard"
                    Layout.fillWidth: true
                    Layout.preferredHeight: resultColumn.implicitHeight + 36
                    visible: explainerPage.hasResult
                    radius: 16
                    color: horizonTheme.surface
                    border.color: horizonTheme.border
                    border.width: 1

                    Rectangle {
                        anchors.left: parent.left
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        anchors.margins: 1
                        width: 6
                        radius: 3
                        color: explainerPage.seriousnessColor(explainerPage.hasResult
                            ? explainerPage.result.seriousness : "")
                    }

                    ColumnLayout {
                        id: resultColumn

                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 18
                        anchors.leftMargin: 24
                        spacing: 10

                        Label {
                            objectName: "seriousnessLabel"
                            text: explainerPage.hasResult
                                ? explainerPage.result.seriousnessText
                                    + (explainerPage.result.fromRecent
                                        ? " · " + explainerPage.result.timesText + " in the last 24 hours" : "")
                                : ""
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            color: explainerPage.seriousnessColor(explainerPage.hasResult
                                ? explainerPage.result.seriousness : "")
                        }

                        Label {
                            objectName: "explanationTitle"
                            Layout.fillWidth: true
                            text: explainerPage.hasResult ? explainerPage.result.title : ""
                            textFormat: Text.PlainText
                            font.pixelSize: 22
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            Layout.fillWidth: true
                            text: explainerPage.hasResult ? explainerPage.result.explanation : ""
                            textFormat: Text.PlainText
                            font.pixelSize: 15
                            color: horizonTheme.text
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            Layout.topMargin: 4
                            text: "What to do"
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Repeater {
                            model: explainerPage.hasResult ? explainerPage.result.steps : []

                            delegate: RowLayout {
                                required property string modelData
                                required property int index

                                Layout.fillWidth: true
                                spacing: 10

                                Label {
                                    Layout.alignment: Qt.AlignTop
                                    text: (index + 1) + "."
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.accentStrong
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData
                                    textFormat: Text.PlainText
                                    font.pixelSize: 15
                                    color: horizonTheme.text
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: explainerPage.hasResult && explainerPage.result.also
                                && explainerPage.result.also.length > 0
                            text: explainerPage.hasResult && explainerPage.result.also
                                ? "Also in the message: " + explainerPage.result.also.join(" · ") : ""
                            textFormat: Text.PlainText
                            font.pixelSize: 13
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }

                        Flow {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            spacing: 8

                            ChipButton {
                                objectName: "explainerFixButton"
                                property var info: explainerPage.hasResult && explainerPage.result.actionId
                                    ? actionRunner.actionInfo(explainerPage.result.actionId) : ({})
                                visible: explainerPage.hasResult && explainerPage.result.actionId.length > 0
                                text: (info.title || "") + "…"
                                strong: true
                                enabled: !actionRunner.busy
                                onClicked: explainerPage.handleFix(explainerPage.result.actionId)

                                ToolTip.text: info.whatItDoes || ""
                                ToolTip.visible: hovered
                                ToolTip.delay: 500
                            }

                            ChipButton {
                                visible: explainerPage.hasResult && explainerPage.result.page.length > 0
                                text: explainerPage.hasResult ? explainerPage.result.pageTitle : ""
                                onClicked: explainerPage.openPage(explainerPage.result.page)
                            }

                            ChipButton {
                                visible: explainerPage.hasResult && explainerPage.result.panel.length > 0
                                text: explainerPage.hasResult ? explainerPage.result.panelTitle : ""
                                onClicked: explainerPage.openPanel(explainerPage.result.panel)
                            }

                            ChipButton {
                                objectName: "forumButton"
                                text: "Copy for a help forum…"
                                onClicked: forumDialog.start()

                                ToolTip.text: "Shows what will be copied first. Personal details are removed."
                                ToolTip.visible: hovered
                                ToolTip.delay: 500
                            }

                            ChipButton {
                                id: detailsChip
                                property bool open: false
                                visible: explainerPage.hasResult && explainerPage.result.line.length > 0
                                text: open ? "Hide details" : "Show details"
                                onClicked: open = !open
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: detailsChip.open && detailsChip.visible
                            text: explainerPage.hasResult
                                ? (explainerPage.result.known ? "The line Everstead recognized:\n" : "The message:\n")
                                    + explainerPage.result.line
                                : ""
                            textFormat: Text.PlainText
                            font.family: "monospace"
                            font.pixelSize: 12
                            color: horizonTheme.muted
                            wrapMode: Text.WrapAnywhere
                        }
                    }
                }

                // ---- Recent problems ------------------------------------------
                RowLayout {
                    id: recentHeader

                    Layout.fillWidth: true
                    Layout.topMargin: 10
                    spacing: 10

                    Label {
                        Layout.fillWidth: true
                        text: "Recent problems on this PC"
                        font.pixelSize: 21
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    ChipButton {
                        objectName: "refreshProblemsButton"
                        text: errorExplainer.recentLoading ? "Checking…" : "Refresh"
                        enabled: !errorExplainer.recentLoading
                        onClicked: errorExplainer.refreshRecent()
                    }
                }

                RecentProblemsList {
                    Layout.fillWidth: true
                    limit: 40
                    onExplainRequested: function(key) { explainerPage.explainProblem(key) }
                }

                Item {
                    Layout.preferredHeight: 10
                }
            }
        }
    }
}
