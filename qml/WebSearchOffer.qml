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

    spacing: 6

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
