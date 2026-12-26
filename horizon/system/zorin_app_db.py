# SPDX-License-Identifier: GPL-3.0-or-later
"""Zorin OS's list of Windows apps and what to use on Linux, read where it is.

Zorin OS ships ``/usr/share/zorin-exec-guard/app_db.json`` in the package
``zorin-exec-guard-app-db`` (GPL-2+, Zorin OS Technologies Ltd). Its own .exe
dialog uses it. Everstead only reads it, on Zorin, while running: it is never
copied, bundled or changed (Dec 26, 0.6.14). Other systems don't have
it, and Everstead uses its own list (horizon/system/windows_alternatives.json).

The file isn't a documented interface, so anything unexpected is skipped and a
missing or broken file just means "no extra names". Never raises.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ZORIN_APP_DB = Path("/usr/share/zorin-exec-guard/app_db.json")
MAX_BYTES = 2_000_000          # the real file is about 126 KB

# Zorin's names sometimes describe the link, not the app ("Dropbox website").
_LINK_WORDS = re.compile(r"\s+(website|webpage|web page|download page|installer|download)$", re.IGNORECASE)
FLATPAK_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$")
PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]{1,80}$")
LAUNCHER = re.compile(r"^[A-Za-z0-9_.+-]{1,120}\.desktop$")


@dataclass(frozen=True)
class ZorinApp:
    """One usable entry: a Linux app (flatpak, package or launcher) and/or a website."""

    name: str                 # "Adobe Photoshop"
    linux_name: str = ""      # the app to use on Linux ("LibreOffice"), "" = the same app
    flatpak_id: str = ""
    package: str = ""
    launcher: str = ""        # "libreoffice-startcenter.desktop"
    web_href: str = ""        # https only
    web_message: str = ""     # Zorin's sentence, e.g. "You can use Microsoft Teams on the web"

    @property
    def has_linux_app(self) -> bool:
        """Something Install apps can install. A launcher alone only opens an app
        that is already there (its install is usually a download from a website)."""
        return bool(self.flatpak_id or self.package)

    @property
    def app_id(self) -> str:
        """The id Everstead's Install apps looks up (a search by name follows if it isn't found)."""
        if self.flatpak_id:
            return self.flatpak_id
        if self.launcher:
            return self.launcher[: -len(".desktop")]
        return self.package


def clean_name(name: str) -> str:
    """ "Dropbox website" -> "Dropbox"; "Adobe Photoshop CS6 installer" -> "Adobe Photoshop CS6"."""
    name = " ".join(str(name or "").split())
    return _LINK_WORDS.sub("", name).strip()


def _text(value, limit: int = 200) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _sentence(text: str) -> str:
    """Zorin's messages have no full stop; Everstead's sentences do."""
    return text + "." if text and text[-1] not in ".!?" else text


def _entry(raw) -> ZorinApp | None:
    if not isinstance(raw, dict):
        return None
    name = clean_name(_text(raw.get("name")))
    if not name or raw.get("noButton"):
        return None                       # e.g. the antivirus note, which names no app
    flatpak = raw.get("flatpak") if isinstance(raw.get("flatpak"), dict) else {}
    flatpak_id = _text(flatpak.get("id"))
    if not FLATPAK_ID.match(flatpak_id) or _text(flatpak.get("remote")) not in ("", "flathub"):
        flatpak_id = ""
    package = _text(raw.get("apt"))
    package = package if PACKAGE.match(package) else ""
    launcher = _text(raw.get("desktopLauncher"))
    launcher = launcher if LAUNCHER.match(launcher) else ""
    web = raw.get("webLink") if isinstance(raw.get("webLink"), dict) else {}
    href = _text(web.get("href"), 300)
    href = href if re.match(r"^https://[A-Za-z0-9.-]+(/\S*)?$", href) else ""
    alternative = raw.get("alternative") if isinstance(raw.get("alternative"), dict) else {}
    linux_name = clean_name(_text(alternative.get("name")))
    if linux_name.lower().startswith("on "):        # "on Steam": a place, not an app
        linux_name = ""
    app = ZorinApp(name=name, linux_name=linux_name, flatpak_id=flatpak_id, package=package,
                   launcher=launcher, web_href=href, web_message=_sentence(_text(raw.get("mainMessage"), 300)))
    if not app.has_linux_app and not app.web_href:
        return None
    return app


def load(path: Path = ZORIN_APP_DB) -> list[ZorinApp]:
    """Zorin's entries that name an app and give a Linux app or a website; [] if
    the file is missing, too big or not what Everstead expects."""
    try:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    if not isinstance(data, list):
        return []
    apps = []
    for raw in data:
        try:
            app = _entry(raw)
        except Exception:
            app = None
        if app is not None:
            apps.append(app)
    return apps
