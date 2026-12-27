# SPDX-License-Identifier: GPL-3.0-or-later
"""A few Home answers picked by plain rules (tester, Dec 27, 0.6.38).

"how do I play a non-Steam game", "can I play my Epic games", "Battle.net on
Linux": the other-game-stores answer. "how do I dual boot", "keep Windows and
Zorin": the dual-boot answer. Only picks an answer id. It never runs anything.
"""

from __future__ import annotations

import re

from horizon.assistant.matcher import normalise

GAMES_INTENT = "other_games"
DUAL_BOOT_INTENT = "dual_boot"
INTENTS = frozenset({GAMES_INTENT, DUAL_BOOT_INTENT, "games_discord"})
GAME_INTENTS = frozenset({GAMES_INTENT, "games_discord"})

# Popular online games whose anti-cheat keeps them off Linux (Dec 27, 2026; this
# changes, so the answers link areweanticheatyet.com). Name as said -> how to write it.
ANTICHEAT_GAMES = {
    "fortnite": "Fortnite", "valorant": "Valorant", "league of legends": "League of Legends",
    "call of duty": "Call of Duty", "warzone": "Call of Duty", "apex legends": "Apex Legends",
    "rainbow six siege": "Rainbow Six Siege", "rainbow six": "Rainbow Six Siege", "r6 siege": "Rainbow Six Siege",
    "pubg": "PUBG", "destiny 2": "Destiny 2",
}

# Games from anywhere but Steam.
NOT_STEAM = re.compile(r"\b(?:non ?steam|not (?:on|from|in|through) steam|outside (?:of )?steam|without steam|"
                       r"isn t on steam|aren t on steam|isn t in steam|aren t in steam)\b")
STORES = re.compile(r"\b(?:epic(?: games?)?(?: store| launcher)?|gog(?: galaxy)?|battle ?net|battlenet|blizzard|"
                    r"ea app|ea games|origin games|ubisoft(?: connect)?|uplay|amazon games|prime gaming|"
                    r"rockstar(?: games)? launcher|game launchers?|games launchers?)\b")
GAME = re.compile(r"\b(?:game|games|gaming|play|launcher)\b")
WINDOWS_GAME = re.compile(r"\bwindows (?:game|games)\b")
# A Windows setup file name ("battle.net-setup.exe") is the Windows program card's.
SETUP_FILE = re.compile(r"\.(?:exe|msi)\b|\bsetup\b")

DUAL = re.compile(r"\b(?:dual ?boot(?:ing)?|dualboot|(?:install|put|run|have|keep|use)\b.{0,30}\b(?:alongside|next to|"
                  r"beside|as well as|and) (?:windows|linux|zorin|ubuntu|mint)\b.{0,30}\b(?:same|one|both|start|"
                  r"computer|pc|laptop|alongside)?|both windows and (?:linux|zorin|ubuntu|mint)|"
                  r"windows and (?:linux|zorin|ubuntu|mint) on (?:the same|one|my) (?:computer|pc|laptop|drive|disk))\b")
KEEP_WINDOWS = re.compile(r"\b(?:keep|still (?:use|have|boot)|go back to|switch (?:back )?to|choose) windows\b.*"
                          r"\b(?:start|startup|boot|too|as well|alongside|same|both)\b")


def _text(question: str) -> str:
    text = normalise(question).replace("’", "'").replace("'", " ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def anticheat_game(question: str) -> str:
    """The anti-cheat game this question names ("can I play Fortnite"), or ""."""
    text = " " + _text(question) + " "
    for said in sorted(ANTICHEAT_GAMES, key=len, reverse=True):
        if f" {said} " in text:
            return ANTICHEAT_GAMES[said]
    return ""


def parse(question: str) -> str | None:
    """The answer id for this question, or None."""
    raw = str(question or "").lower()
    text = normalise(question).replace("’", "'").replace("'", " ")
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())
    if not text or len(text.split()) > 20:
        return None
    if DUAL.search(text) or KEEP_WINDOWS.search(text):
        return DUAL_BOOT_INTENT
    if SETUP_FILE.search(raw):
        return None
    if NOT_STEAM.search(text) and GAME.search(text):
        return GAMES_INTENT
    if STORES.search(text):
        return GAMES_INTENT
    if WINDOWS_GAME.search(text) and "steam" in text.split():
        return GAMES_INTENT
    # "can I play Fortnite", "does valorant work on linux": the games answer, with a plain no.
    if anticheat_game(question) and (GAME.search(text) or re.search(r"\b(?:work|run|linux|zorin|install)\b", text)
                                     or len(text.split()) <= 5):
        return "games_discord"
    return None
