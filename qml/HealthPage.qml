// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

Page {
    id: healthPage

    objectName: "healthPage"

    property var pageStack
    // A card's link to another Everstead page ("recentProblems").
    signal pageRequested(string page)
    // Bumped every 30 seconds so "Last checked 2 min ago" stays current.
    property int clockTick: 0
    // Which cards have "Show details" open, by check id. Kept here so it
    // survives the cards being rebuilt when new results arrive.
    property var expanded: ({})

    function toggleDetails(checkId) {
        var copy = Object.assign({}, expanded)
        copy[checkId] = !copy[checkId]
        expanded = copy
    }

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

    function lastCheckedText() {
        // Reading clockTick makes this re-evaluate as time passes.
        var tick = healthPage.clockTick
        var when = healthService.lastChecked

        if (when <= 0)
            return healthService.checking ? "Checking now…" : "Not checked yet"

        var minutes = Math.floor((Date.now() - when) / 60000)
        var text

        if (minutes < 1)
            text = "Last checked just now"
        else if (minutes === 1)
            text = "Last checked 1 min ago"
        else if (minutes < 60)
            text = "Last checked " + minutes + " min ago"
        else
            text = "Last checked at "
                + Qt.formatTime(new Date(when), "h:mm AP")

        return healthService.checking ? text + " · Checking again…" : text
    }

    // A Fix button was pressed: ask the runner, which decides whether an
    // approval card is needed. Nothing runs without one (except risk-free
    // fixes that need no password, such as opening the update tool).
    function handleFix(actionId) {
        var answer = actionRunner.request(actionId)

        // Look again at the helper / restore point setup (for example after
        // the install command was run); an open card updates by itself.
        actionRunner.checkSetup()

        if (answer === "card")
            approvalCard.show(actionRunner.actionInfo(actionId))
        else if (answer === "busy")
            notificationManager.show(
                "Another fix is running. Please wait for it to finish.", "info")
    }

    function resultColor(status) {
        if (status === "done")
            return horizonTheme.good
        if (status === "failed")
            return horizonTheme.danger
        return horizonTheme.muted
    }

    function resultWord(status) {
        if (status === "done")
            return "Done"
        if (status === "failed")
            return "Didn't work"
        return "Canceled"
    }

    function historyTime(seconds) {
        var when = new Date(seconds * 1000)
        var now = new Date()
        var time = Qt.formatTime(when, "h:mm AP")

        if (when.toDateString() === now.toDateString())
            return "Today, " + time

        var yesterday = new Date(now.getTime() - 86400000)
        if (when.toDateString() === yesterday.toDateString())
            return "Yesterday, " + time

        return Qt.formatDate(when, "MMM d, yyyy") + ", " + time
    }

    ApprovalCard {
        id: approvalCard
        objectName: "approvalCard"

        onApproved: function(actionId) { actionRunner.approve(actionId) }
        onCancelled: function(actionId) { actionRunner.cancel(actionId) }
        onAlternativeChosen: function(actionId) { healthPage.handleFix(actionId) }
    }

    // The helper and restore point setup are checked in the background; an
    // open card picks up the answer.
    Connections {
        target: actionRunner

        function onSetupChanged() {
            approvalCard.refresh(actionRunner.actionInfo(approvalCard.info.id || ""))
        }
    }

    Timer {
        interval: 30000
        repeat: true
        running: true
        onTriggered: healthPage.clockTick++
    }

    // Show the saved results straight away; check again in the
    // background only if they are more than five minutes old.
    Component.onCompleted: {
        healthService.refreshIfStale()
        actionRunner.checkSetup()
        errorExplainer.refreshRecentIfStale()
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
                text: "←  Home"
                font.pixelSize: 15

                ToolTip.text: "Return to the Everstead Home screen."
                ToolTip.visible: hovered
                ToolTip.delay: 700

                objectName: "homeButton"
                onClicked: Navigation.goHome(pageStack)
            }

            Item {
                Layout.fillWidth: true
            }
        }

        Label {
            text: "Health"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        Label {
            Layout.fillWidth: true
            text: "How your computer is doing, in plain language. Nothing changes unless you approve it."
            font.pixelSize: 15
            color: horizonTheme.muted
            wrapMode: Text.WordWrap
        }

        // Overall headline.
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: headlineRow.implicitHeight + 32

            radius: 16
            color: horizonTheme.surface
            border.color: horizonTheme.border

            RowLayout {
                id: headlineRow

                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                spacing: 16

                Rectangle {
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                    radius: 11
                    color: healthPage.statusColor(healthService.overall)
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3

                    Label {
                        Layout.fillWidth: true
                        text: healthService.headline
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        Layout.fillWidth: true
                        text: healthPage.lastCheckedText()
                        font.pixelSize: 13
                        color: horizonTheme.muted
                    }
                }

                Button {
                    text: healthService.checking ? "Checking..." : "↻  Check again"
                    font.pixelSize: 14
                    enabled: !healthService.checking

                    ToolTip.text: "Run all the health checks again."
                    ToolTip.visible: hovered
                    ToolTip.delay: 700

                    onClicked: healthService.refresh()
                }
            }
        }

        // What the running fix is doing, then how it ended.
        Rectangle {
            id: actionStatus

            property var result: actionRunner.lastResult
            property bool hasResult: result && result.status !== undefined
            property bool showOutput: false

            Layout.fillWidth: true
            Layout.preferredHeight: actionStatusColumn.implicitHeight + 24
            visible: actionRunner.busy || hasResult

            radius: 14
            color: horizonTheme.surface
            border.color: actionRunner.busy
                ? horizonTheme.borderStrong
                : healthPage.resultColor(hasResult ? result.status : "")

            onResultChanged: showOutput = false

            ColumnLayout {
                id: actionStatusColumn

                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                anchors.leftMargin: 18
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    BusyIndicator {
                        visible: actionRunner.busy
                        running: actionRunner.busy
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                    }

                    Label {
                        visible: !actionRunner.busy && actionStatus.hasResult
                        text: !actionStatus.hasResult ? ""
                            : actionStatus.result.status === "done" ? "✓"
                            : actionStatus.result.status === "failed" ? "✕" : "↺"
                        font.pixelSize: 20
                        font.weight: Font.Bold
                        color: healthPage.resultColor(
                            actionStatus.hasResult ? actionStatus.result.status : "")
                    }

                    Label {
                        Layout.fillWidth: true
                        text: actionRunner.busy
                            ? actionRunner.progress
                            : actionStatus.hasResult ? actionStatus.result.message : ""
                        textFormat: Text.PlainText
                        font.pixelSize: 15
                        color: horizonTheme.text
                        wrapMode: Text.WordWrap
                    }

                    Button {
                        id: outputButton

                        visible: !actionRunner.busy && actionStatus.hasResult
                            && (actionStatus.result.details || "").length > 0
                        flat: true
                        text: actionStatus.showOutput ? "Hide details" : "Show details"
                        onClicked: actionStatus.showOutput = !actionStatus.showOutput

                        contentItem: Label {
                            text: outputButton.text
                            font.pixelSize: 13
                            font.underline: outputButton.hovered
                            color: horizonTheme.accentStrong
                        }

                        background: Rectangle {
                            radius: 6
                            color: outputButton.hovered ? horizonTheme.subtle : "transparent"
                        }
                    }

                    ToolButton {
                        visible: !actionRunner.busy && actionStatus.hasResult
                        text: "×"
                        font.pixelSize: 20
                        ToolTip.text: "Dismiss this message"
                        ToolTip.visible: hovered
                        onClicked: actionRunner.clearResult()
                    }
                }

                // A choice offered with the result (e.g. no restore point could
                // be made: "Install updates anyway" or Cancel). Never automatic.
                RowLayout {
                    objectName: "resultChoice"
                    Layout.fillWidth: true
                    Layout.leftMargin: 40
                    spacing: 10
                    visible: !actionRunner.busy && actionStatus.hasResult
                        && (actionStatus.result.nextActionId || "").length > 0

                    Button {
                        objectName: "resultChoiceButton"
                        text: actionStatus.hasResult ? (actionStatus.result.nextLabel || "") : ""
                        onClicked: {
                            var next = actionStatus.result.nextActionId
                            actionRunner.clearResult()
                            healthPage.handleFix(next)
                        }
                    }

                    Button {
                        objectName: "resultChoiceCancel"
                        text: "Cancel"
                        flat: true
                        onClicked: {
                            actionRunner.clearResult()
                            notificationManager.show("Nothing was installed.", "info")
                        }
                    }

                    Item { Layout.fillWidth: true }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: outputLabel.implicitHeight + 16
                    visible: actionStatus.showOutput && !actionRunner.busy
                    radius: 8
                    color: horizonTheme.surfaceHover

                    Label {
                        id: outputLabel

                        anchors.fill: parent
                        anchors.margins: 8
                        text: actionStatus.hasResult ? (actionStatus.result.details || "") : ""
                        textFormat: Text.PlainText
                        font.family: "monospace"
                        font.pixelSize: 12
                        color: horizonTheme.secondary
                        wrapMode: Text.WrapAnywhere
                    }
                }
            }
        }

        ScrollView {
            id: healthScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: healthScroll.availableWidth
                spacing: 12

                Repeater {
                    model: healthService.results

                    delegate: Rectangle {
                        id: checkCard

                        required property var modelData
                        property bool showDetails: healthPage.expanded[modelData.id] === true

                        Layout.fillWidth: true
                        Layout.preferredHeight: cardColumn.implicitHeight + 28

                        radius: 14
                        color: horizonTheme.surface
                        border.color: horizonTheme.border

                        // Colored status stripe.
                        Rectangle {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            anchors.margins: 10
                            width: 5
                            radius: 3
                            color: healthPage.statusColor(checkCard.modelData.status)
                        }

                        ColumnLayout {
                            id: cardColumn

                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.leftMargin: 28
                            anchors.rightMargin: 18
                            anchors.topMargin: 14
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10

                                Label {
                                    Layout.fillWidth: true
                                    text: checkCard.modelData.title
                                    font.pixelSize: 17
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }

                                Label {
                                    text: checkCard.modelData.checking
                                        ? "Checking…"
                                        : healthPage.statusWord(checkCard.modelData.status)
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: checkCard.modelData.checking
                                        ? horizonTheme.muted
                                        : healthPage.statusColor(checkCard.modelData.status)
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                text: checkCard.modelData.summary
                                textFormat: Text.PlainText
                                font.pixelSize: 14
                                color: horizonTheme.text
                                wrapMode: Text.WordWrap
                            }

                            // Fix buttons: one per action that can help with this check.
                            Flow {
                                Layout.fillWidth: true
                                Layout.topMargin: 2
                                spacing: 8
                                visible: (checkCard.modelData.actionIds || []).length > 0

                                Repeater {
                                    model: checkCard.modelData.actionIds || []

                                    delegate: Button {
                                        id: fixButton

                                        required property string modelData
                                        property var fixInfo: actionRunner.actionInfo(modelData)
                                        property bool running: actionRunner.currentActionId === modelData
                                        // Next to "Make a restore point, then install updates":
                                        // a small link, not a second big button (Dec 14).
                                        property bool asLink: modelData === "open_software_updater"

                                        objectName: "fix_" + modelData
                                        text: running ? "Working…"
                                            : asLink ? "Open the update tool"
                                            : (fixInfo.title || modelData)
                                        enabled: !actionRunner.busy
                                        height: 36
                                        flat: asLink

                                        ToolTip.text: actionRunner.busy && !running
                                            ? "Another fix is running"
                                            : (fixInfo.whatItDoes || "")
                                        ToolTip.visible: hovered
                                        ToolTip.delay: 500

                                        onClicked: healthPage.handleFix(modelData)

                                        contentItem: Label {
                                            text: fixButton.text
                                            font.pixelSize: 13
                                            font.weight: fixButton.asLink ? Font.Normal : Font.DemiBold
                                            font.underline: fixButton.asLink && fixButton.hovered
                                            color: !fixButton.enabled ? horizonTheme.muted
                                                : fixButton.asLink ? horizonTheme.accentStrong
                                                : horizonTheme.textStrong
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            leftPadding: 6
                                            rightPadding: 6
                                        }

                                        background: Rectangle {
                                            radius: 9
                                            color: fixButton.asLink ? "transparent"
                                                : fixButton.hovered && fixButton.enabled
                                                ? horizonTheme.subtle : horizonTheme.subtleAlt
                                            border.color: fixButton.enabled
                                                ? horizonTheme.accent : horizonTheme.border
                                            border.width: fixButton.asLink ? 0 : 1
                                        }
                                    }
                                }
                            }

                            // A link to an Everstead page, e.g. Recent problems for a drive card,
                            // or a help topic ("help:<title>", e.g. finding a busy browser tab).
                            Button {
                                id: pageLink
                                objectName: "pageLink_" + checkCard.modelData.id
                                readonly property string page: checkCard.modelData.page || ""
                                visible: page === "recentProblems" || page === "settings:health"
                                         || page.indexOf("help:") === 0
                                text: page.indexOf("help:") === 0 ? busyWatch.helpButton
                                    : page === "settings:health" ? "Open Settings → Health" : "See recent problems"
                                height: 36
                                onClicked: healthPage.pageRequested(checkCard.modelData.page)

                                contentItem: Label {
                                    text: pageLink.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    leftPadding: 6
                                    rightPadding: 6
                                }

                                background: Rectangle {
                                    radius: 9
                                    color: pageLink.hovered ? horizonTheme.subtle : horizonTheme.subtleAlt
                                    border.color: horizonTheme.border
                                    border.width: 1
                                }
                            }

                            // Disabled buttons can't show tooltips, so say it plainly.
                            Label {
                                Layout.fillWidth: true
                                visible: actionRunner.busy
                                    && (checkCard.modelData.actionIds || []).length > 0
                                    && (checkCard.modelData.actionIds || []).indexOf(
                                        actionRunner.currentActionId) === -1
                                text: "Another fix is running. These buttons work again when it's done."
                                font.pixelSize: 12
                                color: horizonTheme.muted
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                visible: checkCard.modelData.details.length > 0
                                         || checkCard.modelData.canDismiss === true

                                Button {
                                    id: detailsButton

                                    visible: checkCard.modelData.details.length > 0
                                    text: checkCard.showDetails
                                        ? "Hide details" : "Show details"
                                    font.pixelSize: 13
                                    flat: true

                                    onClicked: healthPage.toggleDetails(checkCard.modelData.id)

                                    // Theme colours, so it reads well in Light and Dark.
                                    contentItem: Label {
                                        text: (checkCard.showDetails ? "▾  " : "▸  ")
                                            + detailsButton.text
                                        font.pixelSize: 13
                                        font.underline: detailsButton.hovered
                                        color: horizonTheme.accentStrong
                                        verticalAlignment: Text.AlignVCenter
                                    }

                                    background: Rectangle {
                                        radius: 6
                                        color: detailsButton.hovered
                                            ? horizonTheme.subtle : "transparent"
                                    }
                                }

                                Item {
                                    Layout.fillWidth: true
                                }

                                // 0.6.49: for something the person has decided on.
                                // Never offered for a failing drive.
                                Button {
                                    id: dismissButton
                                    objectName: "dismiss_" + checkCard.modelData.id
                                    visible: checkCard.modelData.canDismiss === true
                                    text: "Don't remind me about this"
                                    font.pixelSize: 13
                                    flat: true
                                    ToolTip.text: "It leaves the count and goes under Dismissed. It comes back "
                                        + "by itself if the problem changes or gets worse."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 500
                                    onClicked: healthService.dismiss(checkCard.modelData.id)

                                    contentItem: Label {
                                        text: dismissButton.text
                                        font.pixelSize: 13
                                        font.underline: dismissButton.hovered
                                        color: horizonTheme.muted
                                        verticalAlignment: Text.AlignVCenter
                                    }

                                    background: Rectangle {
                                        radius: 6
                                        color: dismissButton.hovered ? horizonTheme.subtle : "transparent"
                                    }
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: detailsLabel.implicitHeight + 20
                                visible: checkCard.showDetails
                                    && checkCard.modelData.details.length > 0

                                radius: 9
                                color: horizonTheme.surfaceHover

                                Label {
                                    id: detailsLabel

                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 10
                                    text: checkCard.modelData.details
                                    font.pixelSize: 13
                                    color: horizonTheme.secondary
                                    wrapMode: Text.WordWrap
                                    textFormat: Text.PlainText
                                }
                            }
                        }
                    }
                }

                // Dismissed (0.6.49): out of the count, each can be brought back.
                Label {
                    objectName: "dismissedHeading"
                    visible: (healthService.dismissedResults || []).length > 0
                    Layout.topMargin: 14
                    text: "Dismissed"
                    font.pixelSize: 21
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }

                Label {
                    visible: (healthService.dismissedResults || []).length > 0
                    Layout.fillWidth: true
                    text: "You chose not to be reminded about these. They don't count, and they come back by "
                        + "themselves if the problem changes or gets worse."
                    font.pixelSize: 13
                    color: horizonTheme.muted
                    wrapMode: Text.WordWrap
                }

                Repeater {
                    model: healthService.dismissedResults

                    delegate: Rectangle {
                        id: dismissedCard
                        required property var modelData
                        objectName: "dismissedCard_" + modelData.id
                        Layout.fillWidth: true
                        Layout.preferredHeight: dismissedRow.implicitHeight + 24
                        radius: 14
                        color: horizonTheme.surface
                        border.color: horizonTheme.border

                        RowLayout {
                            id: dismissedRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 18
                            anchors.rightMargin: 14
                            spacing: 10

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    text: dismissedCard.modelData.title
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.text
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: dismissedCard.modelData.summary
                                    textFormat: Text.PlainText
                                    font.pixelSize: 13
                                    color: horizonTheme.muted
                                    wrapMode: Text.WordWrap
                                }
                            }

                            ChipButton {
                                objectName: "restore_" + dismissedCard.modelData.id
                                text: "Show it again"
                                onClicked: healthService.restore(dismissedCard.modelData.id)
                            }
                        }
                    }
                }

                // Recent problems from the PC's own records (last 24 hours).
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 14
                    spacing: 10

                    Label {
                        Layout.fillWidth: true
                        text: "Recent problems"
                        font.pixelSize: 21
                        font.weight: Font.DemiBold
                        color: horizonTheme.textStrong
                    }

                    ChipButton {
                        text: errorExplainer.recentLoading ? "Checking…" : "Refresh"
                        enabled: !errorExplainer.recentLoading
                        onClicked: errorExplainer.refreshRecent()
                    }

                    ChipButton {
                        objectName: "explainAnErrorButton"
                        text: "Explain an error…"
                        onClicked: healthPage.pageStack.push(errorExplainerComponent)

                        ToolTip.text: "Paste an error message and Everstead explains it"
                        ToolTip.visible: hovered
                        ToolTip.delay: 500
                    }
                }

                RecentProblemsList {
                    objectName: "healthRecentProblems"
                    Layout.fillWidth: true
                    limit: 5
                    onExplainRequested: function(key) {
                        healthPage.pageStack.push(errorExplainerComponent, { initialProblem: key })
                    }
                }

                // History of every fix Everstead ran, newest first.
                Label {
                    Layout.topMargin: 14
                    text: "What Everstead changed"
                    font.pixelSize: 21
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: historyColumn.implicitHeight + 24

                    radius: 14
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    ColumnLayout {
                        id: historyColumn

                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        anchors.leftMargin: 18
                        anchors.rightMargin: 18
                        spacing: 0

                        Label {
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            Layout.bottomMargin: 4
                            visible: actionRunner.history.length === 0
                            text: "Everstead hasn't changed anything yet. Every fix you approve will be listed here."
                            font.pixelSize: 14
                            color: horizonTheme.muted
                            wrapMode: Text.WordWrap
                        }

                        Repeater {
                            model: actionRunner.history

                            delegate: ColumnLayout {
                                id: historyRow

                                required property var modelData
                                required property int index

                                Layout.fillWidth: true
                                spacing: 3

                                Rectangle {
                                    Layout.fillWidth: true
                                    Layout.bottomMargin: 8
                                    visible: historyRow.index > 0
                                    height: 1
                                    color: horizonTheme.divider
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10

                                    Label {
                                        Layout.fillWidth: true
                                        text: historyRow.modelData.title
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        text: healthPage.resultWord(historyRow.modelData.result)
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        color: healthPage.resultColor(historyRow.modelData.result)
                                    }

                                    Label {
                                        text: healthPage.historyTime(historyRow.modelData.time)
                                        font.pixelSize: 12
                                        color: horizonTheme.muted
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true
                                    Layout.bottomMargin: 8
                                    text: historyRow.modelData.message
                                        + (historyRow.modelData.restorePoint
                                            ? " A restore point was made first." : "")
                                    textFormat: Text.PlainText
                                    font.pixelSize: 13
                                    color: horizonTheme.secondary
                                    wrapMode: Text.WordWrap
                                }
                            }
                        }
                    }
                }

                Item {
                    Layout.preferredHeight: 8
                }
            }
        }
    }
}
