import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Home's USB drive and disc card (0.6.33): "where's my usb", "eject usb", "usb
// read only", "usb not showing", "format usb", "my cd drive". Everything comes
// from driveService (horizon/drive_help.py); this only shows it. Format opens
// the Drives page's own checks and approval card; nothing here erases a drive.
ColumnLayout {
    id: card
    objectName: "driveHelpCard"

    // where | eject | readOnly | notShowing | format | disc
    property string mode: "where"
    // Asks the Home panel to show things.
    signal folderRequested(string folder)
    signal formatRequested(string drivePath)
    signal appRequested(var application)
    signal appDetailsRequested(string appId, string name)
    // installedById(appId, name) from the Home panel.
    property var findApp: function(appId, name) { return null }

    property string pendingOpen: ""
    property string pendingEject: ""
    property var results: ({})      // drive path -> what happened (eject / open)

    spacing: 8

    readonly property var shown: {
        var all = driveService.homeDrives || []
        var list = []
        for (var i = 0; i < all.length; i++) {
            var d = all[i]
            if (mode === "disc" ? d.optical : (mode === "eject" ? (d.canEject || d.optical) : !d.optical))
                list.push(d)
        }
        if (mode === "format")
            return list.filter(function(d) { return d.canFormat })
        return list
    }
    readonly property bool anyReadOnly: shown.some(function(d) {
        return d.state === "readOnly" || d.state === "fastStartup" })

    function leadText() {
        if (!driveService.homeLooked)
            return "Looking for drives…"
        if (shown.length === 0) {
            if (mode === "disc")
                return "Everstead doesn't see a CD or DVD drive. Many newer computers don't have one; a USB DVD drive works too."
            if (mode === "format")
                return "There's no USB drive or memory card to format. Plug one in, and it shows here. (Everstead never formats your computer's own drives.)"
            if (mode === "eject")
                return "There's nothing to eject: no USB drive, memory card or disc drive is connected."
            return "Everstead doesn't see any USB drive or memory card. Try another USB port (one on the back of a desktop PC, not a hub), and for an external hard drive try another cable. If it still doesn't show up, the drive may be faulty: Open Disks to check."
        }
        if (mode === "readOnly" && !anyReadOnly)
            return "None of your drives is read-only right now. If saving still fails, the drive may be full: check the free space below."
        if (mode === "format")
            return "Choose the drive to format. You'll see what's on it, pick how to set it up (exFAT works on Windows, Mac and Linux), and confirm before anything is erased."
        return ""
    }

    function open(drive) {
        if (!drive.openPart)
            return
        pendingOpen = drive.path
        if (!driveService.open(drive.openPart)) {
            pendingOpen = ""
            notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
        }
    }

    function eject(drive) {
        notificationManager.dismissContaining("safe to unplug")   // never left over (0.6.37)
        pendingEject = drive.path
        if (!driveService.ejectHome(drive.path)) {
            pendingEject = ""
            notificationManager.show("Please wait: Everstead is still busy with a drive.", "info")
        }
    }

    function setResult(path, text, ok) {
        var copy = Object.assign({}, results)
        copy[path] = { text: text, ok: ok }
        results = copy
    }

    function runApp(choices) {
        for (var i = 0; i < choices.length; i++) {
            var app = findApp(choices[i][0], choices[i][1])
            if (app) {
                appRequested(app)
                return
            }
        }
        appDetailsRequested(choices[0][0], choices[0][1])
    }

    function appLabel(verb, choices) {
        for (var i = 0; i < choices.length; i++)
            if (findApp(choices[i][0], choices[i][1]))
                return verb + " (" + findApp(choices[i][0], choices[i][1]).name + ")"
        return "Get " + choices[0][1] + "…"
    }

    readonly property var disksApp: [["org.gnome.DiskUtility", "Disks"]]
    readonly property var videoApps: [["org.videolan.VLC", "VLC"]]
    readonly property var musicApps: [["org.gnome.Rhythmbox3", "Rhythmbox"], ["org.videolan.VLC", "VLC"]]
    readonly property var ripApps: [["org.gnome.SoundJuicer", "Sound Juicer"], ["asunder", "Asunder"]]
    readonly property var burnApps: [["org.gnome.Brasero", "Brasero"]]

    Component.onCompleted: driveService.refresh()

    // Drives come and go: look again every few seconds while the card shows.
    Timer {
        interval: 4000
        repeat: true
        running: card.visible
        onTriggered: driveService.refresh()
    }

    Connections {
        target: driveService
        function onOpenFinished(result) {
            if (!card.pendingOpen)
                return
            var path = card.pendingOpen
            card.pendingOpen = ""
            if (result.ok)
                card.folderRequested(result.folder)
            else
                card.setResult(path, result.message, false)
        }
        function onHomeEjectFinished(result) {
            if (!card.pendingEject)
                return
            card.setResult(card.pendingEject, result.message, result.ok)
            card.pendingEject = ""
            if (result.ok)
                notificationManager.show(result.message, "success")
            else
                notificationManager.dismissContaining("safe to unplug")   // 0.6.37
        }
    }

    Label {
        objectName: "driveHelpLead"
        Layout.fillWidth: true
        visible: text.length > 0
        text: card.leadText()
        wrapMode: Text.WordWrap
        font.pixelSize: 14
        color: horizonTheme.textStrong
    }

    ChipButton {
        objectName: "driveHelpDisksEmpty"
        visible: driveService.homeLooked && card.shown.length === 0 && card.mode !== "disc" && card.mode !== "format"
        text: card.appLabel("Open Disks", card.disksApp)
        onClicked: card.runApp(card.disksApp)
    }

    Repeater {
        model: card.shown

        delegate: Rectangle {
            id: row
            required property var modelData
            required property int index
            objectName: "driveHelpRow_" + index
            Layout.fillWidth: true
            implicitHeight: rowColumn.implicitHeight + 20
            radius: 12
            color: horizonTheme.subtle
            border.color: modelData.state === "fastStartup" || modelData.state === "readOnly"
                          ? horizonTheme.danger : horizonTheme.border

            readonly property var result: card.results[modelData.path]
            readonly property bool music: modelData.disc === "music"
            readonly property bool movie: modelData.disc === "movieDvd" || modelData.disc === "movieBluray"
            readonly property bool broken: ["unformatted", "unreadable", "bitlocker", "locked", "noCard"]
                                           .indexOf(modelData.state) >= 0

            ColumnLayout {
                id: rowColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 10
                spacing: 6

                Label {
                    objectName: "driveHelpTitle"
                    Layout.fillWidth: true
                    text: modelData.title + (modelData.sizeText ? "  ·  " + modelData.sizeText : "")
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    wrapMode: Text.WordWrap
                }
                Label {
                    objectName: "driveHelpMessage"
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: modelData.message || (modelData.state === "notOpened"
                          ? "Plugged in, not opened yet. Click Open to see your files." : "")
                    color: horizonTheme.text
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
                Label {
                    objectName: "driveHelpResult"
                    Layout.fillWidth: true
                    visible: !!row.result
                    text: row.result ? row.result.text : ""
                    color: row.result && !row.result.ok ? horizonTheme.danger : horizonTheme.good
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 6

                    ChipButton {
                        objectName: "driveHelpOpen"
                        visible: modelData.canOpen && card.mode !== "format"
                        strong: true
                        text: "Open"
                        onClicked: card.open(modelData)
                    }
                    ChipButton {
                        objectName: "driveHelpPlay"
                        visible: row.music || row.movie
                        strong: true
                        text: card.appLabel("Play", row.movie ? card.videoApps : card.musicApps)
                        onClicked: card.runApp(row.movie ? card.videoApps : card.musicApps)
                    }
                    ChipButton {
                        objectName: "driveHelpRip"
                        visible: row.music
                        text: card.findApp(card.ripApps[0][0], card.ripApps[0][1])
                              || card.findApp(card.ripApps[1][0], card.ripApps[1][1])
                              ? "Copy songs to my computer" : "Get Sound Juicer to copy songs…"
                        onClicked: card.runApp(card.ripApps)
                    }
                    ChipButton {
                        objectName: "driveHelpBurn"
                        visible: modelData.optical && (modelData.disc === "blank" || modelData.disc === "empty"
                                                       || card.mode === "disc" && modelData.disc === "data")
                        text: card.findApp(card.burnApps[0][0], card.burnApps[0][1])
                              ? "Burn a disc" : "Get Brasero to burn discs…"
                        onClicked: card.runApp(card.burnApps)
                    }
                    ChipButton {
                        objectName: "driveHelpFormat"
                        visible: modelData.canFormat && (card.mode === "format" || row.broken)
                        strong: card.mode === "format"
                        text: "Format…"
                        onClicked: card.formatRequested(modelData.path)
                    }
                    ChipButton {
                        objectName: "driveHelpDisks"
                        visible: card.mode === "notShowing" && row.broken
                        text: card.appLabel("Open Disks", card.disksApp)
                        onClicked: card.runApp(card.disksApp)
                    }
                    ChipButton {
                        objectName: "driveHelpEject"
                        visible: (modelData.canEject || modelData.optical) && card.mode !== "format"
                        enabled: card.pendingEject !== modelData.path
                        // USB drives and memory cards say "Safely remove", like the Drives page;
                        // discs keep "Eject" (0.6.38).
                        text: card.pendingEject === modelData.path
                            ? (modelData.optical ? "Ejecting…" : "Removing…")
                            : (modelData.optical ? "Eject" : "Safely remove")
                        onClicked: card.eject(modelData)
                    }
                }
            }
        }
    }
}
