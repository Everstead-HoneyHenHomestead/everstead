# SPDX-License-Identifier: GPL-3.0-or-later
"""The user's own name, for Home's greeting. Read locally from the system's user
database (the account's full name, which Settings -> Users and AccountsService
keep there on Ubuntu-family systems); never sent anywhere, never the login name.
"""

from __future__ import annotations

import os
import pwd
from typing import Optional


def first_name(full_name: Optional[str] = None) -> str:
    """The first word of the account's full name ("Alex J. Rivera" -> "Alex"),
    or "" when the account has none. ``full_name`` is the raw full-name field
    ("Alex,,,"); read from this account when not given."""
    if full_name is None:
        try:
            full_name = pwd.getpwuid(os.getuid()).pw_gecos
        except (KeyError, OSError):
            return ""
    name = (full_name or "").split(",")[0].strip()
    return name.split()[0] if name else ""
