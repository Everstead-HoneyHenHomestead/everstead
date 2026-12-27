# SPDX-License-Identifier: GPL-3.0-or-later
"""Dictionary questions in Home search (0.6.35): "define serendipity", "what
does ubiquitous mean", "meaning of gregarious", "how do you spell necessary".

Only finds the word. Home then offers "Look up … in the dictionary" (opens
Wiktionary, only when clicked) and, for spelling, checks it offline first.
Linux words ("what does sudo mean") and Everstead's own answers come first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFINE = "define"
SPELL = "spell"

_WORD = r"([a-z][a-z'’-]*(?: [a-z][a-z'’-]*){0,2})"
PATTERNS = (
    (SPELL, re.compile(r"^(?:how (?:does one|should i) spell) " + _WORD + r"$")),
    (SPELL, re.compile(r"^(?:how is|how s) " + _WORD + r" (?:spelled|spelt)(?: correctly)?$")),
    (SPELL, re.compile(r"^(?:how do (?:you|i) spell|how to spell|spell|spelling of|correct spelling of|"
                       r"the spelling of|the correct spelling of|what s the spelling of|what is the spelling of|"
                       r"spell check|spellcheck|check the spelling of|check spelling of) " + _WORD + r"$")),
    (SPELL, re.compile(r"^is " + _WORD + r" spelled (?:right|correctly|wrong)$")),
    (DEFINE, re.compile(r"^(?:define|definition of|the definition of|what s the definition of|"
                        r"what is the definition of|meaning of|the meaning of|what s the meaning of|"
                        r"what is the meaning of|look up the word|look up|dictionary|synonym for|"
                        r"another word for|a word for) " + _WORD + r"$")),
    (DEFINE, re.compile(r"^what (?:does|do|did) " + _WORD + r" mean$")),
    (DEFINE, re.compile(r"^what is (?:the word |a |an )?" + _WORD + r" mean(?:ing)?$")),
    (DEFINE, re.compile(r"^(?:what does the word|meaning of the word|define the word) " + _WORD
                        + r"(?: mean)?$")),
)

# Not a word to look up.
VAGUE = {"a word", "word", "words", "this word", "that word", "this", "that", "it", "them", "something",
         "a", "an", "the", "me", "this mean", "that mean", "it mean"}
# "what does this error mean", "what does my screen mean": not a dictionary word.
OWNERS = {"this", "that", "these", "those", "my", "your", "it", "its", "our", "his", "her", "their"}
FILLER = re.compile(r"^(?:the word|word|a|an|the) ")


@dataclass(frozen=True)
class DictionaryRequest:
    kind: str           # define | spell
    word: str


def parse(question: str) -> DictionaryRequest | None:
    """The dictionary question in this text, or None."""
    text = question.lower().replace("’", "'").strip()
    text = re.sub(r"[\"“”?!.,:;]+", " ", text)
    text = text.replace("'", " ")
    text = re.sub(r"\b(please|can you|could you|tell me|hey|ok)\b", " ", text)
    text = " ".join(text.split())
    for kind, pattern in PATTERNS:
        match = pattern.match(text)
        if match:
            word = FILLER.sub("", match.group(1)).strip()
            if not word or word in VAGUE or word.split()[0] in OWNERS:
                return None
            return DictionaryRequest(kind, word)
    return None
