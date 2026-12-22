# SPDX-License-Identifier: GPL-3.0-or-later
"""Steam's two file formats ("VDF"), read with strict limits.

- Text VDF: libraryfolders.vdf, appmanifest_*.acf, loginusers.vdf.
  "key" "value" pairs and "key" { ... } blocks.
- Binary VDF: shortcuts.vdf (the non-Steam games in a Steam library).
  Each item is a type byte, a name ending in a zero byte, then the value.

Both parsers only read bytes they were given: they never open files, never
run anything, and stop with VdfError on anything unexpected or too large
(deeply nested, too many items, a string that runs off the end). The
binary form keeps every item's type and order, so a file Everstead reads and
writes back unchanged is byte-for-byte the same.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any

MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_BINARY_BYTES = 4 * 1024 * 1024
MAX_DEPTH = 16
MAX_ITEMS = 50_000


class VdfError(ValueError):
    """The file isn't the VDF Everstead expected (or is too big)."""


# ----------------------------------------------------------------------
# Text VDF
# ----------------------------------------------------------------------

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def parse_text(text: str) -> dict[str, Any]:
    """Text VDF -> nested dicts of strings. Keys are kept as written; a key
    that appears twice keeps its first value."""
    if not isinstance(text, str):
        raise VdfError("Not text.")
    if len(text) > MAX_TEXT_BYTES:
        raise VdfError("Too big.")
    tokens = _tokens(text)
    root: dict[str, Any] = {}
    stack = [root]
    items = 0
    index = 0
    count = len(tokens)
    while index < count:
        kind, value = tokens[index]
        if kind == "}":
            if len(stack) == 1:
                raise VdfError("Unexpected }.")
            stack.pop()
            index += 1
            continue
        if kind != "str":
            raise VdfError("Expected a name.")
        if index + 1 >= count:
            raise VdfError("A name without a value.")
        next_kind, next_value = tokens[index + 1]
        items += 1
        if items > MAX_ITEMS:
            raise VdfError("Too many items.")
        if next_kind == "{":
            if len(stack) >= MAX_DEPTH:
                raise VdfError("Nested too deeply.")
            child: dict[str, Any] = {}
            stack[-1].setdefault(value, child)
            stack.append(child)
            index += 2
        elif next_kind == "str":
            stack[-1].setdefault(value, next_value)
            index += 2
        else:
            raise VdfError("Unexpected }.")
    if len(stack) != 1:
        raise VdfError("A block isn't closed.")
    return root


def _tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    index, end = 0, len(text)
    while index < end:
        ch = text[index]
        if ch in " \t\r\n﻿":
            index += 1
        elif ch == "/" and text.startswith("//", index):
            newline = text.find("\n", index)
            index = end if newline < 0 else newline + 1
        elif ch in "{}":
            tokens.append((ch, ch))
            index += 1
        elif ch == '"':
            index += 1
            parts: list[str] = []
            while True:
                if index >= end:
                    raise VdfError("A string isn't closed.")
                ch = text[index]
                if ch == '"':
                    index += 1
                    break
                if ch == "\\" and index + 1 < end and text[index + 1] in _ESCAPES:
                    parts.append(_ESCAPES[text[index + 1]])
                    index += 2
                    continue
                parts.append(ch)
                index += 1
            tokens.append(("str", "".join(parts)))
        elif ch == "[":                      # conditionals like [$WIN32]: skipped
            close = text.find("]", index)
            if close < 0:
                raise VdfError("A [ isn't closed.")
            index = close + 1
        else:                                # an unquoted word
            start = index
            while index < end and text[index] not in ' \t\r\n{}"':
                index += 1
            tokens.append(("str", text[start:index]))
        if len(tokens) > 2 * MAX_ITEMS + 2:
            raise VdfError("Too many items.")
    return tokens


def lower_keys(block: Any) -> Any:
    """The same data with every key in lower case (Steam isn't consistent)."""
    if isinstance(block, dict):
        result: dict[str, Any] = {}
        for key, value in block.items():
            result.setdefault(key.lower(), lower_keys(value))
        return result
    return block


# ----------------------------------------------------------------------
# Binary VDF
# ----------------------------------------------------------------------

MAP, STRING, INT32, FLOAT32, POINTER, WIDESTRING, COLOR, UINT64, END, INT64 = (
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x0A)
_FIXED = {INT32: "<i", FLOAT32: "<f", POINTER: "<I", COLOR: "<I", UINT64: "<Q", INT64: "<q"}


