// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Progress for every software change (install, uninstall, missing tool,
// "Check for new apps"; apt, Flatpak and Snap), shown above every page so it
// stays visible wherever the change was started from: what's being changed,
// the current step ("Waiting for your password…", "Making a restore
// point…"), a bar that keeps moving while the time isn't known, Cancel only
// while it can still stop, and the result when it's finished.
Rectangle {
    id: banner

    objectName: "softwareBanner"

    // "" (hidden), "working" or "result".
    readonly property string mode: softwareService.working ? "working" : (result ? "result" : "")
    property var result: null          // {ok, message} of the change that just finished

    function showResult(r) {
        result = r
        hideTimer.restart()
    }

    visible: mode.length > 0
    implicitHeight: visible ? content.implicitHeight + 20 : 0
    height: implicitHeight
    color: mode === "result" && result && !result.ok ? horizonTheme.subtle : horizonTheme.surface
    border.color: horizonTheme.borderStrong
    border.width: visible ? 1 : 0

    Accessible.role: Accessible.StatusBar
    Accessible.name: mode === "working" ? softwareService.activity + ". " + softwareService.progressText
        : result ? result.message : ""

    // A new change: forget the last result.
    onModeChanged: if (mode === "working") result = null

    // Success fades away by itself; a problem stays until it's closed.
    Timer {
        id: hideTimer
        interval: 8000
        onTriggered: if (banner.result && banner.result.ok) banner.result = null
    }

    Connections {
        target: softwareService

        function onInstallFinished(r) { banner.showResult(r) }
        function onUninstallFinished(r) { banner.showResult(r) }
        function onToolInstallFinished(r) { banner.showResult(r) }
        function onRefreshFinished(r) { banner.showResult(r) }
    }

    RowLayout {
        id: content

        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 36
        // Leaves room for the Notifications button, which sits on top at the right.
        anchors.rightMargin: 180
        spacing: 16

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6

            Label {
                objectName: "bannerTitle"
                Layout.fillWidth: true
                text: banner.mode === "working" ? softwareService.activity
                    : banner.result ? (banner.result.ok ? "✓  Done" : "⚠  It didn't finish") : ""
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: banner.mode === "result" && banner.result
                    ? (banner.result.ok ? horizonTheme.good : horizonTheme.warning) : horizonTheme.textStrong
                elide: Text.ElideRight
            }

            Label {
                objectName: "bannerStep"
                Layout.fillWidth: true
                text: banner.mode === "working" ? (softwareService.progressText || "Working…")
                    : banner.result ? banner.result.message : ""
                font.pixelSize: 14
                color: horizonTheme.text
                wrapMode: Text.Wrap
            }

            ProgressBar {
                objectName: "bannerProgress"
                Layout.fillWidth: true
                Layout.maximumWidth: 640
                visible: banner.mode === "working"
                from: 0
                to: 100
                value: Math.max(0, softwareService.progress)
                // Waiting for a password or making a restore point: no
                // percentage, but it keeps moving so you can see it's working.
                indeterminate: softwareService.progress < 0
            }
        }

        ChipButton {
            objectName: "bannerCancel"
            visible: banner.mode === "working" && softwareService.canCancel
            text: "Cancel"
            onClicked: softwareService.cancelInstall()
        }

        ChipButton {
            objectName: "bannerClose"
            visible: banner.mode === "result"
            text: "Close"
            onClicked: banner.result = null
        }
    }
}
