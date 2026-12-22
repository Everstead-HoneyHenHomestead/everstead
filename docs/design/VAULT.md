# Password Vault and Recovery Kit

Status: **approved Dec 5, 2026. Not built yet.**

Decisions: 1a a random Recovery Key locks the vault and the everyday password unlocks it
on this PC · 2a a printable one-page kit, confirmed by typing back 2 of the 8 words, and
the vault can't be used until the kit is done; the key is never stored online · 3a unlock
with the everyday password, auto-lock after 5, 15 or 60 minutes (user's choice) · 4a after
each change, an encrypted copy goes to a drive the user chooses, keeping the last 10.

## The one rule

If the key is lost, nobody can open the vault: not the user, not Everstead, not anyone.
Everything here exists so that a forgotten password or a dead PC never means losing every
password. Everstead says this in plain English when the vault is created.

## How the keys work (decision 1a)

- **The vault** is a standard **KDBX 4** file (KeePassXC's format; Argon2id key
  derivation), so it opens in KeePassXC on any computer. Never an Everstead-only format.
- **The Recovery Key** is the vault's master password: **8 words** chosen at random
  from the EFF large word list (7,776 words; about 103 bits) with Python's `secrets`.
  Shown as `maple-river-copper-…`, case and separators forgiven when typed.
- **The everyday password** unlocks the Recovery Key on this PC: the Recovery Key is
  stored encrypted in `~/.local/share/everstead/vault/unlock.bin` (owner-only, 0600), with
  a key derived from the everyday password by **Argon2id** and sealed with an
  authenticated cipher (AES-256-GCM or XChaCha20-Poly1305) from a well-known library.
  No home-made cryptography.
- **Forgot the everyday password:** "Use my Recovery Key" opens the vault and sets a new
  everyday password.
- **Lost the PC:** the vault backup plus the printed Recovery Key open it anywhere,
  in Everstead or KeePassXC.
- **Change the Recovery Key** (e.g. if the paper was seen by someone): makes a new kit
  first, then changes the vault's master password, then re-wraps it. The old kit stops
  working, and Everstead says so.
- The everyday password is never stored. Wrong passwords are slowed down by Argon2id.

## The Recovery Kit (decision 2a)

- A one-page printable kit: the 8 words in large, clear type with numbers, what it's
  for, where to keep it ("with your important papers, not on your computer"), the date,
  and how to use it (in Everstead, or in KeePassXC on any computer).
- Shown on screen. **Print…** lists the PC's printers inside the kit page (from CUPS)
  and sends a private PDF with `lp`; the temporary file (0600, in a 0700 folder in the
  user's runtime folder) is removed as soon as CUPS has it. No print dialog: on Wayland
  Qt's dialog opened unseen and blocked the whole window (Dec 9). Saving it as a file is
  allowed only on request, with a warning ("anyone who finds this file can open your
  vault; a USB stick in a drawer is fine, your Desktop is not").
- **Confirm:** type back 2 of the 8 words (chosen at random, by number). Until then the
  vault can't be used, and Everstead reminds the user.
- Never stored online, never in history, logs or notifications.

## Everyday use (decision 3a)

- Unlock with the everyday password. Auto-lock after 5, 15 or 60 minutes of not using
  the vault (Settings; default 15), and always when the screen locks, the PC sleeps or
  the user logs out.
- First-time setup (the kit, typing back 2 words, the backup folder) never auto-locks
  (Dec 9). If the screen lock locks it anyway, the next unlock carries on at the
  same step; the vault isn't usable until the kit is confirmed (that fact lives only in
  the encrypted unlock file). Making a new Recovery Key still auto-locks, which simply
  cancels the change.
- Locked means the decrypted vault and keys are dropped from Everstead's memory as far as
  Python allows; nothing decrypted is ever written to disk.

## Backups (decision 4a)

- After each change, an **encrypted** copy of the vault (the KDBX file as saved) goes to
  a folder the user chooses (e.g. the 8 TB drive), named with the date and time. The last
  10 are kept; older ones go to the Trash.
- Each copy is checked after writing (size and KDBX header). If the drive isn't
  connected, Everstead says so and catches up next time.
- The unlock file is not backed up (it only works on this PC anyway); the Recovery Key is
  what opens a backup.

## What it protects against (said honestly in Help)

- Protects: someone getting the vault file or the PC while the vault is locked; a
  forgotten everyday password (with the kit); a dead PC (with a backup and the kit).
- Doesn't protect: a program running as you while the vault is unlocked, someone who has
  your Recovery Key paper, or forgetting both the everyday password and the kit.

## Steps

- **V1:** create the vault, Recovery Key, printable kit and confirmation, everyday
  password and unlock file, unlock/lock and auto-lock, "Use my Recovery Key", change
  everyday password, change Recovery Key, backups. A plain list of logins is enough to
  prove it works.
- **V2:** logins: add, edit, search, password generator, copy with automatic clipboard
  clearing (marked as a password so clipboard managers skip it), open in KeePassXC.
  Decided Dec 11:
  - **Open in KeePassXC** hands the Recovery Key to KeePassXC on its standard input
    (`--pw-stdin`, never the command line, clipboard or screen), then locks Everstead's copy so
    only one app edits at a time. Changes made there are noticed at the next unlock (the
    encrypted file's fingerprint) and backed up. Everstead always saves on top of the file as it
    is on disk, so nothing made elsewhere is overwritten. Missing KeePassXC: "Get KeePassXC…"
    (Software). The Snap can't read `~/.local/share`, so it's refused with a plain reason.
  - **Clipboard:** a copied password stops pasting after **30 seconds**, and on lock.
    Everstead stays the clipboard's owner and hands the password out only on request, so
    no focus is needed (test step 6, Dec 11: Qt on Wayland keeps its own UTF-8 copy, so
    blanking Qt's text didn't work). GNOME's compositor keeps a copy of each new clipboard,
    asked for within ~40 ms of copying, and puts it back when the owner quits (step 7); it
    ignores the password mark. Requests in the first half second get empty text, so that copy
    is empty. Not guaranteed: a clipboard-history app that ignores the mark may keep its own
    copy; the page says so in one line.
  - **Delete** moves a login to the vault's Recycle Bin (KeePass's own) with Undo until the
    vault locks.
  - **Generator:** 20 characters by default (12–40), letters, numbers and symbols without
    look-alikes, with "Letters and numbers only".
- **Bring in an existing vault** (Password Vault item; Dec 11: copy, with key files):
  an existing KeePass vault (KDBX 3.1 or 4, from KeePassXC or a phone) is opened read-only in
  memory with its own master password, plus its key file if it has one, and its logins are
  copied into a new folder ("From <file name>") of Everstead's vault, where the Recovery Kit
  protects them. Folders, notes, custom fields, one-time-code settings and attachments come
  along; old versions and its Recycle Bin don't. Logins already in the vault are skipped, so
  bringing the same file in twice adds nothing. Undo moves the folder to the Recycle Bin.
  The old file is never changed and its password is never kept. Hardware keys (YubiKey) aren't
  supported: Everstead says so and points to KeePassXC. Files only from home or plugged-in drives.
- **V3, browser autofill** (Browser autofill item; Dec 11): KeePassXC-Browser talks to
  KeePassXC, never to Everstead, so autofill works while the vault is open in KeePassXC ("Open in
  KeePassXC": the key is handed over and Everstead locks its copy; nothing new is stored). Brave
  (system package) first; Firefox next (Flatpak Firefox needs the desktop's WebExtensions
  portal); other Flatpak/Snap browsers are listed as "not yet". The "Fill in passwords in
  Brave" card shows four steps, each ticked when Everstead sees it done:
  1. Get KeePassXC (Software). The Flatpak version: Everstead says how to tick Brave in KeePassXC.
  2. Set up KeePassXC for Brave: an approval card, then Everstead sets `[Browser] Enabled=true`
     in KeePassXC's settings (other lines untouched, a copy kept as `keepassxc.ini.before-horizon`)
     and writes Brave's connection file for KeePassXC (the same file KeePassXC writes). Refused,
     changing nothing, while KeePassXC is open (it would write its settings back). What was
     changed is recorded, and "Turn off autofill setup" puts back exactly that.
  3. Add KeePassXC-Browser to Brave: opens its Chrome Web Store page (uses the internet, said on
     the card); the person clicks "Add to Brave". Seen from the profile folder's extension list.
  4. Connect: in KeePassXC-Browser, Connect, then name it in KeePassXC. KeePassXC saves the
     connection in the vault; Everstead only counts them when the vault is unlocked here.
  Brave's profiles and settings are never changed.

## Libraries

`pykeepass` (KDBX 4), `argon2-cffi`, `cryptography`, installed in Everstead's virtual
environment and pinned. Well-known, maintained libraries only.

## Multi-distro (CLAUDE.md principle 6)

Pure Python plus the screen-lock signal (GNOME/Cinnamon/COSMIC screensaver or logind),
which goes through `horizon/system/`.
