# SPDX-License-Identifier: GPL-3.0-or-later
"""The app icon provider never returns None (Qt printed "expected QImage,
got NoneType" and "Failed to get image from provider"): not for an old
address after the app list reloads, not for an unknown address, and not
when the theme has no generic icon either.

Icons need a GUI application of their own, so the checks run in a new process.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

CHECK = r"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPixmap
app = QGuiApplication([])
from horizon.application_icons import ApplicationIconProvider

def icon(color):
    pixmap = QPixmap(128, 128); pixmap.fill(QColor(color)); return QIcon(pixmap)

THEME = {"red-app": icon("red"), "blue-app": icon("blue"), "application-x-executable": icon("green")}
def theme(name):
    return THEME.get(name, QIcon())

def ask(provider, image_id, width=48, height=48):
    size = QSize()
    image = provider.requestImage(image_id, size, QSize(width, height))
    assert isinstance(image, QImage), (image_id, image)
    assert not image.isNull(), image_id
    assert (size.width(), size.height()) == (image.width(), image.height())
    return image

def colour(image):
    return image.pixelColor(image.width() // 2, image.height() // 2).name()

first = [{"name": "Red", "icon": "red-app"}, {"name": "Nothing", "icon": ""},
         {"name": "Missing", "icon": "not-in-theme"}]
provider = ApplicationIconProvider(first, icon_for_name=theme)
red_url = first[0]["icon_url"]
assert red_url.startswith("image://appicons/"), red_url
# No icon, or one the theme doesn't have: no address at all (QML shows its symbol).
assert first[1]["icon_url"] == "" and first[2]["icon_url"] == "", first
assert colour(ask(provider, red_url[len("image://appicons/"):])) == "#ff0000"

# The list reloads (after an install): new addresses...
second = [{"name": "Blue", "icon": "blue-app"}]
provider.set_applications(second)
blue_id = second[0]["icon_url"][len("image://appicons/"):]
assert second[0]["icon_url"] != red_url
assert colour(ask(provider, blue_id)) == "#0000ff"
# ...and the old list's addresses, still asked for while QML switches, still answer correctly.
stale = red_url[len("image://appicons/"):]
assert colour(ask(provider, stale)) == "#ff0000"

# Two reloads later the old address is unknown: the generic app icon, never None.
provider.set_applications([{"name": "Blue", "icon": "blue-app"}])
provider.set_applications([{"name": "Blue", "icon": "blue-app"}])
assert colour(ask(provider, stale)) == "#008000"
assert colour(ask(provider, "99/53")) == "#008000"
assert colour(ask(provider, "rubbish")) == "#008000"
# No size asked for: the default size.
image = ask(provider, "99/53", 0, 0)
assert image.width() == 64 and image.height() == 64, image.size()

# No generic icon in the theme either: a transparent image of the asked size.
bare = ApplicationIconProvider([], icon_for_name=lambda name: QIcon())
image = ask(bare, "2/53", 40, 30)
assert (image.width(), image.height()) == (40, 30)
assert image.pixelColor(5, 5).alpha() == 0
print("ICONS OK")
"""


def test_icon_provider_never_returns_none():
    pytest.importorskip("PySide6.QtQuick")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run([sys.executable, "-c", CHECK], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=60)
    assert "ICONS OK" in result.stdout, result.stdout[-2000:] + result.stderr[-2000:]
    assert "NoneType" not in result.stderr, result.stderr[-2000:]


def test_page_shows_its_symbol_when_there_is_no_icon():
    page = (ROOT / "qml" / "ApplicationsPage.qml").read_text()
    assert "applicationIcon.status === Image.Null" in page
