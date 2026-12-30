# SPDX-License-Identifier: GPL-3.0-or-later
"""Privacy → "What Everstead itself can see" (0.6.49): each statement checked
against the code, and every action that uses the internet is named."""

from pathlib import Path

from horizon.actions import registry
from horizon.system import privacy, problem_logs, tracker_shield

ROOT = Path(__file__).resolve().parent.parent


def internet_actions() -> set[str]:
    found = set()
    for name in dir(registry):
        table = getattr(registry, name)
        if isinstance(table, dict):
            found |= {a.id for a in table.values() if getattr(a, "uses_internet", False)}
    return found


def test_every_action_that_uses_the_internet_is_listed():
    listed = {a for entry in privacy.SELF_INTERNET for a in entry["actions"]}
    assert listed == internet_actions()


def test_the_page_gets_plain_lists():
    view = privacy.self_view()
    assert view["intro"].startswith("Everstead runs on this PC")
    assert [r["title"] for r in view["reads"]] == ["Health", "Recent problems", "Apps", "My Files", "Privacy",
                                                    "Passwords", "Home"]
    assert len(view["internet"]) == len(privacy.SELF_INTERNET)


def text(word):
    return next(e["text"] for e in privacy.SELF_INTERNET if word in e["text"])


def test_statements_match_the_code():
    assert tracker_shield.TEST_NAME in text("Tracker Shield")                 # the one test lookup
    assert "GitHub" in text("Tracker Shield")
    assert "fwupd.org" in (ROOT / "horizon/firmware_service.py").read_text()
    assert "Wiktionary" in text("Look up")
    assert "en.wiktionary.org" in (ROOT / "horizon/assistant/assistant.py").read_text()
    assert "flathub" in (ROOT / "horizon/system/software.py").read_text().lower()
    assert problem_logs.HOURS == 24 and "24 hours" in dict(privacy.SELF_READS)["Recent problems"]
    assert privacy.PASSWORD_FOLDERS == ("Documents", "Desktop", "Downloads")
    reads = dict(privacy.SELF_READS)
    assert all(folder in reads["Privacy"] for folder in privacy.PASSWORD_FOLDERS)
    assert "Off by default" in (ROOT / "horizon/assistant/not_understood.py").read_text()
