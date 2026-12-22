# Windows programs

Status: **approved Dec 5, 2026. Not built yet.**

Decisions: 1a run Windows programs through Bottles (Flatpak), not system Wine · 2a a
built-in list of common Windows programs with Linux alternatives · 3a downloaded files
show where they came from and a plain caution · 4a Steam games and non-Steam shortcuts
listed under Games, started through Steam.

## Goal

Answer the Windows switcher's first worry, "will my programs work?", honestly and safely.
Everstead never runs a Windows program just because it was double-clicked.

## Opening a .exe / .msi (My Files, Downloads, Home search)

A card instead of running it:

> **"setup.exe" is a Windows program.** Linux can't run it directly. Here's what you can do:

1. **Use a Linux app instead** (shown first, when the program is on the list): e.g.
   "Notepad++ → Text Editor or Kate", with a button to that app in Install apps.
2. **Run it with Bottles**: "Runs Windows programs in their own separate space. Many
   work; some don't." If Bottles isn't installed, offer to install it through Install
   apps (Flathub, verified). The program goes into its own bottle, named after it.
3. **Open with Steam** (games and game launchers): add it to Steam as a non-Steam game,
   which runs it with Proton, or explain how if that can't be done automatically.
4. **Cancel.**

Recognising the program: by file name and the Windows version information inside the
file (product and company name), read without running it.

## Downloaded files (decision 3a)

- If the file has a download origin (the `user.xdg.origin.url` attribute that browsers
  set), the card says "Downloaded from example.com on 5 Dec".
- Plain caution on every downloaded program: "Only run programs from websites you
  trust." Everstead never says a file is "safe" or "virus-free".
- No antivirus claims, no uploading the file anywhere.

## Bottles (decision 1a)

- Bottles Flatpak (`com.usebottles.bottles`). Everstead starts the program through Bottles'
  own command-line tool, with argument lists only.
- One bottle per program by default ("Notepad++"), so programs don't share a Windows
  folder. The bottle's files live in Bottles' own data folder.
- System Wine is not offered (decision 1a). Existing Wine shortcuts still work as before.
- Bottles' Flatpak permissions are shown on the install card like any app, and Everstead
  doesn't widen them. If Bottles can't see the file's folder, Everstead offers to copy the
  installer into a folder Bottles can reach (e.g. Downloads), and says so.

## Linux alternatives (decision 2a)

`horizon/system/windows_alternatives.json`: about 50 common Windows programs, each with
one to three Linux alternatives by AppStream id, a one-line reason, and whether the
alternative opens the same files. Examples: Notepad++, Paint.NET, Photoshop, Microsoft
Office, Outlook, iTunes, VLC (same app on Linux), 7-Zip, WinRAR, PuTTY, CCleaner (explain
Everstead's Cleanup), Windows Media Player, Adobe Reader, Skype, Zoom (native), Discord
(native), Steam (native), Battle.net (through Steam). Kept as data so it's easy to extend.

## Shortcuts that don't work

- Wine/Bottles shortcuts whose program file no longer exists, or whose Wine prefix is
  missing, get a note in Applications: "This shortcut points to a Windows program that
  isn't there any more."
- Known launchers that crash under plain Wine but work through Steam (Battle.net, EA app,
  Ubisoft Connect): the right-click menu and details say "Works best through Steam" with
  "Open Steam".

## Steam games (decision 4a)

- Installed Steam games (from Steam's library files) and non-Steam shortcuts (from
  Steam's `shortcuts.vdf`) appear under **Games**, with their names and icons where
  available.
- They start through Steam (`steam://rungameid/…`), never directly.
- Read only: Everstead never edits Steam's files, except adding a non-Steam game when the
  user chooses "Open with Steam" and only if that can be done safely while Steam is
  closed; otherwise it explains the two clicks in Steam.
- Steam can be a .deb or a Flatpak (`com.valvesoftware.Steam`), so both locations are
  checked through `horizon/system/`.

## Steps

- **W1:** the .exe card, download origin and caution, alternatives list, Bottles (install
  offer, one bottle per program, run).
- **W2:** Steam games and non-Steam shortcuts under Games, "Open with Steam", and the
  broken-shortcut notes.

## Multi-distro (CLAUDE.md principle 6)

Bottles and Steam paths, and Flatpak vs .deb Steam, go through `horizon/system/`. Tests
with Zorin, Mint and Pop!_OS fixtures.
