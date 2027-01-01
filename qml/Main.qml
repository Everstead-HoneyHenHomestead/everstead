// SPDX-License-Identifier: GPL-3.0-or-later

import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import "Navigation.js" as Navigation
import "ChipRows.js" as ChipRows

ApplicationWindow {
    id: root

    // Started at login with --tray: wait in the tray until opened.
    // Maximised the first time, then as it was left (see windowState below).
    visibility: startInTray ? Window.Hidden
        : windowState.startMaximised ? Window.Maximized : Window.Windowed
    // The Tester's guide (everstead --tester) sits on the right; pages keep their room.
    readonly property int testerWidth: tester.active ? 380 : 0
    // "Show off my wallpaper" has faded Home's tiles: the wallpaper shows fully
    // clear, no veil and no blur (Dec 26).
    readonly property bool showingOffWallpaper: horizonTheme.usingWallpaper
        && wallpaperMode.enabled && wallpaperMode.idle && stack.depth === 1
    // How it opens (horizon/window_state.py; Dec 26, 0.6.16): maximised
    // the first time, then as it was left, or always maximised (Settings).
    // Never full screen: the system's taskbar stays visible.
    width: windowState.startWidth + testerWidth
    height: windowState.startHeight
    property bool shownOnce: !startInTray

    // Started in the tray: the first time it's opened, open it as chosen.
    function showAsChosen() {
        if (!shownOnce && windowState.startMaximised)
            root.showMaximized()
        else
            root.show()
        shownOnce = true
    }

    onVisibilityChanged: function() {
        if (root.visibility === Window.Maximized)
            windowState.rememberMaximised(true)
        else if (root.visibility === Window.Windowed)
            windowState.rememberMaximised(false)
    }
    onWidthChanged: windowSizeSaver.restart()
    onHeightChanged: windowSizeSaver.restart()

    // The windowed size, once it has settled (never the maximised size).
    Timer {
        id: windowSizeSaver
        interval: 800
        onTriggered: {
            if (root.visibility === Window.Windowed)
                windowState.rememberSize(root.width - root.testerWidth, root.height)
        }
    }
    minimumWidth: 900 + testerWidth
    minimumHeight: 650
    title: "Everstead"
    color: horizonTheme.background

    // Scenery: the background picture behind every page, under a tint in
    // the theme's colour. Light on Home, stronger on busier pages so text
    // stays easy to read. Pages are see-through only while a picture has
    // actually loaded (horizonTheme.sceneryShowing); otherwise they use
    // their plain colours.
    Item {
        id: scenery

        anchors.fill: parent
        visible: horizonTheme.sceneryEnabled

        // Decode at screen size, not the photo's full 3344x1882.
        readonly property size pictureSize: Qt.size(
            Math.max(Screen.width, 1280) * Screen.devicePixelRatio,
            Math.max(Screen.height, 720) * Screen.devicePixelRatio
        )

        // Both pictures sit in one layer, so the desktop's own wallpaper (any
        // picture, often a busy one) can be softened with a blur, as much as
        // Settings -> Appearance -> "Wallpaper clarity" asks (none for Clear,
        // the default). Everstead's scenery is never blurred.
        Item {
            id: pictures

            objectName: "backgroundPictures"
            anchors.fill: parent
            // Qt's software renderer (no graphics acceleration, e.g. some virtual
            // machines) can't draw the blur and would hide the picture: the veil
            // alone softens it there.
            layer.enabled: horizonTheme.usingWallpaper && horizonTheme.wallpaperBlur > 0
                && GraphicsInfo.api !== GraphicsInfo.Software
            layer.effect: MultiEffect {
                objectName: "wallpaperBlur"
                blurEnabled: true
                blur: root.showingOffWallpaper ? 0 : horizonTheme.wallpaperBlur
                blurMax: 24
                autoPaddingEnabled: false

                Behavior on blur {
                    NumberAnimation {
                        duration: root.showingOffWallpaper
                            ? (wallpaperMode.reduceMotion ? 0 : 1500) : 0
                        easing.type: Easing.InOutQuad
                    }
                }
            }

        // The light picture stays underneath; the dark one fades in and
        // out on top of it, which gives a true cross-fade.
        Image {
            id: lightPicture

            objectName: "lightPicture"

            anchors.fill: parent
            source: horizonTheme.sceneryEnabled ? horizonTheme.lightBackgroundUrl : ""
            asynchronous: true
            cache: false
            fillMode: Image.PreserveAspectCrop
            sourceSize: scenery.pictureSize
            opacity: status === Image.Ready
                && (!horizonTheme.isDark || darkPicture.status === Image.Ready) ? 1 : 0

            Behavior on opacity {
                NumberAnimation { duration: horizonTheme.fadeDuration }
            }

            onStatusChanged: {
                horizonTheme.setPictureReady("Light", status === Image.Ready)
                if (status === Image.Error)
                    horizonTheme.pictureFailed(source.toString())
            }
        }

        Image {
            id: darkPicture

            objectName: "darkPicture"

            anchors.fill: parent
            source: horizonTheme.sceneryEnabled ? horizonTheme.darkBackgroundUrl : ""
            asynchronous: true
            cache: false
            fillMode: Image.PreserveAspectCrop
            sourceSize: scenery.pictureSize
            opacity: horizonTheme.isDark && status === Image.Ready ? 1 : 0

            Behavior on opacity {
                NumberAnimation { duration: horizonTheme.fadeDuration }
            }

            onStatusChanged: {
                horizonTheme.setPictureReady("Dark", status === Image.Ready)
                if (status === Image.Error)
                    horizonTheme.pictureFailed(source.toString())
            }
        }
        }

        Rectangle {
            objectName: "homeVeil"
            anchors.fill: parent
            color: horizonTheme.background
            opacity: stack.depth > 1 ? horizonTheme.pageTint
                : root.showingOffWallpaper ? 0 : horizonTheme.homeTint

            // Fades out with the tiles (1.5 s); back at the usual speed.
            Behavior on opacity {
                NumberAnimation {
                    duration: root.showingOffWallpaper
                        ? (wallpaperMode.reduceMotion ? 0 : 1500)
                        : horizonTheme.fadeDuration
                    easing.type: Easing.InOutQuad
                }
            }

            Behavior on color {
                ColorAnimation { duration: horizonTheme.fadeDuration }
            }
        }
    }

    // Right-click menus, shared by every page.
    FileMenu {
        id: sharedFileMenu

        onOpenRequested: function(entry) { root.openFileEntry(entry) }
        onOpenManyRequested: function(list) {
            var page = stack.currentItem
            if (page && page.objectName === "myFilesPage")
                page.openEntries(list)
        }
        onShowInFolderRequested: function(path) { root.showFileInFolder(path) }
    }

    AppMenu {
        id: sharedAppMenu

        // "More details…" from Applications: the same details page as Install apps.
        onDetailsPageRequested: function(appId) {
            stack.push(appDetailsComponent, { appId: appId })
        }
    }

    // Opening a Windows program anywhere shows this card instead of running it.
    WindowsProgramCard {
        id: windowsProgramCard

        onAppDetailsRequested: function(appId) { stack.push(appDetailsComponent, { appId: appId }) }
        onInstallSearchRequested: function(text) { stack.push(installAppsComponent, { initialSearch: text }) }
        onPageRequested: function(page) {
            if (page === "applications")
                stack.push(applicationsComponent)
            else
                stack.push(healthComponent)
        }
    }

    Connections {
        target: windowsPrograms

        function onCardReady(info) { windowsProgramCard.show(info) }
    }

    function openFileEntry(entry) {
        var page = stack.currentItem
        if (page && page.objectName === "myFilesPage")
            page.openEntry(entry)
        else if (page && page.objectName === "homePage")
            page.launchHomeFileResult(entry)
    }

    // Open My Files at the item's folder with the item selected.
    function showFileInFolder(path) {
        var folder = path.substring(0, path.lastIndexOf("/"))
        var page = stack.currentItem
        if (page && page.objectName === "myFilesPage")
            page.showInFolder(path)
        else
            stack.push(myFilesComponent, { initialDirectory: folder, initialSelection: path })
    }

    // Progress of any software change, above every page (it may have been
    // started from a right-click menu, so no page can be relied on to show it).
    SoftwareProgressBanner {
        id: softwareBanner
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.rightMargin: root.testerWidth
        z: 2
    }

    TesterPanel {
        id: testerPanel
        visible: tester.active
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        width: root.testerWidth
        z: 3
    }

    StackView {
        id: stack
        objectName: "pageStack"
        anchors.top: softwareBanner.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.rightMargin: root.testerWidth
        anchors.bottom: parent.bottom
        initialItem: homeComponent

        // First-run welcome (a page, never a dialog). Everstead used before the
        // welcome existed gets a one-time note instead (Dec 14).
        Component.onCompleted: {
            if (welcome.startState === "show")
                stack.push(welcomeComponent)
            else if (welcome.startState === "note") {
                notificationManager.show(welcome.noteText, "info")
                welcome.noteShown()
            }
            // After an upgrade: the new Background choice, once (Dec 21).
            if (horizonTheme.backgroundTip !== "") {
                notificationManager.show(horizonTheme.backgroundTip, "info")
                horizonTheme.backgroundTipShown()
            }
        }
    }

    // The window's overlay, where every dialog, menu and tooltip is shown
    // (Overlay.overlay only works on an Item, not on the window itself).
    Item {
        id: overlayProbe
        readonly property Item overlay: Overlay.overlay
    }

    // How many dialogs and menus are open. They take keyboard focus when
    // they open; tooltips never do, so they don't count.
    function openPopupCount() {
        var overlay = overlayProbe.overlay
        var count = 0
        if (overlay) {
            for (var i = 0; i < overlay.children.length; i++) {
                var child = overlay.children[i]
                if (child.visible && child.focus)
                    count++
            }
        }
        return count
    }

    property int overlayChildren: 0
    property real popupClosedAt: 0

    // Menus close as soon as Alt is pressed, before the Left key arrives, so
    // remember when something last closed in the overlay (a dialog, a menu,
    // or a tooltip: a short pause after a tooltip does no harm).
    Connections {
        target: overlayProbe.overlay

        function onChildrenChanged() {
            var count = overlayProbe.overlay.children.length
            if (count < root.overlayChildren)
                root.popupClosedAt = Date.now()
            root.overlayChildren = count
        }
    }

    // Alt+Left: back one page, from any page (nothing on Home). Not while a
    // dialog or menu is open; a focused control that handles Alt+Left
    // itself gets it first.
    Shortcut {
        objectName: "backShortcut"
        sequences: ["Alt+Left"]
        context: Qt.WindowShortcut
        enabled: stack.depth > 1 && !stack.busy
        onActivated: {
            // Not while a dialog or menu is open, nor when the same key press
            // just closed one (pressing Alt closes a menu).
            if (root.openPopupCount() === 0 && Date.now() - root.popupClosedAt > 800)
                Navigation.goBack(stack)
        }
    }

    // Alt+Home: straight to Home (Dec 26, 0.6.20). Same rules as Alt+Left.
    Shortcut {
        objectName: "homeShortcut"
        sequences: ["Alt+Home"]
        context: Qt.WindowShortcut
        enabled: stack.depth > 1 && !stack.busy
        onActivated: {
            if (root.openPopupCount() === 0 && Date.now() - root.popupClosedAt > 800)
                Navigation.goHome(stack)
        }
    }

    // Home key: top of the page. A focused text box keeps Home for itself
    // (start of the line): it claims the key before this shortcut.
    Shortcut {
        objectName: "topShortcut"
        sequences: ["Home"]
        context: Qt.WindowShortcut
        enabled: root.pageScrolls && !stack.busy
        onActivated: {
            if (root.openPopupCount() === 0)
                root.scrollToTop()
        }
    }

    property bool notificationCenterOpen: false
    // Set when the user closed Everstead while an admin fix was running.
    property bool quitWhenFixFinishes: false

    // An admin fix (for example removing software) must never be stopped
    // halfway, so closing waits for it. Other fixes are simply stopped.
    onClosing: function(close) {
        // With a tray, closing the window keeps Everstead running there.
        if (horizonTray.available) {
            close.accepted = false
            // The first time, say so inside the window and hide it only
            // once the note is closed (closing again counts as OK).
            if (trayCloseNote.opened) {
                trayCloseNote.close()
                return
            }
            if (horizonTray.needsCloseNote()) {
                root.show()
                root.raise()
                trayCloseNote.open()
                return
            }
            root.hide()
            return
        }
        if (!actionRunner.canQuitNow()) {
            close.accepted = false
            root.quitWhenFixFinishes = true
            notificationManager.show(
                "A change is still finishing. Please wait a moment. "
                + "Everstead will close by itself when it's done.", "warning")
        }
    }

    // "Everstead is still running": shown the first time the window is
    // closed into the tray. Any way of closing it (OK, Escape, closing the
    // window again) counts as seen, then the window hides.
    HorizonDialog {
        id: trayCloseNote

        objectName: "trayCloseNote"
        title: "Everstead is still running"

        Label {
            Layout.fillWidth: true
            text: horizonTray.closeNote
            font.pixelSize: 15
            color: horizonTheme.text
            wrapMode: Text.WordWrap
        }

        buttons: [
            ChipButton {
                id: trayCloseNoteOk
                objectName: "trayCloseNoteOk"
                text: "OK"
                strong: true
                Layout.minimumWidth: 90
                onClicked: trayCloseNote.close()
            }
        ]

        onOpened: trayCloseNoteOk.forceActiveFocus()
        onClosed: {
            horizonTray.closeNoteSeen()
            root.hide()
        }
    }

    // Open Everstead from the tray, on a page: "" (as it was), "health" or
    // "explainError".
    // Opens one of Everstead's pages by its id (the ids in assistant.PAGE_TITLES).
    function openPageById(page) {
        var pages = {
            "health": healthComponent, "applications": applicationsComponent,
            "installApps": installAppsComponent, "myFiles": myFilesComponent,
            "devices": devicesComponent, "settings": settingsComponent,
            "explainError": errorExplainerComponent, "vault": vaultComponent,
            "trackerShield": trackerShieldComponent, "privacy": privacyComponent,
            "printerFix": printerFixComponent, "drivers": driversComponent,
            "sendFile": sendFileComponent
        }
        if (page === "recentProblems")
            stack.push(errorExplainerComponent, { showRecent: true })
        else if (pages[page])
            stack.push(pages[page])
    }

    function showFromTray(page) {
        if (root.visible)
            root.show()
        else
            root.showAsChosen()
        root.raise()
        root.requestActivate()
        var before = stack.currentItem ? stack.currentItem.objectName : ""
        // Ctrl+Alt+Del (0.6.38): Home's close-an-app list, as if asked "close a frozen app".
        if (page === "closeApp") {
            Navigation.goHome(stack)
            if (stack.currentItem && stack.currentItem.askAssistant)
                stack.currentItem.askAssistant("close a frozen app")
        }
        if (page === "health" || page === "explainError") {
            var wanted = page === "health" ? "healthPage" : "errorExplainerPage"
            if (before !== wanted) {
                Navigation.goHome(stack)
                stack.push(page === "health" ? healthComponent : errorExplainerComponent)
            }
        }
        // One short line per tray request (rare); never logged on ordinary window focus.
        if (page !== "")
            console.info("Everstead tray: " + before + " -> "
                         + (stack.currentItem ? stack.currentItem.objectName : ""))
    }

    // "Quit Everstead" (tray menu or Settings). An admin fix is never stopped
    // halfway: Everstead then waits for it and quits by itself.
    function quitHorizon() {
        if (!actionRunner.canQuitNow()) {
            root.quitWhenFixFinishes = true
            root.showFromTray("")
            notificationManager.show(
                "A change is still finishing. Please wait a moment. "
                + "Everstead will close by itself when it's done.", "warning")
            return
        }
        Qt.quit()
    }

    Connections {
        target: horizonTray

        function onOpenRequested(page) { root.showFromTray(page) }
        function onQuitRequested() { root.quitHorizon() }
    }

    Connections {
        target: actionRunner

        function onActionFinished(result) {
            if (root.quitWhenFixFinishes) {
                Qt.quit()
                return
            }

            // The Health page shows the result itself; elsewhere, use a notification.
            var page = stack.currentItem
            var onHealth = page && page.objectName === "healthPage"
            // The Home answer panel shows the result itself too.
            var onAnswer = page && page.objectName === "homePage" && page.assistantOpen

            // A cancelled action didn't happen: a warning that stays in
            // Notification History until dismissed and counts on the badge
            // (0.6.42). Where the page shows the result itself, history only.
            if (result.status === "cancelled" && result.notice) {
                if (onHealth || onAnswer)
                    notificationManager.record(result.notice, "warning")
                else
                    notificationManager.show(result.notice, "warning")
                return
            }

            // A success also takes down that action's earlier error popup.
            notificationManager.showActionResult(
                result.actionId || "",
                (onHealth || onAnswer) ? "" : result.message + (result.nextActionId
                    ? " Open Health to choose what to do." : ""),
                result.status === "done" ? "success"
                    : result.status === "failed" ? "error" : "info")
        }
    }
    property bool confirmClearHistory: false

    // "Quit Everstead" in the main window (0.6.49: it was only in Settings and the
    // tray menu; the window's × only hides Everstead when there's a tray).
    ToolButton {
        id: quitButton

        objectName: "quitButton"
        anchors.top: parent.top
        anchors.right: temperatureButton.visible ? temperatureButton.left : notificationCenterButton.left
        anchors.topMargin: 12
        anchors.rightMargin: 8
        height: 42
        z: 1002

        text: "Quit Everstead"
        font.pixelSize: 14
        leftPadding: 14
        rightPadding: 14
        Accessible.name: "Quit Everstead"
        ToolTip.text: horizonTray.available
            ? "Close Everstead completely. The window's \u00d7 only hides it in the tray."
            : "Close Everstead."
        ToolTip.visible: hovered
        ToolTip.delay: 500
        onClicked: root.quitHorizon()

        background: Rectangle {
            radius: 9
            color: horizonTheme.surface
            border.color: horizonTheme.borderStrong
        }
    }

    // The processor's temperature (Dec 20): a small thermometer, green,
    // yellow or red relative to this processor's own limit, beside Notifications.
    // Hidden when the PC has no temperature sensor. Click: Health.
    ToolButton {
        id: temperatureButton

        objectName: "temperatureButton"
        visible: tempMonitor.available
        anchors.top: parent.top
        anchors.right: notificationCenterButton.left
        anchors.topMargin: 12
        anchors.rightMargin: 8
        width: 42
        height: 42
        z: 1002

        Accessible.name: tempMonitor.tooltip
        ToolTip.text: tempMonitor.tooltip
        ToolTip.visible: hovered
        onClicked: root.showFromTray("health")

        background: Rectangle {
            radius: 9
            color: horizonTheme.surface
            border.color: horizonTheme.borderStrong
        }

        contentItem: Item {
            Item {
                id: thermometer

                anchors.centerIn: parent
                width: 12
                height: 20

                // The tube, filled up to roughly the temperature.
                Rectangle {
                    id: tube

                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    width: 6
                    height: 14
                    radius: 3
                    color: "transparent"
                    border.color: tempMonitor.colour
                    border.width: 1.5

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        anchors.bottom: parent.bottom
                        width: 3
                        radius: 1.5
                        height: Math.max(3, Math.min(1, tempMonitor.safeUpTo > 0
                            ? tempMonitor.temp / tempMonitor.safeUpTo : 0) * (parent.height - 2))
                        color: tempMonitor.colour
                    }
                }

                // The bulb.
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    width: 9
                    height: 9
                    radius: 4.5
                    color: tempMonitor.colour
                }
            }
        }

        // One gentle pulse when it becomes hot.
        SequentialAnimation {
            id: hotPulse

            NumberAnimation { target: thermometer; property: "scale"; to: 1.35; duration: 260; easing.type: Easing.OutQuad }
            NumberAnimation { target: thermometer; property: "scale"; to: 1.0; duration: 420; easing.type: Easing.InOutQuad }
        }

        Connections {
            target: tempMonitor
            function onEnteredHot() { hotPulse.restart() }
        }
    }

    // Persistent notification-center access.
    // While a page is scrolled, a soft band behind the top-right buttons, so text
    // fades out under it instead of running under "Notifications" (Dec 23,
    // Ubuntu 26.04 test). At rest it's hidden and pages look as before.
    property Item pageFlickable: null

    // The page's main scrolling area: the tallest one (at the smallest window
    // size a page's scrolling area can be short, under its title and buttons).
    function findPageFlickable(item, depth) {
        if (!item || depth > 6 || item.visible === false)
            return null
        if (item.contentY !== undefined && item.contentHeight !== undefined
                && item.flicking !== undefined && item.height > 100)
            return item
        var best = null
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = root.findPageFlickable(kids[i], depth + 1)
            if (found && (!best || found.height > best.height))
                best = found
        }
        return best
    }

    Connections {
        target: stack
        function onCurrentItemChanged() {
            root.pageFlickable = root.findPageFlickable(stack.currentItem, 0)
            Qt.callLater(root.reserveScrollSpace)
        }
    }

    // Pages that scroll (Dec 26, 0.6.20): once scrolled down, a small
    // round button at the bottom right goes back to the top (0.6.49: only that).
    // It sits in a strip kept free at the bottom of the page (the page's own
    // bottom padding), so it never covers the page's text or buttons, at any
    // window size. The strip is kept once a page scrolls (no jumping about).
    readonly property int scrollMenuSpace: 60
    readonly property bool pageScrolls: !!pageFlickable
        && pageFlickable.contentHeight > pageFlickable.height + 8
    readonly property bool pageScrolledDown: pageScrolls
        && pageFlickable.contentY - pageFlickable.originY > 60

    // Later, not inside the change: keeping the strip changes the page's
    // height, which this very value depends on.
    onPageScrollsChanged: Qt.callLater(root.reserveScrollSpace)

    // A page's scrolling area can appear after it opens (results, a list
    // that fills in): look again now and then. Cheap: a few levels deep.
    Timer {
        interval: 1000
        repeat: true
        running: root.visible
        onTriggered: {
            var found = root.findPageFlickable(stack.currentItem, 0)
            if (found !== root.pageFlickable)
                root.pageFlickable = found
        }
    }

    function reserveScrollSpace() {
        var page = stack.currentItem
        if (page && root.pageScrolls && page.bottomPadding !== undefined
                && page.bottomPadding < root.scrollMenuSpace)
            page.bottomPadding = root.scrollMenuSpace
    }

    function scrollToTop() {
        var flick = root.pageFlickable
        if (!flick)
            return
        scrollTopAnimation.target = flick
        scrollTopAnimation.to = flick.originY
        scrollTopAnimation.restart()
    }

    NumberAnimation {
        id: scrollTopAnimation
        property: "contentY"
        duration: 220
        easing.type: Easing.OutCubic
    }

    RoundButton {
        id: scrollMenuButton
        objectName: "scrollMenuButton"

        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 24 + root.testerWidth
        anchors.bottomMargin: (root.scrollMenuSpace - height) / 2
        width: 44
        height: 44
        z: 1002
        visible: root.pageScrolledDown && !stack.busy
        // Never takes keyboard focus (Home, Alt+Home and Alt+Left do the same).
        focusPolicy: Qt.NoFocus

        text: "↑"
        font.pixelSize: 20
        // Only "Back to top" (0.6.49): Home and Back stay visible at the top of
        // every page, so the little menu that also offered them is gone.
        Accessible.name: "Back to top"
        ToolTip.text: "Back to top"
        ToolTip.visible: hovered
        ToolTip.delay: 600
        onClicked: root.scrollToTop()

        background: Rectangle {
            radius: width / 2
            color: horizonTheme.surface
            border.color: horizonTheme.borderStrong
        }
    }

    Rectangle {
        id: scrolledTopBand
        objectName: "scrolledTopBand"

        readonly property bool scrolled: !!root.pageFlickable && root.pageFlickable.contentY > 4

        // Only behind the buttons at the top right (0.6.49): across the whole
        // width it covered each page's Home and Back once the page scrolled.
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.rightMargin: root.testerWidth
        width: parent.width - root.testerWidth - quitButton.x + 24
        height: notificationCenterButton.y + notificationCenterButton.height + 16
        z: 900
        opacity: scrolled ? 1 : 0
        visible: opacity > 0
        gradient: Gradient {
            GradientStop { position: 0.0; color: horizonTheme.background }
            GradientStop { position: 0.65; color: horizonTheme.background }
            GradientStop { position: 1.0; color: "transparent" }
        }

        Behavior on opacity { NumberAnimation { duration: 150 } }
    }

    ToolButton {
        id: notificationCenterButton
        objectName: "notificationCenterButton"

        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: 12
        anchors.rightMargin: 24 + root.testerWidth
        width: 132
        height: 42
        z: 1002

        text: "Notifications"
        onClicked: {
            root.notificationCenterOpen =
                !root.notificationCenterOpen
            root.confirmClearHistory = false

            if (root.notificationCenterOpen)
                notificationManager.markAllRead()
        }

        ToolTip.text: "View notification history"
        ToolTip.visible: hovered

        background: Rectangle {
            radius: 9
            color: horizonTheme.surface
            border.color: horizonTheme.borderStrong
        }

        contentItem: Label {
            text: notificationCenterButton.text
            color: horizonTheme.text
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        Rectangle {
            visible: notificationManager.unreadCount > 0
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.rightMargin: -5
            anchors.topMargin: -5
            width: 21
            height: 21
            radius: 11
            color: "#c65353"

            Label {
                anchors.centerIn: parent
                text: notificationManager.unreadCount > 99
                    ? "99+" : notificationManager.unreadCount.toString()
                color: "#ffffff"
                font.pixelSize: 10
                font.weight: Font.Bold
            }
        }
    }

    // Notification history panel, independent of page navigation.
    Rectangle {
        id: notificationCenterPanel

        anchors.top: notificationCenterButton.bottom
        anchors.right: parent.right
        anchors.topMargin: 12
        anchors.rightMargin: 24 + root.testerWidth
        width: Math.min(420, parent.width - 48)
        height: Math.min(parent.height - 100, 560)
        visible: root.notificationCenterOpen
        z: 1001

        radius: 14
        color: horizonTheme.overlay
        border.color: horizonTheme.borderStrong
        clip: true

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 12

            RowLayout {
                Layout.fillWidth: true

                Label {
                    text: "Notification History"
                    font.pixelSize: 19
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                    Layout.fillWidth: true
                }

                ToolButton {
                    text: "×"
                    font.pixelSize: 21
                    ToolTip.text: "Close notification history"
                    ToolTip.visible: hovered
                    onClicked: {
                        root.notificationCenterOpen = false
                        root.confirmClearHistory = false
                    }
                }
            }

            Label {
                objectName: "notificationHistoryCount"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: notificationManager.history.length + " of 100 saved notifications"
                    + (notificationManager.problemCount === 1 ? " · 1 needs a look (shown first)"
                       : notificationManager.problemCount > 1
                         ? " · " + notificationManager.problemCount + " need a look (shown first)" : "")
                font.pixelSize: 12
                color: horizonTheme.muted
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: horizonTheme.divider
            }

            Label {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: notificationHistoryList.count === 0
                text: "You're all caught up.\nThere are no saved notifications."
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                wrapMode: Text.WordWrap
                font.pixelSize: 14
                color: horizonTheme.muted
            }

            ListView {
                id: notificationHistoryList
                objectName: "notificationHistoryList"

                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: count > 0
                spacing: 8
                clip: true
                // Failures and warnings first, then the rest, newest first (0.6.44).
                model: notificationManager.historyForView
                // Always visible when there's more below, so nothing looks gone.
                ScrollBar.vertical: ScrollBar {
                    objectName: "notificationHistoryScrollBar"
                    policy: notificationHistoryList.contentHeight > notificationHistoryList.height
                            ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
                }

                delegate: Rectangle {
                    id: historyEntry

                    required property var modelData

                    width: notificationHistoryList.width - (notificationHistoryList.contentHeight > notificationHistoryList.height ? 14 : 0)
                    height: historyEntryContent.implicitHeight + 20
                    radius: 9
                    color: horizonTheme.subtleAlt
                    border.color: horizonTheme.border

                    RowLayout {
                        id: historyEntryContent

                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 9

                        Rectangle {
                            Layout.preferredWidth: 4
                            Layout.fillHeight: true
                            radius: 2
                            color: root.notificationColor(
                                historyEntry.modelData.type
                            )
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true

                                Label {
                                    text: historyEntry.modelData.type.toUpperCase()
                                    font.pixelSize: 10
                                    font.weight: Font.DemiBold
                                    color: root.notificationColor(
                                        historyEntry.modelData.type
                                    )
                                }

                                Rectangle {
                                    visible: !historyEntry.modelData.read
                                    width: 7
                                    height: 7
                                    radius: 4
                                    color: horizonTheme.accent
                                }

                                Item {
                                    Layout.fillWidth: true
                                }

                                Label {
                                    text: historyEntry.modelData.timestamp
                                    font.pixelSize: 10
                                    color: horizonTheme.muted
                                }
                            }

                            Label {
                                Layout.fillWidth: true
                                text: historyEntry.modelData.message
                                wrapMode: Text.WordWrap
                                font.pixelSize: 13
                                color: horizonTheme.text
                            }
                        }

                        ToolButton {
                            text: "×"
                            ToolTip.text: "Delete this history entry"
                            ToolTip.visible: hovered
                            Layout.alignment: Qt.AlignTop

                            onClicked: notificationManager.deleteHistoryEntry(
                                historyEntry.modelData.id
                            )
                        }
                    }
                }
            }

            RowLayout {
                visible: notificationManager.canUndoDelete
                Layout.fillWidth: true
                spacing: 8

                Label {
                    Layout.fillWidth: true
                    text: "Notification deleted."
                    color: horizonTheme.muted
                    font.pixelSize: 12
                }

                Button {
                    text: "Undo"
                    ToolTip.text: "Restore the deleted notification"
                    onClicked: notificationManager.undoDelete()
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: horizonTheme.divider
            }

            RowLayout {
                Layout.fillWidth: true

                Button {
                    text: root.confirmClearHistory
                        ? "Confirm clear" : "Clear history"
                    enabled: notificationHistoryList.count > 0

                    onClicked: {
                        if (root.confirmClearHistory) {
                            notificationManager.clearHistory()
                            root.confirmClearHistory = false
                        } else {
                            root.confirmClearHistory = true
                        }
                    }
                }

                Button {
                    visible: root.confirmClearHistory
                    text: "Cancel"
                    onClicked: root.confirmClearHistory = false
                }

                Item {
                    Layout.fillWidth: true
                }

                Label {
                    text: "Stored on this computer"
                    font.pixelSize: 11
                    color: horizonTheme.muted
                }
            }
        }
    }

    // Global notification display, independent of page navigation.
    ListModel {
        id: activeNotifications
    }

    function notificationColor(type) {
        if (type === "warning")
            return horizonTheme.warning
        if (type === "error")
            return horizonTheme.danger
        return horizonTheme.accent
    }

    function removeNotification(notificationId) {
        for (var i = 0; i < activeNotifications.count; i++) {
            if (activeNotifications.get(i).notificationId === notificationId) {
                activeNotifications.remove(i)
                return
            }
        }
    }

    Connections {
        target: notificationManager

        function onNotificationRequested(notificationId, message, type) {
            activeNotifications.append({
                notificationId: notificationId,
                message: message,
                notificationType: type
            })
        }

        function onNotificationDismissed(notificationId) {
            root.removeNotification(notificationId)
        }
    }

    Column {
        id: notificationStack

        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: 68
        anchors.rightMargin: 24 + root.testerWidth
        width: 380
        spacing: 10
        z: 1000

        Repeater {
            model: activeNotifications

            delegate: Rectangle {
                id: notificationCard

                required property int notificationId
                required property string message
                required property string notificationType

                width: 380
                implicitHeight: notificationContent.implicitHeight + 24

                radius: 12
                color: horizonTheme.overlay
                border.color: horizonTheme.border
                clip: true

                RowLayout {
                    id: notificationContent

                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 10

                    Rectangle {
                        Layout.preferredWidth: 5
                        Layout.fillHeight: true
                        radius: 3
                        color: root.notificationColor(notificationCard.notificationType)
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4

                        Label {
                            text: notificationCard.notificationType.toUpperCase()
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            color: root.notificationColor(notificationCard.notificationType)
                        }

                        Label {
                            Layout.fillWidth: true
                            text: notificationCard.message
                            wrapMode: Text.WordWrap
                            font.pixelSize: 14
                            color: horizonTheme.text
                        }
                    }

                    ToolButton {
                        text: "×"
                        font.pixelSize: 20
                        Layout.alignment: Qt.AlignTop

                        ToolTip.text: "Dismiss this notification"
                        ToolTip.visible: hovered

                        onClicked: notificationManager.dismiss(notificationCard.notificationId)
                    }
                }

                Timer {
                    interval: 5000
                    repeat: false
                    running: notificationCard.notificationType === "info"
                        || notificationCard.notificationType === "success"

                    onTriggered: notificationManager.dismiss(notificationCard.notificationId)
                }
            }
        }
    }

    Component {
        id: applicationsComponent

        ApplicationsPage {
            pageStack: stack
            appMenu: sharedAppMenu
            installAppsPage: installAppsComponent
        }
    }

    Component {
        id: installAppsComponent

        InstallAppsPage {
            pageStack: stack
            detailsPage: appDetailsComponent
            appMenu: sharedAppMenu
        }
    }

    Component {
        id: appDetailsComponent

        AppDetailsPage {
            pageStack: stack
            appMenu: sharedAppMenu
        }
    }

    Component {
        id: myFilesComponent

        MyFilesPage {
            pageStack: stack
            fileManager: horizonFileManager
            fileMenu: sharedFileMenu
            drivesPage: drivesComponent
        }
    }

    Component {
        id: devicesComponent

        DevicesPage {
            pageStack: stack
            drivesPage: drivesComponent
        }
    }

    Component {
        id: drivesComponent

        DrivesPage {
            pageStack: stack
            myFilesPage: myFilesComponent
        }
    }

    Component {
        id: settingsComponent

        SettingsPage {
            pageStack: stack
        }
    }

    Component {
        id: healthComponent

        HealthPage {
            pageStack: stack
            onPageRequested: function(page) {
                if (page === "recentProblems")
                    stack.push(errorExplainerComponent, { showRecent: true })
                else if (page === "settings:health")
                    stack.push(settingsComponent, { initialSection: "health" })
                else if (page.indexOf("help:") === 0)
                    stack.push(helpComponent, { initialTopic: page.substring(5) })
            }
        }
    }

    Component {
        id: errorExplainerComponent

        ErrorExplainerPage {
            pageStack: stack
        }
    }

    Component {
        id: trackerShieldComponent

        TrackerShieldPage {
            pageStack: stack
        }
    }

    // Fix my printer (0.6.17).
    Component {
        id: printerFixComponent

        PrinterFixPage {
            pageStack: stack
        }
    }

    // Drivers (0.6.18; firmware joins it in 0.6.19).
    Component {
        id: driversComponent

        DriversPage {
            pageStack: stack
        }
    }

    // Send a big file (0.6.20).
    Component {
        id: sendFileComponent

        SendFilePage {
            pageStack: stack

            // "Get LocalSend…" / "Get Warp…": Install apps, on that app's page.
            onSoftwareRequested: function(search, appId, source, note) {
                stack.push(installAppsComponent, { initialSearch: search, openAppId: appId,
                                                   openSource: source || "", openNote: note || "" })
            }
        }
    }


    Component {
        id: welcomeComponent

        WelcomePage {
            pageStack: stack
            onPageRequested: function(page) {
                if (page === "health")
                    stack.push(healthComponent)
                else if (page === "privacy")
                    stack.push(privacyComponent)
            }
        }
    }

    Component {
        id: privacyComponent

        PrivacyPage {
            pageStack: stack
            onPageRequested: function(page) {
                if (page === "trackerShield")
                    stack.push(trackerShieldComponent)
                else if (page === "vault")
                    stack.push(vaultComponent)
            }
        }
    }

    Component {
        id: vaultComponent

        VaultPage {
            pageStack: stack

            // "Get KeePassXC…": search Software, then open the app's page if found.
            onSoftwareRequested: function(search, appId, source, note) {
                stack.push(installAppsComponent, { initialSearch: search, openAppId: appId,
                                                   openSource: source || "", openNote: note || "" })
            }
        }
    }

    Component {
        id: helpComponent

        HelpPage {
            pageStack: stack
            onPageRequested: function(page) { root.openPageById(page) }
        }
    }

    Component {
        id: homeComponent

        Page {
            id: homePage

            objectName: "homePage"

            // The Assistant's answer replaces the tiles while it's open.
            property bool assistantOpen: assistant.busy
                || assistant.answer.question !== undefined
            property var homeHelpResults: assistant.searchHelp(homeSearchField.text)

            property string homeSearchMessage: ""
            property bool showHomeSearchResults: false
            property var homeFileSearchResults: []
            property bool homeFileSearchPending: false
            property int homeSearchRequestId: -1
            property bool launchWhenFileSearchFinishes: false

            property var homeSearchResults: {
                var term = homeSearchField.text.trim().toLowerCase()

                if (term.length === 0)
                    return []

                return applications.filter(function(app) {
                    return (app.name || "").toLowerCase().includes(term)
                        || (app.description || "").toLowerCase().includes(term)
                        || (app.generic_name || "").toLowerCase().includes(term)
                }).slice(0, 5)
            }

            function launchHomeApplication(application) {
                if (!application
                    || !application.installations
                    || application.installations.length === 0) {
                    homeSearchMessage = "This application cannot be launched."
                    notificationManager.show(homeSearchMessage, "error")
                    showHomeSearchResults = false
                    return
                }

                var desktopId = application.installations[0].desktop_id
                var launchResult = applicationLauncher.launch(desktopId)

                homeSearchMessage = launchResult

                if (launchResult.indexOf("Opening ") === 0) {
                    notificationManager.show(launchResult, "success")
                } else {
                    notificationManager.show(launchResult, "error")
                }

                showHomeSearchResults = false
                homeSearchField.focus = false
            }

            // Enter or a chip: ask the Assistant. The text is only matched
            // against Everstead's phrase library; it is never run.
            // "install software", "app store": open Install apps straight away
            // instead of an answer about it (Dec 26, 0.6.15).
            Connections {
                target: assistant

                function onAnswerChanged() {
                    var answer = assistant.answer
                    if (!answer || answer.openPage !== true || !answer.page)
                        return
                    var page = answer.page
                    var folder = answer.folder || ""
                    assistant.clear()
                    homeSearchField.text = ""
                    homePage.openAnswerPage(page, folder)
                }
            }

            function askAssistant(question) {
                var text = (question || "").trim()
                if (text.length === 0)
                    return
                showHomeSearchResults = false
                homeSearchMessage = ""
                // A pasted error message: explain it instead (only matched
                // against Everstead's built-in list, never run). The bar is
                // cleared so the pasted text isn't kept here.
                if (errorExplainer.looksLikeError(text)) {
                    homeSearchField.text = ""
                    stack.push(errorExplainerComponent, { initialText: text })
                    return
                }
                assistant.ask(text)
            }

            function handleFix(actionId) {
                var answer = actionRunner.request(actionId)
                actionRunner.checkSetup()
                if (answer === "card")
                    homeApprovalCard.show(actionRunner.actionInfo(actionId))
                else if (answer === "busy")
                    notificationManager.show(
                        "Another fix is running. Please wait for it to finish.", "info")
            }

            function openAnswerPage(page, folder) {
                if (page === "health")
                    stack.push(healthComponent)
                else if (page === "applications")
                    stack.push(applicationsComponent)
                else if (page === "installApps")
                    stack.push(installAppsComponent, folder ? { initialSearch: folder } : {})
                else if (page === "myFiles")
                    stack.push(myFilesComponent, folder ? { initialDirectory: folder } : {})
                else if (page === "devices")
                    stack.push(devicesComponent)
                else if (page === "drivesFormat")       // Home's "format usb" (0.6.33)
                    stack.push(drivesComponent, { formatOnOpen: folder })
                else if (page === "settings")
                    stack.push(settingsComponent)
                else if (page === "help")
                    stack.push(helpComponent)
                else if (page === "explainError")
                    stack.push(errorExplainerComponent)
                else if (page === "recentProblems")
                    stack.push(errorExplainerComponent, { showRecent: true })
                else if (page === "vault")
                    stack.push(vaultComponent)
                else if (page === "trackerShield")
                    stack.push(trackerShieldComponent)
                else if (page === "privacy")
                    stack.push(privacyComponent)
                else if (page === "printerFix")
                    stack.push(printerFixComponent)
                else if (page === "drivers")
                    stack.push(driversComponent)
                else if (page === "sendFile")
                    stack.push(sendFileComponent)
            }

            // The eight Home tiles: big while nothing is asked, a compact row
            // under the answer while one is open, so they're always one click away.
            readonly property var homeTiles: [
                { name: "Health", detail: "Check how your PC is doing", symbol: "♥" },
                { name: "Applications", detail: "Your apps, ready to go", symbol: "▦" },
                { name: "My Files", detail: "Documents, photos and more", symbol: "▤" },
                { name: "Devices", detail: "Connected equipment", symbol: "▣" },
                { name: "Passwords", detail: "Your logins, locked safely", symbol: "⚿" },
                { name: "Privacy", detail: "What can see and reach your things", symbol: "◉" },
                { name: "Settings", detail: "Make Everstead yours", symbol: "⚙" },
                { name: "Everstead Help", detail: "Friendly help when needed", symbol: "?" }
            ]

            function openTile(tile) {
                if (tile.name === "Health") {
                    stack.push(healthComponent)
                } else if (tile.name === "Applications") {
                    stack.push(applicationsComponent)
                } else if (tile.name === "My Files") {
                    stack.push(myFilesComponent)
                } else if (tile.name === "Devices") {
                    stack.push(devicesComponent)
                } else if (tile.name === "Passwords") {
                    stack.push(vaultComponent)
                } else if (tile.name === "Privacy") {
                    stack.push(privacyComponent)
                } else if (tile.name === "Settings") {
                    stack.push(settingsComponent)
                } else if (tile.name === "Everstead Help") {
                    stack.push(helpComponent)
                } else {
                    stack.push(destinationComponent, {
                        destinationName: tile.name,
                        destinationDetail: tile.detail
                    })
                }
            }

            function openHelpTopic(title) {
                showHomeSearchResults = false
                stack.push(helpComponent, { initialTopic: title })
            }

            ApprovalCard {
                id: homeApprovalCard
                objectName: "homeApprovalCard"

                onApproved: function(actionId) { actionRunner.approve(actionId) }
                onCancelled: function(actionId) { actionRunner.cancel(actionId) }
                onAlternativeChosen: function(actionId) { homePage.handleFix(actionId) }
            }

            Connections {
                target: actionRunner

                function onSetupChanged() {
                    homeApprovalCard.refresh(
                        actionRunner.actionInfo(homeApprovalCard.info.id || ""))
                }
            }

            function homeSearchTerm() {
                return homeSearchField.text.trim()
            }

            function noFilesMessage() {
                return "No files found for '" + homeSearchTerm()
                    + "'. Try a different word."
            }

            function nothingFoundMessage() {
                return "No apps or files found for '" + homeSearchTerm()
                    + "'. Try a different word."
            }

            function cancelHomeFileSearch() {
                if (homeSearchRequestId !== -1)
                    horizonFileManager.cancel_search(homeSearchRequestId)

                homeSearchRequestId = -1
                launchWhenFileSearchFinishes = false
            }

            // After a rename, Trash or paste from a right-click menu, search
            // again so the file results show the change.
            function refreshFileResults() {
                if (homeSearchField.text.trim().length > 0)
                    performHomeFileSearch()
            }

            Connections {
                target: fileActions

                function onTrashFinished(result) { homePage.refreshFileResults() }
                function onRenameFinished(result) {
                    if (result.ok)
                        homePage.refreshFileResults()
                }
                function onPasteFinished(result) { homePage.refreshFileResults() }
            }

            function performHomeFileSearch() {
                var term = homeSearchField.text.trim()

                if (homeSearchRequestId !== -1)
                    horizonFileManager.cancel_search(homeSearchRequestId)
                homeSearchRequestId = -1

                if (term.length === 0) {
                    homeFileSearchResults = []
                    homeFileSearchPending = false
                    return
                }

                // Runs on a background thread; results arrive in
                // handleHomeFileSearchFinished.
                homeFileSearchPending = true
                homeSearchRequestId = horizonFileManager.start_search(term)
            }

            function handleHomeFileSearchFinished(requestId, result) {
                if (requestId !== homeSearchRequestId)
                    return

                homeSearchRequestId = -1
                homeFileSearchPending = false

                if (result.ok) {
                    homeFileSearchResults = result.results.slice(0, 5)
                } else {
                    homeFileSearchResults = []
                    homeSearchMessage = result.message
                }

                if (launchWhenFileSearchFinishes) {
                    launchWhenFileSearchFinishes = false
                    launchFirstSearchResult()
                }
            }

            Connections {
                target: horizonFileManager

                function onSearchFinished(requestId, result) {
                    homePage.handleHomeFileSearchFinished(requestId, result)
                }
            }

            function launchHomeFileResult(fileResult) {
                if (!fileResult)
                    return

                homeFileSearchTimer.stop()

                if (fileResult.is_dir) {
                    stack.push(myFilesComponent, {
                        "initialDirectory": fileResult.path
                    })
                    homeSearchMessage = ""
                } else {
                    var openResult =
                        horizonFileManager.open_file(fileResult.path)

                    homeSearchMessage = openResult

                    if (openResult.indexOf("Windows program:") === 0) {
                        homeSearchMessage = ""      // the Windows-program card opens instead
                    } else if (openResult.indexOf("Opening:") === 0) {
                        notificationManager.show(openResult, "success")
                    } else {
                        notificationManager.show(openResult, "error")
                    }
                }

                showHomeSearchResults = false
                homeSearchField.focus = false
            }

            function launchFirstSearchResult() {
                if (homeSearchResults.length > 0) {
                    homeFileSearchTimer.stop()
                    cancelHomeFileSearch()
                    homeFileSearchPending = false
                    launchHomeApplication(homeSearchResults[0])
                } else if (homeFileSearchPending) {
                    // Start now if still waiting on the typing delay, and
                    // open the first file result once it arrives.
                    if (homeFileSearchTimer.running) {
                        homeFileSearchTimer.stop()
                        performHomeFileSearch()
                    }

                    launchWhenFileSearchFinishes = true
                    homeSearchMessage = "Searching files and folders..."
                } else if (homeFileSearchResults.length > 0) {
                    launchHomeFileResult(homeFileSearchResults[0])
                } else {
                    homeSearchMessage = nothingFoundMessage()
                    showHomeSearchResults = false
                }
            }

            // Run the health checks shortly after start-up, in the
            // background, so the Home card has something to show.
            Timer {
                interval: 1500
                repeat: false
                running: true
                onTriggered: healthService.refreshIfStale()
            }

            Timer {
                id: homeFileSearchTimer
                interval: 300
                repeat: false
                onTriggered: homePage.performHomeFileSearch()
            }

            background: Rectangle {
                color: horizonTheme.pageBackground
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 48
                spacing: 28

                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 90
                    spacing: 18

                    // The title (Dec 21): the sunrise logo, "Everstead" in the
                    // logo's gold-to-orange, the tagline smaller beneath. No box: a soft
                    // shadow keeps it readable on any picture, light or dark. Drawn on a
                    // Canvas, which looks the same with or without graphics acceleration.
                    // Fades with the tiles in "Show off my wallpaper".
                    Row {
                        id: homeTitleBlock

                        objectName: "homeTitleBlock"
                        Layout.alignment: Qt.AlignTop | Qt.AlignLeft
                        Layout.leftMargin: -8
                        spacing: 14
                        opacity: homeTileArea.showOffOpacity

                        Accessible.role: Accessible.Heading
                        Accessible.name: "Everstead. A computer that works the way you think."

                        Image {
                            objectName: "homeTitleLogo"
                            anchors.verticalCenter: parent.verticalCenter
                            width: 60
                            height: 60
                            source: Qt.resolvedUrl("../assets/icons/everstead.svg")
                            sourceSize: Qt.size(width * Screen.devicePixelRatio,
                                                height * Screen.devicePixelRatio)
                            fillMode: Image.PreserveAspectFit
                            smooth: true

                            // Behind the logo and both lines of the title: a child
                            // below its parent, and the logo is drawn first.
                            SoftScrim {
                                objectName: "homeTitleScrim"
                                z: -1
                                // Light (0.6.54): always a soft light backing over any
                                // picture, so the gold name and the line under it read on
                                // bright and busy pictures alike. Dark: as before.
                                strength: horizonTheme.isDark ? horizonTheme.textScrim
                                    : (horizonTheme.sceneryShowing ? Math.max(horizonTheme.textScrim, 0.75) : 0)
                                x: -48
                                y: (parent.height - height) / 2
                                width: homeTitleBlock.width + 96
                                height: homeTitleText.height + 52
                            }
                        }

                        Canvas {
                            id: homeTitleText

                            objectName: "homeTitleText"
                            readonly property string title: "Everstead"
                            readonly property string tagline: "A computer that works the way you think."
                            // Installed for sure (horizon/fonts.py), never the desktop's wish.
                            readonly property string family: (typeof canvasFontFamily !== "undefined" && canvasFontFamily) ? canvasFontFamily : Qt.application.font.family
                            // Mulish ExtraBold (bundled, OFL), slightly wider spaced;
                            // the system font if it couldn't be loaded.
                            readonly property string titleFamily: titleFontFamily || family
                            readonly property real titleSpacing: 1.2
                            readonly property int titleSize: 40
                            readonly property int taglineSize: 14
                            readonly property int pad: 10          // room for the shadow
                            // The logo's sun: gold to soft orange. Light mode uses deeper
                            // amber to bronze, so it reads on bright pictures (Dec 21).
                            readonly property color gold: horizonTheme.isDark ? "#ffd76a" : "#a86a00"
                            readonly property color orange: horizonTheme.isDark ? "#f2a93b" : "#93460f"
                            onGoldChanged: requestPaint()
                            onOrangeChanged: requestPaint()
                            readonly property color taglineColor: horizonTheme.isDark
                                ? horizonTheme.text : horizonTheme.textStrong
                            // Opposite of the tagline's colour, so it reads on any picture.
                            readonly property color taglineHalo: horizonTheme.isDark
                                ? Qt.rgba(0, 0, 0, 0.85) : Qt.rgba(1, 1, 1, 0.95)

                            TextMetrics {
                                id: titleMetrics
                                text: homeTitleText.title
                                font.family: homeTitleText.titleFamily
                                font.pixelSize: homeTitleText.titleSize
                                font.weight: Font.ExtraBold
                                font.letterSpacing: homeTitleText.titleSpacing
                            }

                            TextMetrics {
                                id: taglineMetrics
                                text: homeTitleText.tagline
                                font.family: homeTitleText.family
                                font.pixelSize: homeTitleText.taglineSize
                            }

                            width: Math.ceil(Math.max(titleMetrics.advanceWidth, taglineMetrics.advanceWidth)) + 2 * pad
                            height: titleSize + taglineSize + 14 + 2 * pad
                            renderTarget: Canvas.Image

                            onTaglineColorChanged: requestPaint()
                            onWidthChanged: requestPaint()
                            // The tagline's halo twice over a clear wallpaper.
                            readonly property int passes: horizonTheme.isDark ? Math.max(1, horizonTheme.textHaloPasses)
                                                                           : Math.max(2, horizonTheme.textHaloPasses)
                            onPassesChanged: requestPaint()

                            onPaint: {
                                var ctx = getContext("2d")
                                ctx.reset()
                                var titleBase = pad + titleSize * 0.85
                                var titleWidth = titleMetrics.advanceWidth

                                ctx.font = "800 " + titleSize + "px '" + titleFamily + "'"
                                var sun = ctx.createLinearGradient(pad, 0, pad + titleWidth, 0)
                                sun.addColorStop(0, gold)
                                sun.addColorStop(1, orange)
                                ctx.fillStyle = sun
                                // Dark: a dark shadow. Light (0.6.54): a soft light glow
                                // instead, drawn twice, so the deep gold stands out from any
                                // picture rather than sinking into a dark smudge.
                                ctx.shadowColor = horizonTheme.isDark ? Qt.rgba(0, 0, 0, 0.55) : Qt.rgba(1, 1, 1, 0.95)
                                ctx.shadowBlur = horizonTheme.isDark ? 8 : 9
                                ctx.shadowOffsetY = horizonTheme.isDark ? 1 : 0
                                var titlePasses = horizonTheme.isDark ? 1 : 2
                                for (var p = 0; p < titlePasses; p++) {
                                    // Letter by letter: the Canvas has no letter spacing.
                                    var x = pad
                                    for (var i = 0; i < title.length; i++) {
                                        ctx.fillText(title[i], x, titleBase)
                                        x += ctx.measureText(title[i]).width + titleSpacing
                                    }
                                }

                                ctx.font = taglineSize + "px '" + family + "'"
                                ctx.fillStyle = taglineColor
                                ctx.shadowColor = taglineHalo
                                ctx.shadowBlur = 6
                                ctx.shadowOffsetY = 0
                                for (var q = 0; q < passes; q++)
                                    ctx.fillText(tagline, pad, titleBase + taglineSize + 12)
                            }
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                    }

                    // Small System Health summary; opens the Health page.
                    Rectangle {
                        id: healthCard

                        objectName: "homeHealthCard"
                        Layout.alignment: Qt.AlignBottom
                        Layout.preferredWidth: healthCardRow.implicitWidth + 36
                        Layout.preferredHeight: 54

                        radius: 12
                        color: healthCardMouse.containsMouse
                            ? horizonTheme.surfaceHover
                            : horizonTheme.surface
                        border.color: horizonTheme.border

                        RowLayout {
                            id: healthCardRow

                            anchors.centerIn: parent
                            spacing: 10

                            Rectangle {
                                Layout.preferredWidth: 14
                                Layout.preferredHeight: 14
                                radius: 7
                                color: healthService.overall === "problem"
                                    ? horizonTheme.danger
                                    : healthService.overall === "attention"
                                    ? horizonTheme.warning
                                    : healthService.overall === "ok"
                                    ? horizonTheme.good
                                    : horizonTheme.muted
                            }

                            Label {
                                text: "Health: " + healthService.shortSummary
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                            }

                            Label {
                                text: "→"
                                font.pixelSize: 17
                                color: horizonTheme.accent
                            }
                        }

                        MouseArea {
                            id: healthCardMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: stack.push(healthComponent)
                        }

                        ToolTip.text: healthService.headline
                        ToolTip.visible: healthCardMouse.containsMouse
                        ToolTip.delay: 700
                    }
                }

                // Everything under the title row (Dec 22, 0.6.8): the greeting,
                // search bar and chips sit just above the tiles, and the whole group
                // (greeting → search → chips → tiles) is centred up and down in the
                // window. It never rises past where it sat before (just under the
                // title row), so on the smallest window nothing moves. While an
                // answer is open the group fills the space as before.
                Item {
                    id: homeBody

                    objectName: "homeBody"
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    // The greeting may start this far above the body (its old spot).
                    readonly property int riseAllowed: 36
                    // Everything but the gap above the tiles (spacings as in homeGroup).
                    readonly property real fixedHeight: homeGreeting.height - 18 + homeGroup.spacing
                        + searchContainer.height + homeGroup.spacing - 12 + homeChips.height
                        + (homeMessage.visible ? homeMessage.height + homeGroup.spacing : 0)
                        + homeTileGrid.height
                    // A comfortable gap between the chips and the tiles, smaller only
                    // when the window is too short for it.
                    readonly property real tileGap: Math.max(18, Math.min(32,
                        height + riseAllowed - fixedHeight))
                    // From the greeting's top to the tiles' bottom.
                    readonly property real groupHeight: fixedHeight + tileGap
                    // Centred in the window (the page), in this item's coordinates.
                    readonly property real centredTop: (homePage.height - groupHeight) / 2 - (48 + y)

                    ColumnLayout {
                        id: homeGroup

                        objectName: "homeGroup"
                        width: parent.width
                        y: homePage.assistantOpen
                            ? 0 : Math.max(0, homeBody.centredTop + homeBody.riseAllowed)
                        height: homePage.assistantOpen ? parent.height : implicitHeight
                        spacing: 28

                // The greeting (Dec 21): "Good evening, Alex", with
                // "Your computer, made simpler." beneath; no box, a halo keeps it
                // readable. Fades with the tiles in "Show off my wallpaper".
                Column {
                    id: homeGreeting

                    objectName: "homeGreeting"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: -36
                    Layout.bottomMargin: -18
                    spacing: -14
                    opacity: homeTileArea.showOffOpacity

                    ShadowText {
                        objectName: "homeGreetingText"
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: greeting.text
                        pixelSize: 30
                        bold: true

                        // Behind both lines (a child below its parent).
                        SoftScrim {
                            objectName: "homeGreetingScrim"
                            z: -1
                            readonly property real wide: Math.max(parent.width, homeGreetingSubtitleText.width)
                            x: (parent.width - width) / 2
                            y: -22
                            width: wide + 140
                            height: homeGreeting.height + 44
                        }
                    }

                    ShadowText {
                        id: homeGreetingSubtitleText

                        objectName: "homeGreetingSubtitle"
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: greeting.subtitle
                        pixelSize: 16
                        blur: 6
                    }
                }

                Rectangle {
                    id: searchContainer

                    Layout.alignment: Qt.AlignHCenter
                    Layout.fillWidth: true
                    Layout.maximumWidth: 720
                    Layout.preferredHeight: 62

                    radius: 12
                    color: horizonTheme.subtleAlt
                    border.width: 2
                    border.color: horizonTheme.borderStrong

                    TextField {
                        id: homeSearchField

                        anchors.fill: parent
                        anchors.leftMargin: 18
                        anchors.rightMargin: 18

                        placeholderText: "Ask Everstead or search… e.g. free up space"
                        font.pixelSize: 18

                        color: horizonTheme.text
                        placeholderTextColor: horizonTheme.textStrong
                        selectionColor: horizonTheme.selection
                        selectedTextColor: horizonTheme.selectionText

                        background: null

                        onTextChanged: {
                            homePage.homeSearchMessage = ""
                            homeFileSearchTimer.stop()
                            homePage.cancelHomeFileSearch()

                            // A pasted error message isn't searched for: Enter explains it.
                            if (errorExplainer.looksLikeError(text)) {
                                homePage.showHomeSearchResults = false
                                homePage.homeFileSearchPending = false
                                homePage.homeFileSearchResults = []
                                homePage.homeSearchMessage =
                                    "This looks like an error message. Press Enter and Everstead explains it."
                                return
                            }

                            homePage.showHomeSearchResults =
                                text.trim().length > 0

                            if (text.trim().length > 0) {
                                homePage.homeFileSearchPending = true
                                homeFileSearchTimer.restart()
                            } else {
                                homePage.homeFileSearchPending = false
                                homePage.homeFileSearchResults = []
                            }
                        }

                        // Enter asks the Assistant; results stay clickable.
                        onAccepted: homePage.askAssistant(text)
                        Keys.onEscapePressed: homePage.showHomeSearchResults = false
                    }
                }

                // Quick-action chips: each asks the Assistant. One centred line
                // (wider than the search bar if need be); on a narrow window the
                // fewest even, centred rows (3 + 2), never one chip left alone.
                Item {
                    id: homeChips

                    objectName: "homeChips"
                    Layout.fillWidth: true
                    opacity: homeTileArea.showOffOpacity       // fades with the tiles
                    Layout.topMargin: -12
                    implicitHeight: chipLayout.height

                    readonly property int chipSpacing: 10
                    readonly property int chipRowSpacing: 10
                    property var chipLayout: ({ spots: [], height: 38, rows: 1 })

                    function relayout() {
                        var widths = []
                        var height = 38
                        for (var i = 0; i < chipRepeater.count; i++) {
                            var chip = chipRepeater.itemAt(i)
                            if (!chip)
                                return
                            widths.push(chip.implicitWidth)
                            height = chip.implicitHeight
                        }
                        chipLayout = ChipRows.place(widths, height, width, chipSpacing, chipRowSpacing)
                    }

                    onWidthChanged: relayout()

                    Repeater {
                        id: chipRepeater

                        model: assistant.chips
                        onItemAdded: homeChips.relayout()

                        delegate: ChipButton {
                            required property var modelData
                            required property int index

                            objectName: "homeChip"
                            x: homeChips.chipLayout.spots[index] ? homeChips.chipLayout.spots[index].x : 0
                            y: homeChips.chipLayout.spots[index] ? homeChips.chipLayout.spots[index].y : 0
                            text: modelData.label
                            onImplicitWidthChanged: homeChips.relayout()
                            onClicked: {
                                if (modelData.page) {
                                    homePage.openAnswerPage(modelData.page, "")
                                    return
                                }
                                homeSearchField.text = modelData.question
                                homePage.askAssistant(modelData.question)
                            }
                        }
                    }
                }

                Rectangle {
                    id: homeMessage

                    visible: homePage.homeSearchMessage.length > 0
                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: homeTagline.implicitWidth + 40
                    implicitHeight: homeTagline.implicitHeight + 12

                    radius: height / 2
                    color: horizonTheme.sceneryShowing
                        ? horizonTheme.surface : "transparent"
                    border.color: horizonTheme.sceneryShowing
                        ? horizonTheme.border : "transparent"

                    Label {
                        id: homeTagline

                        anchors.centerIn: parent
                        text: homePage.homeSearchMessage.length > 0
                            ? homePage.homeSearchMessage
                            : "Everything you need, in one place."
                        font.pixelSize: 17
                        color: homePage.homeSearchMessage.length > 0
                            ? horizonTheme.accentStrong
                            : horizonTheme.secondary
                    }
                }

                AssistantPanel {
                    objectName: "homeAnswerPanel"
                    Layout.fillWidth: true
                    // Answers stay near their buttons on wide screens (0.6.40).
                    Layout.maximumWidth: horizonTheme.contentMaxWidth
                    Layout.alignment: Qt.AlignHCenter
                    Layout.fillHeight: true
                    visible: homePage.assistantOpen
                    appMatches: homePage.homeSearchResults
                    fileMatches: homePage.homeFileSearchResults

                    onCloseRequested: assistant.clear()
                    onProblemRequested: function(key) {
                        stack.push(errorExplainerComponent, { initialProblem: key })
                    }
                    onFixRequested: function(actionId) { homePage.handleFix(actionId) }
                    onAskRequested: function(question) {
                        homeSearchField.text = question
                        homePage.askAssistant(question)
                    }
                    onPageRequested: function(page, folder) { homePage.openAnswerPage(page, folder) }
                    onAppDetailsRequested: function(appId) { stack.push(appDetailsComponent, { appId: appId }) }
                    onInstallSearchRequested: function(text) { homePage.openAnswerPage("installApps", text) }
                    onHelpRequested: function(topic) { homePage.openHelpTopic(topic) }
                    onAppRequested: function(application) { homePage.launchHomeApplication(application) }
                    onFileRequested: function(fileResult) { homePage.launchHomeFileResult(fileResult) }
                    onAppMenuRequested: function(application, item, x, y) { sharedAppMenu.openFor(application, item, x, y) }
                    onFileMenuRequested: function(fileResult, item, x, y) { sharedFileMenu.openFor(fileResult, item, x, y) }
                }

                // While an answer is open, the tiles stay below it in a compact row.
                RowLayout {
                    id: compactTiles

                    objectName: "compactTiles"
                    visible: homePage.assistantOpen
                    Layout.fillWidth: true
                    spacing: 12

                    Repeater {
                        model: homePage.homeTiles

                        delegate: Rectangle {
                            required property var modelData

                            Layout.fillWidth: true
                            Layout.preferredHeight: 58

                            radius: 14
                            color: compactTileMouse.containsMouse
                                ? horizonTheme.surfaceHover
                                : horizonTheme.surface
                            border.color: horizonTheme.border

                            Row {
                                anchors.centerIn: parent
                                spacing: 8

                                Label {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.symbol
                                    font.pixelSize: 20
                                    color: horizonTheme.accent
                                }

                                Label {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.name
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.textStrong
                                }
                            }

                            MouseArea {
                                id: compactTileMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: homePage.openTile(modelData)
                            }

                            ToolTip.text: modelData.detail
                            ToolTip.visible: compactTileMouse.containsMouse
                            ToolTip.delay: 600
                        }
                    }
                }

                // The tiles are only as big as their words need (plus padding), all
                // the same size, and centred in the free space so the scenery shows
                // around them. On a narrow window they shrink and the words wrap.
                Item {
                    id: homeTileArea

                    objectName: "homeTileArea"
                    visible: !homePage.assistantOpen
                    Layout.fillWidth: true
                    Layout.preferredHeight: homeTileGrid.height
                    // The gap under the chips (homeBody.tileGap), not the usual spacing.
                    Layout.topMargin: homeBody.tileGap - homeGroup.spacing

                    // "Show off my wallpaper": fade after a quiet spell, back at once on
                    // any input (no animation back, and none at all for reduced motion).
                    // The suggestion chips fade with the tiles (Dec 21); the
                    // search bar itself stays.
                    readonly property bool faded: wallpaperMode.enabled && wallpaperMode.idle
                    readonly property real fadedOpacity: 0.15
                    property real showOffOpacity: 1
                    opacity: showOffOpacity

                    onFadedChanged: {
                        tileFade.stop()
                        if (!faded)
                            showOffOpacity = 1
                        else if (wallpaperMode.reduceMotion)
                            showOffOpacity = fadedOpacity
                        else
                            tileFade.start()
                    }

                    NumberAnimation {
                        id: tileFade

                        target: homeTileArea
                        property: "showOffOpacity"
                        to: homeTileArea.fadedOpacity
                        duration: 1500
                        easing.type: Easing.InOutQuad
                    }

                    readonly property int gap: 18
                    property real widestContent: 0
                    property real tallestContent: 0
                    // Comfortable padding when there's room; on a narrow window the
                    // padding gives way (down to 12 and 14) before the words wrap.
                    readonly property bool roomy: (width - 3 * gap) / 4 >= widestContent + 48
                    readonly property real tileWidth: Math.min(widestContent + 48,
                                                               (width - 3 * gap) / 4)
                    readonly property real paddingX: Math.max(12, (tileWidth - widestContent) / 2)
                    readonly property int paddingY: roomy ? 20 : 14
                    readonly property real tileHeight: tallestContent + 2 * paddingY

                    function measure() {
                        var wide = 0
                        var tall = 0
                        for (var i = 0; i < tileRepeater.count; i++) {
                            var tile = tileRepeater.itemAt(i)
                            if (tile) {
                                wide = Math.max(wide, tile.naturalWidth)
                                tall = Math.max(tall, tile.contentHeight)
                            }
                        }
                        widestContent = wide
                        tallestContent = tall
                    }

                    Grid {
                        id: homeTileGrid

                        objectName: "homeTileGrid"
                        anchors.centerIn: parent
                        columns: 4
                        spacing: homeTileArea.gap

                        Repeater {
                            id: tileRepeater

                            model: homePage.homeTiles
                            onItemAdded: homeTileArea.measure()

                            delegate: Rectangle {
                                id: homeTile

                                required property var modelData
                                // The widest line, unwrapped, and the words' height now.
                                readonly property real naturalWidth: Math.max(tileSymbol.implicitWidth,
                                                                              tileName.implicitWidth,
                                                                              tileDetail.implicitWidth)
                                readonly property real contentHeight: tileContent.implicitHeight

                                onNaturalWidthChanged: homeTileArea.measure()
                                onContentHeightChanged: homeTileArea.measure()

                                objectName: "homeTile"
                                width: homeTileArea.tileWidth
                                height: homeTileArea.tileHeight
                                radius: 18
                                color: tileMouse.containsMouse
                                    ? horizonTheme.surfaceHover
                                    : horizonTheme.surface
                                border.color: horizonTheme.border

                                Column {
                                    id: tileContent

                                    objectName: "homeTileContent"
                                    anchors.centerIn: parent
                                    width: parent.width - 2 * homeTileArea.paddingX
                                    spacing: 10

                                    Label {
                                        id: tileSymbol

                                        anchors.horizontalCenter: parent.horizontalCenter
                                        // One line height for every symbol: ⚿ comes from a font
                                        // with extra line space, which made every tile taller.
                                        height: 36
                                        verticalAlignment: Text.AlignVCenter
                                        text: homeTile.modelData.symbol
                                        font.pixelSize: 30
                                        color: horizonTheme.accent
                                    }

                                    Label {
                                        id: tileName

                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        wrapMode: Text.WordWrap
                                        text: homeTile.modelData.name
                                        font.pixelSize: 19
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                    }

                                    Label {
                                        id: tileDetail

                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        wrapMode: Text.WordWrap
                                        text: homeTile.modelData.detail
                                        font.pixelSize: 13
                                        color: horizonTheme.secondary
                                    }
                                }

                                MouseArea {
                                    id: tileMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor

                                    onClicked: homePage.openTile(homeTile.modelData)
                                }
                            }
                        }
                    }
                }
                    }
                }
            }

            // Floating search results; does not resize the Home layout.
            Rectangle {
                id: homeSearchPopup

                // Follows the bar as the layout settles (48 = the layout's margins).
                x: 48 + homeBody.x + homeGroup.x + searchContainer.x
                y: 48 + homeBody.y + homeGroup.y + searchContainer.y + searchContainer.height + 6
                width: searchContainer.width
                height: Math.min(popupColumn.implicitHeight, homePage.height - y - 16)

                radius: 12
                color: horizonTheme.overlay
                border.color: horizonTheme.borderStrong
                clip: true
                z: 20

                visible: homePage.showHomeSearchResults
                    && homeSearchField.text.trim().length > 0

                Column {
                    id: popupColumn

                    anchors.left: parent.left
                    anchors.right: parent.right

                    // First row: ask Everstead (same as pressing Enter).
                    Rectangle {
                        width: homeSearchPopup.width
                        height: 52
                        color: askRowMouse.containsMouse
                            ? horizonTheme.surfaceHover : horizonTheme.subtle

                        Row {
                            anchors.fill: parent
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 14

                            Label {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "➜"
                                font.pixelSize: 20
                                color: horizonTheme.accent
                            }

                            Label {
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - 140
                                text: "Ask Everstead: “" + homeSearchField.text.trim() + "”"
                                textFormat: Text.PlainText
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                                color: horizonTheme.textStrong
                                elide: Text.ElideRight
                            }

                            Label {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "Enter ↵"
                                font.pixelSize: 12
                                color: horizonTheme.muted
                            }
                        }

                        MouseArea {
                            id: askRowMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: homePage.askAssistant(homeSearchField.text)
                        }
                    }

                    Label {
                        width: parent.width
                        height: 30
                        visible: homePage.homeSearchResults.length > 0
                        leftPadding: 16
                        verticalAlignment: Text.AlignVCenter
                        text: "APPLICATIONS"
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: horizonTheme.muted
                    }

                    Repeater {
                        model: homePage.homeSearchResults

                        delegate: Rectangle {
                            required property var modelData
                            width: homeSearchPopup.width
                            height: 58
                            color: appResultMouse.containsMouse
                                ? horizonTheme.surfaceHover
                                : horizonTheme.surface

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 14

                                Label {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "▦"
                                    font.pixelSize: 23
                                    color: horizonTheme.accent
                                }

                                Column {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 55
                                    spacing: 2

                                    Label {
                                        width: parent.width
                                        text: modelData.name
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        width: parent.width
                                        text: (modelData.description
                                            || modelData.generic_name
                                            || "Open application").split("\n")[0]
                                        maximumLineCount: 1
                                        font.pixelSize: 12
                                        color: horizonTheme.muted
                                        elide: Text.ElideRight
                                    }
                                }
                            }

                            MouseArea {
                                id: appResultMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function(mouse) {
                                    if (mouse.button === Qt.RightButton)
                                        sharedAppMenu.openFor(modelData, appResultMouse, mouse.x, mouse.y)
                                    else
                                        homePage.launchHomeApplication(modelData)
                                }
                            }
                        }
                    }

                    Label {
                        width: parent.width
                        height: 30
                        visible: homePage.homeFileSearchResults.length > 0
                            || homePage.homeSearchResults.length > 0
                        leftPadding: 16
                        verticalAlignment: Text.AlignVCenter
                        text: "FILES AND FOLDERS"
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: horizonTheme.muted
                    }

                    Repeater {
                        model: homePage.homeFileSearchResults

                        delegate: Rectangle {
                            required property var modelData
                            width: homeSearchPopup.width
                            height: 58
                            color: fileResultMouse.containsMouse
                                ? horizonTheme.surfaceHover
                                : horizonTheme.surface

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 14

                                Label {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: modelData.is_dir ? "▰" : "▤"
                                    font.pixelSize: 22
                                    color: horizonTheme.accent
                                }

                                Column {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 55
                                    spacing: 2

                                    Label {
                                        width: parent.width
                                        text: modelData.name
                                        font.pixelSize: 14
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        width: parent.width
                                        text: modelData.path
                                        font.pixelSize: 11
                                        color: horizonTheme.muted
                                        elide: Text.ElideMiddle
                                    }
                                }
                            }

                            MouseArea {
                                id: fileResultMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function(mouse) {
                                    if (mouse.button === Qt.RightButton)
                                        sharedFileMenu.openFor(modelData, fileResultMouse, mouse.x, mouse.y)
                                    else
                                        homePage.launchHomeFileResult(modelData)
                                }
                            }
                        }
                    }

                    // Shown in place of file results: "searching" while the
                    // search runs, then a friendly "nothing found" message.
                    Label {
                        width: parent.width
                        height: 58
                        leftPadding: 16
                        rightPadding: 16
                        visible: homePage.homeFileSearchResults.length === 0
                        text: homePage.homeFileSearchPending
                            ? "Searching files and folders..."
                            : homePage.homeSearchResults.length > 0
                            ? homePage.noFilesMessage()
                            : homePage.nothingFoundMessage()
                        elide: Text.ElideMiddle
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        font.pixelSize: 14
                        color: horizonTheme.muted
                    }

                    Label {
                        width: parent.width
                        height: 30
                        visible: homePage.homeHelpResults.length > 0
                        leftPadding: 16
                        verticalAlignment: Text.AlignVCenter
                        text: "HELP"
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        color: horizonTheme.muted
                    }

                    Repeater {
                        model: homePage.homeHelpResults

                        delegate: Rectangle {
                            required property var modelData
                            width: homeSearchPopup.width
                            height: 58
                            color: helpResultMouse.containsMouse
                                ? horizonTheme.surfaceHover
                                : horizonTheme.surface

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 14

                                Label {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: "?"
                                    font.pixelSize: 22
                                    font.weight: Font.DemiBold
                                    color: horizonTheme.accent
                                }

                                Column {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - 55
                                    spacing: 2

                                    Label {
                                        width: parent.width
                                        text: modelData.title
                                        font.pixelSize: 14
                                        font.weight: Font.DemiBold
                                        color: horizonTheme.textStrong
                                        elide: Text.ElideRight
                                    }

                                    Label {
                                        width: parent.width
                                        text: modelData.summary
                                        font.pixelSize: 11
                                        color: horizonTheme.muted
                                        elide: Text.ElideRight
                                    }
                                }
                            }

                            MouseArea {
                                id: helpResultMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: homePage.openHelpTopic(modelData.title)
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: destinationComponent

        Page {
            id: destinationPage

            property string destinationName: ""
            property string destinationDetail: ""

            background: Rectangle {
                color: horizonTheme.pageBackground
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 48
                spacing: 28

                Button {
                    objectName: "homeButton"
                    text: "←  Home"
                    font.pixelSize: 16
                    onClicked: Navigation.goHome(stack)
                }

                Label {
                    text: destinationPage.destinationName
                    font.pixelSize: 34
                    font.weight: Font.DemiBold
                    color: horizonTheme.textStrong
                }

                Label {
                    text: destinationPage.destinationDetail
                    font.pixelSize: 16
                    color: horizonTheme.muted
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: 18
                    color: horizonTheme.surface
                    border.color: horizonTheme.border

                    Column {
                        anchors.centerIn: parent
                        spacing: 12

                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: "Welcome to " + destinationPage.destinationName
                            font.pixelSize: 23
                            font.weight: Font.DemiBold
                            color: horizonTheme.textStrong
                        }

                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: "Your new space is ready to be built."
                            font.pixelSize: 15
                            color: horizonTheme.muted
                        }
                    }
                }
            }
        }
    }
}