@dataclass
class Node:
    """One binary VDF item: its type byte, name and value (a list of Nodes
    for a MAP, a str for a STRING, a number otherwise)."""

    kind: int
    name: str
    value: Any = None
    # The raw bytes of a STRING's text, so it is written back exactly.
    raw: bytes | None = field(default=None, repr=False)

    def get(self, name: str) -> "Node | None":
        """The child item with this name (case ignored), for a MAP."""
        if self.kind != MAP:
            return None
        wanted = name.lower()
        return next((child for child in self.value if child.name.lower() == wanted), None)

    def text(self, name: str, default: str = "") -> str:
        child = self.get(name)
        return child.value if child is not None and child.kind == STRING else default

    def number(self, name: str, default: int = 0) -> int:
        child = self.get(name)
        if child is not None and child.kind in _FIXED and child.kind != FLOAT32:
            return int(child.value)
        return default


def parse_binary(data: bytes) -> Node:
    """Binary VDF -> a root MAP Node (its children are the file's top items)."""
    if not isinstance(data, (bytes, bytearray)):
        raise VdfError("Not bytes.")
    if len(data) > MAX_BINARY_BYTES:
        raise VdfError("Too big.")
    data = bytes(data)
    reader = _Reader(data)
    root = Node(MAP, "", reader.read_map(0))
    # Steam ends the file with one more END for the root.
    if reader.pos < len(data) and data[reader.pos] == END:
        reader.pos += 1
    if reader.pos != len(data):
        raise VdfError("Extra bytes at the end.")
    return root


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.items = 0

    def _cstring(self) -> bytes:
        end = self.data.find(b"\x00", self.pos)
        if end < 0:
            raise VdfError("A string runs off the end.")
        raw = self.data[self.pos:end]
        self.pos = end + 1
        return raw

    def read_map(self, depth: int) -> list[Node]:
        if depth > MAX_DEPTH:
            raise VdfError("Nested too deeply.")
        children: list[Node] = []
        while True:
            if self.pos >= len(self.data):
                if depth == 0:
                    return children
                raise VdfError("A block isn't closed.")
            kind = self.data[self.pos]
            self.pos += 1
            if kind == END:
                if depth == 0:
                    self.pos -= 1        # the root's END is handled by the caller
                return children
            self.items += 1
            if self.items > MAX_ITEMS:
                raise VdfError("Too many items.")
            name = self._cstring().decode("utf-8", "replace")
            if kind == MAP:
                children.append(Node(MAP, name, self.read_map(depth + 1)))
            elif kind == STRING:
                raw = self._cstring()
                children.append(Node(STRING, name, raw.decode("utf-8", "replace"), raw))
            elif kind in _FIXED:
                fmt = _FIXED[kind]
                size = struct.calcsize(fmt)
                if self.pos + size > len(self.data):
                    raise VdfError("A number runs off the end.")
                (value,) = struct.unpack_from(fmt, self.data, self.pos)
                self.pos += size
                children.append(Node(kind, name, value))
            else:
                raise VdfError(f"Unknown item type {kind}.")


def dump_binary(root: Node) -> bytes:
    """A root MAP Node -> binary VDF bytes (the reverse of parse_binary)."""
    if root.kind != MAP:
        raise VdfError("The top must be a map.")
    out = bytearray()
    _dump_children(root.value, out, 0)
    out += b"\x08"                   # the root's END (always written)
    return bytes(out)


def _dump_children(children: list[Node], out: bytearray, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise VdfError("Nested too deeply.")
    for node in children:
        name = node.name.encode("utf-8")
        if b"\x00" in name:
            raise VdfError("A name can't contain a zero byte.")
        out.append(node.kind)
        out += name + b"\x00"
        if node.kind == MAP:
            _dump_children(node.value, out, depth + 1)
            out.append(END)
        elif node.kind == STRING:
            raw = node.raw if node.raw is not None and node.raw.decode("utf-8", "replace") == node.value \
                else str(node.value).encode("utf-8")
            if b"\x00" in raw:
                raise VdfError("Text can't contain a zero byte.")
            out += raw + b"\x00"
        elif node.kind in _FIXED:
            out += struct.pack(_FIXED[node.kind], node.value)
        else:
            raise VdfError(f"Unknown item type {node.kind}.")


def string(name: str, value: str) -> Node:
    return Node(STRING, name, value)


def int32(name: str, value: int) -> Node:
    return Node(INT32, name, value)


def mapping(name: str, children: list[Node] | None = None) -> Node:
    return Node(MAP, name, list(children or []))
