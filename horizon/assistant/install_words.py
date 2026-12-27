"""Home search: "download firefox", "get vlc", "install gimp", "add steam" (0.6.25).

When the rest of the question names an app, Home offers that app in Install
apps (its "Get" button opens the app's page there, where installing has its
own approval card). The name is looked up in the app catalogs already on this
computer (appstreamcli, the same search Install apps uses: nothing is sent
anywhere). If it isn't an app, Home answers as before ("where are my
downloads" still opens Downloads).
"""

from __future__ import annotations

import re
from typing import Callable, Sequence

from horizon.assistant.matcher import normalise
from horizon.system import software as sw

VERBS = frozenset({"download", "get", "install", "add"})

# Before the verb: "how do I", "I want to", "can I", "where can I".
LEAD = frozenset("""
how do does i can could would like want wanna need to please where is it the a
""".split())

# Around the app's name.
AROUND = frozenset("""
a an the app apps application program software new some this that it my me
on onto for to in of from free latest version please computer pc laptop linux
zorin ubuntu mint here
""".split())

# Not apps, whatever the catalog says ("get rid of", "add a printer").
NOT_APPS = frozenset("""
rid started back help started online internet wifi connected connection updates update
upgrade drivers driver printer printers user users account accounts space storage
file files video videos photo photos picture pictures music song songs movie movies
document documents downloads download virus viruses password passwords device devices
bluetooth keyboard language languages font fonts widget widgets shortcut shortcuts
icon icons wallpaper background screenshot email emails mail
""".split())

MAX_NAME_WORDS = 4


def app_name_in(question: str) -> str:
    """ "how do I download VLC" -> "vlc"; "" when it isn't "<verb> <name>"."""
    words = re.findall(r"[a-z0-9+.]+", normalise(question))
    while words and words[0] in LEAD:
        words = words[1:]
    if len(words) < 2 or words[0] not in VERBS:
        return ""
    rest = [w for w in words[1:] if w not in AROUND]
    if not rest or len(rest) > MAX_NAME_WORDS or any(w in NOT_APPS for w in rest):
        return ""
    return " ".join(rest)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9+]", "", (text or "").lower())


def catalog_match(name: str, entries: Sequence[sw.Entry]) -> sw.Entry | None:
    """The catalog entry that is this app: same name, or the name its id or
    package ends in (org.gimp.GIMP is "gimp"). Apps before add-ons."""
    wanted = _key(name)
    if not wanted:
        return None
    best: tuple[int, sw.Entry] | None = None
    for entry in entries:
        if entry.kind not in ("desktop-application", "desktop", ""):
            continue
        app_id = entry.id.removesuffix(".desktop")
        names = {_key(app_id.rsplit(".", 1)[-1]), _key(entry.package)}
        first_word = _key((entry.name or "").split(" ")[0]) if entry.name else ""
        score = (4 if wanted == _key(entry.name) else 3 if wanted in names
                 else 2 if wanted == first_word else 0)
        if score and (best is None or score > best[0]):
            best = (score, entry)
    return best[1] if best else None


def find_app(name: str, tools: sw.Tools | None = None,
             run: Callable[[list[str]], str] | None = None) -> dict | None:
    """{"id", "name"} of the catalog app called ``name``, or None. Never raises."""
    if not name:
        return None
    try:
        tools = tools or sw.Tools()
        argv = sw.search_argv(tools, name)
        if argv is None:
            return None
        text = run(argv) if run else tools.output(argv, sw.QUICK, ok_codes=(0, 1, 4))
        entry = catalog_match(name, sw.parse_search(text))
    except Exception:
        return None
    if entry is None or not sw.APP_ID.match(entry.id):
        return None
    return {"id": entry.id, "name": " ".join((entry.name or name).split())[:80]}


def install_task(app: dict) -> dict:
    """A task-app style answer ("Get <app>…") for an app from the catalog."""
    return {
        "task": "install",
        "label": "",
        "open": None,
        "install": {"id": app["id"], "name": app["name"]},
        "folder": "",
        "page": "",
        "answer": f"You can get {app['name']} from Install apps.",
    }
