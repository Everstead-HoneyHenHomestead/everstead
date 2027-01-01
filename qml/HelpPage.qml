// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Navigation.js" as Navigation

Page {
    id: helpPage

    property var pageStack

    // A topic's "Open …" button (e.g. "Open Tracker Shield"); Main opens the page.
    signal pageRequested(string page)
    property string normalizedSearch: helpSearchField.text.trim().toLowerCase()

    // Opened from the Home bar on one topic: shows it, already expanded.
    property string initialTopic: ""

    // Shared with the Home bar's help search (horizon/assistant/help_topics.json).
    property var helpTopics: assistant.helpTopics

    Component.onCompleted: {
        if (initialTopic.length > 0)
            helpSearchField.text = initialTopic
    }

    function topicMatches(topic) {
        if (normalizedSearch.length === 0)
            return true

        var searchableText = (
            topic.category + " "
            + topic.title + " "
            + topic.summary + " "
            + topic.details + " "
            + topic.keywords
        ).toLowerCase()

        return searchableText.indexOf(normalizedSearch) !== -1
    }

    function filterTopics() {
        // The setup guide and the FAQ come first (Dec 30).
        var guides = []
        var results = []

        for (var i = 0; i < helpTopics.length; i++) {
            if (!topicMatches(helpTopics[i]))
                continue
            if (helpTopics[i].format === "markdown")
                guides.push(helpTopics[i])
            else
                results.push(helpTopics[i])
        }

        return guides.concat(results)
    }

    // "Getting started guide" and "FAQ": show that guide, opened.
    function openGuide(title) {
        initialTopic = title
        helpSearchField.text = title
    }

    property var visibleTopics: filterTopics()

    background: Rectangle {
        color: horizonTheme.pageBackground
    }

    ColumnLayout {
        // At most horizonTheme.contentMaxWidth wide, centred (0.6.40).
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 36
        anchors.bottomMargin: 36
        width: Math.min(parent.width - 72, horizonTheme.contentMaxWidth)
        spacing: 16

        Button {
            text: "←  Home"
            font.pixelSize: 15

            ToolTip.text: "Return to the Everstead Home screen."
            ToolTip.visible: hovered
            ToolTip.delay: 700

            objectName: "homeButton"
            onClicked: Navigation.goHome(helpPage.pageStack)
        }

        Label {
            text: "Everstead Help"
            font.pixelSize: 34
            font.weight: Font.DemiBold
            color: horizonTheme.textStrong
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Label {
                Layout.fillWidth: true
                text: "Find clear answers and learn how to use Everstead."
                font.pixelSize: 15
                color: horizonTheme.muted
                wrapMode: Text.WordWrap
            }

            ChipButton {
                objectName: "helpExplainErrorButton"
                text: "Explain an error…"
                strong: true
                onClicked: helpPage.pageStack.push(errorExplainerComponent)

                ToolTip.text: "Paste an error message and Everstead explains it in plain language"
                ToolTip.visible: hovered
                ToolTip.delay: 500
            }

            ChipButton {
                objectName: "helpGettingStarted"
                text: "Getting started guide"
                onClicked: helpPage.openGuide("Getting started with Everstead")
            }

            ChipButton {
                objectName: "helpFaq"
                text: "FAQ"
                onClicked: helpPage.openGuide("Everstead FAQ")
            }

            ChipButton {
                objectName: "helpTakeTour"
                text: "Take the quick tour"
                onClicked: helpPage.pageStack.push(welcomeComponent, { tourOnly: true })
            }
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
                    id: helpSearchField

                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    placeholderText: "Search help topics..."
                    font.pixelSize: 17

                    color: horizonTheme.text
                    placeholderTextColor: horizonTheme.textStrong
                    selectionColor: horizonTheme.selection
                    selectedTextColor: horizonTheme.selectionText

                    background: null

                    ToolTip.text: "Search help topics, explanations, and keywords."
                    ToolTip.visible: hovered
                    ToolTip.delay: 700
                }

                Button {
                    visible: helpSearchField.text.length > 0
                    text: "Clear"

                    onClicked: helpSearchField.clear()

                    ToolTip.text: "Clear your search and show all help topics."
                    ToolTip.visible: hovered
                    ToolTip.delay: 700
                }
            }
        }

        Label {
            Layout.fillWidth: true
            Layout.preferredHeight: 100

            visible: helpPage.visibleTopics.length === 0

            text: "No matching help topics found. Try another search."
            font.pixelSize: 16
            color: horizonTheme.muted
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        ScrollView {
            id: helpScroll

            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            visible: helpPage.visibleTopics.length > 0

            ColumnLayout {
                width: helpScroll.availableWidth
                spacing: 14

                Repeater {
                    model: helpPage.visibleTopics

                    delegate: Rectangle {
                        id: topicCard

                        required property var modelData
                        property bool expanded: modelData.title === helpPage.initialTopic

                        Layout.fillWidth: true
                        Layout.preferredHeight: topicColumn.implicitHeight + 36

                        radius: 16
                        color: horizonTheme.surface
                        border.color: horizonTheme.border

                        ColumnLayout {
                            id: topicColumn

                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 18
                            spacing: 10

                            Label {
                                text: topicCard.modelData.category
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                color: horizonTheme.accentStrong
                            }

                            Label {
                                Layout.fillWidth: true
                                text: topicCard.modelData.title
                                font.pixelSize: 19
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                wrapMode: Text.WordWrap
                            }

                            Label {
                                Layout.fillWidth: true
                                text: topicCard.modelData.summary
                                font.pixelSize: 14
                                color: horizonTheme.muted
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                spacing: 10

                                // The topic's own page, where its switches and buttons are
                                // (Dec 22: Help alone didn't lead to Tracker Shield's switch).
                                Button {
                                    objectName: "helpTopicOpenPage"
                                    visible: (topicCard.modelData.pageTitle || "").length > 0
                                    text: topicCard.modelData.pageTitle || ""
                                    highlighted: true

                                    ToolTip.text: "Go to the page this topic is about."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700

                                    onClicked: helpPage.pageRequested(topicCard.modelData.page)
                                }

                                Button {
                                    objectName: "helpTopicReadMore"
                                    text: topicCard.expanded
                                        ? "Show less"
                                        : "Read more"

                                    ToolTip.text: topicCard.expanded
                                        ? "Collapse this explanation."
                                        : "Show the full explanation."
                                    ToolTip.visible: hovered
                                    ToolTip.delay: 700

                                    onClicked: topicCard.expanded = !topicCard.expanded
                                }
                            }

                            Label {
                                objectName: "helpTopicDetails"
                                Layout.fillWidth: true
                                visible: topicCard.expanded
                                text: topicCard.modelData.details
                                // The guides are Markdown, the same text as docs/*.md (Dec 30).
                                textFormat: topicCard.modelData.format === "markdown"
                                    ? Text.MarkdownText : Text.AutoText
                                font.pixelSize: 14
                                color: horizonTheme.secondary
                                wrapMode: Text.WordWrap
                                // A web address in a guide opens your browser, only when clicked.
                                onLinkActivated: function(link) {
                                    if (link.indexOf("https://") === 0)
                                        Qt.openUrlExternally(link)
                                }
                                HoverHandler {
                                    cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor
                                }
                            }

                            // A topic can offer one read-only check (e.g. "Check again" on
                            // Restore points); its result shows right here.
                            RowLayout {
                                Layout.fillWidth: true
                                visible: topicCard.expanded && (topicCard.modelData.action || "").length > 0
                                spacing: 10

                                Button {
                                    objectName: "helpTopicAction"
                                    text: actionRunner.currentActionId === topicCard.modelData.action
                                        ? "Checking…"
                                        : (actionRunner.actionInfo(topicCard.modelData.action || "").title || "")
                                    enabled: !actionRunner.busy
                                    onClicked: {
                                        var answer = actionRunner.request(topicCard.modelData.action)
                                        if (answer === "busy")
                                            notificationManager.show(
                                                "Another change is running. Please wait for it to finish.", "info")
                                    }
                                }

                                Label {
                                    objectName: "helpTopicActionResult"
                                    Layout.fillWidth: true
                                    property var result: actionRunner.lastResult
                                    visible: result && result.actionId === topicCard.modelData.action
                                    text: visible ? result.message : ""
                                    font.pixelSize: 14
                                    color: visible && result.status === "failed"
                                        ? horizonTheme.danger : horizonTheme.text
                                    wrapMode: Text.WordWrap
                                    textFormat: Text.PlainText
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
