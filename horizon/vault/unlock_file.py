# SPDX-License-Identifier: GPL-3.0-or-later
"""unlock.bin: the Recovery Key, sealed with the everyday password.

How it works (no home-made cryptography; only argon2-cffi and cryptography):

- A 32-byte key is derived from the everyday password with **Argon2id**
  (argon2-cffi), using a random 16-byte salt and the cost settings below.
- The Recovery Key is sealed with **AES-256-GCM** (cryptography's AESGCM) and a
  random 12-byte nonce. Everything else in the file (format, version, costs,
  salt, the "kit confirmed" flag) is authenticated as associated data, so
  changing any of it makes the file refuse to open.
- The file is small JSON, written owner-only (0600) into an owner-only
  folder (0700): first to a new temporary file, then renamed into place.

The everyday password itself is never stored. A wrong password is slowed
down by Argon2id; AES-GCM then reports that the seal doesn't match.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

FORMAT = "horizon-vault-unlock"
VERSION = 1
CIPHER = "aes-256-gcm"
KDF = "argon2id"
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
MAX_FILE_BYTES = 16_384


@dataclass(frozen=True)
class Cost:
    """Argon2id cost settings for the everyday password."""

    time_cost: int = 4
    memory_kib: int = 262_144          # 256 MiB
    parallelism: int = 4


DEFAULT_COST = Cost()
# Refuse files asking for silly amounts of work (a damaged or hostile file).
MAX_COST = Cost(time_cost=64, memory_kib=4_194_304, parallelism=64)
MIN_COST = Cost(time_cost=1, memory_kib=8, parallelism=1)


class UnlockFileError(Exception):
    """The unlock file is missing, damaged or not Everstead's."""


class WrongPassword(Exception):
    """The everyday password doesn't open the unlock file."""


@dataclass(frozen=True)
class Sealed:
    """What an opened unlock file held."""

    recovery_key: str
    kit_confirmed: bool


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: object, size: int | None = None) -> bytes:
    if not isinstance(text, str):
        raise UnlockFileError("damaged")
    try:
        data = base64.b64decode(text, validate=True)
    except ValueError as error:
        raise UnlockFileError("damaged") from error
    if size is not None and len(data) != size:
        raise UnlockFileError("damaged")
    return data


def _derive(password: str, salt: bytes, cost: Cost) -> bytearray:
    return bytearray(hash_secret_raw(password.encode("utf-8"), salt, cost.time_cost,
                                     cost.memory_kib, cost.parallelism, KEY_BYTES, Type.ID))


def _wipe(data: bytearray) -> None:
    for i in range(len(data)):
        data[i] = 0


def _header_bytes(header: dict) -> bytes:
    """The authenticated part, in one fixed order."""
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


class Wrapping:
    """The key made from the everyday password, kept (wipeable) only while the
    Recovery Kit still needs confirming, so the file can be updated without
    keeping the password itself. Call ``wipe()`` as soon as it's done."""

    def __init__(self, salt: bytes, cost: Cost, key: bytearray) -> None:
        self.salt = salt
        self.cost = cost
        self.key = key

    @classmethod
    def from_password(cls, password: str, cost: Cost = DEFAULT_COST,
                      salt: bytes | None = None) -> "Wrapping":
        if not password:
            raise ValueError("an everyday password is needed")
        salt = secrets.token_bytes(SALT_BYTES) if salt is None else salt
        return cls(salt, cost, _derive(password, salt, cost))

    def wipe(self) -> None:
        _wipe(self.key)

    def seal(self, recovery_key: str, kit_confirmed: bool) -> bytes:
        """New unlock-file bytes (a fresh random nonce every time)."""
        if not any(self.key):
            raise ValueError("this wrapping key was wiped")
        nonce = secrets.token_bytes(NONCE_BYTES)
        header = {
            "format": FORMAT, "version": VERSION, "kdf": KDF, "cipher": CIPHER,
            "time_cost": self.cost.time_cost, "memory_kib": self.cost.memory_kib,
            "parallelism": self.cost.parallelism, "salt": _b64(self.salt), "nonce": _b64(nonce),
            "kit_confirmed": bool(kit_confirmed),
        }
        sealed = AESGCM(bytes(self.key)).encrypt(nonce, recovery_key.encode("utf-8"),
                                                  _header_bytes(header))
        return json.dumps(dict(header, sealed=_b64(sealed)), indent=1).encode("utf-8")


