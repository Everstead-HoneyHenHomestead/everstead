// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The answer under the Home command bar: what Everstead says, the checks it
// ran, fixes it can offer (each through an approval card) and links.
// Nothing here runs commands: buttons only ask the ActionRunner, open an
// approved Settings panel, an installed app or an Everstead page.
Rectangle {
    id: panel

    property var answer: assistant.answer
    property bool hasAnswer: answer && answer.question !== undefined
    property bool confident: hasAnswer && answer.confident === true
    property bool technical: assistant.mode !== "simple"
    // Search results for the typed text, offered when Everstead isn't sure.
    property var appMatches: []
    property var fileMatches: []

    signal closeRequested()
    signal fixRequested(string actionId)
    signal askRequested(string question)
    signal pageRequested(string page, string folder)
    signal helpRequested(string topic)
    // "what went wrong?": explain one of the recent problems.
    signal problemRequested(string key)

    property bool showsProblems: confident && answer.page === "recentProblems"
    // "app won't open": the Application recovery card (Running apps first).
    property bool showsRecovery: confident && answer.intentId === "app_not_opening"
    // "close Firefox", "app frozen": the Close-an-app card (0.6.29).
    property bool showsCloser: confident && answer.intentId === "close_app"
    // Offer the Ctrl+Alt+Del shortcut only where it works and while it's off (0.6.38).
    property bool ctrlAltDelOffer: typeof ctrlAltDel !== "undefined" && ctrlAltDel.status.available === true
        && ctrlAltDel.status.on !== true
    property var shownActions: assistant.offeredActions.filter(function(id) {
        return id !== "ctrl_alt_del_on" || panel.ctrlAltDelOffer
    })
    onShowsCloserChanged: if (showsCloser && typeof ctrlAltDel !== "undefined") ctrlAltDel.refresh()
    // "where's my usb", "eject the dvd": the drive card (0.6.33).
    readonly property var driveModes: ({ "usb_where": "where", "usb_eject": "eject", "usb_read_only": "readOnly",
                                         "usb_not_showing": "notShowing", "usb_format": "format",
                                         "disc_drive": "disc" })
    property bool showsDrives: confident && driveModes[answer.intentId] !== undefined
    onAnswerChanged: {
        // Read the new answer itself (0.6.48): showsCloser / showsRecovery may
        // not have caught up yet, so "close Everstead" straight after another
        // topic showed the list instead of its message.
        var sure = !!answer && answer.question !== undefined && answer.confident === true
        if (appRecovery.card && appRecovery.card.state)
            appRecovery.close()
        if (appCloser.card && appCloser.card.state)
            appCloser.close()
        if (sure && answer.intentId === "close_app") {
            appCloser.refreshRunning()
            appCloser.openFromQuestion(answer.question || "")
        }
        if (!(sure && answer.intentId === "app_not_opening"))
            return
        appRecovery.refreshRunning()
        var named = appRecovery.findInQuestion(answer.question || "")
        if (named.length > 0)
            appRecovery.open(named)
    }
    onShowsProblemsChanged: if (showsProblems) errorExplainer.refreshRecentIfStale()
    signal appRequested(var application)
    signal fileRequested(var fileResult)
    // Right-click (or the Menu key) on an app or file result.
    signal appMenuRequested(var application, var item, real x, real y)
    signal fileMenuRequested(var fileResult, var item, real x, real y)

    radius: 18
    color: horizonTheme.surface
    border.color: horizonTheme.border

    function statusColor(status) {
        if (status === "problem")
            return horizonTheme.danger
        if (status === "attention")
            return horizonTheme.warning
        if (status === "ok")
            return horizonTheme.good
        return horizonTheme.muted
    }

    function statusWord(status) {
        if (status === "problem")
            return "Needs attention"
        if (status === "attention")
            return "Worth a look"
        if (status === "ok")
            return "All good"
        if (status === "checking")
            return "Checking…"
        return "Couldn't check"
    }

    // The first of the answer's apps that is installed here, or null.
    function installedApp() {
        if (!hasAnswer || !answer.apps)
            return null
        for (var i = 0; i < answer.apps.length; i++) {
            // The app list keeps ids without ".desktop" (0.6.28 fix).
            var wanted = String(answer.apps[i]).replace(/\.desktop$/, "")
            for (var j = 0; j < applications.length; j++) {
                var installs = applications[j].installations || []
                if (installs.length > 0 && installs[0].desktop_id === wanted)
                    return applications[j]
            }
        }
        return null
    }

    // A Windows app's name ("Microsoft Word"): the Linux apps to use instead.
    readonly property var windowsApp: confident && answer.windowsApp ? answer.windowsApp : null
    // A task word ("email", "music"): the app this computer uses for it.
    readonly property var taskApp: confident && answer.taskApp ? answer.taskApp : null
    signal appDetailsRequested(string appId)
    signal installSearchRequested(string text)
    property string pendingAppId: ""
    property string pendingAppName: ""

    // The installed app with this AppStream id (org.gimp.GIMP), or else with
    // this name: the system's own package may use another id (LibreOffice is
    // libreoffice-startcenter.desktop on Ubuntu). Null if it isn't installed.
    function installedById(appId, name) {
        // Read "applications" here so bindings update after installing (0.6.31:
        // the match itself is in Python, for deb, Flatpak and snap alike).
        var count = applications.length
        var index = applicationLauncher.installedIndex(appId || "", name || "")
        return index >= 0 && index < count ? applications[index] : null
    }

    // Its details page in Install apps (found in the catalogs on this computer;
    // no internet), where Install has its own approval card. If it isn't
    // there, Install apps searches for it by name.
    function openAppDetails(appId, name) {
        pendingAppId = appId
        pendingAppName = name
        softwareService.findInstalled(appId, name)
    }

    Connections {
        target: softwareService

        function onDetailsReady(result) {
            if (!panel.pendingAppId || result.desktopId !== panel.pendingAppId)
                return
            var name = panel.pendingAppName
            panel.pendingAppId = ""
            if (result.ok)
                panel.appDetailsRequested(result.id)
            else
                panel.installSearchRequested(name)
        }
    }

    function openPanel(panelId) {
        var result = applicationLauncher.openSettingsPanel(panelId)
        notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
    }

    ScrollView {
        id: scroll

        anchors.fill: parent
        anchors.margins: 4
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            id: content

            width: scroll.availableWidth
            spacing: 14

            Item {
                Layout.preferredHeight: 6
            }

            // "You asked" and close.
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 12
                spacing: 10

                Label {
                    Layout.fillWidth: true
                    text: panel.hasAnswer ? "You asked: “" + panel.answer.question + "”" : ""
                    textFormat: Text.PlainText
                    font.pixelSize: 14
                    color: horizonTheme.muted
                    elide: Text.ElideRight
                }

                ChipButton {
                    objectName: "backToHomeButton"
                    text: "← Back to Home"
                    onClicked: panel.closeRequested()

                    ToolTip.text: "Close this answer and show the Home tiles"
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                }
            }

            RowLayout {
                Layout.leftMargin: 22
                visible: assistant.busy
                spacing: 10

                BusyIndicator {
                    running: assistant.busy
                    Layout.preferredWidth: 26
                    Layout.preferredHeight: 26
                }

                Label {
                    text: "Thinking…"
                    font.pixelSize: 16
                    color: horizonTheme.text
                }
            }

            // Everstead's answer.
            Label {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                visible: panel.hasAnswer && !assistant.busy
                text: panel.hasAnswer ? panel.answer.answer : ""
                textFormat: Text.PlainText
                font.pixelSize: 19
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
                wrapMode: Text.WordWrap
            }

            // "move file", "download": which one the person means (0.6.24),
            // and "Closest matches" when Home isn't sure (0.6.26).
            Flow {
                objectName: "transferChoices"
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 8
                visible: panel.confident && !assistant.busy
                         && !!panel.answer.choices && panel.answer.choices.length > 0

                Repeater {
                    model: panel.confident && panel.answer.choices ? panel.answer.choices : []

                    ChipButton {
                        objectName: "transferChoice_" + modelData.key
                        text: modelData.label
                        strong: index === 0
                        onClicked: {
                            // "Closest matches": ask that answer's own phrase (0.6.26).
                            if (modelData.question) {
                                assistant.noteChoice(modelData.label)
                                panel.askRequested(modelData.question)
                                return
                            }
                            if (modelData.page) {
                                panel.pageRequested(modelData.page, "")
                                return
                            }
                            var result = applicationLauncher.launch(modelData.app)
                            notificationManager.show(result, result.indexOf("Opening ") === 0
                                                     ? "success" : "error")
                        }
                    }
                }
            }

            // A task word: open the app this computer uses, or get a free one.
            ColumnLayout {
                objectName: "taskAppAnswer"
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 8
                visible: panel.taskApp !== null && !assistant.busy

                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    ChipButton {
                        objectName: "taskAppOpen"
                        visible: panel.taskApp !== null && !!panel.taskApp.open
                        text: panel.taskApp && panel.taskApp.open ? "Open " + panel.taskApp.open.name : ""
                        strong: true
                        onClicked: {
                            var result = applicationLauncher.launch(panel.taskApp.open.id)
                            notificationManager.show(result, result.indexOf("Opening ") === 0
                                                     ? "success" : "error")
                        }
                    }

                    ChipButton {
                        objectName: "taskAppGet"
                        visible: panel.taskApp !== null && !!panel.taskApp.install
                        text: panel.taskApp && panel.taskApp.install ? "Get " + panel.taskApp.install.name + "…" : ""
                        strong: true
                        onClicked: panel.openAppDetails(panel.taskApp.install.id, panel.taskApp.install.name)
                    }
                }

                Label {
                    objectName: "taskAppInstallNote"
                    Layout.fillWidth: true
                    visible: panel.taskApp !== null && !!panel.taskApp.install
                    text: "“Get” opens the app in Install apps. Nothing is installed until you approve it there."
                    textFormat: Text.PlainText
                    font.pixelSize: 13
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                }
            }

            // A Windows app's name: open the Linux app, or see it in Install apps.
            // A website only when there's no Linux app, and it says so.
            ColumnLayout {
                objectName: "windowsAppAnswer"
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 8
                visible: panel.windowsApp !== null && !assistant.busy

                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Repeater {
                        model: panel.windowsApp ? panel.windowsApp.alternatives : []

                        delegate: ChipButton {
                            required property var modelData
                            readonly property var installed: panel.installedById(modelData.id, modelData.name)

                            objectName: "windowsAppChoice"
                            strong: true
                            text: installed ? "Open " + installed.name : "Get " + modelData.name + "…"
                            onClicked: {
                                if (installed)
                                    panel.appRequested(installed)
                                else
                                    panel.openAppDetails(modelData.id, modelData.name)
                            }
                        }
                    }

                    ChipButton {
                        objectName: "windowsAppWebsite"
                        visible: panel.windowsApp !== null && !!panel.windowsApp.web
                        text: "Open the website"
                        strong: true
                        onClicked: {
                            var result = assistant.openWindowsAppWebsite()
                            notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
                        }
                    }
                }

                Label {
                    objectName: "windowsAppWebsiteNote"
                    Layout.fillWidth: true
                    visible: panel.windowsApp !== null && !!panel.windowsApp.web
                    text: panel.windowsApp && panel.windowsApp.web ? panel.windowsApp.web.note : ""
                    textFormat: Text.PlainText
                    font.pixelSize: 14
                    color: horizonTheme.textStrong
                    wrapMode: Text.WordWrap
                }

                Label {
                    objectName: "windowsAppInstallNote"
                    Layout.fillWidth: true
                    visible: panel.windowsApp !== null && panel.windowsApp.alternatives.length > 0
                    text: "“Get” opens the app in Install apps. Nothing is installed until you approve it there."
                    textFormat: Text.PlainText
                    font.pixelSize: 13
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                }

                Label {
                    objectName: "windowsAppSource"
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: panel.windowsApp ? panel.windowsApp.sourceNote : ""
                    textFormat: Text.PlainText
                    font.pixelSize: 13
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                }
            }

            // Preview / Advanced: how sure the phrase library was.
            Label {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                visible: panel.technical && panel.hasAnswer && !assistant.busy
                text: panel.confident
                    ? "Matched the built-in topic “" + panel.answer.intentId + "” ("
                        + Math.round(panel.answer.score * 100) + "% match)."
                    : "No built-in topic matched well enough ("
                        + Math.round((panel.answer.score || 0) * 100) + "%; at least 45% is needed)."
                font.pixelSize: 12
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }

            // Not sure: offer a web search first (only on click).
            WebSearchOffer {
                objectName: "webSearchUnsure"
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                visible: panel.hasAnswer && !panel.confident && !assistant.busy
                         && (panel.answer.question || "").length > 0
                question: panel.hasAnswer ? (panel.answer.question || "") : ""
            }

            // Not sure: suggestions.
            Flow {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 8
                visible: panel.hasAnswer && !panel.confident && !assistant.busy

                Repeater {
                    model: panel.hasAnswer && !panel.confident
                        ? (panel.answer.didYouMean
                            ? [{ label: "Did you mean “" + panel.answer.didYouMean + "”?",
                                 question: panel.answer.didYouMean }]
                            : []).concat(panel.answer.chips)
                        : []

                    delegate: ChipButton {
                        required property var modelData
                        text: modelData.label
                        onClicked: panel.askRequested(modelData.question)
                    }
                }
            }

            // Not sure: maybe they wanted to open something they typed.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 6
                visible: panel.hasAnswer && !panel.confident && !assistant.busy
                    && (panel.appMatches.length > 0 || panel.fileMatches.length > 0)

                Label {
                    text: "Or did you want to open one of these?"
                    font.pixelSize: 14
                    color: horizonTheme.secondary
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 8

                    Repeater {
                        model: panel.appMatches.slice(0, 3)

                        delegate: ChipButton {
                            id: appChip
                            required property var modelData
                            text: "▦  " + modelData.name
                            onClicked: panel.appRequested(modelData)
                            onMenuRequested: function(x, y) { panel.appMenuRequested(modelData, appChip, x, y) }
                        }
                    }

                    Repeater {
                        model: panel.fileMatches.slice(0, 3)

                        delegate: ChipButton {
                            id: fileChip
                            required property var modelData
                            text: (modelData.is_dir ? "▰  " : "▤  ") + modelData.name
                            onClicked: panel.fileRequested(modelData)
                            onMenuRequested: function(x, y) { panel.fileMenuRequested(modelData, fileChip, x, y) }
                        }
                    }
                }
            }

            // Numbered steps.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 6
                visible: panel.confident && !assistant.busy && panel.answer.steps.length > 0

                Repeater {
                    model: panel.confident ? panel.answer.steps : []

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
            }

            // "what went wrong?": the recent problems, right here.
            RecentProblemsList {
                objectName: "answerRecentProblems"
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                visible: panel.showsProblems && !assistant.busy
                limit: 5
                onExplainRequested: function(key) { panel.problemRequested(key) }
            }

            // Check results.
            Label {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                visible: panel.confident && assistant.checkResults.length > 0
                text: assistant.checkSummary
                font.pixelSize: 16
                color: horizonTheme.text
                wrapMode: Text.WordWrap
            }

            Repeater {
                model: panel.confident ? assistant.checkResults : []

                delegate: Rectangle {
                    id: checkRow

                    required property var modelData

                    Layout.fillWidth: true
                    Layout.leftMargin: 18
                    Layout.rightMargin: 18
                    Layout.preferredHeight: checkColumn.implicitHeight + 20
                    radius: 12
                    color: horizonTheme.subtleAlt
                    border.color: horizonTheme.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        anchors.leftMargin: 14
                        spacing: 12

                        Rectangle {
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 5
                            Layout.preferredWidth: 12
                            Layout.preferredHeight: 12
                            radius: 6
                            color: panel.statusColor(checkRow.modelData.checking
                                ? "checking" : checkRow.modelData.status)
                        }

                        ColumnLayout {
                            id: checkColumn

                            Layout.fillWidth: true
                            spacing: 2

                            RowLayout {
                                Layout.fillWidth: true

                                Label {
                                    Layout.fillWidth: true
                                    text: checkRow.modelData.title
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    text: panel.statusWord(checkRow.modelData.checking
                                        ? "checking" : checkRow.modelData.status)
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: panel.statusColor(checkRow.modelData.status)
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                text: checkRow.modelData.summary
                                textFormat: Text.PlainText
                                font.pixelSize: 14
                                color: horizonTheme.secondary
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }

            Loader {
                objectName: "driveHelpLoader"
                active: panel.showsDrives
                visible: active
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                sourceComponent: DriveHelpCard {
                    mode: panel.driveModes[panel.answer.intentId] || "where"
                    findApp: function(appId, name) { return panel.installedById(appId, name) }
                    onFolderRequested: function(folder) { panel.pageRequested("myFiles", folder) }
                    onFormatRequested: function(drivePath) { panel.pageRequested("drivesFormat", drivePath) }
                    onAppRequested: function(application) { panel.appRequested(application) }
                    onAppDetailsRequested: function(appId, name) { panel.openAppDetails(appId, name) }
                }
            }

            AppCloseCard {
                visible: panel.showsCloser
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                technical: panel.technical
            }

            // Ctrl+Alt+Del like on Windows (tester, Dec 27, 0.6.38): the button is
            // below, under "What Everstead can do", with its approval card.
            Label {
                objectName: "ctrlAltDelTip"
                visible: panel.showsCloser && panel.ctrlAltDelOffer
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                text: "Tip: you can make Ctrl+Alt+Del work like on Windows, so it opens this list."
                font.pixelSize: 14
                color: horizonTheme.secondary
                wrapMode: Text.WordWrap
            }

            AppRecoveryCard {
                visible: panel.showsRecovery
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                technical: panel.technical
            }

            // Fixes Everstead can offer. Each opens an approval card first.
            Label {
                Layout.leftMargin: 22
                Layout.topMargin: 4
                visible: panel.confident && panel.shownActions.length > 0
                text: "What Everstead can do"
                font.pixelSize: 16
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }

            Repeater {
                model: panel.confident ? panel.shownActions : []

                delegate: Rectangle {
                    id: actionRow

                    required property string modelData
                    property var info: actionRunner.actionInfo(modelData)
                    property bool running: actionRunner.currentActionId === modelData
                    property var ended: !running && actionRunner.lastResult
                        && actionRunner.lastResult.actionId === modelData
                        ? actionRunner.lastResult : null

                    Layout.fillWidth: true
                    Layout.leftMargin: 18
                    Layout.rightMargin: 18
                    Layout.preferredHeight: actionColumn.implicitHeight + 20
                    radius: 12
                    color: horizonTheme.subtleAlt
                    border.color: horizonTheme.accent

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        anchors.leftMargin: 14
                        spacing: 12

                        ColumnLayout {
                            id: actionColumn

                            Layout.fillWidth: true
                            spacing: 3

                            Label {
                                Layout.fillWidth: true
                                text: actionRow.info.title || ""
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                wrapMode: Text.WordWrap
                            }

                            Label {
                                Layout.fillWidth: true
                                text: actionRow.running
                                    ? actionRunner.progress
                                    : (actionRow.info.whatItDoes || "")
                                font.pixelSize: 13
                                color: horizonTheme.secondary
                                wrapMode: Text.WordWrap
                            }

                            // Preview / Advanced: the exact operation.
                            Label {
                                Layout.fillWidth: true
                                visible: panel.technical
                                text: "What will run: " + (actionRow.info.operation || "")
                                textFormat: Text.PlainText
                                font.family: "monospace"
                                font.pixelSize: 12
                                color: horizonTheme.muted
                                wrapMode: Text.WrapAnywhere
                            }

                            // How it ended, with any choice it offers (for example
                            // "Install updates anyway" when no restore point was made).
                            Label {
                                Layout.fillWidth: true
                                visible: actionRow.ended !== null
                                text: actionRow.ended ? actionRow.ended.message : ""
                                textFormat: Text.PlainText
                                font.pixelSize: 13
                                color: actionRow.ended && actionRow.ended.status === "failed"
                                    ? horizonTheme.danger : horizonTheme.text
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                visible: actionRow.ended !== null
                                    && (actionRow.ended.nextActionId || "").length > 0
                                spacing: 8

                                ChipButton {
                                    text: actionRow.ended ? (actionRow.ended.nextLabel || "") : ""
                                    onClicked: {
                                        var next = actionRow.ended.nextActionId
                                        actionRunner.clearResult()
                                        panel.fixRequested(next)
                                    }
                                }

                                ChipButton {
                                    text: "Cancel"
                                    onClicked: actionRunner.clearResult()
                                }
                            }
                        }

                        ChipButton {
                            text: actionRow.running ? "Working…" : "Do this…"
                            enabled: !actionRunner.busy
                            strong: true
                            onClicked: panel.fixRequested(actionRow.modelData)

                            ToolTip.text: actionRunner.busy && !actionRow.running
                                ? "Another fix is running" : "Shows what will happen first"
                            ToolTip.visible: hovered
                            ToolTip.delay: 500
                        }
                    }
                }
            }

            // "What did Everstead change": the latest history.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 6
                visible: panel.confident && panel.answer.showHistory === true

                Label {
                    visible: actionRunner.history.length === 0
                    text: "Everstead hasn't changed anything yet."
                    font.pixelSize: 15
                    color: horizonTheme.muted
                }

                // Rows come ready-made from Python (horizon/actions/history.py
                // recent_changes), each with its plain-language message.
                Repeater {
                    model: panel.confident && panel.answer.showHistory
                        ? actionRunner.recentChanges : []

                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 0

                        Label {
                            Layout.fillWidth: true
                            text: "•  " + modelData.title + ": " + modelData.status
                                + " (" + Qt.formatDateTime(new Date(modelData.time * 1000),
                                                           "MMM d, h:mm AP") + ")"
                            textFormat: Text.PlainText
                            font.pixelSize: 14
                            color: horizonTheme.text
                            wrapMode: Text.WordWrap
                        }

                        Label {
                            visible: modelData.message.length > 0
                            Layout.fillWidth: true
                            Layout.leftMargin: 18
                            text: modelData.message
                            textFormat: Text.PlainText
                            font.pixelSize: 13
                            color: horizonTheme.secondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }

            // Help topics that mention what was typed.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                spacing: 4
                visible: panel.hasAnswer && !assistant.busy && panel.answer.helpMatches.length > 0
                    && !panel.confident

                Label {
                    text: "Help topics"
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    color: horizonTheme.secondary
                }

                Repeater {
                    model: panel.hasAnswer ? panel.answer.helpMatches : []

                    delegate: ChipButton {
                        required property var modelData
                        text: "?  " + modelData.title
                        onClicked: panel.helpRequested(modelData.title)
                    }
                }
            }

            // Links: Settings panel, Everstead page, app, help, Terminal.
            Flow {
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                Layout.topMargin: 4
                spacing: 8
                visible: panel.hasAnswer && !assistant.busy

                ChipButton {
                    // "Open Appearance settings" only without Zorin Appearance (0.6.28).
                    visible: panel.confident && panel.answer.panel.length > 0
                             && !(panel.answer.panelIfNoApp && panel.installedApp() !== null)
                    text: panel.confident ? panel.answer.panelTitle : ""
                    strong: true
                    onClicked: panel.openPanel(panel.answer.panel)
                }

                ChipButton {
                    property var app: panel.confident ? panel.installedApp() : null
                    visible: app !== null
                    text: app ? "Open " + app.name : ""
                    strong: true
                    onClicked: panel.appRequested(app)
                }

                // "Get Steam…", "Get Discord…" (0.6.27): Install apps' details page,
                // where installing asks for approval as usual. "Open" once it's installed.
                Repeater {
                    model: panel.confident && panel.answer.getApps ? panel.answer.getApps : []

                    delegate: ChipButton {
                        objectName: "answerGetApp"
                        readonly property var installed: panel.installedById(modelData.id, modelData.name)
                        text: installed ? "Open " + modelData.name : "Get " + modelData.name + "…"
                        strong: true
                        onClicked: {
                            if (installed)
                                panel.appRequested(installed)
                            else
                                panel.openAppDetails(modelData.id, modelData.name)
                        }
                    }
                }

                // One fixed website the answer offers (from Everstead's own answers).
                ChipButton {
                    objectName: "answerLink"
                    visible: panel.confident && !!panel.answer.link
                    text: panel.answer.link ? panel.answer.link.text : ""
                    onClicked: {
                        var result = assistant.openAnswerLink()
                        notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
                    }
                }

                // A second fixed website (0.6.39: check a game's anti-cheat).
                ChipButton {
                    objectName: "answerExtraLink"
                    visible: panel.confident && !!panel.answer.extraLink
                    text: panel.answer.extraLink ? panel.answer.extraLink.text : ""
                    onClicked: {
                        var result = assistant.openExtraLink()
                        notificationManager.show(result, result.indexOf("Opening ") === 0 ? "success" : "error")
                    }
                }

                ChipButton {
                    visible: panel.confident && panel.answer.page.length > 0
                    text: panel.confident ? panel.answer.pageTitle : ""
                    onClicked: panel.pageRequested(panel.answer.page, panel.answer.folder)
                }

                ChipButton {
                    visible: panel.confident && panel.answer.helpTopic.length > 0
                    text: "Read about it in Help"
                    onClicked: panel.helpRequested(panel.answer.helpTopic)
                }

                // Advanced only: the user's own Terminal, with nothing typed in it.
                ChipButton {
                    visible: assistant.mode === "advanced" && assistant.terminalAvailable
                    text: "Open in Terminal"
                    onClicked: {
                        var result = assistant.openTerminal()
                        notificationManager.show(result,
                            result.indexOf("Opening") === 0 ? "info" : "error")
                    }

                    ToolTip.text: "Opens your Terminal. Everstead doesn't type or run anything in it."
                    ToolTip.visible: hovered
                    ToolTip.delay: 500
                }
            }

            // Under every other answer too, as an extra (only on click).
            WebSearchOffer {
                objectName: "webSearchExtra"
                Layout.fillWidth: true
                Layout.leftMargin: 22
                Layout.rightMargin: 22
                Layout.topMargin: 4
                visible: panel.confident && !assistant.busy && (panel.answer.question || "").length > 0
                question: panel.hasAnswer ? (panel.answer.question || "") : ""
                lookupWord: panel.hasAnswer && panel.answer.dictionary ? (panel.answer.dictionary.lookup || "") : ""
            }

            Item {
                Layout.preferredHeight: 10
            }
        }
    }
}
