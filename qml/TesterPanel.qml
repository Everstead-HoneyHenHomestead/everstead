// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The Tester's guide (everstead --tester; Dec 14): one step at a time,
// beside the normal app. It never runs anything itself: every real change in
// Everstead still uses its normal approval card. No pop-up windows.
Rectangle {
    id: panel
    objectName: "testerPanel"

    property bool showFinish: false
    property string lastQuestion: ""
    property string lastEmail: ""
    property string folderMessage: ""
    // A new step: its own saved note (the note field is typed in, so not bound).
    property string stepId: tester.step.id || ""
    onStepIdChanged: {
        noteField.text = tester.step.note || ""
        stepShownAt = Date.now()
        topArea.tallest = topArea.implicitHeight
    }
    // A click within half a second of a new step appearing is ignored: it was
    // meant for the step before (Dec 14: the wrong step got marked).
    property double stepShownAt: 0
    function settled() { return Date.now() - stepShownAt > 500 }

    color: horizonTheme.surface
    border.color: horizonTheme.borderStrong

    function stepStatusText(status) {
        if (status === "pass") return "You marked this: Pass"
        if (status === "fail") return "You marked this: Fail"
        if (status === "skip") return "You marked this: Skipped"
        return ""
    }

    ScrollView {
        id: scroller
        objectName: "testerScroll"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: bottomBar.top
        anchors.margins: 1
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroller.availableWidth
            spacing: 12

            Item { Layout.preferredHeight: 4 }

            // Everything above the step can change size by itself (save message,
            // folder check, newer version). When it does, the scroll position
            // follows, so what's under the mouse stays put (Dec 14).
            ColumnLayout {
                id: topArea
                Layout.fillWidth: true
                spacing: 12
                // It never shrinks by itself (a message going away leaves its
                // space until the next step), so nothing below it jumps up.
                property real tallest: 0
                Layout.minimumHeight: tallest
                onImplicitHeightChanged: tallest = Math.max(tallest, implicitHeight)
                property real lastHeight: 0
                onHeightChanged: {
                    var flick = scroller.contentItem
                    if (lastHeight > 0 && flick && flick.contentY > 0)
                        flick.contentY = Math.max(0, flick.contentY + height - lastHeight)
                    lastHeight = height
                }

            // ---------------------------------------------------- header
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 4

                Label {
                    text: "Tester's guide"
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }
                Label {
                    objectName: "testerCounts"
                    Layout.fillWidth: true
                    text: tester.counts.pass + " passed · " + tester.counts.fail + " failed · "
                          + tester.counts.skip + " skipped · " + tester.counts.left + " to do"
                    color: horizonTheme.muted
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
                Label {
                    objectName: "testerSaved"
                    Layout.fillWidth: true
                    Layout.preferredHeight: savedMetrics.height * 2 + 2   // fixed: never shifts the panel
                    text: tester.saveMessage
                    color: horizonTheme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    verticalAlignment: Text.AlignTop
                    FontMetrics { id: savedMetrics; font.pixelSize: 12 }
                }
            }

            // ---------------------------------------- the hand-off folder
            Rectangle {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Layout.preferredHeight: folderColumn.implicitHeight + 20
                radius: 10
                color: "transparent"
                border.color: horizonTheme.border

                ColumnLayout {
                    id: folderColumn
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6

                    Label {
                        Layout.fillWidth: true
                        text: tester.folder.length > 0
                              ? "Hand-off folder: " + tester.folder
                              : "Where should your results go? Plug in and unlock the USB stick, then pick it."
                        font.pixelSize: 13
                        color: horizonTheme.text
                        wrapMode: Text.WrapAnywhere
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: tester.folderProblem.length > 0 ? tester.folderProblem : panel.folderMessage
                        color: horizonTheme.danger
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                    Repeater {
                        model: tester.folder.length > 0 ? [] : tester.candidates
                        delegate: Button {
                            objectName: "testerFolder_" + index
                            Layout.fillWidth: true
                            text: "Use " + modelData.label + (modelData.encrypted ? " (encrypted)" : "")
                            onClicked: panel.folderMessage = tester.useFolder(modelData.path)
                        }
                    }
                    RowLayout {
                        spacing: 8
                        Button {
                            objectName: "testerLookAgain"
                            text: tester.folder.length > 0 ? "Check for answers" : "Look again"
                            onClicked: { panel.folderMessage = ""; tester.checkFolder() }
                        }
                        Label {
                            visible: tester.folder.length === 0 && tester.candidates.length === 0
                            Layout.fillWidth: true
                            text: "No USB stick found. Results are still saved on this PC."
                            color: horizonTheme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                    }
                    Label {
                        objectName: "testerAnswered"
                        Layout.fillWidth: true
                        visible: tester.answeredCount > 0
                        text: "The developer has answered " + tester.answeredCount
                              + (tester.answeredCount === 1 ? " question" : " questions")
                              + ". Each answer is shown at its step."
                        color: horizonTheme.text
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // ------------------------------- a newer Everstead on the stick
            Rectangle {
                objectName: "testerNewer"
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                visible: !!tester.newer.version
                Layout.preferredHeight: visible ? newerColumn.implicitHeight + 20 : 0
                radius: 10
                color: horizonTheme.subtleAlt
                border.color: horizonTheme.accentStrong

                ColumnLayout {
                    id: newerColumn
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6

                    Label {
                        Layout.fillWidth: true
                        text: "A newer Everstead (" + (tester.newer.version || "") + ") is on the stick. "
                              + "You have " + (tester.newer.installed || "") + ". Your results so far are kept."
                        font.pixelSize: 13
                        color: horizonTheme.textStrong
                        wrapMode: Text.WordWrap
                    }
                    Button {
                        objectName: "testerInstallNewer"
                        text: "Open it in Software to install"
                        onClicked: Qt.openUrlExternally(tester.newer.url)
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Or type this in a Terminal:"
                        font.pixelSize: 12
                        color: horizonTheme.muted
                    }
                    TextEdit {
                        Layout.fillWidth: true
                        readOnly: true
                        selectByMouse: true
                        text: tester.newer.command || ""
                        font.family: "monospace"
                        font.pixelSize: 12
                        color: horizonTheme.text
                        wrapMode: TextEdit.WrapAnywhere
                    }
                }
            }

                Item { Layout.fillHeight: true }   // the kept space, at the bottom
            }   // topArea

            // ----------------------------------------------- which group
            ComboBox {
                id: groupChooser
                objectName: "testerGroups"
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                model: tester.groups
                currentIndex: {
                    for (var i = 0; i < tester.groups.length; i++)
                        if (tester.groups[i].current) return i
                    return 0
                }
                displayText: currentIndex >= 0 && tester.groups.length > 0
                             ? tester.groups[currentIndex].title + "  (" + tester.groups[currentIndex].done
                               + "/" + tester.groups[currentIndex].total + ")"
                             : ""
                delegate: ItemDelegate {
                    width: groupChooser.width
                    text: modelData.title + "  (" + modelData.done + "/" + modelData.total + ")"
                    onClicked: tester.goTo(modelData.first)
                }
            }

            // ------------------------------------------------- the step
            Rectangle {
                objectName: "testerRisky"
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                visible: !!tester.step.optional
                Layout.preferredHeight: visible ? riskyColumn.implicitHeight + 16 : 0
                radius: 10
                color: "transparent"
                border.color: tester.step.risky ? horizonTheme.danger : horizonTheme.border

                ColumnLayout {
                    id: riskyColumn
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 6
                    Label {
                        Layout.fillWidth: true
                        text: tester.step.risky
                              ? "⚠ Optional, and it changes system settings. Only in a virtual machine, after taking a snapshot. "
                                + "On a real PC, read each card and click Cancel."
                              : "Optional."
                        color: tester.step.risky ? horizonTheme.danger : horizonTheme.text
                        font.pixelSize: 13
                        font.weight: tester.step.risky ? Font.DemiBold : Font.Normal
                        wrapMode: Text.WordWrap
                    }
                    Button {
                        objectName: "testerSkipGroup"
                        text: "Skip this whole group"
                        onClicked: {
                            // Find the group first: skipping moves on, which changes "current".
                            var groupId = ""
                            for (var i = 0; i < tester.groups.length; i++)
                                if (tester.groups[i].current) groupId = tester.groups[i].id
                            if (groupId.length > 0)
                                tester.skipGroup(groupId)
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 8

                Label {
                    objectName: "testerStepNumber"
                    text: "Step " + tester.step.id + "  ·  " + tester.step.number + " of " + tester.step.total
                    color: horizonTheme.muted
                    font.pixelSize: 13
                }
                Label {
                    Layout.fillWidth: true
                    visible: !!tester.step.firstInGroup && !!tester.step.intro
                    text: tester.step.intro || ""
                    color: horizonTheme.muted
                    font.pixelSize: 13
                    font.italic: true
                    wrapMode: Text.WordWrap
                }
                Label {
                    objectName: "testerDo"
                    Layout.fillWidth: true
                    text: tester.step.do || ""
                    color: horizonTheme.textStrong
                    font.pixelSize: 16
                    wrapMode: Text.WordWrap
                }
                Label {
                    objectName: "testerExpect"
                    Layout.fillWidth: true
                    text: "<b>You should see:</b> " + (tester.step.expect || "")
                    textFormat: Text.StyledText
                    color: horizonTheme.text
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    visible: !!tester.step.terminal
                    spacing: 4
                    Label {
                        Layout.fillWidth: true
                        text: "Terminal check: type this yourself in a Terminal (Everstead doesn't run it):"
                        color: horizonTheme.muted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    TextEdit {
                        objectName: "testerTerminal"
                        Layout.fillWidth: true
                        readOnly: true
                        selectByMouse: true
                        text: tester.step.terminal || ""
                        font.family: "monospace"
                        font.pixelSize: 13
                        color: horizonTheme.textStrong
                        wrapMode: TextEdit.WrapAnywhere
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Expected: " + (tester.step.terminalExpect || "")
                        color: horizonTheme.muted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                }

                // The developer's answers to questions asked at this step.
                Repeater {
                    model: tester.step.questions || []
                    delegate: Label {
                        Layout.fillWidth: true
                        text: "<b>Q" + modelData.number + ":</b> " + modelData.text + "<br><b>Developer:</b> "
                              + (modelData.answer.length > 0 ? modelData.answer : "<i>not answered yet</i>")
                        textFormat: Text.StyledText
                        color: horizonTheme.text
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                }

            }

            // ---------------------------------------- questions for the developer
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 6

                Label {
                    text: "Ask a question"
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }
                TextArea {
                    id: questionField
                    objectName: "testerQuestion"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 70
                    placeholderText: "Your question about this step"
                    wrapMode: TextArea.Wrap
                }
                Label {
                    Layout.fillWidth: true
                    property string cleaned: tester.preview(questionField.text)
                    visible: questionField.text.length > 0 && cleaned !== questionField.text
                    text: "Will be saved as: " + cleaned
                    color: horizonTheme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Button {
                    objectName: "testerSaveQuestion"
                    text: "Save the question"
                    enabled: questionField.text.trim().length > 0
                    onClicked: {
                        var saved = tester.ask(questionField.text)
                        if (saved.number) {
                            panel.lastQuestion = "Saved as Q" + saved.number + " in “Questions for the developer”. "
                                + "The developer's answer will show at this step."
                            panel.lastEmail = saved.email
                            questionField.text = ""
                        }
                    }
                }
                Label {
                    objectName: "testerQuestionSaved"
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: panel.lastQuestion
                    color: horizonTheme.text
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
                Button {
                    objectName: "testerEmail"
                    visible: panel.lastEmail.length > 0
                    text: "Also e-mail it to " + tester.contact
                    onClicked: Qt.openUrlExternally(panel.lastEmail)
                }
            }

            // -------------------------------------------------- finish
            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 18
                Layout.rightMargin: 18
                spacing: 6

                Button {
                    objectName: "testerFinish"
                    // Always this text (0.6.31): after saving, it used to stop saying Finish.
                    text: "Finish and save the results"
                    onClicked: {
                        // Open the review first: if building the log fails, the review
                        // (with the error) is still shown, never "nothing happened".
                        tester.clearError()
                        panel.showFinish = true
                        finishText.text = tester.finishPreview()
                    }
                }
                Label {
                    objectName: "testerFinishDone"
                    Layout.fillWidth: true
                    visible: text.length > 0 && !panel.showFinish
                    text: tester.finishMessage
                    color: horizonTheme.text
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
            }

            Item { Layout.preferredHeight: 12 }
        }
    }

    // Finish: the review covers the whole guide (Dec 14: shown below the
    // panel's end it was off screen, so Finish seemed to do nothing). The buttons
    // are at the top, so they're always visible; the log scrolls underneath.
    // 0.6.32: a solid fill (the guide showed through it), and it stops above the
    // bottom bar, so "Finish and save the results" stays on screen after saving.
    Rectangle {
        objectName: "testerFinishReview"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: bottomBar.top
        anchors.margins: 1
        visible: panel.showFinish
        z: 10
        color: horizonTheme.overlay

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 10

            Label {
                text: "Finish and save the results"
                font.pixelSize: 20
                font.weight: Font.DemiBold
                color: horizonTheme.textStrong
            }
            Label {
                Layout.fillWidth: true
                text: "Below is the log that goes with your results, with personal details removed. "
                      + "Read it, then click Save the results."
                color: horizonTheme.text
                font.pixelSize: 13
                wrapMode: Text.WordWrap
            }
            // Off unless ticked (0.6.26): the list is shown first.
            CheckBox {
                id: includeNotUnderstood
                objectName: "testerIncludeNotUnderstood"
                Layout.fillWidth: true
                text: "Include the questions Everstead didn't understand"
                checked: false
                // Wraps instead of being cut off in the narrow guide (0.6.32).
                contentItem: Label {
                    objectName: "testerIncludeNotUnderstoodLabel"
                    text: includeNotUnderstood.text
                    leftPadding: includeNotUnderstood.indicator.width + includeNotUnderstood.spacing
                    verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.WordWrap
                    color: horizonTheme.text
                    font: includeNotUnderstood.font
                }
                onToggled: {
                    tester.setIncludeNotUnderstood(checked)
                    if (checked)
                        notUnderstoodPreview.text = tester.notUnderstoodText()
                            || "The list is empty. (It's kept only if it's turned on in Settings → Privacy.)"
                }
            }
            Label {
                id: notUnderstoodPreview
                objectName: "testerNotUnderstoodPreview"
                Layout.fillWidth: true
                Layout.maximumHeight: 160
                visible: includeNotUnderstood.checked
                clip: true
                color: horizonTheme.text
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Button {
                    objectName: "testerSaveResults"
                    text: "Save the results"
                    highlighted: true
                    enabled: tester.finishMessage !== "Saving your results…"
                    onClicked: tester.finish()
                }
                Button {
                    objectName: "testerFinishBack"
                    text: "Back to the steps"
                    onClicked: panel.showFinish = false
                }
            }
            Label {
                objectName: "testerFinishError"
                Layout.fillWidth: true
                visible: text.length > 0
                text: tester.errorMessage
                color: horizonTheme.danger
                font.pixelSize: 13
                wrapMode: Text.WordWrap
            }
            Label {
                objectName: "testerFinishMessage"
                Layout.fillWidth: true
                visible: text.length > 0
                text: tester.finishMessage
                color: horizonTheme.textStrong
                font.pixelSize: 14
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    id: finishText
                    objectName: "testerFinishPreview"
                    readOnly: true
                    wrapMode: TextArea.Wrap
                    font.family: "monospace"
                    font.pixelSize: 11
                }
            }
        }
    }

    // ---------------------------------------------- pinned at the bottom
    // The note and the Pass / Fail / Skip buttons never scroll and nothing
    // above can push them: new messages grow this bar upwards (Dec 14).
    Rectangle {
        id: bottomBar
        objectName: "testerBottomBar"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 1
        height: bottomColumn.implicitHeight + 20
        color: horizonTheme.surface
        Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: horizonTheme.border }

        ColumnLayout {
            id: bottomColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            anchors.bottomMargin: 10
            spacing: 6

            // An error in any of the guide's actions: shown, never hidden.
            Rectangle {
                objectName: "testerError"
                Layout.fillWidth: true
                                visible: tester.errorMessage.length > 0
                Layout.preferredHeight: visible ? errorColumn.implicitHeight + 16 : 0
                radius: 10
                color: "transparent"
                border.color: horizonTheme.danger
                ColumnLayout {
                    id: errorColumn
                    anchors.fill: parent
                    anchors.margins: 8
                    Label {
                        Layout.fillWidth: true
                        text: tester.errorMessage
                        color: horizonTheme.danger
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                    Button {
                        text: "OK"
                        onClicked: tester.clearError()
                    }
                }
            }


            Label {
                objectName: "testerMarking"
                Layout.fillWidth: true
                text: "Marking: " + (tester.step.id ? "step " + tester.step.id : "")
                color: horizonTheme.muted
                font.pixelSize: 12
                elide: Text.ElideRight
            }
                Label {
                    objectName: "testerStatus"
                    visible: text.length > 0
                    text: panel.stepStatusText(tester.step.status || "")
                    color: tester.step.status === "fail" ? horizonTheme.danger : horizonTheme.good
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }

                TextArea {
                    id: noteField
                    objectName: "testerNote"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 64
                    placeholderText: "Notes (optional): what happened, anything odd"
                    wrapMode: TextArea.Wrap
                    Component.onCompleted: text = tester.step.note || ""
                }
                Label {
                    objectName: "testerNotePreview"
                    Layout.fillWidth: true
                    property string cleaned: tester.preview(noteField.text)
                    visible: noteField.text.length > 0 && cleaned !== noteField.text
                    text: "Will be saved as: " + cleaned
                    color: horizonTheme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Button {
                        objectName: "testerPass"
                        text: "✔ Pass"
                        highlighted: true
                        Layout.fillWidth: true
                        onClicked: if (panel.settled()) tester.mark("pass", noteField.text)
                    }
                    Button {
                        objectName: "testerFail"
                        text: "✘ Fail"
                        Layout.fillWidth: true
                        onClicked: if (panel.settled()) tester.mark("fail", noteField.text)
                    }
                    Button {
                        objectName: "testerSkip"
                        text: "Skip"
                        Layout.fillWidth: true
                        onClicked: if (panel.settled()) tester.mark("skip", noteField.text)
                    }
                }

                // Always on screen (0.6.31): Finish never scrolls away.
                Button {
                    objectName: "testerFinishBar"
                    Layout.fillWidth: true
                    text: "Finish and save the results"
                    onClicked: {
                        tester.clearError()
                        panel.showFinish = true
                        finishText.text = tester.finishPreview()
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Button {
                        objectName: "testerBack"
                        text: "‹ Back"
                        onClicked: tester.move(-1)
                    }
                    Button {
                        objectName: "testerNextStep"
                        text: "Next ›"
                        onClicked: tester.move(1)
                    }
                    Item { Layout.fillWidth: true }
                    Button {
                        objectName: "testerScreenshot"
                        text: "Screenshot"
                        onClicked: tester.takeScreenshot()
                    }
                }

        }
    }

    // Each screenshot is checked before it's kept (Everstead's window only). It
    // covers the guide, so it's always in view.
    Rectangle {
        objectName: "testerShotCheck"
        anchors.fill: parent
        anchors.margins: 1
        visible: tester.pendingShot.length > 0
        z: 9
        color: horizonTheme.surface

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 10
                    Label {
                        Layout.fillWidth: true
                        text: "Check this screenshot of Everstead's window. Keep it only if it shows nothing private."
                        color: horizonTheme.text
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                    Image {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        fillMode: Image.PreserveAspectFit
                        cache: false
                        source: tester.pendingShot
                    }
                    RowLayout {
                        Button {
                            objectName: "testerKeepShot"
                            text: "Keep it"
                            onClicked: tester.keepScreenshot()
                        }
                        Button {
                            objectName: "testerDiscardShot"
                            text: "Delete it"
                            onClicked: tester.discardScreenshot()
                        }
                    }
                }
    }
}
