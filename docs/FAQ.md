# Everstead FAQ

Short answers to the questions people ask most. For step-by-step help, see "Getting started with Everstead".

## Does Everstead change anything without asking?

No. Before Everstead changes anything, it shows an approval card that says what will happen, how risky it is and how to undo it. Nothing happens until you click **Approve**. Looking at things (Health checks, the Privacy page, the welcome) never changes anything.

There's one exception, and you agree to it when you turn Tracker Shield on: if websites stop loading while the shield is on, Everstead turns the shield off by itself so your internet keeps working, and tells you. It stays off until you turn it back on yourself (**Turn it back on…** on the Tracker Shield page).

Every change is listed under **What Everstead changed** at the bottom of the Health page.

## What does Everstead read about my PC, and does it send anything?

Everstead reads what it needs to help you, and everything it reads stays on your PC. For example: how full your drives are, memory, temperatures, waiting updates, which apps are installed, error messages from the last 24 hours, and your vault when you unlock it. The full list is on the **Privacy** page, under **What Everstead itself can see**.

It has no account, sends no usage data (no "telemetry") and uploads nothing. It only uses the internet when you click something that says so: checking for or installing updates, apps and drivers, checking for firmware updates, turning on or updating Tracker Shield, searching the web or looking up a word, and opening a website link.

## Does Everstead change my network?

Only if you ask it to, and only in two ways:

- **Tracker Shield**, if you turn it on, changes how your PC looks up website addresses (its "DNS"). Turning it off puts that back exactly how it was.
- **Reconnect** (offered when your internet isn't working) switches your connection off and on again. You're offline for a few seconds.

Everstead never changes your Wi-Fi passwords, your VPN or your firewall. Setting up Brave autofill doesn't change any network settings either.

## What is Tracker Shield, and why does my browser say it's managed?

Tracker Shield blocks ads and trackers in your apps and browsers. It uses a public list of ad and tracker sites, and sends your other website lookups encrypted to a provider you choose (Quad9, Mullvad or AdGuard). It's off until you turn it on, on the Tracker Shield page. If you use a VPN that answers website lookups itself, some ads may get through while it's on; the Tracker Shield page tells you when that's happening.

A browser that uses its own "secure DNS" (also called "DNS over HTTPS") looks up websites by itself and goes around the shield. To check a browser, and to turn its secure DNS off, follow the numbered steps in the Tracker Shield part of the setup guide (also in Help). They include Firefox, LibreWolf, Chrome and Brave.

This version of Everstead doesn't change your browsers' settings. If a browser says it's "managed by your organization", that comes from something else, such as a work setup or another program. Older versions of Everstead did turn off the browsers' own "secure DNS" this way. Everstead removes that old setting the next time Tracker Shield is turned off.

## What does Everstead do with KeePassXC?

KeePassXC is a free password app. Everstead's vault is a standard KeePass file, so KeePassXC can open it too (**Open in KeePassXC** on the Passwords page).

Everstead only sets KeePassXC up if you ask for Brave autofill, on the **Fill in passwords in Brave (optional)** card. Then it turns on KeePassXC's browser setting and lets Brave talk to KeePassXC. Both are small settings in your own home folder. Undo them with **Turn off autofill setup…** on the Passwords page, or **Undo Everstead's changes for you** in **Settings → Before you uninstall Everstead**.

Get KeePassXC from **Your system's software (apt)**. Flathub and Snap are two other places to get apps; their versions run sealed off from the rest of your PC, so autofill can't work with them.

## Do I need Timeshift?

No, it's optional. Timeshift is a free app that makes restore points: saved copies of your system's settings and apps you can go back to if something goes wrong. It doesn't save your personal files.

If you skip it, three Everstead buttons ask you to set it up first: removing software nobody uses, installing the recommended drivers, and **Make a restore point, then install updates**. You can still install updates with **Open the update tool**. If you already have your own backups, skipping Timeshift is fine.

## Which driver will Everstead install?

The one your system recommends for your hardware, the same one your system's own driver tool would pick (on Ubuntu-family systems, `ubuntu-drivers`). Open **Devices → Drivers & firmware**.

Before you approve, the card shows the exact package and version, and the driver each device uses now. Everstead makes a restore point first, then installs exactly that version. If anything changed since you saw the card, it installs nothing and asks you to look again. If the version can't be found, it says so and installs nothing. Secure Boot is a PC safety feature that only lets approved software start. If Secure Boot needs a special password for the driver, Everstead sends you to your system's own driver tool instead.

## How do I dismiss a Health reminder, and get it back?

On the Health card, click **Don't remind me about this**. The card leaves the count at the top right and moves to the **Dismissed** list on the Health page. To bring it back, click **Show it again** there.

A dismissed card comes back by itself if the problem changes or gets worse, for example a different service stops working, or free space drops clearly. A failing drive and waiting security updates can't be dismissed.

## How do I quit, not just close?

Clicking the × only closes the window. If your desktop shows tray icons, Everstead keeps running there. To stop it completely, click **Quit Everstead** at the top right of the window, or use **Settings → Starting and closing → Quit Everstead**, or the **Quit Everstead** item in the tray icon's menu.

## How do I uninstall, and what's left behind?

First open **Settings → Before you uninstall Everstead** and click **Undo Everstead's changes for you** if it's there. Removing the package alone leaves the Brave autofill setup in place. Then quit Everstead and remove it in your software app (under **Installed**), or in the Terminal with `sudo apt remove everstead`.

If Tracker Shield was on, it's turned off as Everstead is removed. Left behind: your vault, files and Everstead's settings in your home folder, your restore points in Timeshift, and the blocker app if you didn't choose **Remove Tracker Shield completely** first. `sudo apt purge everstead` also removes the system settings Everstead kept.

## Which systems are supported?

Ubuntu 24.04-family systems on a 64-bit Intel or AMD PC: Zorin OS 18, Linux Mint 22, Ubuntu 24.04 and Pop!_OS. So far only Zorin OS 18 has been tested by hand, including installing by double-clicking the file. The others should work, and reports are welcome. If double-clicking doesn't install it on your system, the guide shows a Terminal way. On Ubuntu 26.04, Everstead runs, but the box on Home understands unusual wording less well.

## Is Everstead available in other languages?

Not yet. Everstead is in English only for now, including what you type in the box on Home. There's no date for other languages, and we can't promise any yet. If you'd like Everstead in your language, tell us which one: see "How do I report a problem?" below.

## Is it free, and what is Pro?

Everstead is free, open-source software under the GNU General Public License, version 3 or later. You can use it, share it and read its code. There are no ads and no account.

Everstead Pro is a planned paid version with extra features. It isn't available yet. Safety features stay free.

## How do I report a problem?

- Open an issue on Codeberg: https://codeberg.org/Everstead/everstead/issues. Issues are public, so leave out personal details.
- Or e-mail support@honeyhenhomestead.com.

Say which system you use (for example Zorin OS 18), what you did, what you expected and what happened instead. If you saw an error message, Everstead's **Explain an error** (in Help) can tell you what it means.
