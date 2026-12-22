# SPDX-License-Identifier: GPL-3.0-or-later
"""The bundled title font (Mulish ExtraBold, OFL; Dec 21, 0.6.6): it loads,
the system font is used when it's missing, and its licence ships with it."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# A font database needs a full GUI application: run in its own process.
PROBE = """
import json, sys
from pathlib import Path
from PySide6.QtGui import QGuiApplication, QFont, QFontDatabase
app = QGuiApplication(["probe", "-platform", "offscreen"])
from horizon import fonts
family = fonts.load_title_font()
styles = QFontDatabase.styles(family)
fallback = fonts.load_title_font(Path(sys.argv[1]))
print(json.dumps({"family": family, "styles": styles, "fallback": fallback,
                  "system": QGuiApplication.font().family()}))
"""


def probe(tmp_path):
    result = subprocess.run([sys.executable, "-c", PROBE, str(tmp_path / "nowhere")],
                            cwd=ROOT, capture_output=True, text=True, timeout=60)
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_title_font_loads_as_mulish_extrabold(tmp_path):
    found = probe(tmp_path)
    assert found["family"] == "Mulish"
    assert any("ExtraBold" in style for style in found["styles"])


def test_missing_font_falls_back_to_the_system_font(tmp_path):
    found = probe(tmp_path)
    assert found["fallback"] == found["system"]


def test_licence_ships_beside_the_font_and_in_the_package():
    fonts = ROOT / "assets" / "fonts"
    assert (fonts / "Mulish-ExtraBold.ttf").is_file()
    assert "SIL Open Font License, Version 1.1" in (fonts / "Mulish-OFL.txt").read_text()
    copyright_file = (ROOT / "packaging" / "debian" / "copyright").read_text()
    assert "Files: opt/everstead/assets/fonts/*" in copyright_file
    assert "License: OFL-1.1" in copyright_file
