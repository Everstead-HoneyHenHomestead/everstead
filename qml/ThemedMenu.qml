// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls

// A right-click menu in Everstead's colours. Items are ThemedMenuItem.
Menu {
    id: menu

    // Fixed per menu (items wrap their second line to fit it).
    property int menuWidth: 250

    padding: 6
    implicitWidth: menuWidth

    background: Rectangle {
        implicitWidth: menu.menuWidth
        radius: 10
        color: horizonTheme.overlay
        border.color: horizonTheme.borderStrong
    }

    delegate: ThemedMenuItem {}
}
