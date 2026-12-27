# SPDX-License-Identifier: GPL-3.0-or-later
"""Plain task words in Home search: "email", "internet", "music", "calculator"…
(Dec 26, 0.6.15).

Each opens the app this computer uses for that job: the system's default
where one is set (horizon/system/default_apps.py), otherwise a well-known app
that is installed. If there's none, Everstead suggests a free one; "Get" opens
it in Install apps, where installing has its own approval card.

Only when the question is just the task word, give or take a few everyday
words ("open my email", "play music", "take a screenshot"). "my documents",
"my photos" and "my files" still open those folders, and "camera permissions"
or "internet not working" still get their own answers. These come before the
Windows-app answers, so "photos" never means Windows Photos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from horizon.assistant.matcher import normalise
from horizon.system import default_apps

# Everyday words around a task word. "my" only counts where it can't mean a
# folder ("check my email" yes; "my documents" is the Documents folder).
FILLER = frozenset("""
    open start launch run use show me the a an app application program i want wanna to need default
    check read send write play listen watch view see look at take make new please do can how some
    browse go on surf get where is quick let s
""".split())


@dataclass(frozen=True)
class Task:
    key: str
    words: tuple[str, ...]            # the task words, as normalised phrases
    label: str                        # "email app"
    mime: str = ""                    # the system default for this kind of file or link
    known: tuple[str, ...] = ()       # well-known apps, in order
    install: dict | None = None       # {"id", "name"}: a free one to suggest
    folder: str = ""                  # a folder word for folder_for ("pictures")
    my_ok: bool = True                # "my email" still means the app
    page: str = ""                    # an Everstead page offered too
    tip: str = ""                     # said whether or not an app is found
    note: str = ""                    # said after the answer, always
    app_tips: tuple[tuple[str, str], ...] = ()   # (desktop id, where to look in that app)
    # Names that mean this task wherever they are in the question ("does norton
    # work on linux", "download malwarebytes"; 0.6.38). Only distinctive names.
    brands: tuple[str, ...] = ()


TASKS: tuple[Task, ...] = (
    Task("email", ("email", "e mail", "emails", "mail", "my mail", "inbox"), "email app",
         mime="x-scheme-handler/mailto",
         known=("thunderbird.desktop", "thunderbird_thunderbird.desktop", "org.mozilla.Thunderbird.desktop",
                "net.thunderbird.Thunderbird.desktop", "org.gnome.Evolution.desktop", "org.gnome.Geary.desktop",
                "org.kde.kmail2.desktop"),
         install={"id": "org.mozilla.Thunderbird", "name": "Thunderbird"}),
    # "contacts", "address book" (0.6.24). Thunderbird keeps them in its Address Book.
    Task("contacts", ("contacts", "contact", "my contacts", "contact list", "address book",
                      "addressbook", "address books", "rolodex", "phone numbers", "phone book",
                      "phonebook"), "contacts app",
         known=("org.gnome.Contacts.desktop", "gnome-contacts.desktop", "org.kde.kaddressbook.desktop",
                "thunderbird.desktop", "thunderbird_thunderbird.desktop", "org.mozilla.Thunderbird.desktop",
                "net.thunderbird.Thunderbird.desktop", "org.gnome.Evolution.desktop"),
         install={"id": "org.gnome.Contacts", "name": "GNOME Contacts"},
         note="Want them kept in sync with a Google or Nextcloud account? "
              "Add the account in Settings → Online Accounts.",
         app_tips=tuple((i, "Your contacts are in its Address Book.") for i in (
             "thunderbird.desktop", "thunderbird_thunderbird.desktop", "org.mozilla.Thunderbird.desktop",
             "net.thunderbird.Thunderbird.desktop")) + (
             ("org.gnome.Evolution.desktop", "Your contacts are under Contacts at the bottom left."),)),
    Task("browser", ("internet", "the internet", "browser", "web browser", "internet browser", "web",
                     "the web", "internet explorer"), "web browser",
         mime="x-scheme-handler/https",
         known=("firefox.desktop", "firefox_firefox.desktop", "org.mozilla.firefox.desktop",
                "google-chrome.desktop", "com.google.Chrome.desktop", "chromium.desktop",
                "chromium_chromium.desktop", "org.chromium.Chromium.desktop", "brave-browser.desktop",
                "com.brave.Browser.desktop", "io.gitlab.librewolf-community.desktop"),
         install={"id": "org.mozilla.firefox", "name": "Firefox"}),
    Task("music", ("music", "songs"), "music player", mime="audio/mpeg",
         known=("org.gnome.Rhythmbox3.desktop", "rhythmbox.desktop", "org.gnome.Music.desktop",
                "io.bassi.Amberol.desktop", "org.kde.elisa.desktop", "org.videolan.VLC.desktop", "vlc.desktop"),
         install={"id": "org.gnome.Rhythmbox3", "name": "Rhythmbox"}, folder="music", my_ok=False),
    Task("photos", ("photos", "photo", "pictures", "picture", "images"), "picture viewer", mime="image/jpeg",
         known=("org.gnome.Loupe.desktop", "org.gnome.eog.desktop", "eog.desktop", "org.gnome.Shotwell.desktop",
                "org.kde.gwenview.desktop", "xviewer.desktop", "ristretto.desktop"),
         install={"id": "org.gnome.Loupe", "name": "Image Viewer"}, folder="pictures", my_ok=False),
    Task("videos", ("videos", "video", "movies", "movie", "films"), "video player", mime="video/mp4",
         known=("org.gnome.Showtime.desktop", "org.gnome.Totem.desktop", "totem.desktop",
                "org.videolan.VLC.desktop", "vlc.desktop", "io.github.celluloid_player.Celluloid.desktop",
                "celluloid.desktop"),
         install={"id": "org.videolan.VLC", "name": "VLC"}, folder="videos", my_ok=False),
    Task("documents", ("documents", "document", "word processor", "a document", "wordpad", "word pad"),
         "word processor",
         mime="application/vnd.oasis.opendocument.text",
         known=("libreoffice-writer.desktop", "org.libreoffice.LibreOffice.writer.desktop",
                "libreoffice-startcenter.desktop", "org.libreoffice.LibreOffice.desktop",
                "org.onlyoffice.desktopeditors.desktop"),
         install={"id": "org.libreoffice.LibreOffice", "name": "LibreOffice"}, folder="documents", my_ok=False),
    Task("spreadsheet", ("spreadsheet", "spreadsheets"), "spreadsheet app",
         mime="application/vnd.oasis.opendocument.spreadsheet",
         known=("libreoffice-calc.desktop", "org.libreoffice.LibreOffice.calc.desktop",
                "libreoffice-startcenter.desktop", "org.libreoffice.LibreOffice.desktop",
                "org.onlyoffice.desktopeditors.desktop"),
         install={"id": "org.libreoffice.LibreOffice", "name": "LibreOffice"}),
    Task("notes", ("notes", "note", "notepad", "note pad", "text editor", "text file", "a note"), "text editor",
         mime="text/plain",
         known=("org.gnome.TextEditor.desktop", "org.gnome.gedit.desktop", "gedit.desktop", "xed.desktop",
                "org.xfce.mousepad.desktop", "mousepad.desktop", "pluma.desktop", "org.kde.kate.desktop",
                "org.kde.kwrite.desktop"),
         install={"id": "org.gnome.TextEditor", "name": "Text Editor"}),
    Task("sticky", ("sticky notes", "sticky note", "stickies", "post it notes", "post its"), "sticky notes app",
         known=("com.vixalien.sticky.desktop", "xpad.desktop", "indicator-stickynotes.desktop",
                "org.kde.knotes.desktop"),
         install={"id": "com.vixalien.sticky", "name": "Sticky Notes"}),
    Task("calculator", ("calculator", "calc"), "calculator",
         known=("org.gnome.Calculator.desktop", "gnome-calculator.desktop", "org.kde.kcalc.desktop",
                "galculator.desktop", "mate-calc.desktop", "qalculate-gtk.desktop"),
         install={"id": "org.gnome.Calculator", "name": "Calculator"}),
    Task("camera", ("camera", "webcam", "web cam"), "camera app",
         known=("org.gnome.Snapshot.desktop", "org.gnome.Cheese.desktop", "cheese.desktop",
                "org.kde.kamoso.desktop", "guvcview.desktop"),
         install={"id": "org.gnome.Snapshot", "name": "Camera"}),
    Task("screenshot", ("screenshot", "screenshots", "screen shot", "screen capture", "picture of my screen",
                        "picture of the screen"), "screenshot app",
         known=("org.gnome.Screenshot.desktop", "gnome-screenshot.desktop", "org.kde.spectacle.desktop",
                "org.flameshot.Flameshot.desktop", "xfce4-screenshooter.desktop", "mate-screenshot.desktop"),
         tip="Press the Print Screen key (PrtSc) on your keyboard to take a screenshot."),
    Task("files", ("files", "file manager", "file browser", "file explorer", "windows explorer", "explorer",
                   "this pc", "my computer", "computer"), "file manager", mime="inode/directory",
         known=("org.gnome.Nautilus.desktop", "nautilus.desktop", "nemo.desktop", "thunar.desktop",
                "org.kde.dolphin.desktop", "caja.desktop", "pcmanfm.desktop"),
         my_ok=False, page="myFiles"),
    Task("monitor", ("task manager", "system monitor", "ctrl alt delete", "ctrl alt del", "control alt delete",
                     "activity monitor", "resource monitor"), "system monitor",
         known=("org.gnome.SystemMonitor.desktop", "gnome-system-monitor.desktop", "io.missioncenter.MissionCenter.desktop",
                "org.kde.plasma-systemmonitor.desktop", "mate-system-monitor.desktop", "xfce4-taskmanager.desktop"),
         install={"id": "io.missioncenter.MissionCenter", "name": "Mission Center"}, page="health",
         tip="To close an app that's stuck, use the system monitor's list of running apps. Everstead's Health page "
             "shows what's slowing your computer."),
    Task("terminal", ("command prompt", "cmd", "powershell", "terminal", "command line", "console", "dos prompt"),
         "Terminal",
         known=("org.gnome.Terminal.desktop", "org.gnome.Console.desktop", "org.gnome.Ptyxis.desktop",
                "org.kde.konsole.desktop", "xfce4-terminal.desktop", "mate-terminal.desktop", "terminator.desktop",
                "xterm.desktop"),
         install={"id": "org.gnome.Console", "name": "Console"},
         tip="The Terminal is Linux's command line, for experts. You never need it for anything Everstead does."),
    Task("pdf", ("pdf", "pdfs", "pdf reader", "pdf viewer", "a pdf"), "PDF viewer", mime="application/pdf",
         known=("org.gnome.Papers.desktop", "org.gnome.Evince.desktop", "evince.desktop", "org.kde.okular.desktop",
                "xreader.desktop", "atril.desktop"),
         install={"id": "org.gnome.Papers", "name": "Document Viewer"}),
    Task("trash", ("recycle bin", "trash", "rubbish bin", "deleted files", "bin"), "file manager",
         mime="inode/directory", known=("org.gnome.Nautilus.desktop", "nautilus.desktop", "nemo.desktop", "thunar.desktop",
                "org.kde.dolphin.desktop", "caja.desktop", "pcmanfm.desktop"),
         tip="Deleted files go to the Trash. Open Files and choose Trash on the left to get them back."),
    # Windows features with nothing to install: where they are on Linux.
    Task("control", ("control panel", "control centre", "control center"), "",
         page="settings", tip="Everstead's Settings is the place for this. It also opens your computer's own "
                              "settings: display, sound, network, printers and more."),
    Task("devices", ("device manager", "devices and printers"), "", page="devices",
         tip="Everstead's Devices page shows what's connected to your computer and whether it's working."),
    Task("start", ("start menu", "start button", "windows key"), "", page="applications",
         tip="Press the Super key (the one with the Windows logo), or click the menu button at the corner of the "
             "taskbar, to see all your apps. Everstead's Applications page lists them too."),
    Task("registry", ("regedit", "registry", "registry editor"), "", page="settings",
         tip="Linux has no registry. Each app keeps its own settings, and Everstead's Settings opens your "
             "computer's ones."),
    Task("defrag", ("defrag", "defragment", "defragmenter", "disk defragmenter", "optimize drives"), "",
         page="health", tip="Linux doesn't need defragmenting: it keeps files tidy by itself. Everstead's Health "
                            "page shows how much space you have."),
    Task("antivirus", ("antivirus", "anti virus", "windows defender", "defender", "virus scan", "virus scanner"), "",
         page="health", tip="Windows viruses can't run on Linux, so Windows security programs (Malwarebytes, Norton, "
                            "McAfee and the like) aren't needed here, and most don't run. Keep your updates on and "
                            "get apps from Install apps, and your computer stays safe. Health shows whether updates "
                            "are waiting.",
         # Windows security programs (tester, Dec 27, 0.6.38: "malwarebytes" gave Closest matches).
         brands=("malwarebytes", "malware bytes", "norton", "norton 360", "mcafee", "mc afee", "avast", "avg",
                 "kaspersky", "bitdefender", "bit defender", "windows defender", "microsoft defender", "eset",
                 "avira", "webroot", "trend micro", "sophos", "panda antivirus", "total av", "totalav")),
    Task("power", ("shut down", "shutdown", "turn off", "power off", "restart", "reboot", "log out", "sign out",
                   "log off"), "",
         tip="Click the power icon at the corner of the taskbar (the system menu) to restart, shut down or "
             "log out."),
    Task("backup", ("backup", "backups", "back up", "file history", "backup my files", "back up my files"),
         "backup app",
         known=("org.gnome.DejaDup.desktop", "deja-dup.desktop", "org.kde.kbackup.desktop", "pika-backup.desktop",
                "org.gnome.World.PikaBackup.desktop"),
         install={"id": "org.gnome.DejaDup", "name": "Backups"},
         tip="Backups copies your files to another drive or online, and gets them back. A restore point "
             "(ask \"make a restore point\") covers your system settings and apps instead."),
    Task("usb", ("usb", "usb stick", "usb drive", "flash drive", "memory stick", "thumb drive", "external drive",
                 "sd card"), "", page="devices",
         tip="Plug it in: it shows up on the left of My Files, and on Everstead's Devices page."),
    Task("clipboard", ("clipboard", "copy and paste", "copy paste"), "",
         tip="Copy with Ctrl+C and paste with Ctrl+V, the same as on Windows. Right-click works too."),
    Task("store", ("microsoft store", "windows store"), "", page="installApps",
         tip="On Linux, apps come from Everstead's Install apps page. It's free and checks each app's source."),
)


def task_for(question: str) -> Task | None:
    """The task a question is just the word for, or None."""
    words = re.findall(r"[a-z0-9]+", normalise(question))
    if not words or len(words) > 8:
        return None
    for task in TASKS:
        for brand in task.brands:
            named = brand.split()
            if any(words[start:start + len(named)] == named for start in range(len(words) - len(named) + 1)):
                return task
    for task in TASKS:
        for phrase in task.words:
            named = phrase.split()
            for start in range(len(words) - len(named) + 1):
                if words[start:start + len(named)] != named:
                    continue
                rest = words[:start] + words[start + len(named):]
                allowed = FILLER | ({"my"} if task.my_ok else set())
                if all(word in allowed for word in rest):
                    return task
    return None


def resolve(task: Task, default_for: Callable[[str], str] = default_apps.default_desktop_id,
            installed: Callable = default_apps.installed_app,
            is_browser: Callable[[str], bool] = default_apps.is_web_browser) -> dict:
    """What the answer offers for ``task`` on this computer, as plain data."""
    if not task.label:                  # a pointer, nothing to open or install
        return {"task": task.key, "label": "", "open": None, "install": None, "folder": task.folder,
                "page": task.page, "answer": task.tip}
    candidates = []
    default = default_for(task.mime) if task.mime else ""
    # A web browser set as the default for pictures or music is usually an
    # accident (a browser claimed the file type): use a real viewer then.
    if default and (task.key == "browser" or not is_browser(default)):
        candidates.append(default)
    candidates.extend(i for i in task.known if i not in candidates)
    desktop_id, name = installed(candidates)
    if desktop_id:
        answer = (f"Here's your {name}." if name.lower() in (task.label.lower(), task.label.split()[0].lower())
                  else f"Here's your {task.label}: {name}.")
        if task.tip:
            answer = f"{task.tip} Or use {name}."
    elif task.tip:
        answer = task.tip
    elif task.install:
        article = "an" if task.label[0] in "aeiou" else "a"
        answer = (f"You don't have {article} {task.label} yet. {task.install['name']} is a free one: "
                  "you can get it in Install apps.")
    else:
        answer = f"Everstead couldn't find a {task.label} on this computer."
    app_tip = dict(task.app_tips).get(desktop_id, "") if desktop_id else ""
    for extra in (app_tip, task.note):
        if extra:
            answer = f"{answer} {extra}"
    return {
        "task": task.key,
        "label": task.label,
        "open": {"id": desktop_id, "name": name} if desktop_id else None,
        "install": dict(task.install) if task.install and not desktop_id else None,
        "folder": task.folder,
        "page": task.page,
        "answer": answer,
    }


class TaskApps:
    """Home search's task words (asked off the GUI thread)."""

    def __init__(self, default_for: Callable[[str], str] = default_apps.default_desktop_id,
                 installed: Callable = default_apps.installed_app,
                 is_browser: Callable[[str], bool] = default_apps.is_web_browser) -> None:
        self._default_for = default_for
        self._installed = installed
        self._is_browser = is_browser

    def by_key(self, key: str) -> dict | None:
        """The answer for one task ("files", "browser"), or None."""
        task = next((t for t in TASKS if t.key == key), None)
        if task is None:
            return None
        try:
            return resolve(task, self._default_for, self._installed, self._is_browser)
        except Exception:
            return None

    def find(self, question: str) -> dict | None:
        task = task_for(question)
        if task is None:
            return None
        try:
            return resolve(task, self._default_for, self._installed, self._is_browser)
        except Exception:
            return None
