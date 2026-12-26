// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls

// "Install it" for a free system package a feature needs ("Install missing
// tools"). Python only offers packages from horizon/system/missing_tools.py,
// asks PackageKit what it would change, and shows the approval card first.
// `installed()` lets the page carry on where the user was.
Item {
    id: toolButton

    property string packageName: ""
    property bool preparing: false
    property bool installing: false
    property string token: ""
    // The button's words before it's pressed (Fix my printer names the driver).
    property string idleText: "Install it"

    signal installed()

    implicitWidth: chip.implicitWidth
    implicitHeight: chip.implicitHeight

    ChipButton {
        id: chip

        objectName: "toolInstallButton"
        strong: true
        text: toolButton.installing
            ? (softwareService.progress >= 0 ? "Installing… " + softwareService.progress + "%" : "Installing…")
            : toolButton.preparing ? "Checking…" : toolButton.idleText
        enabled: !toolButton.preparing && !toolButton.installing && !softwareService.working
        Accessible.name: "Install " + toolButton.packageName
        onClicked: {
            if (softwareService.prepareToolInstall(toolButton.packageName))
                toolButton.preparing = true
            else
                notificationManager.show("Please wait: Everstead is still busy installing something.", "info")
        }
    }

    Connections {
        target: softwareService

        function onToolInstallReady(card) {
            if (card.package !== toolButton.packageName || !toolButton.preparing)
                return
            toolButton.preparing = false
            if (card.problem && card.problem.length > 0) {
                notificationManager.show(card.problem, "info")
                return
            }
            toolButton.token = card.token
            toolApproval.show(card)
        }

        function onToolInstallFinished(result) {
            if (result.package !== toolButton.packageName || !toolButton.installing)
                return
            toolButton.installing = false
            notificationManager.show(result.message,
                result.ok ? "success" : result.cancelled ? "info" : "error")
            if (result.ok)
                toolButton.installed()
        }
    }

    ApprovalCard {
        id: toolApproval

        objectName: "toolApproval"

        onApproved: function(actionId) {
            var token = toolButton.token
            toolButton.token = ""
            if (softwareService.install(token))
                toolButton.installing = true
            else
                notificationManager.show("Please wait: Everstead is still busy installing something. Nothing was installed.", "info")
        }
        onCancelled: function(actionId) {
            softwareService.cancelInstallPlan(toolButton.token)
            toolButton.token = ""
        }
        onAlternativeChosen: function(actionId) {
            actionRunner.request(actionId)
        }
    }
}
