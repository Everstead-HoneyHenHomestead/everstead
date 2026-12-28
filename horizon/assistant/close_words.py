"""Home search: "close Firefox", "force quit spotify", "kill zoom", "Firefox is
frozen", "app not responding" (0.6.29), like Windows' Task Manager "End task".

Only words are read here: which app is meant is decided against the apps
Everstead discovered itself (horizon/app_closer.py), and nothing typed is ever
run. A few names are never closed (Everstead, the desktop, system services, the
root helper); for those Home explains why instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

# "kill zoom", "force close teams": clearly about closing an app.
STRONG = ("force close", "force quit", "force stop", "force kill", "force end", "kill", "end task for",
          "end task", "end the task for", "end process", "terminate")
# "close firefox", "stop spotify": only when it names one of your apps (else "stop updates" would match).
# ("shut down" is the computer's power, never an app.)
WEAK = ("close", "quit", "exit", "stop", "end")

LEAD = ("please", "can you", "could you", "would you", "will you", "can i", "how do i", "how can i",
        "how to", "i want to", "i need to", "i'd like to", "id like to", "help me", "everstead", "just",
        "hey", "ok", "okay", "try to", "lets", "let's", "go ahead and", "you", "me")
TRAIL = ("please", "for me", "right now", "now", "already", "completely", "for good", "immediately",
         "all of it", "all windows", "all its windows", "all the windows", "windows", "window",
         "the app", "the program", "app", "application", "program", "process", "processes",
         "it", "thanks", "thank you", "asap", "quickly")
ARTICLES = ("the", "my", "a", "an", "this", "that", "all", "every")

# "Firefox is frozen", "zoom won't close": the app is stuck.
STUCK = re.compile(
    r"^(?P<name>.+?)\s+(?:is\s+|has\s+|keeps\s+|got\s+|seems\s+|went\s+)?"
    r"(?:frozen|froze|freezing|stuck|hung|hanging|crashed|locked up|not responding|unresponsive|"
    r"isn't responding|isnt responding|is not responding|stopped responding|won't close|wont close|"
    r"will not close|won't quit|wont quit|can't close|cant close|doesn't close|doesnt close|"
    r"won't shut|wont shut)(?:\s+.*)?$")

# Not apps: "my computer is frozen" is about the whole computer.
NOT_APPS = frozenset("""computer pc laptop screen mouse keyboard system everything machine display cursor
internet wifi wi-fi phone sound audio printer page website video it this""".split())
# "stop updates", "stop the noise": things a plain close/stop word is about that
# aren't apps, even when an app's name contains the word ("Software & Updates";
# Dec 27, 0.6.30). "kill"/"force close" still count.
NOT_APP_WORDS = frozenset("""updates update upgrades notifications notification sharing noise noises sound sounds
music video videos audio download downloads downloading upload uploads sync syncing printing tracking ads adverts
popups autoplay timer alarm alarms recording beeping beep fan scrolling ringing buzzing flickering spam emails
messages pinging prompts crashing freezing lagging autocorrect spellcheck""".split())
NOT_APP_OBJECTS = NOT_APP_WORDS | {"screen sharing", "print job", "pop ups", "caps lock", "it", "this", "that",
                                   "everything", "asking for my password"}
# "close an app", "an app is frozen": no app named (the list of running apps).
GENERIC = frozenset("""app apps application applications program programs window windows something
software task tasks process frozen stuck one game""".split())

# Never closed; Home explains instead.
SELF, DESKTOP, SERVICE, HELPER = "self", "desktop", "service", "helper"
PROTECTED: dict[str, tuple[str, ...]] = {
    SELF: ("everstead", "horizon", "this app", "yourself"),
    DESKTOP: ("desktop", "the desktop", "taskbar", "task bar", "panel", "shell", "gnome shell", "gnome-shell",
              "gnome", "cinnamon", "plasma", "plasmashell", "kde", "kwin", "mutter", "muffin", "xorg",
              "xwayland", "wayland", "start menu", "dock", "top bar", "zorin menu", "menu bar", "window manager",
              "explorer", "explorer.exe", "windows explorer", "file explorer process"),
    SERVICE: ("systemd", "dbus", "d-bus", "pipewire", "pulseaudio", "wireplumber", "networkmanager",
              "network manager", "gdm", "polkit", "cups", "keyring", "gnome keyring", "sound server",
              "system service", "system services", "services", "service", "ibus", "tracker", "login",
              "system process", "system processes", "the system", "linux", "kernel", "init"),
    HELPER: ("root helper", "everstead helper", "helper", "pkexec", "admin helper"),
}
EXPLAIN = {
    SELF: "Everstead can't close itself from here. To quit it, choose Quit Everstead in Settings "
          "or in its tray icon's menu.",
    DESKTOP: "That's part of your desktop: the taskbar, menus and windows. Everstead won't close it, because "
             "everything on screen would stop. If the screen seems frozen, wait a minute, or restart your computer.",
    SERVICE: "That's part of the system, the background work that keeps things like sound, Wi-Fi and your login "
             "going. Everstead only closes your apps, never system services. If something isn't working, ask "
             "Everstead about it, for example \"no sound\".",
    HELPER: "Everstead's helper only runs for a moment when you approve a change, and it closes by itself. "
            "There's nothing to close.",
}
_PROTECTED_BY_WORD = {w: kind for kind, words in PROTECTED.items() for w in words}


@dataclass(frozen=True)
class CloseRequest:
    name: str = ""          # what the person called the app ("" when none was named)
    strong: bool = False    # "kill", "force close": clearly about closing
    protected: str = ""     # SELF / DESKTOP / SERVICE / HELPER, or ""
    # "stop updates", "stop the music": sounds like a thing, not an app. Only an
    # app if it's exactly (the start of) one of your apps' names ("Music Player").
    thing: bool = False

    @property
    def vague(self) -> bool:
        return not self.name and not self.protected


SELF_ONLY = ("shut down", "shutdown", "close down", "turn off", "switch off", "get out of", "leave")


def _words(text: str) -> str:
    text = text.lower().replace("’", "'").replace("-", " ").replace(".exe", "")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return " ".join(text.split())


def _strip_lead(text: str) -> str:
    changed = True
    while changed and text:
        changed = False
        for lead in sorted(LEAD, key=len, reverse=True):
            if text == lead or text.startswith(lead + " "):
                text = text[len(lead):].strip()
                changed = True
                break
    return text


def _strip_trail(text: str) -> str:
    changed = True
    while changed and text:
        changed = False
        for trail in sorted(TRAIL, key=len, reverse=True):
            if text == trail and text not in GENERIC:
                return ""
            if text.endswith(" " + trail):
                text = text[: -len(trail) - 1].strip()
                changed = True
                break
    return text


def _name(text: str) -> str:
    text = _strip_trail(text.strip())
    words = text.split()
    while words and words[0] in ARTICLES:
        words.pop(0)
    while words and words[-1] in ("frozen", "stuck", "that's", "thats", "which", "that"):
        words.pop()
    text = " ".join(words)
    if text.endswith(" app") or text.endswith(" program"):
        text = text.rsplit(" ", 1)[0]
    return text


def _protected(name: str) -> str:
    return _PROTECTED_BY_WORD.get(name, "")


def parse(question: str) -> CloseRequest | None:
    """What a "close <app>" question asks, or None if it isn't one."""
    text = _strip_lead(_words(question))
    if not text:
        return None
    # "shut down everstead" (0.6.48): only Everstead itself; "shut down" alone
    # is about the computer, and "turn off <thing>" means a setting.
    for verb in SELF_ONLY:
        if text.startswith(verb + " ") and _protected(_name(text[len(verb):])) == SELF:
            return CloseRequest(name=_name(text[len(verb):]), protected=SELF)
    for verbs, strong in ((STRONG, True), (WEAK, False)):
        for verb in sorted(verbs, key=len, reverse=True):
            if text == verb or text.startswith(verb + " "):
                return _request(text[len(verb):].strip(), strong)
    found = STUCK.match(text)
    if found:
        name = _name(found.group("name"))
        if name in NOT_APPS or name.split()[-1:] and name.split()[-1] in NOT_APPS:
            return None
        return _request(name, False, named_already=True)
    if text in ("not responding", "frozen app", "frozen apps", "frozen program", "stuck app", "stuck program",
                "app frozen", "program frozen", "app stuck", "program stuck", "app not responding",
                "program not responding", "window not responding", "task manager end task"):
        return CloseRequest()
    return None


