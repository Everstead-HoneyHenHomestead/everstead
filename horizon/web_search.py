# SPDX-License-Identifier: GPL-3.0-or-later
"""Search the web for what was typed in Home search (Dec 26, 0.6.15).

Only when the person clicks "Search the web for …": the browser opens the
chosen search engine with exactly the words shown on the button. Nothing is
sent anywhere before that. DuckDuckGo by default (it doesn't track searches);
Settings -> Privacy -> "Web search engine" changes it.
"""

from __future__ import annotations

from urllib.parse import quote_plus

DEFAULT_ENGINE = "duckduckgo"
SETTING = "privacy/webSearchEngine"
MAX_QUERY = 200

# key: (name shown, address the search words are added to)
ENGINES: dict[str, tuple[str, str]] = {
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/?q="),
    "startpage": ("Startpage", "https://www.startpage.com/do/search?q="),
    "brave": ("Brave Search", "https://search.brave.com/search?q="),
    "google": ("Google", "https://www.google.com/search?q="),
}


def engine_or_default(key) -> str:
    return key if key in ENGINES else DEFAULT_ENGINE


def search_url(query: str, engine: str = DEFAULT_ENGINE) -> str:
    """The search address for ``query`` ("" if there's nothing to search for)."""
    words = " ".join(str(query or "").split())[:MAX_QUERY]
    if not words:
        return ""
    return ENGINES[engine_or_default(engine)][1] + quote_plus(words)


def engine_name(engine: str) -> str:
    return ENGINES[engine_or_default(engine)][0]


def engine_host(engine: str) -> str:
    """ "duckduckgo.com", for "Opens duckduckgo.com in your web browser"."""
    address = ENGINES[engine_or_default(engine)][1]
    return address.split("/")[2].removeprefix("www.")
