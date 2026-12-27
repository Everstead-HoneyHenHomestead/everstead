"""Which drive answer a question is about (0.6.33).

"where's my usb", "eject the flash drive", "usb is read only", "usb not
showing", "format my thumb drive", "play a dvd", "open the tray". Home then
shows the drive card for that answer (horizon/drive_help.py fills it in).

Only picks an answer id. It never runs anything.
"""

from __future__ import annotations

import re

from horizon.assistant.matcher import normalise

USB_INTENT = {
    "where": "usb_where",
    "eject": "usb_eject",
    "read_only": "usb_read_only",
    "not_showing": "usb_not_showing",
    "format": "usb_format",
}
DISC_INTENT = "disc_drive"
# "Where's my C: drive", "This PC": Linux has no drive letters (tester, Dec 27, 0.6.38).
LETTERS_INTENT = "drive_letters"
INTENTS = frozenset(USB_INTENT.values()) | {DISC_INTENT, LETTERS_INTENT}
SPACE_INTENT = "free_space"

# Things people call a USB drive or memory card.
USB_NOUNS = (
    "usb stick", "usb drive", "usb key", "usb flash drive", "usb memory", "usb", "flash drive",
    "flashdrive", "thumb drive", "thumbdrive", "pen drive", "pendrive", "memory stick", "jump drive",
    "external drive", "external hard drive", "external hdd", "external ssd", "external disk",
    "portable drive", "portable hard drive", "sd card", "micro sd", "microsd", "memory card",
    "card reader", "stick",
)
# "E: drive", "D drive": Windows letters for a plugged-in drive.
DRIVE_LETTER = re.compile(r"\b[d-k] ?(?::|drive\b)")

# C: is always the Windows drive; D: is often a second one. "This PC" and "My
# Computer" are where Windows lists them.
WINDOWS_LETTER = re.compile(r"\b[cd] ?(?::|drive\b)|\bdrive letters?\b|\bthis pc\b")
MY_COMPUTER = re.compile(r"^(?:where is |where s |where are |open |find |show me |how do i open |how do i find )?"
                         r"(?:the )?(?:my computer|my pc|this computer)(?: icon| window| folder)?$")

# "my C: drive is full" is the free-space answer's.
SPACE = re.compile(r"\b(?:full|space|storage|clean|cleanup|free up|freeing|almost full|running out)\b")

DISC_NOUNS = ("cd", "dvd", "dvds", "cds", "disc", "discs", "blu ray", "bluray", "cd drive", "dvd drive",
              "cd rom", "cdrom", "disc drive", "disc tray", "cd tray", "dvd player", "music cd", "audio cd")
TRAY = re.compile(r"\b(open|close|eject)\b.*\btray\b|\btray\b.*\b(open|won t|stuck)\b")

# Not about a drive at all, or another answer already covers it.
NOT_DRIVES = re.compile(
    r"\b(rescue|bootable|boot|install linux|installer|live usb|printer|mouse|keyboard|headset|"
    r"headphones|microphone|webcam|camera|tether|tethering|hub|charger|charging|phone|"
    r"controller|gamepad|wifi|wi fi|bluetooth|dongle|speaker|cable modem|stick figure|"
    r"joystick|hockey|fire stick|firestick)\b")

EJECT = re.compile(r"\b(eject|unplug|safely remove|safe to remove|remove safely|take out|pull out|"
                   r"safely|disconnect)\b")
FORMAT = re.compile(r"\b(format|formatting|reformat|wipe|erase|clean out completely)\b")
# "can't", "cannot", "won't", "doesn't", "isn't" (Home's normalise writes "can not", "will not").
NEG = r"(?:can not|can t|cannot|will not|won t|does not|doesn t|do not|don t|is not|isn t|not|no longer)"
READ_ONLY = re.compile(
    r"\b(read only|readonly|write protected|write protect|permission denied|locked|"
    + NEG + r" (?:let me )?(?:save|copy|write|delete|put|move|add|edit))\b")
NOT_SHOWING = re.compile(
    r"\b(" + NEG + r" (?:show|showing|show up|showing up|detected|recogni[sz]ed|recogni[sz]e it|"
    r"working|work|reading|read|appear|appearing|found|see|see it|mount|mounting|open|opening)|"
    r"unreadable|corrupt|corrupted|broken|dead|disappeared|vanished|missing)\b")


SHORT_FORMS = re.compile(r"\b(can|won|isn|doesn|don|aren|wasn|didn|couldn|wouldn)t\b")


def _has(text: str, nouns) -> bool:
    return any(re.search(r"\b" + re.escape(noun) + r"\b", text) for noun in nouns)


def parse(question: str) -> str | None:
    """The drive answer for this question, or None if it isn't about one."""
    text = normalise(question).replace("’", "'").replace("'", " ")
    text = " ".join(re.sub(r"[^a-z0-9:]+", " ", text).split())
    text = SHORT_FORMS.sub(lambda m: m.group(1) + " t", text)      # "cant" -> "can t"
    if not text or NOT_DRIVES.search(text):
        return None
    usb_named = _has(text, USB_NOUNS)
    # "my C: drive is full": the free-space answer (0.6.38).
    if WINDOWS_LETTER.search(text) and SPACE.search(text) and not usb_named:
        return SPACE_INTENT
    if (WINDOWS_LETTER.search(text) or MY_COMPUTER.match(text)) and not usb_named \
            and not EJECT.search(text) and not FORMAT.search(text) and not SPACE.search(text) \
            and len(text.split()) <= 20:
        return LETTERS_INTENT
    if len(text.split()) > 14:
        return None
    disc = _has(text, DISC_NOUNS) or bool(TRAY.search(text))
    usb = _has(text, USB_NOUNS) or bool(DRIVE_LETTER.search(text))
    if disc and not usb:
        return DISC_INTENT
    if not usb:
        return None
    if FORMAT.search(text):
        return USB_INTENT["format"]
    if EJECT.search(text):
        return USB_INTENT["eject"]
    if READ_ONLY.search(text):
        return USB_INTENT["read_only"]
    if NOT_SHOWING.search(text):
        return USB_INTENT["not_showing"]
    # A bare "stick" only counts with a drive-ish word ("usb stick" is caught above).
    if not _has(text, [n for n in USB_NOUNS if n != "stick"]) and not DRIVE_LETTER.search(text):
        return None
    return USB_INTENT["where"]
