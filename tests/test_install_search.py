# SPDX-License-Identifier: GPL-3.0-or-later
"""Install apps search on a real-looking PC (a test: "calculator" and
"files" must find GNOME Calculator and Files), and the way from an installed
app in Applications to its details page.
"""

from __future__ import annotations

from pathlib import Path

from horizon import install_apps as ia
from horizon.system import software as sw
from tests.test_install_apps import Catalog, make_service, qapp, wait_until  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def zorin_desktop_catalog() -> Catalog:
    """The system's catalog still uses old "….desktop" ids; Flathub doesn't."""
    c = Catalog()
    c.apps += [
        ("org.gnome.Calculator.desktop", "desktop-application", "apt", "Calculator",
         "Perform arithmetic", "gnome-calculator", None),
        ("org.gnome.Calculator", "desktop-application", "flatpak", "Calculator",
         "Perform arithmetic", "", True),
        ("deepin-calculator.desktop", "desktop-application", "apt", "Deepin Calculator",
         "An easy to use calculator", "deepin-calculator", None),
        ("org.kde.filelight.desktop", "desktop-application", "apt", "Filelight",
         "Show what's using your disk and files", "filelight", None),
        ("com.example.FileShows", "desktop-application", "flatpak", "File Shows",
         "Show your files as a slideshow", "", True),
        ("org.gnome.Nautilus.desktop", "desktop-application", "apt", "Files",
         "Access and organize files", "nautilus", None),
        ("nemo.desktop", "desktop-application", "apt", "Files",
         "Access and organize files", "nemo", None),
    ]
    c.flathub_ids = {"org.gnome.Calculator": "5 MB", "com.example.FileShows": "3 MB"}
    c.installed_debs = {"gnome-calculator", "nautilus"}
    return c


def search(qapp, service, text):
    service.search(text)
    assert wait_until(qapp, lambda: service.results and not service.searching)
    return service.results


def test_same_app_key():
    assert ia.same_app_key("org.gnome.Calculator.desktop") == "org.gnome.Calculator"
    assert ia.same_app_key("org.gnome.Calculator") == "org.gnome.Calculator"
    assert ia.same_app_key("nemo.desktop") == "nemo"


def test_calculator_is_one_installed_result_first(qapp, tmp_path):
    service, _, _, _ = make_service(zorin_desktop_catalog(), tmp_path)
    results = search(qapp, service, "calculator")
    calculators = [r for r in results if r["name"] == "Calculator"]
    assert len(calculators) == 1                        # apt and Flathub are the same app
    first = results[0]
    assert first["name"] == "Calculator" and first["installed"]
    assert first["id"] == "org.gnome.Calculator"        # Flathub's id (installs use it)
    details = service.details("org.gnome.Calculator.desktop")      # found by either id
    assert details["name"] == "Calculator" and {s["key"] for s in details["sources"]} == {"apt", "flathub"}


def test_files_comes_first_and_namesakes_are_told_apart(qapp, tmp_path):
    service, _, _, _ = make_service(zorin_desktop_catalog(), tmp_path)
    results = search(qapp, service, "files")
    names = [r["name"] for r in results]
    assert names[:2] == ["Files (Nautilus)", "Files (nemo)"], names    # exact name first, installed first
    assert results[0]["installed"] and not results[1]["installed"]


def test_namesake_tag_is_never_the_name_itself():
    apps = [ia.App(id="org.gnome.Settings.desktop", name="Settings", sources=[ia.Source("apt", package="gnome-control-center")]),
            ia.App(id="org.kde.plasmasettings", name="Settings", sources=[ia.Source("apt", package="plasma-settings")])]
    assert [r["name"] for r in ia.as_results(apps)] == ["Settings (gnome-control-center)", "Settings (plasma-settings)"]


def test_rank_keeps_catalog_order_otherwise():
    apps = [ia.App(id="a", name="Photo Tool"), ia.App(id="b", name="Paint"),
            ia.App(id="c", name="Photo"), ia.App(id="d", name="Photos", installed="apt")]
    assert [a.id for a in ia.rank(apps, "photo")] == ["c", "d", "a", "b"]
    assert [a.id for a in ia.rank(apps, "")] == ["a", "b", "c", "d"]


def test_installed_app_from_applications_finds_its_details(qapp, tmp_path):
    service, runner, _, _ = make_service(zorin_desktop_catalog(), tmp_path)
    answers = []
    service.detailsReady.connect(answers.append)
    service.findInstalled("org.gnome.Nautilus", "Files")
    assert wait_until(qapp, lambda: answers)
    assert answers[0]["ok"] and answers[0]["desktopId"] == "org.gnome.Nautilus"
    details = service.details(answers[0]["id"])
    assert details["name"] == "Files" and details["installed"]
    assert not any(c[1] == "search" for c in runner.calls if Path(c[0]).name == "appstreamcli")
    assert not any("remote-info" in c for c in runner.calls)         # no internet


def test_installed_calculator_from_applications_is_the_merged_app(qapp, tmp_path):
    service, _, _, _ = make_service(zorin_desktop_catalog(), tmp_path)
    answers = []
    service.detailsReady.connect(answers.append)
    service.findInstalled("org.gnome.Calculator", "Calculator")
    assert wait_until(qapp, lambda: answers)
    assert answers[0] == {"ok": True, "desktopId": "org.gnome.Calculator", "id": "org.gnome.Calculator"}
    assert service.details("org.gnome.Calculator")["installed"]


def test_app_missing_from_the_catalog_says_so(qapp, tmp_path):
    service, _, _, _ = make_service(zorin_desktop_catalog(), tmp_path)
    answers = []
    service.detailsReady.connect(answers.append)
    service.findInstalled("my-own-script", "My script")
    assert wait_until(qapp, lambda: answers)
    assert not answers[0]["ok"]
    assert answers[0]["message"].startswith("My script isn't in the app catalog on your computer")


def test_result_rows_have_a_details_button_and_no_empty_gap():
    page = (ROOT / "qml" / "InstallAppsPage.qml").read_text()
    button = page[page.index('objectName: "resultDetailsButton"') - 80:]
    assert button.lstrip().startswith("ChipButton") or "ChipButton {" in button[:120]   # Tab, Enter, Space
    assert 'text: "Details ›"' in button
    assert "cursorShape: Qt.PointingHandCursor" in page and "rowMouse.containsMouse" in page
    assert "visible: messageLabel.text.length > 0 || toolInstall.wanted" in page


def test_show_details_dialog_offers_more_details_and_uninstall():
    menu = (ROOT / "qml" / "AppMenu.qml").read_text()
    for name in ("dialogMoreDetails", "dialogUninstall", "dialogUninstallReason"):
        assert f'objectName: "{name}"' in menu
    main = (ROOT / "qml" / "Main.qml").read_text()
    assert "onDetailsPageRequested" in main
