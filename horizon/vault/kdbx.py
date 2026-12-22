# SPDX-License-Identifier: GPL-3.0-or-later
"""The vault file: a standard KeePass KDBX 4 database, through pykeepass.

Everstead never invents its own format: the vault opens in KeePassXC, KeePassDX
or Strongbox with the Recovery Key as the master password. New vaults use
**Argon2id** (pykeepass's blank database uses Argon2d, so the key-derivation
header is switched before the first save) and AES-256 for the contents.

Saving always goes to memory first and is checked by opening it again with
the same key before the file on disk is replaced, so a failed save never
leaves a vault that won't open.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from pykeepass import PyKeePass
from pykeepass.exceptions import CredentialsError, HeaderChecksumError, PayloadChecksumError
from pykeepass.kdbx_parsing import kdf_uuids
from pykeepass.pykeepass import BLANK_DATABASE_LOCATION, BLANK_DATABASE_PASSWORD

from . import unlock_file

DATABASE_NAME = "Everstead vault"
# KDBX file signature, then minor and major version (little-endian).
SIGNATURE = bytes.fromhex("03d9a29a67fb4bb5")
MAX_VAULT_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class KdfCost:
    """Argon2id settings stored in the vault's header. Light enough that phone
    KeePass apps open it quickly; the 8-word key (about 103 bits) is what
    makes it strong."""

    iterations: int = 10
    memory_bytes: int = 64 * 1024 * 1024     # 64 MiB
    parallelism: int = 2


DEFAULT_KDF = KdfCost()


class WrongKey(Exception):
    """The Recovery Key doesn't open this vault."""


class BadKeyFile(Exception):
    """The key file given isn't one KeePass can use (a damaged key file)."""


class VaultFileError(Exception):
    """The vault file is missing, damaged or not a KDBX 4 file."""


def looks_like_kdbx(data: bytes) -> bool:
    """True for any KeePass 2 file Everstead can read (KDBX 3.1 or 4)."""
    return len(data) >= 12 and data[:8] == SIGNATURE and int.from_bytes(data[10:12], "little") in (3, 4)


def looks_like_kdbx4(data: bytes) -> bool:
    """True if ``data`` starts with a KDBX header of major version 4."""
    return len(data) >= 12 and data[:8] == SIGNATURE and int.from_bytes(data[10:12], "little") == 4


def _to_bytes(database: PyKeePass) -> bytes:
    stream = io.BytesIO()
    database.save(filename=stream)
    return stream.getvalue()


def _set_argon2id(database: PyKeePass, cost: KdfCost) -> None:
    params = database.kdbx.header.value.dynamic_header.kdf_parameters.data.dict
    params["$UUID"].value = kdf_uuids["argon2id"]
    params["I"].value = cost.iterations
    params["M"].value = cost.memory_bytes
    params["P"].value = cost.parallelism


def open_bytes(data: bytes, key: str) -> PyKeePass:
    """Open vault bytes with the Recovery Key (``maple-river-…``)."""
    if not looks_like_kdbx4(data):
        raise VaultFileError("not a KDBX 4 file")
    try:
        return PyKeePass(io.BytesIO(data), password=key)
    except CredentialsError as error:
        raise WrongKey() from error
    except (HeaderChecksumError, PayloadChecksumError) as error:
        raise VaultFileError("damaged") from error
    except Exception as error:  # pykeepass raises construct errors for damaged files
        raise VaultFileError("damaged") from error


def read(path: Path) -> bytes:
    """The vault file's bytes."""
    path = Path(path)
    if path.is_symlink():
        raise VaultFileError("the vault is a link")
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as error:
        raise VaultFileError("can't be read") from error
    if len(data) > MAX_VAULT_BYTES:
        raise VaultFileError("too big")
    return data


def new_vault_bytes(key: str, cost: KdfCost = DEFAULT_KDF) -> bytes:
    """A new, empty KDBX 4 vault (Argon2id, AES-256) locked with ``key``."""
    database = PyKeePass(BLANK_DATABASE_LOCATION, BLANK_DATABASE_PASSWORD)
    database.password = key
    database.database_name = DATABASE_NAME
    database.root_group.name = DATABASE_NAME
    _set_argon2id(database, cost)
    data = _to_bytes(database)
    open_bytes(data, key)            # check it opens before anyone relies on it
    return data


def rekey_bytes(data: bytes, old_key: str, new_key: str) -> bytes:
    """The same vault, now locked with ``new_key`` (checked to open with it)."""
    database = open_bytes(data, old_key)
    database.password = new_key
    result = _to_bytes(database)
    open_bytes(result, new_key)
    return result


def checked_bytes(database: PyKeePass) -> bytes:
    """The open vault as bytes, checked to open again with its own key."""
    data = _to_bytes(database)
    open_bytes(data, database.password)
    return data


def digest(data: bytes) -> str:
    """A fingerprint of the (encrypted) vault file, to notice changes made by
    another app such as KeePassXC. It says nothing about what's inside."""
    return hashlib.sha256(data).hexdigest()


