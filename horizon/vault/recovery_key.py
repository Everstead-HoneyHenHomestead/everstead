# SPDX-License-Identifier: GPL-3.0-or-later
"""The Recovery Key: 8 random words from the EFF large word list.

The key is the vault's master password, written as lowercase words joined by
hyphens (``maple-river-copper-…``), exactly as KeePassXC needs it typed. When
someone types it into Everstead, case and separators are forgiven.

Randomness comes only from Python's ``secrets`` module.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from functools import lru_cache
from pathlib import Path

WORD_COUNT = 8
LIST_SIZE = 7776
WORDLIST_PATH = Path(__file__).with_name("eff_large_wordlist.txt")
WORDLIST_SHA256 = "addd35536511597a02fa0a9ff1e5284677b8883b83e986e43f15a3db996b903e"
SEPARATOR = "-"
# The longest thing anyone could reasonably type as a key.
MAX_TYPED = 400


class WordListError(RuntimeError):
    """The bundled word list is missing or has been changed."""


@lru_cache(maxsize=1)
def words() -> tuple[str, ...]:
    """The 7,776 words, checked against the published list's SHA-256."""
    try:
        data = WORDLIST_PATH.read_bytes()
    except OSError as error:
        raise WordListError("Everstead's word list is missing.") from error
    if hashlib.sha256(data).hexdigest() != WORDLIST_SHA256:
        raise WordListError("Everstead's word list has been changed, so no key can be made.")
    found = tuple(line.split("\t", 1)[1] for line in data.decode("ascii").splitlines())
    if len(found) != LIST_SIZE or len(set(found)) != LIST_SIZE:
        raise WordListError("Everstead's word list is damaged.")
    return found


@lru_cache(maxsize=1)
def _word_set() -> frozenset[str]:
    return frozenset(words())


@lru_cache(maxsize=1)
def _joined_words() -> dict[str, str]:
    """Hyphenated words ("t-shirt") by their parts' first token and squashed form."""
    return {w.replace(SEPARATOR, ""): w for w in words() if SEPARATOR in w}


@lru_cache(maxsize=1)
def ambiguous() -> frozenset[str]:
    """Words that read the same once typed: the list has both "yo-yo" and "yoyo".
    A key with one of them could be typed back as the other (Dec 14: about 1 key
    in 1,000 then didn't open its own vault). New keys never use them."""
    known = _word_set()
    pairs = {w for w in known if SEPARATOR in w and w.replace(SEPARATOR, "") in known}
    return frozenset(pairs | {w.replace(SEPARATOR, "") for w in pairs})


@lru_cache(maxsize=1)
def _key_words() -> tuple[str, ...]:
    return tuple(w for w in words() if w not in ambiguous())


def generate(count: int = WORD_COUNT) -> list[str]:
    """Pick ``count`` words at random with ``secrets`` (about 12.9 bits each),
    never one of the two look-alikes (see ``ambiguous``)."""
    pool = _key_words()
    return [secrets.choice(pool) for _ in range(count)]


def readings(typed: str) -> list[str]:
    """Every master password a typed key could be: normally one; two or more only
    when it has "yoyo"/"yo-yo", which a kit made before Dec 14 may show either way."""
    parsed = parse(typed)
    if parsed is None:
        return []
    swap = {}
    for word in ambiguous():
        if SEPARATOR in word:
            squashed = word.replace(SEPARATOR, "")
            swap[word], swap[squashed] = squashed, word
    options: list[list[str]] = [[]]
    for word in parsed:
        choices = [word, swap[word]] if word in swap else [word]
        options = [done + [choice] for done in options for choice in choices]
    found: list[str] = []
    for option in options:
        if join(option) not in found:
            found.append(join(option))
    return found


def join(key_words: list[str]) -> str:
    """The key as the vault's master password: ``maple-river-…``."""
    return SEPARATOR.join(key_words)


def split(key: str) -> list[str]:
    """The words of a key made by ``join`` (hyphenated words kept whole), exactly
    as they were joined: "yoyo" stays "yoyo" and "yo-yo" stays "yo-yo"."""
    parsed = parse(key)
    if parsed is None:
        raise ValueError("not a Recovery Key")
    if join(parsed) == key:
        return parsed
    for reading in readings(key):
        if reading == key:
            return [w for w in _exact_words(reading, parsed)]
    raise ValueError("not a Recovery Key")


def _exact_words(key: str, parsed: list[str]) -> list[str]:
    """``parsed`` with each look-alike switched to the form ``key`` really uses."""
    result, rest = [], key
    for word in parsed:
        for form in (word, word.replace(SEPARATOR, ""), _hyphenated(word)):
            if form and (rest == form or rest.startswith(form + SEPARATOR)):
                result.append(form)
                rest = rest[len(form) + 1:]
                break
        else:
            raise ValueError("not a Recovery Key")
    return result


def _hyphenated(word: str) -> str:
    return _joined_words().get(word, "")


def parse(typed: str, count: int = WORD_COUNT) -> list[str] | None:
    """Read a Recovery Key as someone typed it, or None if it isn't one.

    Case doesn't matter and any spaces, hyphens, dots, commas or numbers
    ("1. maple 2. river") between the words are fine. The four list words
    that contain a hyphen (drop-down, felt-tip, t-shirt, yo-yo) can be typed
    with any separator or none; their first halves aren't list words on their
    own, so there's only ever one way to read them.
    """
    if not typed or len(typed) > MAX_TYPED:
        return None
    tokens = re.findall(r"[a-z]{1,20}", typed.lower())
    known = _word_set()
    joined = _joined_words()
    result: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if i + 1 < len(tokens) and token + tokens[i + 1] in joined:
            result.append(joined[token + tokens[i + 1]])
            i += 2
        elif token in joined:
            result.append(joined[token])
            i += 1
        elif token in known:
            result.append(token)
            i += 1
        else:
            return None
    return result if len(result) == count else None


def normalise(typed: str) -> str | None:
    """The master password for what was typed, or None if it isn't a key."""
    parsed = parse(typed)
    return join(parsed) if parsed else None


def confirmation_positions(count: int = WORD_COUNT) -> tuple[int, int]:
    """Two different word numbers (1-based, in order) to type back."""
    first = secrets.randbelow(count)
    second = secrets.randbelow(count - 1)
    if second >= first:
        second += 1
    return tuple(sorted((first + 1, second + 1)))  # type: ignore[return-value]


def word_matches(key_words: list[str], position: int, typed: str) -> bool:
    """Is ``typed`` word number ``position`` (1-based)? Case and spaces forgiven."""
    if not 1 <= position <= len(key_words) or len(typed) > 40:
        return False
    tokens = re.findall(r"[a-z]{1,20}", typed.lower())
    return "".join(tokens) == key_words[position - 1].replace(SEPARATOR, "") and bool(tokens)
