# SPDX-License-Identifier: GPL-3.0-or-later
"""Talk to UDisks2, the system's own drive service, over D-Bus.

Everstead never runs mount, umount or mkfs itself. It asks UDisks2, which
checks permissions with polkit (removable drives usually need no password;
internal drives may ask for one in the normal system window).

The D-Bus messages are sent with `busctl` (part of systemd, on every
Ubuntu-family system) because it returns UDisks2's nested replies as JSON;
PySide6's own D-Bus module can't read them. busctl is only ever given:

- an object path that came from UDisks2's own list of objects
  (`GetManagedObjects`) and looks like a UDisks2 path;
- one of a few allow-listed methods, with a fixed argument signature and
  only allow-listed options;
- an argument list, never a shell string, with "--" before the arguments so
  nothing typed by the user can be read as an option.

The two methods that erase a drive (Block.Format and
PartitionTable.CreatePartitionAndFormat) are guarded: `call()` refuses them.
Only `format_call()` runs them, and only with a single-use FormatPermit that
horizon/drive_format.py issues after every Format check has passed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

SERVICE = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
PREFIX = "org.freedesktop.UDisks2."

BLOCK = PREFIX + "Block"
DRIVE = PREFIX + "Drive"
FILESYSTEM = PREFIX + "Filesystem"
PARTITION = PREFIX + "Partition"
PARTITION_TABLE = PREFIX + "PartitionTable"
ENCRYPTED = PREFIX + "Encrypted"
SWAPSPACE = PREFIX + "Swapspace"
LOOP = PREFIX + "Loop"
MANAGER = PREFIX + "Manager"

MANAGER_PATH = ROOT + "/Manager"
ATA = PREFIX + "Drive.Ata"
NVME_CONTROLLER = PREFIX + "NVMe.Controller"


@dataclass(frozen=True)
class Method:
    """One allow-listed method.

    `args` are the D-Bus types of the arguments before the final options
    dictionary ("s" text, "t" a whole number, "a{sv}" an options
    dictionary). `options` are the only option names allowed in any of the
    method's dictionaries, with their D-Bus type.
    """

    args: tuple[str, ...] = ()
    options: dict[str, str] = field(default_factory=dict)
    guarded: bool = False           # erases data: only through format_call()
    with_options: bool = True       # ends with an a{sv} options dictionary

    @property
    def signature(self) -> str:
        return "".join(self.args) + ("a{sv}" if self.with_options else "")


# The only methods Everstead may call.
ALLOWED_CALLS: dict[tuple[str, str], Method] = {
    (FILESYSTEM, "Mount"): Method(options={"options": "s"}),
    (FILESYSTEM, "Unmount"): Method(),
    (FILESYSTEM, "SetLabel"): Method(args=("s",)),
    (DRIVE, "PowerOff"): Method(),
    (DRIVE, "Eject"): Method(),
    (ENCRYPTED, "Lock"): Method(),
    # Read-only: can this computer make this kind of file system?
    (MANAGER, "CanFormat"): Method(args=("s",), with_options=False),
    # Format (step D2). Guarded: see format_call().
    (BLOCK, "Format"): Method(args=("s",), guarded=True),
    (PARTITION_TABLE, "CreatePartitionAndFormat"): Method(
        args=("t", "t", "s", "s", "a{sv}", "s"),
        options={"label": "s", "take-ownership": "b"},
        guarded=True,
    ),
}

# Mount may only be asked for read-only (to look inside before formatting).
ALLOWED_OPTION_VALUES = {("options", "s"): {"ro"}}

# The partition table types Format may write.
TABLE_TYPES = frozenset({"dos", "gpt"})
# The file systems Format may create.
FILESYSTEM_TYPES = frozenset({"exfat", "vfat", "ext4"})

OBJECT_PATH = re.compile(r"^/org/freedesktop/UDisks2/(block_devices|drives)/[A-Za-z0-9_]+$")

LIST_TIMEOUT = 15
# Long enough for the user to type a password in the system's window.
CALL_TIMEOUT = 120
# Reading SMART data (answered from UDisks2's own cache).
SMART_TIMEOUT = 15
# Making a file system on a big, slow USB drive can take a while.
FORMAT_TIMEOUT = 900


class UDisksError(Exception):
    """UDisks2 refused or failed. `name` is its D-Bus error name, if any."""

    def __init__(self, message: str, name: str = ""):
        super().__init__(message)
        self.name = name


def _plain(value: Any, signature: str) -> Any:
    """busctl's {"type", "data"} values -> plain Python. Byte strings become text."""
    if signature == "ay":
        return bytes(value).rstrip(b"\0").decode("utf-8", "surrogateescape")
    if signature == "aay":
        return [_plain(item, "ay") for item in value]
    return value