def seal(recovery_key: str, password: str, kit_confirmed: bool,
         cost: Cost = DEFAULT_COST) -> bytes:
    """The bytes of a new unlock file holding ``recovery_key`` (fresh salt)."""
    wrapping = Wrapping.from_password(password, cost)
    try:
        return wrapping.seal(recovery_key, kit_confirmed)
    finally:
        wrapping.wipe()


def _read_header(data: bytes) -> tuple[dict, bytes, Cost]:
    if len(data) > MAX_FILE_BYTES:
        raise UnlockFileError("too big")
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise UnlockFileError("damaged") from error
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise UnlockFileError("not an unlock file")
    if document.get("version") != VERSION or document.get("kdf") != KDF \
            or document.get("cipher") != CIPHER:
        raise UnlockFileError("made by a newer Everstead")
    sealed = _unb64(document.pop("sealed", None))
    try:
        cost = Cost(int(document["time_cost"]), int(document["memory_kib"]),
                    int(document["parallelism"]))
    except (KeyError, TypeError, ValueError) as error:
        raise UnlockFileError("damaged") from error
    for field in ("time_cost", "memory_kib", "parallelism"):
        if not getattr(MIN_COST, field) <= getattr(cost, field) <= getattr(MAX_COST, field):
            raise UnlockFileError("damaged")
    if not isinstance(document.get("kit_confirmed"), bool):
        raise UnlockFileError("damaged")
    _unb64(document.get("salt"), SALT_BYTES)
    _unb64(document.get("nonce"), NONCE_BYTES)
    return document, sealed, cost


def open_sealed(data: bytes, password: str, keep_wrapping: bool = False):
    """Open unlock-file bytes with the everyday password.

    Returns a ``Sealed``; with ``keep_wrapping`` a ``(Sealed, Wrapping)`` pair
    (the caller must wipe the wrapping)."""
    header, sealed, cost = _read_header(data)
    if not password:
        raise WrongPassword()
    wrapping = Wrapping.from_password(password, cost, _unb64(header["salt"]))
    try:
        plain = AESGCM(bytes(wrapping.key)).decrypt(_unb64(header["nonce"]), sealed,
                                                    _header_bytes(header))
    except InvalidTag as error:
        wrapping.wipe()
        raise WrongPassword() from error
    result = Sealed(plain.decode("utf-8"), header["kit_confirmed"])
    if keep_wrapping:
        return result, wrapping
    wrapping.wipe()
    return result


def kit_confirmed(data: bytes) -> bool:
    """Whether the file says the kit was confirmed (unauthenticated peek, for
    reminders only; opening the file checks it properly)."""
    return _read_header(data)[0]["kit_confirmed"]


def write_private(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` owner-only: a new 0600 temporary file in the
    same folder, flushed to disk, then renamed over ``path``."""
    path = Path(path)
    make_private_folder(path.parent)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    _sync_folder(path.parent)


def make_private_folder(folder: Path) -> None:
    """Create ``folder`` (and parents) and make it owner-only (0700)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.is_symlink():
        raise UnlockFileError("the vault folder is a link")
    os.chmod(folder, 0o700)


def read(path: Path) -> bytes:
    """The unlock file's bytes (refuses links and oversized files)."""
    path = Path(path)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise UnlockFileError("can't be read") from error
    with os.fdopen(descriptor, "rb") as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise UnlockFileError("too big")
    return data


def _sync_folder(folder: Path) -> None:
    try:
        descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)
