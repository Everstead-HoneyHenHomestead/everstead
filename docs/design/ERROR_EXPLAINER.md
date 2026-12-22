# Error explainer

Status: **approved Dec 5, 2026. Not built yet.**

Decisions: 1a errors come from pasting and from a "Recent problems" list built from the
PC's own logs · 2a never looked up online · 3a a built-in list of about 60 common errors; anything else gets
an honest "I don't recognise this one" with safe general steps · 4a "Copy for a help
forum" removes personal details first.

## Goal

Turn a scary error into plain English: what it means, how serious it is, and what to do,
with an Everstead fix where one exists. Nothing leaves the PC.

## Where errors come from (decision 1a)

- **Paste:** in the Home command bar (long or multi-line text that looks like an error is
  treated as "explain this"), and in a new Help topic / page "Explain an error".
- **Recent problems** (a section on Health, and "what went wrong?" in the command bar):
  - the journal for the last 24 hours, priority error and worse, from the user's own
    session, plus system messages if the user may read them (adm or systemd-journal
    group); if not, it says so plainly;
  - crash reports the user owns (`/var/crash/*.crash`, and the desktop's crash records
    where present), read only for the program name and time;
  - grouped and de-duplicated ("Battle.net crashed 3 times today"), noise filtered out
    (known harmless messages are listed in the data file, not shown);
  - read only through the system layer, never modified, never sent anywhere.

## Explanations (decision 3a)

`horizon/system/error_patterns.json`: about 60 patterns, each with:
- what to match (simple, bounded regular expressions, tested against real samples);
- a plain-English title and explanation;
- how serious: "Nothing to worry about", "Worth a look", "Needs attention";
- what to do, as plain steps;
- optional: an Everstead action id (Cleanup, Reconnect, Restart the Settings app, Check for
  updates…) or an Everstead page to open.

Starting set (examples): disk or partition full; permission denied; read-only file system;
package manager busy (dpkg/apt lock); broken packages; unmet dependencies; repository not
signed or unreachable; DNS failure; network unreachable; out of memory / OOM killer;
segmentation fault / app crashed; core dumped; GPU / driver failed to load; Wayland or X
display errors; missing library (`.so` not found); command not found; Python traceback;
Flatpak / Snap errors; Wine / Proton errors; USB device errors; disk I/O errors (serious,
suggests checking the drive); file system needs checking; overheating / thermal
throttling; Bluetooth and Wi-Fi firmware messages; sound (PipeWire) errors; certificate
errors; time not synced.

Anything not on the list: **"I don't recognise this one."** Then safe general steps
(restart the app, check for updates, copy for a help forum). Never a guess presented as a
diagnosis.

## Sharing (decision 4a)

"Copy for a help forum" puts a cleaned copy on the clipboard, with:
- the username and home folder path replaced (`/home/alex` → `/home/USER`);
- the computer's name, email addresses, IP and MAC addresses, and long hex/serial-like
  ids replaced with placeholders;
- a short header: distro and version, desktop, and Everstead's plain-English reading.
The user sees exactly what will be copied before copying.

## Privacy

- Logs, crash reports and pasted text are never stored beyond what's needed to show them
  and never sent anywhere (principle 2).
- Pasted text is only analysed, never run or opened as a path.

## Multi-distro (CLAUDE.md principle 6)

Journal access, crash report folders and the patterns that differ between distros
(package tools, desktop names) go through `horizon/system/`. Tests use Zorin, Mint and
Pop!_OS samples.
