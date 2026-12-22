# SPDX-License-Identifier: GPL-3.0-or-later
"""The password generator (docs/design/VAULT.md, step V2).

Random characters from Python's ``secrets``: letters, numbers and symbols,
without look-alikes (l, 1, I, O, 0) so a password can be read off a screen
and typed. 20 characters by default (Dec 11), 12 to 40 on request, and
"no symbols" for sites that refuse them. Every kind of character asked for
appears at least once, because many sites insist on it.
"""

from __future__ import annotations

import secrets

DEFAULT_LENGTH = 20
MIN_LENGTH = 12
MAX_LENGTH = 40

LOWER = "abcdefghijkmnopqrstuvwxyz"        # no l
UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"         # no I, O
DIGITS = "23456789"                        # no 0, 1
SYMBOLS = "!#$%&*+-=?@^_~"                 # none that break quoting or look alike


def generate(length: int = DEFAULT_LENGTH, symbols: bool = True) -> str:
    """A new random password of ``length`` characters (kept within 12–40)."""
    length = max(MIN_LENGTH, min(MAX_LENGTH, int(length)))
    kinds = [LOWER, UPPER, DIGITS] + ([SYMBOLS] if symbols else [])
    alphabet = "".join(kinds)
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(char in kind for char in password) for kind in kinds):
            return password