def _request(rest: str, strong: bool, named_already: bool = False) -> CloseRequest | None:
    name = rest if named_already else _name(rest)
    if not name or name in GENERIC or all(w in GENERIC | set(ARTICLES) for w in name.split()):
        return CloseRequest(strong=strong)
    protected = _protected(name)
    if protected:
        return CloseRequest(name=name, strong=strong, protected=protected)
    if name in NOT_APPS:
        return None
    # "stop updates", "stop the noise", "stop sharing my screen": not an app.
    words = name.split()
    thing = not strong and (name in NOT_APP_OBJECTS or words[0] in NOT_APP_WORDS
                            or (len(words) <= 2 and words[-1] in NOT_APP_WORDS))
    return CloseRequest(name=name, strong=strong, thing=thing)


# ----------------------------------------------------------------------
# Which installed app a name means
# ----------------------------------------------------------------------


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", " and ")).split())


def match_app(name: str, apps: Iterable[tuple[str, str]], exact: bool = False) -> str:
    """The desktop id of the installed app `name` means, or "".

    `apps` is (desktop id, app name) pairs. Best first: the same name, then a
    name that starts with it ("firefox" → "Firefox Web Browser"), then a whole
    word of the name, then the last part of its id ("org.mozilla.firefox").
    exact: only the same name or the start of it."""
    wanted = _plain(name)
    if len(wanted) < 2:
        return ""
    apps = list(apps)
    tiers: list[list[tuple[int, str]]] = [[], [], [], []]
    for desktop_id, app_name in apps:
        plain = _plain(app_name)
        last = _plain(desktop_id.removesuffix(".desktop").split(".")[-1])
        if plain == wanted:
            tiers[0].append((len(plain), desktop_id))
        elif plain.startswith(wanted + " "):
            tiers[1].append((len(plain), desktop_id))
        elif len(wanted) >= 3 and f" {wanted} " in f" {plain} ":
            tiers[2].append((len(plain), desktop_id))
        elif len(wanted) >= 3 and wanted.replace(" ", "") == last.replace(" ", ""):
            tiers[3].append((len(plain), desktop_id))
    for tier in tiers[:2] if exact else tiers:
        if tier:
            return sorted(tier)[0][1]
    return ""
