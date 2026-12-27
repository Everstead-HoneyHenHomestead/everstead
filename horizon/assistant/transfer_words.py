"""Home search: words about moving a file somewhere (0.6.24).

"send video to my phone" clearly means another device or person, so it gets
Send a big file. "move file" or "download" alone could mean three things
(another device, another folder, the internet), so Home asks which.

Plain word rules, no AI and nothing run. Anything longer or different
("download Firefox", "where are my downloads", "move files to free up
space") is left to the phrase library as before.
"""

from __future__ import annotations

import re

from horizon.assistant.matcher import normalise

SEND = "send"       # Send a big file
ASK = "ask"         # "What would you like to do?" with three choices

# Words that only fill a sentence ("how do I send a file").
FILLER = frozenset("""
a an the my some this that these those it them me i you please can could how do
want need to would like will just way best easiest quickest fastest what is
""".split())

# Things a person sends.
OBJECTS = frozenset("""
file files video videos photo photos picture pictures pic pics document documents
movie movies song songs music
""".split())

# Clear "to another device or person" verbs when they come with a thing.
SEND_VERBS = frozenset({"send", "sending", "transfer", "transferring", "share", "sharing"})

# Could mean another device, another folder or the internet.
VAGUE_VERBS = frozenset({"move", "moving", "copy", "copying", "download", "downloading",
                         "upload", "uploading", "transfer", "send", "share"})

# Any word about moving a thing, when a device or person is named.
MOVE_VERBS = SEND_VERBS | VAGUE_VERBS | frozenset({"airdrop"})
# "get", "put" and "sync" count only when a thing is named ("get photos off my
# phone", never "get my phone working"): a thing alone is enough for that.

# Not a file: these stay with the phrase library ("share my screen with a friend").
NOT_FILES = frozenset("""
screen internet wifi connection hotspot location password passwords contacts
app apps game games email emails mail message messages text texts sms number
""".split())

# Size words are all the same ("send a huge video", "transfer a 4GB file").
SIZE_WORDS = frozenset("""
big bigger biggest large larger largest huge giant massive heavy oversized
enormous long kb mb gb tb megabyte megabytes gigabyte gigabytes terabyte terabytes
""".split())
_SIZE = re.compile(r"^\d+(?:kb|mb|gb|tb)?$")       # "4gb", or "2" in "2 gb"
# "too large for email", "too big to email"
EMAIL_WORDS = frozenset({"email", "emails", "mail", "gmail", "outlook", "attach", "attachment"})

# Another device or person.
DEVICES = frozenset("""
phone phones iphone android tablet ipad mobile cellphone smartphone
friend friends someone somebody family mum mom dad son daughter
""".split())
COMPUTERS = frozenset({"computer", "computers", "pc", "pcs", "laptop", "laptops", "mac", "macbook"})
OTHER = frozenset({"another", "other", "different", "second", "new", "old", "between"})

MAX_WORDS = 12


def _words(question: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalise(question).replace("'", ""))


def _names_device(words: list[str]) -> bool:
    if any(word in DEVICES for word in words):
        return True
    # "another computer", "between computers", "my other laptop"
    return any(word in COMPUTERS and index > 0 and words[index - 1] in OTHER
               for index, word in enumerate(words))


def transfer_kind(question: str) -> str:
    """SEND, ASK or "" (not about moving a file; the phrase library decides)."""
    words = _words(question)
    if not words or len(words) > MAX_WORDS:
        return ""
    sized = [w for w in words if w in SIZE_WORDS or _SIZE.match(w)]
    words = [w for w in words if w not in sized]
    things = [w for w in words if w in OBJECTS]
    # "send a large file", "file too large for email": clearly Send a big file.
    if sized and things and (any(w in SEND_VERBS for w in words)
                             or any(w in EMAIL_WORDS for w in words)):
        return SEND
    if any(word in NOT_FILES for word in words):
        return ""
    verbs = [w for w in words if w in MOVE_VERBS]
    things = [w for w in words if w in OBJECTS]
    # "send to my phone", "get photos off my phone", "file to another computer"
    if _names_device(words) and (verbs or things):
        return SEND
    rest = [w for w in words if w not in FILLER]
    if not rest or rest[0] not in VAGUE_VERBS:
        return ""
    if len(rest) == 1:
        return ASK                                      # "transfer", "download"
    if len(rest) == 2 and rest[1] in OBJECTS:
        if rest[0] in SEND_VERBS:
            return SEND                                 # "send video", "transfer photos"
        return ASK                                      # "move file", "copy video"
    return ""
