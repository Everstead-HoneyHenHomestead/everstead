# SPDX-License-Identifier: GPL-3.0-or-later
"""The .deb's files agree with Everstead (Dec 14). Building and installing
the package is tested separately in a throwaway system: packaging/test-deb.sh."""

import configparser
import re
import subprocess
from pathlib import Path

from horizon.system import tray

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"


def pins(path):
    found = {}
    for line in path.read_text().splitlines():
        line = line.split("#")[0].strip()
        if "==" in line:
            name, version = line.split("==")
            found[name.strip().lower().replace("_", "-")] = version.strip()
    return found


def test_the_version_sorts_tester_builds_before_the_release():
    version = (PACKAGING / "VERSION").read_text().strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    result = subprocess.run(["dpkg", "--compare-versions", version + "~test2", "lt", version])
    assert result.returncode == 0


def test_bundled_libraries_are_the_tested_versions():
    tested = pins(ROOT / "requirements.txt")
    bundled = pins(PACKAGING / "requirements.txt") | pins(PACKAGING / "constraints.txt")
    assert bundled["pyside6-essentials"] == bundled["shiboken6"] == tested["pyside6"]
    for name in ("pykeepass", "argon2-cffi", "cryptography", "secretstorage", "jeepney"):
        assert bundled[name] == tested[name], name


def test_the_menu_entry_matches_the_window():
    app_id = tray.DESKTOP_FILE_NAME                                # the window's app id
    assert app_id == "com.honeyhenhomestead.Everstead"
    entry = configparser.ConfigParser(interpolation=None)
    entry.optionxform = str
    entry.read(PACKAGING / f"{app_id}.desktop")
    desktop = entry["Desktop Entry"]
    assert desktop["Exec"] == "everstead" and desktop["Icon"] == app_id
    assert desktop["StartupWMClass"] == app_id and desktop["Terminal"] == "false"
    build = (PACKAGING / "build-deb.sh").read_text()
    assert f"APP_ID={app_id}" in build and "apps/$APP_ID.png" in build and "apps/$APP_ID.svg" in build


def test_the_software_app_listing():                               # AppStream (Dec 14)
    import xml.etree.ElementTree as ET

    app_id = tray.DESKTOP_FILE_NAME
    root = ET.parse(PACKAGING / f"{app_id}.metainfo.xml.in").getroot()
    assert root.get("type") == "desktop-application"
    assert root.findtext("id") == app_id
    assert root.find("launchable").text == f"{app_id}.desktop"
    # The Software app's Uninstall needs the package name: the app id has no
    # ".desktop" ending, so GNOME Software can't find the package from the file.
    assert root.findtext("pkgname") == "everstead"
    # Everstead was Horizon before 0.6.0: the Software app treats it as the same app.
    assert root.findtext("replaces/id") == "com.honeyhenhomestead.Horizon"
    assert root.findtext("url[@type='homepage']") == "https://honeyhenhomestead.com/everstead"
    assert root.findtext("project_license") == "GPL-3.0-or-later"
    assert root.find("developer").findtext("name") == "Michael L. Moore"
    assert root.findtext("update_contact") == "support@honeyhenhomestead.com"
    assert "support@honeyhenhomestead.com" in ET.tostring(root.find("description"), encoding="unicode")
    assert root.find("releases/release").get("version") == "@VERSION@"
    assert "$ROOT/usr/share/metainfo/$APP_ID.metainfo.xml" in (PACKAGING / "build-deb.sh").read_text()


def test_the_package_refreshes_the_menu_and_icons():               # Dec 14
    for script in ("postinst", "postrm"):
        text = (PACKAGING / "debian" / script).read_text()
        assert "update-desktop-database -q /usr/share/applications || true" in text
        assert "gtk-update-icon-cache -q -f -t /usr/share/icons/hicolor || true" in text
        assert "appstreamcli refresh-cache --force >/dev/null 2>&1 || true" in text


def test_removal_runs_only_the_package_cleanup():
    prerm = (PACKAGING / "debian" / "prerm").read_text()
    helper = (ROOT / "helper" / "everstead-helper").read_text()
    assert '[ "$1" = "remove" ]' in prerm                           # never on upgrade
    assert re.findall(r"everstead-helper (\w+)", prerm) == ["package_cleanup"]
    assert ('PACKAGE_HANDLERS = {"package_cleanup": do_package_cleanup, '
            '"package_migrate": do_package_migrate}') in helper
    # Moving Horizon's system records runs only after installing (never on removal).
    postinst = (PACKAGING / "debian" / "postinst").read_text()
    assert re.findall(r"everstead-helper (\w+)", postinst) == ["package_migrate"]
    postrm = (PACKAGING / "debian" / "postrm").read_text()
    assert '[ "$1" = "purge" ]' in postrm
    assert "home" not in postrm.split('"purge" ]')[1]               # never anyone's home folder