def save(path: Path, data: bytes) -> None:
    """Replace the vault file with ``data`` (owner-only, written then renamed)."""
    if not looks_like_kdbx4(data):
        raise VaultFileError("refusing to save something that isn't a vault")
    unlock_file.write_private(Path(path), data)


def logins(database: PyKeePass) -> list[dict]:
    """A plain list of the logins (no passwords), sorted by title."""
    recycle = database.recyclebin_group
    found = []
    for entry in database.entries:
        group = entry.group
        if recycle is not None and _inside(group, recycle):
            continue
        if group is not None and group.name == PRIVATE_FOLDERS_GROUP \
                and group.parentgroup is not None and group.parentgroup.uuid == database.root_group.uuid:
            continue      # folder passwords: Everstead's own, not logins
        path = [part for part in (group.path or []) if part] if group is not None else []
        found.append({
            "id": entry.uuid.hex,
            "title": entry.title or "(no name)",
            "username": entry.username or "",
            "url": entry.url or "",
            "folder": " › ".join(path),
        })
    found.sort(key=lambda item: (item["title"].lower(), item["username"].lower()))
    return found


# Everstead's own group of folder passwords, at the top of the vault. Never shown as logins.
PRIVATE_FOLDERS_GROUP = "Private Folders (Everstead)"


def browser_connections(database: PyKeePass) -> list[str]:
    """Names of the browser connections KeePassXC saved in this vault after
    "Connect" in KeePassXC-Browser (only the names; their keys aren't read)."""
    names = []
    for key in database.tree.findall("Meta/CustomData/Item/Key"):
        text = key.text or ""
        if text.startswith("KPXC_BROWSER_"):
            names.append(text[len("KPXC_BROWSER_"):])
    return sorted(names)


def _inside(group, ancestor) -> bool:
    while group is not None:
        if group.uuid == ancestor.uuid:
            return True
        group = group.parentgroup
    return False


def kdf_name(database: PyKeePass) -> str:
    """The key-derivation function in the header (e.g. "argon2id")."""
    return database.kdf_algorithm


# ----------------------------------------------------------------------
# Logins: add, edit, delete (step V2)
# ----------------------------------------------------------------------

MAX_FIELD = 20_000      # characters; far more than any real login needs


class LoginMissing(Exception):
    """No login with that id (deleted, perhaps in another app)."""


