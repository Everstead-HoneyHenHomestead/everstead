// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Recent problems (last 24 hours), grouped: used on Health and on the
// Explain an error page. Data comes from errorExplainer.recent; this only
// shows it. "Explain" asks the page to show the plain-language reading.
Rectangle {
    id: list

    objectName: "recentProblemsList"

    // How many groups to show (Health shows a few, the Explain page all).
    property int limit: 5
    property var groups: errorExplainer.recent

    signal explainRequested(string key)

    function seriousnessColor(level) {
        if (level === "attention")
            return horizonTheme.danger
        if (level === "look")
            return horizonTheme.warning
        if (level === "fine" || level === "info")
            return horizonTheme.good
        return horizonTheme.muted
    }

    function whenText(seconds) {
        if (!seconds)
            return ""
        var when = new Date(seconds * 1000)
        var today = new Date()
        var time = Qt.formatTime(when, "h:mm AP")
        return (when.toDateString() === today.toDateString() ? "today at " : "yesterday at ") + time
    }

    implicitHeight: listColumn.implicitHeight + 24
    radius: 14
    color: horizonTheme.surface
    border.color: horizonTheme.border

    ColumnLayout {
        id: listColumn

        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 12
        anchors.leftMargin: 18
        anchors.rightMargin: 14
        spacing: 6

        Label {
            Layout.fillWidth: true
            text: errorExplainer.recentNote
            visible: text.length > 0
            font.pixelSize: 13
            color: horizonTheme.secondary
            wrapMode: Text.WordWrap
        }

        RowLayout {
            visible: errorExplainer.recentLoading && list.groups.length === 0
            spacing: 10

            BusyIndicator {
                running: parent.visible
                Layout.preferredWidth: 24
                Layout.preferredHeight: 24
            }

            Label {
                text: "Looking through the last 24 hours…"
                font.pixelSize: 14
                color: horizonTheme.text
            }
        }

        Label {
            objectName: "noProblemsLabel"
            Layout.fillWidth: true
            visible: errorExplainer.recentLoaded && !errorExplainer.recentLoading && list.groups.length === 0
            text: "Nothing went wrong in the last 24 hours."
            font.pixelSize: 15
            color: horizonTheme.good
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: list.groups.slice(0, list.limit)

            delegate: ColumnLayout {
                id: problemRow

                required property var modelData
                required property int index

                Layout.fillWidth: true
                spacing: 2

                Rectangle {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    Layout.bottomMargin: 4
                    visible: problemRow.index > 0
                    height: 1
                    color: horizonTheme.divider
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Rectangle {
                        Layout.alignment: Qt.AlignVCenter
                        Layout.preferredWidth: 12
                        Layout.preferredHeight: 12
                        radius: 6
                        color: list.seriousnessColor(problemRow.modelData.seriousness)
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1

                        Label {
                            Layout.fillWidth: true
                            text: problemRow.modelData.title
                            textFormat: Text.PlainText
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                            elide: Text.ElideRight
                        }

                        Label {
                            Layout.fillWidth: true
                            text: problemRow.modelData.seriousnessText + " · "
                                + problemRow.modelData.timesText + " · latest "
                                + list.whenText(problemRow.modelData.last)
                            font.pixelSize: 12
                            color: list.seriousnessColor(problemRow.modelData.seriousness)
                            elide: Text.ElideRight
                        }
                    }

                    ChipButton {
                        objectName: "explainProblemButton"
                        text: "Explain"
                        onClicked: list.explainRequested(problemRow.modelData.key)
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            visible: list.groups.length > list.limit
            text: "And " + (list.groups.length - list.limit) + " more."
            font.pixelSize: 13
            color: horizonTheme.muted
        }

        Label {
            Layout.fillWidth: true
            visible: errorExplainer.recentHidden > 0
            text: errorExplainer.recentHidden === 1
                ? "1 harmless message was left out."
                : errorExplainer.recentHidden + " harmless messages were left out."
            font.pixelSize: 12
            color: horizonTheme.muted
        }
    }
}