def parse_managed_objects(text: str) -> dict[str, dict[str, dict[str, Any]]]:
    """busctl's JSON reply to GetManagedObjects -> {path: {interface: {property: value}}}."""
    reply = json.loads(text)
    data = reply["data"][0] if isinstance(reply, dict) else reply[0]
    objects: dict[str, dict[str, dict[str, Any]]] = {}
    for path, interfaces in data.items():
        objects[path] = {
            interface: {
                name: _plain(prop.get("data"), prop.get("type", ""))
                for name, prop in properties.items()
            }
            for interface, properties in interfaces.items()
        }
    return objects


@dataclass
class UDisksBus:
    """The real D-Bus connection. Tests replace `run`."""

    which: Callable[[str], str | None] = shutil.which
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run

    def _busctl(self) -> str:
        program = self.which("busctl")
        if not program:
            raise UDisksError("Everstead can't reach the drive service on this computer (busctl is missing).")
        return program

    def _call(self, argv: Sequence[str], timeout: int) -> str:
        try:
            result = self.run(list(argv), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise UDisksError("The drive didn't answer in time.")
        except OSError:
            raise UDisksError("Everstead can't reach the drive service on this computer.")
        if result.returncode != 0:
            raise error_from(result.stderr or "")
        return result.stdout

    def managed_objects(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Every drive, partition and file system UDisks2 knows about."""
        text = self._call(
            [self._busctl(), "--system", "--json=short", "--timeout=10", "call", "--",
             SERVICE, ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"],
            LIST_TIMEOUT,
        )
        try:
            return parse_managed_objects(text)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise UDisksError("The drive service gave an answer Everstead couldn't read.")

    def call(self, object_path: str, interface: str, method: str, *args: Any,
             options: dict[str, Any] | None = None) -> Any:
        """Call one allow-listed UDisks2 method.

        `args` are the method's own arguments before the options (SetLabel
        and CanFormat have one: text). `options` may only hold the method's
        allow-listed options. The methods that erase drives are refused here.
        """
        spec = ALLOWED_CALLS.get((interface, method))
        if spec is None or spec.guarded:
            raise UDisksError("Everstead doesn't allow that drive action.")
        return self._send(spec, object_path, interface, method, args, options, CALL_TIMEOUT)

    def read_smart(self, object_path: str, interface: str) -> Any:
        """Read a drive's SMART attributes (Drive.Ata or NVMe.Controller).

        Read-only: UDisks2 answers from the data it already collected, so the
        drive isn't woken or tested. Never asks for a password
        (--allow-interactive-authorization=no). Raises UDisksError.
        """
        if interface not in (ATA, NVME_CONTROLLER) or not (
                isinstance(object_path, str) and OBJECT_PATH.match(object_path)):
            raise UDisksError("That isn't a drive Everstead knows.")
        text = self._call(
            [self._busctl(), "--system", "--json=short", f"--timeout={SMART_TIMEOUT - 5}",
             "--allow-interactive-authorization=no", "call", "--",
             SERVICE, object_path, interface, "SmartGetAttributes", "a{sv}", "0"],
            SMART_TIMEOUT,
        )
        try:
            return json.loads(text).get("data", [None])[0]
        except (ValueError, AttributeError, IndexError, TypeError):
            raise UDisksError("The drive service gave an answer Everstead couldn't read.")

    def format_call(self, permit: "FormatPermit", object_path: str, interface: str,
                    method: str, *args: Any, options: dict[str, Any] | None = None) -> Any:
        """Run one of the two methods that erase a drive.

        Only with a FormatPermit for exactly this block device, issued by
        horizon/drive_format.py after every check passed. Each permit allows
        one Block.Format and then one CreatePartitionAndFormat, in that order.
        """
        spec = ALLOWED_CALLS.get((interface, method))
        if spec is None or not spec.guarded:
            raise UDisksError("Everstead doesn't allow that drive action.")
        if not isinstance(permit, FormatPermit) or not permit.allows(object_path, method):
            raise UDisksError("Everstead refused to format this drive: its safety checks didn't pass.")
        if method == "Format" and (len(args) != 1 or args[0] not in TABLE_TYPES):
            raise UDisksError("Everstead doesn't allow that drive action.")
        if method == "CreatePartitionAndFormat" and (len(args) != 6 or args[5] not in FILESYSTEM_TYPES):
            raise UDisksError("Everstead doesn't allow that drive action.")
        permit.use(method)
        return self._send(spec, object_path, interface, method, args, options, FORMAT_TIMEOUT)

    def _send(self, spec: Method, object_path: str, interface: str, method: str,
              args: Sequence[Any], options: dict[str, Any] | None, timeout: int) -> Any:
        path_ok = isinstance(object_path, str) and (
            OBJECT_PATH.match(object_path) if interface != MANAGER else object_path == MANAGER_PATH)
        if not path_ok:
            raise UDisksError("That isn't a drive Everstead knows.")
        if len(args) != len(spec.args):
            raise UDisksError("Everstead doesn't allow that drive action.")
        encoded: list[str] = []
        for kind, value in zip(spec.args, args):
            encoded += _encode(kind, value, spec)
        if spec.with_options:
            encoded += _encode("a{sv}", options or {}, spec)
        elif options:
            raise UDisksError("Everstead doesn't allow that drive action.")
        text = self._call(
            [self._busctl(), "--system", "--json=short", f"--timeout={timeout - 5}",
             "--allow-interactive-authorization=yes", "call", "--",
             SERVICE, object_path, interface, method, spec.signature, *encoded],
            timeout,
        )
        if not text.strip():
            return None
        try:
            return json.loads(text).get("data")
        except (ValueError, AttributeError):
            return None


def _encode(kind: str, value: Any, spec: Method) -> list[str]:
    """One argument in busctl's words. Refuses anything not allow-listed."""
    refused = UDisksError("Everstead doesn't allow that drive action.")
    if kind == "s":
        if not isinstance(value, str) or "\0" in value:
            raise refused
        return [value]
    if kind == "t":
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise refused
        return [str(value)]
    if kind == "a{sv}":
        if not isinstance(value, dict):
            raise refused
        out = [str(len(value))]
        for name, item in value.items():
            option_type = spec.options.get(name)
            if option_type is None:
                raise refused
            allowed_values = ALLOWED_OPTION_VALUES.get((name, option_type))
            if allowed_values is not None and item not in allowed_values:
                raise refused
            if option_type == "b":
                if not isinstance(item, bool):
                    raise refused
                out += [name, "b", "true" if item else "false"]
            else:
                out += [name, "s", *_encode("s", item, spec)]
        return out
    raise refused


class FormatPermit:
    """Leave to erase one block device, once. Made by horizon/drive_format.py
    only after every Format check passed; useless for any other device."""

    def __init__(self, block_path: str):
        self.block_path = block_path
        self.table_path = block_path    # the partition table lives on the same device
        self._next = "Format"

    def allows(self, object_path: str, method: str) -> bool:
        return (object_path == self.block_path and method == self._next)

    def use(self, method: str) -> None:
        self._next = "CreatePartitionAndFormat" if method == "Format" else ""


# busctl prints e.g. "Call failed: Error unmounting /dev/sdb1: target is busy".
# The D-Bus error name isn't printed, so the message text is read instead.
def error_from(stderr: str) -> UDisksError:
    text = stderr.strip().splitlines()[-1] if stderr.strip() else ""
    if text.startswith("Call failed: "):
        text = text[len("Call failed: "):]
    lower = text.lower()
    if "busy" in lower:
        name = "DeviceBusy"
    elif "not authorized" in lower or "authentication" in lower or "permission denied" in lower:
        name = "NotAuthorized"
    elif "dismissed" in lower or "cancel" in lower:
        name = "Cancelled"
    elif "not mounted" in lower:
        name = "NotMounted"
    elif "already mounted" in lower:
        name = "AlreadyMounted"
    elif any(word in lower for word in ("does not exist", "no such interface", "no such object", "unknown object")):
        name = "Gone"
    else:
        name = ""
    return UDisksError(text or "The drive service reported a problem.", name)
