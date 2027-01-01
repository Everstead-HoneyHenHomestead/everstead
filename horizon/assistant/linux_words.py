"""Linux words in plain language, for "what does sudo mean", "what is a distro",
"what's flatpak" (0.6.27). A fixed list: a question about one of these words
gets its answer, and never falls through to "not sure". Nothing is run.

Every answer starts with a one-sentence plain definition of the word (
Dec 27, 0.6.28); then either that word's Everstead answer (with its buttons)
or a short explanation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Word:
    words: tuple[str, ...]          # how people write it
    define: str                     # ONE plain sentence: what the word means (always first)
    more: str = ""                  # a longer explanation after it
    intent: str = ""                # or: the Everstead answer that follows it (with its buttons)


WORDS: tuple[Word, ...] = (
    Word(("sudo",), "\"sudo\" means \"do this as the administrator\".", intent="sudo_password"),
    Word(("root", "superuser", "su"),
         "Root is the administrator account, the one allowed to change the whole system.",
         intent="sudo_password"),
    Word(("admin password", "root password", "administrator password"),
         "The admin password is simply the password you log in with: Linux asks for it before changes.",
         intent="sudo_password"),
    Word(("terminal", "command line", "shell", "bash", "console", "command prompt"),
         "The Terminal is a window where you type commands instead of clicking, like Command Prompt or "
         "PowerShell on Windows.", intent="no_terminal"),
    Word(("proton", "steam play"),
         "Proton is a tool built into Steam that lets many Windows games run on Linux.", intent="games_discord"),
    Word(("wine",),
         "Wine is a tool that lets some Windows programs run on Linux without Windows.",
         more="It works with many programs but not all. For games, Steam's Proton (built on Wine) is the easy way, "
              "and Install apps often has a Linux version of the program you need."),
    Word(("distro", "distribution", "linux distro", "linux distribution", "distros"),
         "A distro (short for distribution) is one complete version of Linux, put together with its own look, "
         "apps and settings. Zorin OS is a distro, and so are Ubuntu and Linux Mint.", intent="what_is_linux"),
    Word(("linux",),
         "Linux is a free operating system, the part that runs your computer, like Windows does.",
         intent="what_is_linux"),
    Word(("zorin", "zorin os", "ubuntu", "linux mint", "mint", "pop os", "pop!_os"),
         "It's a distro: one complete version of Linux, with its own look, apps and settings.",
         intent="what_is_linux"),
    Word(("driver", "drivers"),
         "A driver is the small piece of software that lets your computer talk to a device, like a graphics "
         "card, printer or Wi-Fi chip.", intent="drivers"),
    Word(("firmware",),
         "Firmware is the small program built into a device, like your computer's main board (the BIOS), "
         "a drive or a dock.",
         intent="firmware"),
    Word(("kernel", "linux kernel"),
         "The kernel is the core of the system: the part that talks to your hardware.",
         more="You never need to touch it; updates keep it current."),
    Word(("package", "packages", "deb", ".deb", "deb file", "package manager"),
         "A package is how Linux delivers an app, a bit like a Windows installer.",
         more="You don't need to handle them: Install apps finds and installs apps for you."),
    Word(("apt", "apt get", "apt-get"),
         "apt is the tool behind the scenes that installs and updates apps from your system's own app library.",
         more="Install apps and Software Updates use it for you, so you never need to type it."),
    Word(("repository", "repositories", "repo", "repos", "ppa", "ppas", "software sources"),
         "A repository is a trusted online library of apps that your computer installs from.",
         more="It's like an app store's shelves. Install apps already uses the right ones."),
    Word(("flatpak", "flathub"),
         "Flatpak is a way to install apps that keeps each app in its own box, with only the access it needs.",
         more="Flathub is the big app store for it. Install apps shows when an app comes from Flathub."),
    Word(("snap", "snaps", "snap store"),
         "A snap is another kind of boxed app, from Canonical's Snap Store.",
         more="It works like a Flatpak. Install apps picks the safest source for each app."),
    Word(("appimage", "app image"),
         "An AppImage is a single file that is the whole app, a bit like a portable .exe.",
         more="It runs without installing; Install apps is usually the easier way."),
    Word(("desktop environment", "gnome", "kde", "plasma", "cinnamon", "xfce", "mate"),
         "The desktop environment is the look and layout of your screen: the taskbar, menus and windows.",
         more="It's like the Windows desktop; yours came set up and ready."),
    Word(("mount", "mounted", "mounting", "unmount", "eject"),
         "Mounting means connecting a drive so you can open its files.",
         more="It's like a USB stick showing up as a drive letter on Windows, and it happens by itself when "
              "you plug a drive in."),
    Word(("partition", "partitions"),
         "A partition is a section of a drive, like C: and D: on one disk in Windows.",
         more="You don't need to change them for everyday use."),
    Word(("grub", "boot menu", "bootloader", "boot loader"),
         "GRUB is the menu that can appear when your computer starts, letting you choose a system.",
         more="For example Linux or Windows. You can leave it as it is."),
    Word(("swap", "swap file", "swap space"),
         "Swap is space on the drive the computer uses when the memory is full, like Windows' page file.",
         more="It's set up for you."),
    Word(("home folder", "home directory", "/home"),
         "Your home folder is where your own files live, like C:\\Users\\YourName on Windows.",
         more="My Files opens there."),
    Word(("open source", "free software", "foss", "gpl"),
         "Open source means anyone can read and check an app's code.",
         more="Most Linux apps are open source and free."),
    Word(("timeshift", "snapshot", "snapshots", "restore point"),
         "A snapshot is a restore point for your system, like Windows System Restore.",
         more="Everstead can make one before risky changes when Timeshift is installed."),
)

# "what does X mean", "what is (a/an) X", "what's X", "X meaning", "define X",
# "what is X for", "what does X stand for", "explain X".
_ASKS = (
    re.compile(r"^(?:what|wat)\s+(?:does|do)\s+(?:the\s+word\s+)?(?:a\s+|an\s+|the\s+)?(.+?)\s+(?:mean|means|stand for|do|stands for)\b"),
    re.compile(r"^(?:what|wat)\s*(?:is|s|are|'s)\s+(?:a\s+|an\s+|the\s+)?(.+?)(?:\s+(?:for|in linux|on linux|exactly|anyway))*$"),
    re.compile(r"^(?:define|explain|meaning of)\s+(?:a\s+|an\s+|the\s+)?(.+)$"),
    re.compile(r"^(.+?)\s+(?:meaning|definition)$"),
)


def _clean(text: str) -> str:
    text = text.lower().replace("’", "'").replace("what's", "what is").replace("whats", "what is")
    first = re.split(r"[,?.;!]| and why | and how | and what ", text, maxsplit=1)[0]
    return re.sub(r"\s+", " ", first).strip().strip("\"'")


_BY_WORD = {w: entry for entry in WORDS for w in entry.words}


def word_in(question: str) -> Word | None:
    """The Linux word a "what does X mean" question asks about, or None."""
    text = _clean(question)
    for pattern in _ASKS:
        found = pattern.match(text)
        if not found:
            continue
        asked = found.group(1).strip().strip("\"'")
        asked = re.sub(r"^(?:this|that|these|those)\s+", "", asked)
        if asked in _BY_WORD:
            return _BY_WORD[asked]
        if asked.endswith("s") and asked[:-1] in _BY_WORD:
            return _BY_WORD[asked[:-1]]
    return None


def title_for(word: Word) -> str:
    return word.words[0]


def answer_text(word: Word, then: str = "") -> str:
    """The definition first, then the longer explanation. A leading "Yes." or
    "No." from the word's answer is dropped (it answered a different question),
    and so is a first sentence that repeats the definition."""
    rest = then or word.more
    for opener in ("Yes. ", "No. "):
        if rest.startswith(opener):
            rest = rest[len(opener):]
    if rest.startswith(word.define):
        rest = rest[len(word.define):].lstrip()
    return f"{word.define} {rest}".strip()
