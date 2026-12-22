# SPDX-License-Identifier: GPL-3.0-or-later
"""No VPN product names anywhere in Everstead's interface or Help (Dec 14).

The project page may name tools (with disclosed links); the app itself never
recommends or names a VPN product. "Mullvad" appears only as the name of a DNS
service on Tracker Shield's provider choice, which is what that service is called.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VPN_BRANDS = re.compile(
    r"surfshark|nord ?vpn|express ?vpn|proton ?vpn|private internet access|\bpia\b|"
    r"cyberghost|ipvanish|windscribe|tunnelbear|pure ?vpn|hotspot shield|atlas ?vpn|"
    r"hide\.?me|ivpn|private ?vpn|strongvpn|vyprvpn|mullvad ?vpn|airvpn|torguard",
    re.IGNORECASE)


def ui_texts():
    """Every QML file, the Help and assistant texts, and every string literal in horizon/."""
    for path in sorted((ROOT / "qml").glob("*.qml")):
        yield path.name, path.read_text(encoding="utf-8")
    for name in ("help_topics.json", "intents.json"):
        path = ROOT / "horizon/assistant" / name
        yield name, json.dumps(json.loads(path.read_text(encoding="utf-8")), ensure_ascii=False)
    for path in sorted((ROOT / "horizon").rglob("*.json")):
        yield str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")
    string = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
    for path in sorted((ROOT / "horizon").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        yield str(path.relative_to(ROOT)), "\n".join(string.findall(source))


def test_no_vpn_brand_names_in_the_app():
    found = [(name, match.group(0)) for name, text in ui_texts() for match in VPN_BRANDS.finditer(text)]
    assert found == []


def test_the_check_would_notice_one():
    assert VPN_BRANDS.search("Your Surfshark app is also answering lookups")
    assert VPN_BRANDS.search("NordVPN") and not VPN_BRANDS.search("Mullvad DNS")


def test_vpn_note_is_brand_free():
    from horizon.system.tracker_shield import VPN_NOTE

    assert VPN_NOTE == ("Your VPN is also answering lookups, so some ads may get through. "
                        "If your VPN has its own ad blocker, turning it on can help.")
