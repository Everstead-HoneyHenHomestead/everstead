# Drives

Status: **approved Dec 4, 2026. Not built yet.**

Decisions: 1a USB and other removable drives only can be formatted · 2a confirm a
format by typing the drive's name · 3a choices are exFAT, ext4 and "Older devices
(FAT32)" · 4a drives can be renamed from the right-click menu.

## Goal

A Drives page (reached from Devices → Storage → Settings, and from My Files) that turns
"sda1" into something a Windows user understands, and handles drives safely: open,
eject, rename and format. Everything goes through **UDisks2** over D-Bus, the system's own
drive service, so no sudo and no `mount`/`mkfs` commands of our own.

## What the page shows

- One card per drive, with a plain label:
  - "SanDisk USB drive, 64 GB, 41 GB free";
  - "Backup drive, 8 TB" for a drive whose label or contents mark it as a backup
    (Timeshift's drive, or one holding `*.bundle` / backup folders);
  - internal drives as "Internal drive", the system drive as "This computer's main
    drive".
- Partitions are shown inside their drive only when there is more than one, in plain
  words ("2 parts").
- Free space, and whether the drive is connected but not opened.

## Actions

| Action | Who can use it | Notes |
|---|---|---|
| **Open** | every drive the user may read | Mounts it if needed (UDisks2 `Filesystem.Mount`), then opens it in My Files. Fixes the "drive is plugged in but not there" problem. |
| **Safely remove** | removable drives | Unmount every part, then `Drive.PowerOff` where supported. Says "Safe to unplug" in plain English. If busy: "An app is still using this drive", naming the app where Everstead can tell, with a "Try again" button. |
| **Rename** (right-click) | removable drives, and internal non-system drives | `Filesystem.SetLabel`. Checks length and characters for the file system (FAT32: 11 characters, shown in capitals; exFAT: 15; ext4: 16). Unmounts first if the file system needs it, and says so. |
| **Format** | **USB and other removable drives only** (decision 1a) | See below. |

## Format safety (the only action in Everstead that can't be undone)

1. **Never offered** for:
   - the system drive, or any drive holding `/`, `/boot`, `/boot/efi`, `/home` or swap;
   - the drive Everstead itself runs from;
   - any internal (non-removable) drive, including a backup drive;
   - a drive that can't be unmounted because something is using it (it explains why).
2. **Before formatting, Everstead shows what's on it**: "1,204 files, 38 GB, including
   'Family photos'". If the drive isn't open, Everstead opens it read-only to
   look, then closes it. If it can't look, it says "Everstead couldn't look inside this
   drive. Formatting erases whatever is on it."
3. **Extra warning** if the drive is Timeshift's backup drive or looks like a backup
   drive: "This looks like a backup drive. Formatting it deletes your backups."
4. **Choices** (decision 3a), each with a one-line explanation:
   - **Use on any computer (exFAT)**: Windows, Mac, Linux, most TVs. *Default.*
   - **Best for Linux backups (ext4)**: Linux only; best for Timeshift and big files.
   - **Older devices (FAT32)**: car stereos, cameras, older game consoles. Files
     larger than 4 GB can't be stored.
5. **Name**: the user can name the drive (checked for the chosen file system).
6. **Confirm by typing the drive's name** (decision 2a): the dialog shows the drive's
   current name (label, or the maker's model name if there is no label) and the Format
   button stays disabled until it's typed exactly. Then the normal approval card.
7. **How it's done**: UDisks2 `Block.Format` on the whole drive: one partition table
   (MBR for exFAT/FAT32 for maximum compatibility, GPT for ext4), one partition, the
   chosen file system and label. For ext4, the user is made the owner
   (`take-ownership`), otherwise they couldn't write to their own drive.
8. Progress shown, the UI never freezes, the result is recorded in "What Everstead
   changed". Cancel is only offered before formatting starts.
9. If a tool is missing (for example `exfatprogs` for exFAT), the choice says so and
   offers to install it through the normal approval card, or hides itself.

## Multi-distro (CLAUDE.md principle 6)

UDisks2 is on every Ubuntu-family desktop. Anything that differs (how "removable" is
reported, which file system tools are installed, where Timeshift keeps its settings)
goes through `horizon/system/`. Tests use fixtures for Zorin, Mint and Pop!_OS.

## Tests that must exist

- The "never offered" rules, with fixtures: system drive, `/home` on a second drive,
  internal 8 TB drive, a busy drive, a removable USB stick (allowed).
- Name checks per file system.
- The typed-name confirmation (exact match only).
- That every UDisks2 call uses the drive's object path from discovery, never a path or
  name typed by the user.
- Real formatting is tested only on a **loop-device image file** created in the test, or
  a USB stick the tester chooses during manual testing. Never on a real drive in automated
  tests.
