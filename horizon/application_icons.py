# SPDX-License-Identifier: GPL-3.0-or-later
"""Provide Linux application icons to the Everstead QML interface."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage
from PySide6.QtQuick import QQuickImageProvider

DEFAULT_SIZE = 64
GENERIC_ICON = "application-x-executable"


class ApplicationIconProvider(QQuickImageProvider):
    """Resolve application icons and serve them as QML images.

    It never returns None (Qt would print a warning and show nothing): an
    address it doesn't know gets the generic application icon, or a
    transparent image if the theme has none."""

    def __init__(self, applications, icon_for_name=QIcon.fromTheme, icon_for_file=QIcon):
        super().__init__(QQuickImageProvider.Image)

        self._icon_for_name = icon_for_name
        self._icon_for_file = icon_for_file
        self.icons = {}
        self._previous = {}
        self._generation = 0
        self.set_applications(applications)

    def set_applications(self, applications):
        """Icons for a new list of installed apps. Each list gets new image
        addresses, so QML never shows an old, cached icon for another app.
        An app without an icon gets no address (QML shows its own symbol)."""
        self._generation += 1
        icons = {}

        for index, application in enumerate(applications):
            icon_name = (application.get("icon") or "").strip()

            if icon_name and Path(icon_name).is_absolute():
                icon = self._icon_for_file(icon_name)
            elif icon_name:
                icon = self._icon_for_name(icon_name)
            else:
                icon = QIcon()

            if icon.isNull():
                application["icon_url"] = ""
                continue

            key = "{}/{}".format(self._generation, index)
            icons[key] = icon
            application["icon_url"] = "image://appicons/{}".format(key)

        # The list on screen may still ask for the old addresses while QML
        # switches to the new list: keep answering them correctly once.
        self._previous = self.icons
        self.icons = icons

    def requestImage(self, image_id, size, requested_size):
        """Return the requested application icon (never None)."""
        width = requested_size.width()
        height = requested_size.height()
        if width <= 0 or height <= 0:
            width = height = DEFAULT_SIZE

        icon = self.icons.get(image_id) or self._previous.get(image_id)
        image = self._render(icon, width, height)
        if image is None:
            image = self._render(self._icon_for_name(GENERIC_ICON), width, height)
        if image is None:
            image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)

        size.setWidth(image.width())
        size.setHeight(image.height())
        return image

    @staticmethod
    def _render(icon, width, height):
        if icon is None or icon.isNull():
            return None
        image = icon.pixmap(QSize(width, height)).toImage()
        return None if image.isNull() else image
