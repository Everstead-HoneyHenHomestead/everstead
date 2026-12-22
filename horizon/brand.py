# SPDX-License-Identifier: GPL-3.0-or-later
"""The product's name and where its files live, in one place.

Horizon was renamed Everstead in 0.6.0 (Dec 19: a trademark conflict).
The Python package keeps its old name ``horizon`` for now; nothing a person
sees says Horizon any more, except where it explains the rename.

The user's own folders follow the XDG rules: config, data, state and cache.
Until the first run of Everstead has copied a Horizon folder across (see
``horizon/migration.py``), the old Horizon folder is used, so nothing is ever
lost or seen as empty halfway through.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional

NAME = "Everstead"
OLD_NAME = "Horizon"
APP_ID = "com.honeyhenhomestead.Everstead"
OLD_APP_ID = "com.honeyhenhomestead.Horizon"
COMMAND = "everstead"
OLD_COMMAND = "horizon"
PACKAGE = "everstead"
OLD_PACKAGE = "horizon"
WEBSITE = "https://honeyhenhomestead.com/everstead"
CONTACT = "support@honeyhenhomestead.com"

# QSettings(organisation, application): ~/.config/<org>/<app>.conf
SETTINGS_ORG = NAME
SETTINGS_APP = NAME
OLD_SETTINGS_ORG = "Project Horizon"
OLD_SETTINGS_APP = "Project Horizon"

DIR = "everstead"          # the folder name under ~/.config, ~/.local/share, ...
OLD_DIR = "horizon"

# System-wide (root-owned; changed only by the helper).
SYSTEM_CONFIG = "/etc/everstead"
SYSTEM_STATE = "/var/lib/everstead"
OLD_SYSTEM_CONFIG = "/etc/horizon"
OLD_SYSTEM_STATE = "/var/lib/horizon"
HELPER_PATH = "/usr/libexec/everstead/everstead-helper"
OLD_HELPER_PATH = "/usr/libexec/horizon/horizon-helper"
INSTALL_DIR = "/opt/everstead"

# XDG kind -> (variable, default under the home folder)
_XDG = {
    "config": ("XDG_CONFIG_HOME", ".config"),
    "data": ("XDG_DATA_HOME", ".local/share"),
    "state": ("XDG_STATE_HOME", ".local/state"),
    "cache": ("XDG_CACHE_HOME", ".cache"),
}


def xdg_base(kind: str, home: Optional[Path] = None,
             environ: Optional[Mapping[str, str]] = None) -> Path:
    """~/.config, ~/.local/share, ~/.local/state or ~/.cache (or the XDG variable).
    With an explicit ``home`` that isn't the real one, the variable is ignored."""
    variable, default = _XDG[kind]
    environ = os.environ if environ is None else environ
    real_home = Path.home()
    home = real_home if home is None else Path(home)
    value = environ.get(variable) if home == real_home else None
    return Path(value) if value else home / default


def new_dir(kind: str, home: Optional[Path] = None,
            environ: Optional[Mapping[str, str]] = None) -> Path:
    return xdg_base(kind, home, environ) / DIR


def old_dir(kind: str, home: Optional[Path] = None,
            environ: Optional[Mapping[str, str]] = None) -> Path:
    return xdg_base(kind, home, environ) / OLD_DIR


def app_dir(kind: str, home: Optional[Path] = None,
            environ: Optional[Mapping[str, str]] = None) -> Path:
    """Everstead's own folder of this kind. The old Horizon folder only while it
    hasn't been copied across yet (the new one appears in one step when it has)."""
    new = new_dir(kind, home, environ)
    old = old_dir(kind, home, environ)
    try:
        if not new.exists() and old.is_dir():
            return old
    except OSError:
        pass
    return new


def config_dir(home: Optional[Path] = None) -> Path:
    return app_dir("config", home)


def data_dir(home: Optional[Path] = None) -> Path:
    return app_dir("data", home)


def state_dir(home: Optional[Path] = None) -> Path:
    return app_dir("state", home)


def cache_dir(home: Optional[Path] = None) -> Path:
    return app_dir("cache", home)


def pick(base: Path) -> Path:
    """``base``/everstead, or ``base``/horizon while that hasn't been copied
    across yet. For code that works out its own base folder."""
    base = Path(base)
    new, old = base / DIR, base / OLD_DIR
    try:
        if not new.exists() and old.is_dir():
            return old
    except OSError:
        pass
    return new
