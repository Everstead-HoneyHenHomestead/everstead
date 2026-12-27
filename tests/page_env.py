# SPDX-License-Identifier: GPL-3.0-or-later
"""The environment for tests that run the real Everstead window (main.py).

Every page test gets its own data, state and cache folders, so the real
window never reads or writes the user's own Everstead files (history, vault,
Health state such as drive_health.json). Found Dec 11: the Error explainer
page test opened Health, whose real checks saved their state into
~/.local/state/everstead.
"""

from __future__ import annotations

import os
from pathlib import Path


def page_env(where, **extra) -> dict:
    """os.environ for an off-screen Everstead window with private XDG folders.
    ``where`` is pytest's tmp_path_factory, or a test's own tmp_path."""
    if hasattr(where, "mktemp"):
        base = where.mktemp("xdg")
    else:
        base = Path(where) / "xdg"
        base.mkdir(exist_ok=True)
    folders = {}
    # All four, so the Everstead -> Everstead move at start-up (horizon/migration.py)
    # and the start-up entry only ever see these private folders.
    for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        path = base / name.lower()
        path.mkdir(exist_ok=True)
        folders[name] = str(path)
    # Never the real keyring.
    folders["HORIZON_NO_KEYRING"] = "1"
    # Never this PC's real desktop wallpaper (Settings -> Appearance -> Background).
    folders["HORIZON_NO_DESKTOP_WALLPAPER"] = "1"
    # Its own single-instance name: never talks to a real running Everstead.
    import uuid
    folders["HORIZON_INSTANCE_NAME"] = "horizon-test-" + uuid.uuid4().hex
    # No plain-language model (0.6.26) unless a test asks for it: tests/test_closest_window.py.
    folders["HORIZON_CLOSEST_MODEL_DIR"] = str(base / "no-closest-model")
    folders.update(extra)
    return dict(os.environ, QT_QPA_PLATFORM="offscreen", **folders)


def welcome_already_done(windowed: bool = True) -> None:
    """For drivers of the real window: Everstead is already in use, so the first-run
    welcome (which opens on top of Home) doesn't appear. Call after QSettings.setPath."""
    from PySide6.QtCore import QSettings

    from horizon import brand

    settings = QSettings(brand.SETTINGS_ORG, brand.SETTINGS_APP)
    settings.setValue("welcome/done", True)
    # An Everstead in use has made its Background choice: no one-time upgrade tip.
    settings.setValue("appearance/backgroundSource", "scenery")
    # Last left windowed, so the window opens at its usual 1200 x 800 (the first
    # run opens maximised: tests/test_window_state.py checks that).
    if windowed and settings.value("window/maximised") is None:
        settings.setValue("window/maximised", False)
    settings.sync()
