// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

// Text that reads on any picture, light or dark, without a box: a soft halo in
// the opposite colour (white behind dark text in Light, black behind light text
// in Dark), like the Home title's tagline. Drawn on a Canvas, so it looks the
// same with or without graphics acceleration.
Canvas {
    id: shadowText

    property string text: ""
    property int pixelSize: 16
    property bool bold: false
    property color color: horizonTheme.isDark ? horizonTheme.text : horizonTheme.textStrong
    property color halo: horizonTheme.isDark ? Qt.rgba(0, 0, 0, 0.85) : Qt.rgba(1, 1, 1, 0.95)
    property real blur: 8
    // Drawn twice over a clear wallpaper, so the halo is stronger where the
    // veil behind Home does less (Settings -> Appearance -> Wallpaper clarity).
    property int passes: horizonTheme.textHaloPasses
    // An installed family (horizon/fonts.py): a Canvas keeps its last font when
    // given a name that isn't installed, e.g. XFCE's Cantarell on Zorin.
    readonly property string family: (typeof canvasFontFamily !== "undefined" && canvasFontFamily) ? canvasFontFamily : Qt.application.font.family
    readonly property int pad: Math.ceil(blur) + 2

    Accessible.role: Accessible.StaticText
    Accessible.name: text

    TextMetrics {
        id: metrics
        text: shadowText.text
        font.family: shadowText.family
        font.pixelSize: shadowText.pixelSize
        font.weight: shadowText.bold ? Font.DemiBold : Font.Normal
    }

    implicitWidth: Math.ceil(metrics.advanceWidth) + 2 * pad
    implicitHeight: Math.ceil(pixelSize * 1.3) + 2 * pad
    width: implicitWidth
    height: implicitHeight
    renderTarget: Canvas.Image

    onTextChanged: requestPaint()
    onColorChanged: requestPaint()
    onHaloChanged: requestPaint()
    onPassesChanged: requestPaint()
    onWidthChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        ctx.font = (bold ? "600 " : "") + pixelSize + "px '" + family + "'"
        ctx.fillStyle = color
        ctx.shadowColor = halo
        ctx.shadowBlur = blur
        for (var i = 0; i < Math.max(1, passes); i++)
            ctx.fillText(text, pad, pad + pixelSize)
    }
}
