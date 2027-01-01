# SPDX-License-Identifier: GPL-3.0-or-later
"""The setup guide and the FAQ (Dec 30): one text each in docs/, shown in Help and
on Codeberg. Every button and menu name they mention must exist in Everstead."""

import re
from pathlib import Path

from horizon.assistant.assistant import GUIDES_DIR, load_guides, load_help_topics, search_help
from horizon.assistant.matcher import Matcher

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "SETUP_GUIDE.md"
FAQ = ROOT / "docs" / "FAQ.md"

# Button, page and menu names the guides use, exactly as Everstead shows them.
UI_NAMES = (
    "Skip for now", "Welcome and tour", "Asking Everstead", "Start Everstead's tray icon when you log in",
    "Start using Everstead", "Approve", "What Everstead changed", "Set up restore points",
    "Make a restore point, then install updates", "Open the update tool", "Set up your password vault",
    "Fill in passwords in Brave (optional)", "Get KeePassXC…", "Set up KeePassXC for Brave…",
    "Open the extension page in Brave", "Open in KeePassXC", "Turn off autofill setup…",
    "Your system's software (apt)", "Open Tracker Shield", "Remove Tracker Shield completely",
    "Before you uninstall Everstead", "Undo Everstead's changes for you", "Quit Everstead",
    "Starting and closing", "Drivers & firmware", "Don't remind me about this", "Dismissed",
    "Show it again", "What Everstead itself can see", "Explain an error", "Reconnect",
    "Welcome to Everstead", "How much detail would you like?", "Quick tour",
    "Remove Tracker Shield completely…", "Keyboard", "Check again", "Turn it back on…",
)
# Everstead names only the free version's guide uses (its browser check): they must exist in
# Everstead, but the private guide doesn't need them.
FREE_GUIDE_NAMES = ("Tracker Shield is on",)
# Timeshift's own setup screens and buttons (checked in Timeshift 24.01, when it's installed).
TIMESHIFT_NAMES = ("Next", "Select Snapshot Type", "RSYNC", "Estimate", "Select Snapshot Location",
                   "Select Snapshot Levels", "Daily", "Keep", "User Home Directories", "Exclude All Files",
                   "Setup Complete", "Finish")
# Names in other apps that can't be checked here: Timeshift's main-window button, and the
# browsers' own secure DNS settings (public guide only).
OTHER_APP_NAMES = ("Create", "DNS over HTTPS", "Off", "Use secure DNS", "Proceed")
TILES = ("Health", "Applications", "My Files", "Devices", "Passwords", "Privacy", "Settings", "Everstead Help")


def code_text() -> str:
    parts = [p.read_text(encoding="utf-8") for p in (ROOT / "qml").glob("*.qml")]
    parts += [p.read_text(encoding="utf-8") for p in (ROOT / "horizon").rglob("*.py")]
    # QML and Python write curly quotes and the ellipsis as escapes sometimes.
    return "\n".join(parts).replace("\\u2019", "’").replace("\\u2026", "…")


def test_both_guides_load_as_help_topics():
    guide, faq = load_guides()
    assert guide["title"] == "Getting started with Everstead" and guide["format"] == "markdown"
    assert faq["title"] == "Everstead FAQ"
    assert guide["summary"].startswith("Everstead is an app that helps you")
    assert "## Uninstalling" in guide["details"] and "## How do I report a problem?" in faq["details"]
    assert GUIDES_DIR == ROOT / "docs"


def test_the_guide_covers_what_was_asked():
    text = GUIDE.read_text(encoding="utf-8")
    for heading in ("## What you need", "## Downloading", "## Installing", "### The easy way: double-click",
                    "### The second way: the Terminal", "## The first start", "## Restore points (Timeshift)",
                    "## Optional: Passwords, Brave autofill and Tracker Shield", "## Keeping things up to date",
                    "## Quitting", "## Uninstalling"):
        assert heading in text, heading
    for part in ("### Passwords", "### Brave autofill (with KeePassXC)", "### Tracker Shield"):
        section = text.split(part, 1)[1].split("\n### ", 1)[0]
        for label in ("**What it does:**", "**What it changes:**", "**How to undo it:**"):
            assert label in section, (part, label)
    uninstall = text.split("## Uninstalling", 1)[1]
    assert "Before you uninstall Everstead" in uninstall and "Brave autofill" in uninstall
    assert "skip" in text.split("## Restore points (Timeshift)", 1)[1].split("\n## ", 1)[0]


def test_the_faq_answers_the_questions():
    questions = re.findall(r"^## (.+)$", FAQ.read_text(encoding="utf-8"), re.MULTILINE)
    assert questions == [
        "Does Everstead change anything without asking?",
        "What does Everstead read about my PC, and does it send anything?",
        "Does Everstead change my network?",
        "What is Tracker Shield, and why does my browser say it's managed?",
        "What does Everstead do with KeePassXC?",
        "Do I need Timeshift?",
        "Which driver will Everstead install?",
        "How do I dismiss a Health reminder, and get it back?",
        "How do I quit, not just close?",
        "How do I uninstall, and what's left behind?",
        "Which systems are supported?",
        "Is Everstead available in other languages?",
        "Is it free, and what is Pro?",
        "How do I report a problem?",
    ]


