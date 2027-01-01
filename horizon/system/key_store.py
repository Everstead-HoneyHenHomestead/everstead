# SPDX-License-Identifier: GPL-3.0-or-later
"""Keys Everstead kept in the desktop keyring (Secret Service: GNOME Keyring, KWallet)
under Horizon's name, before the rename: copied to Everstead's name, then removed
from Settings → Old Horizon files. Blocking calls: run them off the GUI thread. The
keyring may show its own unlock prompt."""

from __future__ import annotations

APPLICATION = "everstead"
OLD_APPLICATION = "horizon"          # keys saved before the rename (Horizon 0.5.x)
SERVICE = "online-ai"

NO_KEYRING = "This computer's keyring isn't available, so Everstead couldn't use it."


class KeyringError(RuntimeError):
    """Plain-language reason the keyring couldn't be used."""


class SecretServiceStore:
    """The real keyring, through the secretstorage library."""

    def _collection(self, create: bool = False):
        """The default keyring, unlocked. Only saving a key may create one (create=True)."""
        try:
            import secretstorage
            connection = secretstorage.dbus_init()
            if create:
                collection = secretstorage.get_default_collection(connection)
            else:
                collection = self._existing_collection()
                if collection is None:
                    raise KeyringError(NO_KEYRING)
            if collection.is_locked():
                collection.unlock()
            if collection.is_locked():
                raise KeyringError("The keyring is locked, so the key couldn't be used.")
            return collection
        except KeyringError:
            raise
        except Exception:
            raise KeyringError(NO_KEYRING) from None

    @staticmethod
    def _attributes(provider: str, application: str = APPLICATION) -> dict:
        return {"application": application, "service": SERVICE, "provider": provider}

    def copy_old_keys(self) -> str:
        """Copy Horizon's keys to Everstead's name (the old ones stay until "Remove old
        Everstead files"). Never asks to unlock the keyring at start-up: if it's locked,
        returns "later" and tries again next time. Returns "copied", "later" or ""."""
        try:
            collection = self._existing_collection()
            if collection is None:
                return ""
            old = list(collection.search_items({"application": OLD_APPLICATION, "service": SERVICE}))
            if not old:
                return ""
            if collection.is_locked():
                return "later"
            for item in old:
                provider = item.get_attributes().get("provider", "")
                if not provider or list(collection.search_items(self._attributes(provider))):
                    continue
                label = item.get_label().replace("Everstead:", "Everstead:", 1)
                collection.create_item(label, self._attributes(provider), item.get_secret(), replace=True)
            return "copied"
        except Exception:
            return "later"

    @staticmethod
    def _existing_collection():
        """The default keyring if there is one, else None. Never creates a keyring
        and never asks to unlock one (0.6.49: a fresh PC with no keyring got the
        system's "create a new keyring" window at every start)."""
        import secretstorage
        from secretstorage.exceptions import ItemNotFoundException
        connection = secretstorage.dbus_init()
        try:
            return secretstorage.Collection(connection)
        except ItemNotFoundException:
            return None

    def remove_old_keys(self) -> None:
        try:
            if self._existing_collection() is None:
                return          # no keyring, so no old keys in it
        except Exception:
            raise KeyringError(NO_KEYRING) from None
        collection = self._collection()
        for item in list(collection.search_items({"application": OLD_APPLICATION, "service": SERVICE})):
            item.delete()

class MemoryStore:
    """A pretend keyring for tests (never the real one)."""

    def __init__(self, available: bool = True) -> None:
        self.keys: dict[str, str] = {}
        self.available = available

    def _check(self) -> None:
        if not self.available:
            raise KeyringError(NO_KEYRING)

    # Keys saved under Horizon's name, before the rename.
    old_keys: dict

    def copy_old_keys(self) -> str:
        old = getattr(self, "old_keys", {})
        if not old:
            return ""
        if not self.available:
            return "later"
        for provider, key in old.items():
            self.keys.setdefault(provider, key)
        return "copied"

    def remove_old_keys(self) -> None:
        self._check()
        self.old_keys = {}
