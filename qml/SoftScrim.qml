// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

// A soft, feathered glow of the theme's colour behind Home's title and
// greeting (Dec 26): it keeps them readable over a clear wallpaper
// without dimming the rest of the picture. Drawn on a Canvas, so it looks the
// same with or without graphics acceleration. Nothing at strength 0.
Canvas {
    id: scrim

    property color color: horizonTheme.background
    property real strength: horizonTheme.textScrim

    visible: strength > 0
    renderTarget: Canvas.Image

    onColorChanged: requestPaint()
    onStrengthChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        if (width <= 0 || height <= 0 || strength <= 0)
            return
        // A circle's gradient, stretched into an ellipse that fills the item.
        ctx.save()
        ctx.translate(width / 2, height / 2)
        ctx.scale(width / 2, height / 2)
        var glow = ctx.createRadialGradient(0, 0, 0, 0, 0, 1)
        function at(alpha) { return Qt.rgba(color.r, color.g, color.b, alpha) }
        glow.addColorStop(0, at(strength))
        glow.addColorStop(0.55, at(strength * 0.85))
        glow.addColorStop(0.8, at(strength * 0.35))
        glow.addColorStop(1, at(0))
        ctx.fillStyle = glow
        ctx.fillRect(-1, -1, 2, 2)
        ctx.restore()
    }
}
