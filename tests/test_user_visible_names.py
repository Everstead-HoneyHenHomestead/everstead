"""Nothing a person sees says "Horizon" any more, except where Everstead
explains the rename (0.6.30), and launch messages read "Opening <app>."."""

import re
from pathlib import Path

from horizon.application_launcher import ApplicationLauncher
from horizon.system import tester_kit

ROOT = Path(__file__).resolve().parents[1]
# Where Everstead tells people about the old name on purpose.
ABOUT_THE_RENAME = ("called Horizon", "older version (Horizon)", "Horizon is now called Everstead",
                    "Horizon: before updates", "Horizon's", "Horizon files", "Horizon folders",
                    "Horizon was replaced", "replaced by Everstead")


def _strings(text: str) -> list[str]:
    return re.findall(r'"((?:[^"\\\n]|\\.)*)"', text)


def test_no_horizon_in_qml_text():
    found = []
    for path in sorted((ROOT / "qml").glob("*.qml")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip().startswith("//") or "objectName" in line or "function " in line:
                continue
            for text in _strings(line):
                if "Horizon" in text and not any(ok in text for ok in ABOUT_THE_RENAME):
                    found.append(f"{path.name}:{number}: {text}")
    assert found == []


def test_no_horizon_in_python_messages():
    found = []
    for path in sorted((ROOT / "horizon").rglob("*.py")):
        in_doc = False
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.count('"""') == 1:
                in_doc = not in_doc
                continue
            if in_doc or '"""' in line:
                continue                      # docstrings: for developers
            code = line.split("#", 1)[0]
            for text in _strings(code):
                if re.search(r"\bHorizon\b", text) and not any(ok in text for ok in ABOUT_THE_RENAME) \
                        and "brand.py" not in str(path) and "Project Horizon" not in text \
                        and not text.startswith(("com.honeyhenhomestead", "X-Horizon")):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {text}")
    assert found == []


def test_tester_results_and_review_say_everstead():
    assert tester_kit.FINISHED_ZIP == "Everstead test results (finished).zip"
    assert tester_kit.REPORT_HTML.startswith("Everstead") and tester_kit.REPORT_JSON.startswith("Everstead")
    service = (ROOT / "horizon" / "tester_service.py").read_text()
    assert "\\nEverstead {self._version" in service and "\\nHorizon {" not in service


def test_launch_messages_say_opening(tmp_path):
    launched = []

    class _Popen:
        def __init__(self, args, **kwargs):
            launched.append(args)

    apps = [{"name": "Text Editor", "installations": [{"desktop_id": "org.gnome.TextEditor",
                                                       "source_file": str(tmp_path / "te.desktop")}]}]
    launcher = ApplicationLauncher(apps, popen=_Popen, which=lambda name: "/usr/bin/" + name, home=tmp_path)
    result = launcher.launch("org.gnome.TextEditor")
    assert result == "Opening Text Editor.", result


def test_no_qml_still_looks_for_the_old_launch_message():
    for path in (ROOT / "qml").glob("*.qml"):
        assert "Launch request" not in path.read_text(), path.name
