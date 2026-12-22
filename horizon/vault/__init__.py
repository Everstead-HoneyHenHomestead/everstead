# SPDX-License-Identifier: GPL-3.0-or-later
"""The password vault (docs/design/VAULT.md).

A standard KeePass KDBX 4 file locked with an 8-word Recovery Key; the everyday
password unlocks that key on this PC through ``unlock.bin``. Only well-known
libraries do the cryptography: pykeepass, argon2-cffi and cryptography.
"""
