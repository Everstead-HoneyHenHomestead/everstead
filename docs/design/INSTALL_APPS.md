# Install apps

Status: **approved Dec 4, 2026. Not built yet.**

Decisions: 1a sources are apt and Flathub (Snap: uninstall existing only) · 2a "safest"
= verified Flathub for desktop apps, apt for system tools and drivers and when there's no
verified Flatpak; unverified Flathub apps warned · 3a Flatpak apps installed for the
current user only (no password) · 4a permissions shown in plain English, broad access
warned · 5a uninstall keeps settings and data unless the user ticks "Also remove its
settings and data".

## Goal

One simple, private place to find, install and remove software. Also the path that
"Install missing tools" (for example `exfatprogs`) and right-click → Uninstall use.

## Finding apps

- Search by name or by need ("photo editor", "open PDFs"). Matches name, summary,
  keywords and categories from **AppStream** catalogs (apt's and Flathub's), which are on
  the PC. No search is sent to any server.
- **One result per app**, merged across sources by AppStream id, showing: name, one-line
  description, icon, the source Everstead recommends, and "Installed" if it is.
- Refreshing the catalogs uses the internet, so it only happens when the user asks
  ("Check for new apps") or as part of the existing "Check for new updates" action, and
  the UI says so (principle 2).
- Details page: description, screenshots only if already in the local catalog (no
  automatic downloads), developer, licence, size, source choices, permissions.

## Choosing the safest source (decision 2a)

| App kind | Preferred source |
|---|---|
| Desktop app with a **verified** Flathub developer | Flathub (sandboxed) |
| Desktop app with no verified Flatpak | apt, if it's in the distro's repositories |
| System tools, drivers, codecs, command-line tools, "missing tools" | apt |
| Only an **unverified** Flatpak exists | Flathub, with a warning: "The developer of this app hasn't been verified by Flathub." |

The user can pick another listed source on the details page. Snap is never offered for
new installs (decision 1a); installed Snap apps can be uninstalled.

## Installing

- Always through the **approval card**: where it comes from, download size, "Uses the
  internet", and, for Flatpaks, **what it can access** (decision 4a):
  - plain English for each permission ("Your whole home folder", "Your camera and other
    devices", "The internet", "Sound", "Notifications");
  - a clear warning for broad access: whole home or whole file system, all devices,
    talking to other programs on the session or system bus without limits, or
    permission to run commands outside its sandbox.
  - Flatpak permissions come from the app's metadata (fetching it uses the internet and
    the card says so).
- **Flatpak:** installed for the current user (`--user`, decision 3a), no password. Adds
  the Flathub remote for the user if it's missing, through the same approval.
- **apt:** through **PackageKit** (the system's own install service, polkit password
  prompt), never by running `apt` ourselves. Restore point first if the action is
  medium risk (as Task B).
- Progress shown, UI never freezes, cancellable before the download finishes, recorded
  in "What Everstead changed". The new app appears in Applications in its group.

## Uninstalling

- From right-click → **Uninstall** on Applications, and from the app's details page.
- Approval card with a tick box **"Also remove its settings and data"**, unticked by
  default (decision 5a). When ticked, Flatpak's `--delete-data`; for apt, purge, with
  the user's own settings folders listed before removal.
- Never offered for apps the system needs (packages marked essential, the desktop
  itself, Everstead, the current default browser without a replacement), with a plain
  reason.

## Steps

- **I1:** catalog search, merged results, details page, Flatpak install and uninstall for
  the user (no password), permissions on the card. Snap uninstall.
- **I2:** apt install and uninstall through PackageKit, "Install missing tools" (exFAT
  and others) using the same path, essential-package protections.

## Multi-distro (CLAUDE.md principle 6)

AppStream, Flatpak and PackageKit are on every Ubuntu-family distro. Catalog locations,
the default remotes, and which packages count as "system" go through `horizon/system/`.
Tests use Zorin, Mint and Pop!_OS fixtures.
