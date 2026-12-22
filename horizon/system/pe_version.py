# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the version information inside a Windows program, without running it.

A Windows program (.exe) usually carries a "version resource": the product
name, the company and a description, as shown in Windows' Properties →
Details. Everstead reads it to recognise the program ("Notepad++, by Don Ho").

This is plain, bounded, read-only parsing of the file's bytes (the PE
format): the file is opened for reading only, never executed, never loaded
as a library, and every offset is checked before it's used. A damaged or
unusual file simply gives no information.

.msi installers are a different format (a compound document). Everstead
recognises them by their first bytes and their file name only.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

MZ = b"MZ"
PE_SIGNATURE = b"PE\0\0"
OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")   # .msi (compound document)

RT_VERSION = 16
RESOURCE_DIRECTORY = 2          # index of the resource table in the data directories
MAX_SECTIONS = 96
MAX_ENTRIES = 512               # entries looked at in one resource directory
MAX_VERSION_BYTES = 64 * 1024   # a version resource is a few KB
MAX_HEADER_OFFSET = 16 * 1024 * 1024

MACHINES = {0x14C: "32-bit", 0x8664: "64-bit", 0xAA64: "ARM 64-bit", 0x1C4: "ARM"}

# The version fields Everstead reads (Windows' own names).
FIELDS = ("ProductName", "CompanyName", "FileDescription", "OriginalFilename",
          "InternalName", "ProductVersion", "FileVersion")


@dataclass(frozen=True)
class ProgramInfo:
    """What the file says about itself. Empty fields mean "not given"."""

    kind: str = ""                     # "exe", "msi" or "" (not a Windows program file)
    machine: str = ""                  # "32-bit", "64-bit", ...
    strings: dict = field(default_factory=dict)   # FIELDS -> text

    def get(self, name: str) -> str:
        return str(self.strings.get(name, "") or "")

    @property
    def product(self) -> str:
        return self.get("ProductName") or self.get("FileDescription")

    @property
    def company(self) -> str:
        return self.get("CompanyName")

    @property
    def version(self) -> str:
        return self.get("ProductVersion") or self.get("FileVersion")


class _Bad(Exception):
    """The file isn't laid out as expected."""


def _read_at(handle: BinaryIO, offset: int, size: int, file_size: int) -> bytes:
    if offset < 0 or size < 0 or offset + size > file_size:
        raise _Bad()
    handle.seek(offset)
    data = handle.read(size)
    if len(data) != size:
        raise _Bad()
    return data


def _u16(data: bytes, offset: int) -> int:
    if offset + 2 > len(data):
        raise _Bad()
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    if offset + 4 > len(data):
        raise _Bad()
    return struct.unpack_from("<I", data, offset)[0]


def _clean(text: str) -> str:
    """Version text as shown: no control characters, trimmed, not too long."""
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(text.split())[:120]


# ----------------------------------------------------------------------
# The version resource (VS_VERSIONINFO)
# ----------------------------------------------------------------------


def _utf16_key(data: bytes, offset: int, end: int) -> tuple[str, int]:
    """A zero-ended UTF-16 text starting at offset -> (text, offset after it)."""
    position = offset
    while position + 2 <= end:
        if data[position:position + 2] == b"\0\0":
            return data[offset:position].decode("utf-16-le", "replace"), position + 2
        position += 2
    raise _Bad()


def _align(offset: int) -> int:
    return (offset + 3) & ~3


def _block(data: bytes, offset: int, limit: int, depth: int = 0) -> tuple[str, bytes, int, list]:
    """One version block -> (key, value bytes, value type, children)."""
    if depth > 4:
        raise _Bad()
    length = _u16(data, offset)
    value_length = _u16(data, offset + 2)
    value_type = _u16(data, offset + 4)
    end = offset + length
    if length < 6 or end > limit:
        raise _Bad()
    key, position = _utf16_key(data, offset + 6, end)
    position = _align(position)
    size = value_length * 2 if value_type == 1 else value_length
    value = data[position:min(position + size, end)]
    position = _align(position + size)
    children = []
    while position + 6 <= end:
        child_length = _u16(data, position)
        if child_length == 0:
            break
        children.append(_block(data, position, end, depth + 1))
        position = _align(position + child_length)
    return key, value, value_type, children


def parse_version_resource(data: bytes) -> dict[str, str]:
    """VS_VERSIONINFO bytes -> the FIELDS it has (English table first)."""
    try:
        key, _value, _type, children = _block(data, 0, len(data))
    except (_Bad, struct.error, UnicodeDecodeError, RecursionError):
        return {}
    if key != "VS_VERSION_INFO":
        return {}
    tables = []
    for child_key, _v, _t, grandchildren in children:
        if child_key == "StringFileInfo":
            tables.extend(grandchildren)
    if not tables:
        return {}
    # Prefer an English (0409) table, as Windows' own Details tab does on English systems.
    tables.sort(key=lambda table: 0 if table[0].lower().startswith("0409") else 1)
    strings: dict[str, str] = {}
    for _table_key, _v, _t, entries in tables:
        for name, value, value_type, _children in entries:
            if name in FIELDS and name not in strings:
                text = value.decode("utf-16-le", "replace") if value_type == 1 else value.decode("latin-1")
                text = _clean(text.split("\0", 1)[0])
                if text:
                    strings[name] = text
    return strings


