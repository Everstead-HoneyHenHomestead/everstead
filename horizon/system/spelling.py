# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline spelling check with the system's own spell checker (0.6.35).

Uses whichever is installed: enchant-2 (Ubuntu, Zorin, Mint and Pop!_OS have
it, with the hunspell dictionaries), else hunspell, else aspell, all in their
standard "ispell pipe" mode. Nothing leaves the computer. The dictionary
follows the computer's language (en_US, en_GB…), with the tool's default if
that one isn't installed.

Only ever given one word at a time, as data on standard input (prefixed with
"^" so the checker reads it as a word, never as a command).
"""

from __future__ import annotations

import difflib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

TOOLS = ("enchant-2", "hunspell", "aspell")
TIMEOUT = 5
WORD = re.compile(r"^[A-Za-z][A-Za-z'’-]{0,39}$")


@dataclass
class Spelling:
    available: bool                 # a spell checker was found and answered
    correct: bool = False
    suggestions: list[str] = field(default_factory=list)

    @property
    def best(self) -> str:
        return self.suggestions[0] if self.suggestions else ""


def language(env: dict | None = None) -> str:
    """en_US from LANG=en_US.UTF-8 (or "" if there's no usable language)."""
    env = os.environ if env is None else env
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(key, "")
        match = re.match(r"^([a-z]{2,3}(?:_[A-Z]{2})?)", value)
        if match and value not in ("C", "POSIX"):
            return match.group(1)
    return ""


def parse_reply(text: str, word: str) -> Spelling:
    """Read the checker's answer for one word (ispell pipe format)."""
    for line in text.splitlines():
        if not line or line.startswith("@(#)"):
            continue
        if line[0] in "*+-":
            return Spelling(True, True)
        if line.startswith("&"):
            _, _, rest = line.partition(":")
            options = [s.strip() for s in rest.split(",") if s.strip()]
            return Spelling(True, False, close_ones(word, options))
        if line.startswith("#"):
            return Spelling(True, False, [])
    return Spelling(False)


def close_ones(word: str, options: list[str]) -> list[str]:
    """Only suggestions that really look like the word ("necesary" -> "necessary",
    never "qwzxv" -> "xxiv"). Keeps the checker's own order."""
    lowered = word.lower()
    keep = []
    for option in options:
        if " " in option or "-" in option and "-" not in word or option.endswith("'s"):
            continue
        if difflib.SequenceMatcher(None, lowered, option.lower()).ratio() >= 0.75:
            keep.append(option)
    return keep[:5]


def check(word: str, env: dict | None = None,
          which: Callable[[str], str | None] = shutil.which,
          run: Callable = subprocess.run) -> Spelling:
    """Is this word spelled right, and if not, what was probably meant."""
    word = word.strip()
    if not WORD.match(word):
        return Spelling(False)
    lang = language(env)
    for tool in TOOLS:
        path = which(tool)
        if not path:
            continue
        attempts = ([path, "-a", "-d", lang], [path, "-a"]) if lang else ([path, "-a"],)
        for argv in attempts:
            try:
                done = run(argv, input=f"^{word}\n", capture_output=True, text=True, timeout=TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                continue
            if done.returncode != 0:
                continue
            result = parse_reply(done.stdout, word)
            if result.available:
                return result
    return Spelling(False)