def test_the_launcher_runs_the_installed_copy_with_its_own_libraries():
    launcher = (PACKAGING / "everstead").read_text()
    assert "exec /usr/bin/python3 -s /opt/everstead/main.py" in launcher
    main = (ROOT / "main.py").read_text()
    assert main.index('_bundled_libraries = Path(__file__).resolve().parent / "lib"') < main.index(
        "from PySide6")


def test_the_package_shows_only_the_public_support_address():
    build = (PACKAGING / "build-deb.sh").read_text()
    assert 'MAINTAINER="Everstead <support@honeyhenhomestead.com>"' in build
    assert "user.email" not in build                               # never a personal address


def test_horizon_is_gpl_3():
    copyright = (PACKAGING / "debian" / "copyright").read_text()
    first = copyright.split("\n\n")[1]
    assert "Files: *" in first and "License: GPL-3+" in first and "or (at your option)" in first
    assert "Copyright: 2026 Michael L. Moore <support@honeyhenhomestead.com>" in first
    assert "all-rights-reserved" not in copyright
    assert (ROOT / "LICENSE").read_text().lstrip().startswith("GNU GENERAL PUBLIC LICENSE")


def test_the_dnscrypt_note_follows_dnscrypt_proxy():
    """Kept on remove; dropped on purge, or when dnscrypt-proxy is gone (Dec 14)."""
    triggers = (PACKAGING / "debian" / "triggers").read_text()
    assert "interest-noawait /usr/sbin/dnscrypt-proxy" in triggers
    postinst = (PACKAGING / "debian" / "postinst").read_text()
    assert '[ "$1" = "triggered" ]' in postinst
    assert "[ ! -e /usr/sbin/dnscrypt-proxy ]" in postinst
    assert "rm -f /etc/everstead/shield/installed-by-everstead" in postinst
    assert "rm -rf /etc/everstead /var/lib/everstead /etc/horizon /var/lib/horizon" in (PACKAGING / "debian" / "postrm").read_text()
    assert '"$PACKAGING/debian/triggers" "$ROOT/DEBIAN/triggers"' in (PACKAGING / "build-deb.sh").read_text()


def test_everstead_replaces_horizon():                             # Dec 19
    """Installing everstead cleanly takes over a PC with horizon 0.5.x."""
    control = (PACKAGING / "debian" / "control.in").read_text()
    assert "Package: everstead\n" in control
    assert "Replaces: horizon (<< 0.6.0~)\n" in control
    assert "Conflicts: horizon (<< 0.6.0~)\n" in control
    assert "Provides: horizon (= @VERSION@)\n" in control
    version = tuple(int(n) for n in (PACKAGING / "VERSION").read_text().strip().split("~")[0].split("."))
    assert version >= (0, 6, 0)                                   # Replaces horizon below 0.6.0
    build = (PACKAGING / "build-deb.sh").read_text()
    assert 'APP="$ROOT/opt/everstead"' in build
    assert 'ln -s everstead "$ROOT/usr/bin/horizon"' in build        # 0.6.x only
    assert '"$ROOT/usr/libexec/everstead/everstead-helper"' in build
    assert "com.honeyhenhomestead.everstead.policy" in build
    assert "horizon-helper" not in build and "org.horizon" not in build


def test_one_deb_runs_on_every_supported_python():                # Dec 23 (Ubuntu 26.04)
    """Ubuntu 26.04 has Python 3.14: no upper limit, and nothing bundled that is built
    for one Python version. lxml and cffi come from the system instead."""
    control = (PACKAGING / "debian" / "control.in").read_text()
    depends = next(line for line in control.splitlines() if line.startswith("Depends:"))
    assert "python3 (>= 3.12)" in depends and "<<" not in depends
    for name in ("python3-lxml", "python3-cffi", "python3-cffi-backend"):
        assert re.search(rf"[ ,]{name}(,|$)", depends), name
    build = (PACKAGING / "build-deb.sh").read_text()
    removed = build.split('rm -rf "$APP/lib/bin"', 1)[1].split("QT=", 1)[0]
    for part in ("lib/lxml ", "lib/cffi ", "lib/_cffi_backend.*", "lib/pycparser "):
        assert part in removed, part
    # Only lib/py312 (onnxruntime for plain-language search, 0.6.26) may be built
    # for one version: it's loaded only on 3.12; other versions use older matching.
    check = build.index("find \"$APP\" -path \"$APP/lib/py3*\" -prune -o -name '*.cpython-3*' -print")
    assert build.index("-name __pycache__") < check < build.index("dpkg-deb --root-owner-group")
    assert "exit 1" in build[check:check + 400]
    assert re.search(rf"[ ,]python3-numpy(,|$)", depends)
    assert '--target "$APP/lib/py312" -r "$PACKAGING/requirements-py312.txt"' in build
    assert (PACKAGING / "requirements-py312.txt").read_text().count("==") == 1