# ----------------------------------------------------------------------
# The PE file around it
# ----------------------------------------------------------------------


def _version_resource(handle: BinaryIO, file_size: int) -> tuple[str, bytes]:
    """(machine, version resource bytes or b"")."""
    dos = _read_at(handle, 0, 64, file_size)
    if dos[:2] != MZ:
        raise _Bad()
    pe_offset = _u32(dos, 0x3C)
    if pe_offset > MAX_HEADER_OFFSET:
        raise _Bad()
    header = _read_at(handle, pe_offset, 24, file_size)
    if header[:4] != PE_SIGNATURE:
        raise _Bad()
    machine = MACHINES.get(_u16(header, 4), "")
    sections = _u16(header, 6)
    optional_size = _u16(header, 20)
    if sections == 0 or sections > MAX_SECTIONS or optional_size < 96:
        return machine, b""
    optional = _read_at(handle, pe_offset + 24, optional_size, file_size)
    magic = _u16(optional, 0)
    if magic == 0x10B:
        count_at, directories_at = 92, 96
    elif magic == 0x20B:
        count_at, directories_at = 108, 112
    else:
        return machine, b""
    if _u32(optional, count_at) <= RESOURCE_DIRECTORY:
        return machine, b""
    resource_rva = _u32(optional, directories_at + RESOURCE_DIRECTORY * 8)
    resource_size = _u32(optional, directories_at + RESOURCE_DIRECTORY * 8 + 4)
    if resource_rva == 0 or resource_size == 0:
        return machine, b""

    table = _read_at(handle, pe_offset + 24 + optional_size, sections * 40, file_size)
    section_list = []
    for index in range(sections):
        base = index * 40
        virtual_size = _u32(table, base + 8)
        virtual_address = _u32(table, base + 12)
        raw_size = _u32(table, base + 16)
        raw_pointer = _u32(table, base + 20)
        section_list.append((virtual_address, max(virtual_size, raw_size), raw_pointer, raw_size))

    def to_offset(rva: int) -> int:
        for virtual_address, span, raw_pointer, raw_size in section_list:
            if virtual_address <= rva < virtual_address + span and rva - virtual_address < raw_size:
                return raw_pointer + (rva - virtual_address)
        raise _Bad()

    root = to_offset(resource_rva)

    def entries(directory_offset: int) -> list[tuple[int, int, bool]]:
        head = _read_at(handle, root + directory_offset, 16, file_size)
        named, numbered = _u16(head, 12), _u16(head, 14)
        total = min(named + numbered, MAX_ENTRIES)
        raw = _read_at(handle, root + directory_offset + 16, total * 8, file_size)
        found = []
        for index in range(total):
            name = _u32(raw, index * 8)
            target = _u32(raw, index * 8 + 4)
            found.append((name, target & 0x7FFFFFFF, bool(target & 0x80000000)))
        return found

    # Level 1: resource types. RT_VERSION has a numeric id (not a name).
    version_dir = next((t for n, t, sub in entries(0) if sub and not n & 0x80000000 and n == RT_VERSION), None)
    if version_dir is None:
        return machine, b""
    # Level 2: the first version resource; level 3: its first language.
    names = [(t, sub) for _n, t, sub in entries(version_dir)]
    if not names or not names[0][1]:
        return machine, b""
    languages = [(t, sub) for _n, t, sub in entries(names[0][0])]
    if not languages or languages[0][1]:
        return machine, b""
    data_entry = _read_at(handle, root + languages[0][0], 16, file_size)
    data_rva, data_size = _u32(data_entry, 0), _u32(data_entry, 4)
    if data_size == 0 or data_size > MAX_VERSION_BYTES:
        return machine, b""
    return machine, _read_at(handle, to_offset(data_rva), data_size, file_size)


def read_program_info(path: str | Path) -> ProgramInfo:
    """What a .exe or .msi says about itself. Never raises; never runs the file."""
    try:
        with open(path, "rb") as handle:
            handle.seek(0, 2)
            file_size = handle.tell()
            handle.seek(0)
            start = handle.read(8)
            if start == OLE_SIGNATURE:
                return ProgramInfo(kind="msi")
            if start[:2] != MZ:
                return ProgramInfo()
            try:
                machine, resource = _version_resource(handle, file_size)
            except (_Bad, struct.error):
                return ProgramInfo(kind="exe")
            return ProgramInfo(kind="exe", machine=machine, strings=parse_version_resource(resource))
    except (OSError, ValueError):
        return ProgramInfo()
