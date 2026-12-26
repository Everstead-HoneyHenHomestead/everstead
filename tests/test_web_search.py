# SPDX-License-Identifier: GPL-3.0-or-later
"""'Search the web for …' under Home search answers (horizon/web_search.py;
Dec 26, 0.6.15): only on click, DuckDuckGo by default, Settings ->
Privacy -> Web search engine. A pretend browser: nothing is opened."""

import time

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon import web_search as ws
from horizon.assistant.assistant import AssistantService
from horizon.task_apps import TaskApps
from horizon.windows_app_answers import WindowsAppAnswers


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def service(settings=None):
    opened = []
    pool = QThreadPool()
    s = AssistantService(settings=settings or FakeSettings(), pool=pool, distro_name=lambda: "Zorin OS",
                         which=lambda name: None, launch=lambda argv, cwd: pytest.fail("nothing launched"),
                         windows_apps=WindowsAppAnswers(zorin_loader=lambda: []),
                         task_apps=TaskApps(default_for=lambda m: "", installed=lambda ids: ("", ""),
                                            is_browser=lambda i: False),
                         open_url=lambda url: opened.append(url) or True)
    return s, pool, opened


def ask(app, s, pool, question):
    s.ask(question)
    deadline = time.monotonic() + 5
    while s.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    pool.waitForDone()


def test_search_addresses():
    assert ws.search_url("free up space") == "https://duckduckgo.com/?q=free+up+space"
    assert ws.search_url("a&b=c #1", "startpage") == "https://www.startpage.com/do/search?q=a%26b%3Dc+%231"
    assert ws.search_url("x", "brave").startswith("https://search.brave.com/search?q=")
    assert ws.search_url("x", "google").startswith("https://www.google.com/search?q=")
    assert ws.search_url("x", "nonsense").startswith("https://duckduckgo.com/")
    assert ws.search_url("   ") == ""
    assert len(ws.search_url("w" * 1000)) < 300
    assert ws.engine_host("duckduckgo") == "duckduckgo.com"


def test_duckduckgo_by_default_and_the_choice_is_kept(app):
    settings = FakeSettings()
    s, pool, opened = service(settings)
    assert s.webSearchEngine == "duckduckgo"
    assert s.webSearchNote == "Opens duckduckgo.com in your web browser. This uses the internet."
    assert s.setWebSearchEngine("startpage") is True
    assert settings.values[ws.SETTING] == "startpage"
    assert s.webSearchNote == "Opens startpage.com in your web browser. This uses the internet."
    assert s.setWebSearchEngine("bing") is False and s.webSearchEngine == "startpage"
    assert service(FakeSettings({ws.SETTING: "evil"}))[0].webSearchEngine == "duckduckgo"


def test_searches_only_when_clicked_and_only_what_was_asked(app):
    s, pool, opened = service()
    assert s.searchWeb() == "There's nothing to search for."
    ask(app, s, pool, "how do I knit a scarf")
    assert opened == []                                    # never automatic
    assert s.searchWeb() == "Searching DuckDuckGo in your web browser."
    assert opened == ["https://duckduckgo.com/?q=how+do+I+knit+a+scarf"]


def test_offered_under_confident_answers_too(app):
    s, pool, opened = service(FakeSettings({ws.SETTING: "brave"}))
    ask(app, s, pool, "free up space")
    assert s.answer["confident"] is True
    s.searchWeb()
    assert opened == ["https://search.brave.com/search?q=free+up+space"]


def test_a_browser_that_won_t_open_says_so(app):
    s, pool, opened = service()
    s._open_url = lambda url: False
    ask(app, s, pool, "anything")
    assert s.searchWeb() == "Your web browser couldn't be opened."
