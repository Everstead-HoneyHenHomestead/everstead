// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// "Search the web for …" under a Home search answer (Dec 26, 0.6.15).
// Only on click: the browser opens the chosen search engine (Settings →
// Privacy → Web search engine) with exactly the words shown here.
ColumnLayout {
    id: offer

    property string question: ""
    // A dictionary question (0.6.35): the word to look up, from the answer itself.
    property string lookupWord: ""

    spacing: 6

    ChipButton {
        objectName: "dictionaryButton"
        visible: offer.lookupWord.length > 0
        text: "Look up “" + offer.lookupWord + "” in the dictionary"
        onClicked: {
            var result = assistant.lookUpWord()
            notificationManager.show(result, result.indexOf("Looking up ") === 0 ? "success" : "error")
        }
    }

    Label {
        objectName: "dictionaryNote"
        visible: offer.lookupWord.length > 0
        Layout.fillWidth: true
        Layout.bottomMargin: 6
        text: assistant.dictionaryNote
        textFormat: Text.PlainText
        font.pixelSize: 13
        color: horizonTheme.muted
        wrapMode: Text.WordWrap
    }

    ChipButton {
        objectName: "webSearchButton"
        readonly property string shown: offer.question.length > 60
            ? offer.question.substring(0, 57) + "…" : offer.question
        text: "Search the web for “" + shown + "”"
        onClicked: {
            var result = assistant.searchWeb()
            notificationManager.show(result, result.indexOf("Searching ") === 0 ? "success" : "error")
        }
    }

    Label {
        objectName: "webSearchNote"
        Layout.fillWidth: true
        text: assistant.webSearchNote
        textFormat: Text.PlainText
        font.pixelSize: 13
        color: horizonTheme.muted
        wrapMode: Text.WordWrap
    }
}