def _uuid(login_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(hex=str(login_id))
    except ValueError as error:
        raise LoginMissing() from error


def _entry(database: PyKeePass, login_id: str, in_recycle_bin: bool = False):
    entry = database.find_entries(uuid=_uuid(login_id), first=True)
    if entry is None:
        raise LoginMissing()
    recycle = database.recyclebin_group
    binned = recycle is not None and _inside(entry.group, recycle)
    if binned != in_recycle_bin:
        raise LoginMissing()
    return entry


def _clean(fields: dict) -> dict:
    cleaned = {}
    for name in ("title", "username", "password", "url", "notes"):
        value = str(fields.get(name) or "")
        if name != "password" and name != "notes":
            value = value.strip()
        cleaned[name] = value[:MAX_FIELD]
    return cleaned


def login_details(database: PyKeePass, login_id: str) -> dict:
    """One login's name, username, website and notes (not the password)."""
    entry = _entry(database, login_id)
    return {"id": entry.uuid.hex, "title": entry.title or "", "username": entry.username or "",
            "url": entry.url or "", "notes": entry.notes or ""}


def login_password(database: PyKeePass, login_id: str) -> str:
    """One login's password, with KeePass field references filled in."""
    entry = _entry(database, login_id)
    value = entry.deref("password")
    return value if isinstance(value, str) else (entry.password or "")


def add_login(database: PyKeePass, fields: dict) -> str:
    """Add a login to the vault's top folder. Returns its id."""
    values = _clean(fields)
    entry = database.add_entry(database.root_group, values["title"], values["username"],
                               values["password"], url=values["url"] or None,
                               notes=values["notes"] or None, force_creation=True)
    return entry.uuid.hex


def update_login(database: PyKeePass, login_id: str, fields: dict) -> bool:
    """Change a login. The old version is kept in the login's history, as
    KeePass apps do. Returns False if nothing actually changed."""
    entry = _entry(database, login_id)
    values = _clean(fields)
    current = {"title": entry.title or "", "username": entry.username or "",
               "password": entry.password or "", "url": entry.url or "",
               "notes": entry.notes or ""}
    if current == values:
        return False
    entry.save_history()
    for name, value in values.items():
        setattr(entry, name, value)
    entry.touch(modify=True)
    return True


def delete_login(database: PyKeePass, login_id: str) -> str:
    """Move a login to the vault's Recycle Bin (KeePass's own, which KeePassXC
    shows too). Returns the id of the folder it was in, for Undo."""
    entry = _entry(database, login_id)
    folder = entry.group.uuid.hex if entry.group is not None else ""
    database.trash_entry(entry)
    return folder


def restore_login(database: PyKeePass, login_id: str, folder_id: str) -> None:
    """Undo a delete: move the login back out of the Recycle Bin."""
    entry = _entry(database, login_id, in_recycle_bin=True)
    folder = None
    if folder_id:
        try:
            folder = database.find_groups(uuid=uuid.UUID(hex=folder_id), first=True)
        except ValueError:
            folder = None
    recycle = database.recyclebin_group
    if folder is None or (recycle is not None and _inside(folder, recycle)):
        folder = database.root_group
    database.move_entry(entry, folder)


def search(found: list[dict], text: str) -> list[dict]:
    """The logins whose name, username, website or folder contain every word
    typed (case doesn't matter). Passwords and notes are never searched."""
    words = str(text or "").lower().split()
    if not words:
        return list(found)
    result = []
    for login in found:
        haystack = " ".join((login.get("title", ""), login.get("username", ""),
                             login.get("url", ""), login.get("folder", ""))).lower()
        if all(word in haystack for word in words):
            result.append(login)
    return result


# ----------------------------------------------------------------------
# Bringing in logins from another KeePass vault (Dec 11: copy them in)
# ----------------------------------------------------------------------

MAX_KEY_FILE_BYTES = 1024 * 1024


def open_other(data: bytes, password: str, key_file: bytes | None = None) -> PyKeePass:
    """Open someone's existing KeePass vault (KDBX 3.1 or 4) in memory, to
    read only. Nothing here can write to their file."""
    if not looks_like_kdbx(data):
        raise VaultFileError("not a KeePass file")
    try:
        return PyKeePass(io.BytesIO(data), password=password or None,
                         keyfile=io.BytesIO(key_file) if key_file else None)
    except CredentialsError as error:
        raise WrongKey() from error
    except AssertionError as error:     # pykeepass: the key file's own check failed
        raise BadKeyFile() from error
    except (HeaderChecksumError, PayloadChecksumError) as error:
        raise VaultFileError("damaged") from error
    except Exception as error:
        raise VaultFileError("damaged") from error


def _login_mark(entry) -> tuple:
    return (entry.title or "", entry.username or "", entry.password or "", entry.url or "")


def _copy_entry(source, folder, target: PyKeePass) -> None:
    entry = target.add_entry(folder, source.title or "", source.username or "",
                             source.password or "", url=source.url or None,
                             notes=source.notes or None, tags=source.tags or None,
                             otp=source.otp or None,
                             expiry_time=source.expiry_time if source.expires else None,
                             force_creation=True)
    if source.icon:
        entry.icon = source.icon
    for name, value in source.custom_properties.items():
        entry.set_custom_property(name, value or "",
                                  protect=source.is_custom_property_protected(name))
    for attachment in source.attachments:
        data = attachment.binary
        if isinstance(data, str):
            data = data.encode("utf-8")
        if data is None:
            continue
        entry.add_attachment(target.add_binary(data), attachment.filename or "attachment")


def _free_folder_name(target: PyKeePass, name: str) -> str:
    taken = {group.name for group in target.root_group.subgroups}
    candidate, number = name, 2
    while candidate in taken:
        candidate, number = f"{name} ({number})", number + 1
    return candidate


def copy_logins(source: PyKeePass, target: PyKeePass, folder_name: str) -> tuple[int, int, str]:
    """Copy every login (with its folders, notes, custom fields and
    attachments; not old versions or the Recycle Bin) from ``source`` into a
    new folder of ``target``. Logins already in ``target`` are skipped.
    Returns (copied, skipped, the new folder's id, or "" if nothing was new)."""
    target_bin = target.recyclebin_group
    existing = {_login_mark(entry) for entry in target.entries
                if target_bin is None or not _inside(entry.group, target_bin)}
    source_bin = source.recyclebin_group
    folder = target.add_group(target.root_group, _free_folder_name(target, folder_name))
    counts = [0, 0]

    def walk(group, into) -> None:
        for entry in group.entries:
            mark = _login_mark(entry)
            if mark in existing:
                counts[1] += 1
                continue
            _copy_entry(entry, into, target)
            existing.add(mark)
            counts[0] += 1
        for sub in group.subgroups:
            if source_bin is not None and sub.uuid == source_bin.uuid:
                continue
            new = target.add_group(into, sub.name or "Folder")
            walk(sub, new)
            if not new.entries and not new.subgroups:
                target.delete_group(new)

    walk(source.root_group, folder)
    if counts[0] == 0:
        target.delete_group(folder)
        return 0, counts[1], ""
    return counts[0], counts[1], folder.uuid.hex


def remove_folder(target: PyKeePass, folder_id: str) -> None:
    """Undo bringing logins in: their folder goes to the Recycle Bin."""
    try:
        group = target.find_groups(uuid=uuid.UUID(hex=folder_id), first=True)
    except ValueError:
        group = None
    if group is None:
        raise LoginMissing()
    target.trash_group(group)
