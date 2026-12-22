# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the Assistant's understanding comes from.

Everstead has one provider: the built-in phrase library (no AI, no internet).
Whatever the provider, it may only return one of the intents in
intents.json; it can never run anything or invent an action.
"""

from __future__ import annotations

from typing import Protocol

from horizon.assistant.matcher import Match, Matcher


class AssistantProvider(Protocol):
    """Turns a question into the best intent (or says it isn't sure)."""

    name: str
    uses_internet: bool

    def match(self, question: str) -> Match:
        ...


class PhraseLibraryProvider:
    """The built-in phrase library: works offline, sends nothing anywhere."""

    name = "Built-in phrase library"
    uses_internet = False

    def __init__(self, matcher: Matcher | None = None) -> None:
        self.matcher = matcher or Matcher()

    def match(self, question: str) -> Match:
        return self.matcher.match(question)