def test_every_name_the_guides_use_exists_in_everstead():
    docs = GUIDE.read_text(encoding="utf-8") + FAQ.read_text(encoding="utf-8")
    code = code_text()
    for name in UI_NAMES + TILES:
        assert name in docs, f"not in the guides: {name}"
        assert name in code, f"not in Everstead: {name}"
    for name in FREE_GUIDE_NAMES:
        assert name in code, f"not in Everstead: {name}"
    # Every **bold** name in the guides is one of them, a heading word, or a plain term.
    plain = {"Linux", "Ubuntu", "package", ".deb", "Terminal", "sudo", "apt", "Install", "Restore",
             "Installed", "First", "Already have your own backups?", "What it does:", "What it changes:",
             "How to undo it:", "Recovery Kit", "KeePassXC", "KeePassXC-Browser", "Add to Brave",
             "DNS", "Tracker Shield", "Home", "approval card", "restore point", "Timeshift",
             "Your system's updates:", "Everstead itself:", "Everstead", "What's left behind:",
             "Passwords", "Tracker Shield", "Reconnect", "Updates", "Restore points",
             "How to check:", "How to tell it worked:", "Ctrl+Shift+V", "Browsers with their own secure DNS:",
             "If you see `E: Unsupported file`:"}
    for bold in re.findall(r"\*\*(.+?)\*\*", docs):
        for part in bold.rstrip(".").split(" → "):       # "Settings → Welcome and tour"
            known = UI_NAMES + TILES + FREE_GUIDE_NAMES + TIMESHIFT_NAMES + OTHER_APP_NAMES
            assert part in known or part.rstrip(":") in known or part in plain, f"unchecked name: {part}"


def test_timeshift_names_match_timeshift():
    import pytest
    program = Path("/usr/bin/timeshift-gtk")
    if not program.exists():
        pytest.skip("Timeshift isn't installed here")
    data = program.read_bytes()
    for name in TIMESHIFT_NAMES:
        assert b"\0" + name.encode() + b"\0" in data, name


def test_the_guides_name_no_people_and_no_private_parts():
    docs = GUIDE.read_text(encoding="utf-8") + FAQ.read_text(encoding="utf-8")
    assert not re.search(r"\bmike\b", docs, re.IGNORECASE)
    for pro in ("Private Folders", "Protected Browser", "Rescue USB"):
        assert pro not in docs, pro


def test_help_and_home_find_them():
    topics = load_help_topics() + load_guides()
    assert search_help(topics, "getting started")[0]["title"] == "Getting started with Everstead"
    assert search_help(topics, "faq")[0]["title"] == "Everstead FAQ"
    matcher = Matcher()
    for typed, intent_id, topic in (("getting started", "getting_started", "Getting started with Everstead"),
                                    ("faq", "faq", "Everstead FAQ")):
        match = matcher.match(typed)
        assert match.confident and match.intent.id == intent_id and match.intent.help_topic == topic


def test_the_package_carries_the_guides():
    build = (ROOT / "packaging" / "build-deb.sh").read_text(encoding="utf-8")
    assert "git ls-files -z -- main.py horizon qml assets tester docs/SETUP_GUIDE.md docs/FAQ.md" in build


def test_help_page_and_welcome_link_to_them():
    help_page = (ROOT / "qml" / "HelpPage.qml").read_text(encoding="utf-8")
    welcome = (ROOT / "qml" / "WelcomePage.qml").read_text(encoding="utf-8")
    for title in ("Getting started with Everstead", "Everstead FAQ"):
        assert f'helpPage.openGuide("{title}")' in help_page
        assert f'welcomePage.openHelp("{title}")' in welcome
    assert "Text.MarkdownText" in help_page


def test_the_install_command_names_the_version_being_built():
    """The guide's copy-ready command and examples must name this build's version (Dec 30:
    the Tab-key way ended in "E: Unsupported file ./everstead" on a real PC)."""
    version = (ROOT / "packaging" / "VERSION").read_text(encoding="utf-8").strip()
    guide = GUIDE.read_text(encoding="utf-8")
    assert f"sudo apt install ./everstead_{version}_amd64.deb" in guide
    named = set(re.findall(r"everstead_(\d[\w.~+-]*?)_amd64\.deb", guide))
    named |= set(re.findall(r"Setting up everstead \(([^)]+)\)", guide))
    named |= set(re.findall(r"number in the command \(([^)]+)\)", guide))
    assert named == {version}, named
    assert "E: Unsupported file" in guide and "Permission denied" in guide


def test_the_vpn_words_the_guides_quote_are_everstead_s():
    """Dec 31: the check steps mention VPNs, quoting the page's own VPN note."""
    docs = GUIDE.read_text(encoding="utf-8") + FAQ.read_text(encoding="utf-8")
    assert "VPN answers website lookups itself" in docs or "VPN that answers website lookups" in docs
    for quoted in re.findall(r'"(Your VPN [^"]+)"', docs):
        assert quoted in code_text(), quoted


def test_the_update_link_says_what_the_guides_say():
    # 0.6.54: the card said "Just open the update tool" while the guides said "Open the
    # update tool". The name test above passed anyway: "Open the update tool" is also the
    # action's title in the code, so finding it *somewhere* in the code wasn't enough.
    qml = (ROOT / "qml" / "HealthPage.qml").read_text(encoding="utf-8")
    label = re.search(r'asLink \? "([^"]+)"', qml).group(1)
    docs = GUIDE.read_text(encoding="utf-8") + FAQ.read_text(encoding="utf-8")
    assert f"**{label}**" in docs, label


def test_the_comfort_levels_have_one_set_of_names():
    # 0.6.54: the guide and the welcome said "Explain and ask first"; Settings said Simple,
    # Preview and Advanced. Now the same three names everywhere.
    from horizon.welcome_service import MODES
    names = [mode["title"] for mode in MODES]
    settings = (ROOT / "qml" / "SettingsPage.qml").read_text(encoding="utf-8")
    for name in names:
        assert f'label: "{name}"' in settings, name
    for old in ('label: "Simple"', 'label: "Preview"', 'label: "Advanced"'):
        assert old not in settings
    assert names[0] in GUIDE.read_text(encoding="utf-8")
