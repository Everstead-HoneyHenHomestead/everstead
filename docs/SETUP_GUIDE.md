# Getting started with Everstead

Everstead is an app that helps you use your Linux PC in plain language. This guide takes you from downloading it to using it every day, and covers how to remove it again. You don't need to know anything about Linux.

## Words you'll see

- **Linux** is the operating system on your PC, the way Windows is on a Windows PC. **Ubuntu** is a popular kind of Linux. Zorin OS, Linux Mint and Pop!_OS are built on Ubuntu, so they work the same way underneath.
- A **package** is how Linux installs an app. Everstead comes as one file ending in **.deb**, a bit like a Windows setup file.
- The **Terminal** is a window where you type commands. You rarely need it for Everstead, but it's offered as a second way for a few steps.
- **sudo** at the start of a Terminal command means "do this as the administrator". Your PC asks for your password first. **apt** is the tool that installs packages.

## What you need

- A PC running an Ubuntu 24.04-family system: Zorin OS 18, Linux Mint 22, Ubuntu 24.04 or Pop!_OS. So far Everstead has only been tested by hand on Zorin OS 18. The others should work, and reports from them are very welcome. On Ubuntu 26.04, Everstead runs, but the box on Home understands unusual wording less well.
- A normal 64-bit Intel or AMD PC. (Everstead doesn't run on Raspberry Pi or other ARM computers yet.)

**How to check:** open the **Terminal** app from your app menu and type `lsb_release -d`, then press Enter. It shows your system's name and version, for example "Zorin OS 18". Then type `uname -m` and press Enter. If it says `x86_64`, you have a 64-bit Intel or AMD processor. (On Zorin OS 18 and Ubuntu 24.04 you can also open Settings, then System, then About.)

- About 350 MB of free space.
- Your password: the one you use to log in. Your PC asks for it when Everstead installs something or changes a system setting.

## Downloading

1. Open the Everstead releases page: https://codeberg.org/Everstead/everstead/releases
2. Under the newest version, download the file whose name starts with `everstead` and ends in `_amd64.deb`, for example `everstead_0.6.54_amd64.deb`. The numbers change with each version. It goes to your Downloads folder.
3. Optional: also download the file with the same name ending in `.sha256`. It lets you check that the download wasn't damaged (see the release notes for how).

## Installing

### The easy way: double-click

1. Open your Downloads folder and double-click the `.deb` file.
2. Your software app opens. On Zorin OS it's called Software. Click **Install**.
3. Type your password when your PC asks.
4. When it's done, open **Everstead** from your app menu (the menu you use to start apps, like the Start menu on Windows).

This has only been checked on Zorin OS so far. If double-clicking doesn't open an installer on your system, use the Terminal way below.

### The second way: the Terminal

1. Open the **Terminal** app from your app menu. Type `cd ~/Downloads` and press Enter. (This moves the Terminal into your Downloads folder.)
2. Type this command, or copy it from here and paste it into the Terminal with **Ctrl+Shift+V** (in the Terminal, Ctrl+V alone doesn't paste):

   ```
   sudo apt install ./everstead_0.6.54_amd64.deb
   ```

   The number in the command (0.6.54) must match the file you downloaded. If your file has a different number, change it in the command to match. Then press Enter.
3. Type your password and press Enter. Nothing shows while you type it; that's normal.
4. If it asks `Do you want to continue? [Y/n]`, type `y` and press Enter. It asks when Everstead needs a few other packages from your system too.
5. You may see a note that starts with `N: Download is performed unsandboxed as root` and ends with `Permission denied`. Despite those words, it's harmless: it only means apt read the file straight from your Downloads folder.

**If you see `E: Unsupported file`:** the file name in the command is incomplete or doesn't match the file in your Downloads folder. Check the exact name in Downloads and type it in full, ending in `_amd64.deb`.

**How to tell it worked:** near the end you'll see a line like `Setting up everstead (0.6.54) ...`, and no lines starting with `E:` (an error). Then open **Everstead** from your app menu.

## The first start

The first time Everstead opens, it shows a short welcome. You can click **Skip for now** at any time, and open it again later from **Settings → Welcome and tour**.

1. **Welcome to Everstead.** Everstead has a quick look at your PC (Health, Updates, Restore points and Privacy) and shows a card for each. Looking never changes anything. Restore points and Privacy are marked optional: nothing there needs doing now.
2. **How much detail would you like?** Pick how much the box on Home shows. "Explain and ask first" suits most people. You can change this later in **Settings → Asking Everstead**. If your desktop shows tray icons (small icons near the clock), you can also tick **Start Everstead's tray icon when you log in**.
3. **Quick tour.** Five short pages: asking in plain words, the tiles on Home, how nothing changes without asking, how to see and undo changes, and where Help is. Click **Start using Everstead** at the end.

After that you're on **Home**. Type what you want in the box at the top ("free up space", "why is my PC slow", "open Downloads") or click a tile: Health, Applications, My Files, Devices, Passwords, Privacy, Settings or Everstead Help.

### How Everstead makes changes

Before Everstead changes anything, it shows an **approval card**. The card says what will happen, how risky it is and how to undo it. Nothing happens until you click **Approve**. If the change needs administrator rights, your PC (not Everstead) asks for your password.

The one exception: if you turned Tracker Shield on and websites stop loading, it turns itself off so your internet keeps working, and tells you.

Every change is listed under **What Everstead changed**, at the bottom of the Health page.

## Restore points (Timeshift)

A **restore point** is a saved copy of your system's settings and apps, so you can go back if an update or a change goes wrong. It's like System Restore on Windows. It doesn't save your personal files (documents, photos), so it isn't a backup of those.

Everstead doesn't make restore points itself. It uses **Timeshift**, a free app that many Linux systems include.

- To set it up: open **Health**, find the **Restore points** card and click **Set up restore points**. Everstead opens Timeshift (or your software app, to install it first). Timeshift asks for your password, then shows its setup screens. Click **Next** after each one:
  1. **Select Snapshot Type:** choose **RSYNC**. (BTRFS is only for systems set up a special way. If you're not sure, it's RSYNC.)
  2. **Estimate:** Timeshift measures your system. Just wait.
  3. **Select Snapshot Location:** pick a drive with plenty of free space. Your main drive is fine for undoing a bad update. A second drive that's always connected is even better, because it also helps if the main drive fails. Drives formatted for Windows (NTFS or FAT) can't be used.
  4. **Select Snapshot Levels:** tick **Daily** and leave **Keep** at 5. Timeshift then keeps the last 5 days' restore points and removes older ones by itself.
  5. **User Home Directories:** leave it on **Exclude All Files**. Your personal files aren't part of restore points, so going back never replaces them.
  6. **Setup Complete:** click **Finish**. To make your first restore point straight away, click **Create** in Timeshift's main window.

  Then come back to Everstead and click **Check again** on Health if the card hasn't changed yet.
- Once it's set up, Everstead makes a restore point first before three bigger changes: removing software nobody uses, installing the recommended drivers, and **Make a restore point, then install updates**. If it can't make one, it changes nothing.
- To go back: open Timeshift, pick a restore point from before the problem, and choose **Restore**.

**Already have your own backups?** Restore points are optional, and you can skip them. Without Timeshift, those three buttons ask you to set it up first, and you can install updates with **Open the update tool** on the Updates card instead.

## Optional: Passwords, Brave autofill and Tracker Shield

Everything in this part is optional. Everstead works fine without it.

### Passwords

**What it does:** keeps your logins in an encrypted vault (a locked file only your password can open). Open **Passwords** on Home and follow **Set up your password vault**. You choose an everyday password, and Everstead makes a **Recovery Kit**: 8 words to print or write down, in case you forget your everyday password. Keep the kit somewhere safe. If you lose both the password and the kit, nobody can open the vault, not even Everstead.

The vault is a standard KeePass file (KDBX 4), so it also opens in KeePassXC on any computer and in KeePass phone apps.

**What it changes:** it only creates files in your own home folder (the vault is in `.local/share/everstead/vault`; folders starting with a dot are hidden, press Ctrl+H in your file manager to see them). Nothing on the system changes.

**How to undo it:** stop using it. The vault stays until you delete it yourself, even if you uninstall Everstead.

### Brave autofill (with KeePassXC)

**What it does:** lets the Brave web browser fill in passwords from your vault. It works through **KeePassXC**, a free password app that opens the same vault, and the **KeePassXC-Browser** extension (an add-on) in Brave. On the Passwords page, the card **Fill in passwords in Brave (optional)** walks you through it once:

1. **Get KeePassXC…** opens your software app. Choose **Your system's software (apt)**. That version can talk to Brave. Flathub and Snap are two other places to get apps; their versions run sealed off from the rest of your PC, so they can't talk to your browser.
2. **Set up KeePassXC for Brave…** shows an approval card.
3. **Open the extension page in Brave** opens the Chrome Web Store (this uses the internet). Click **Add to Brave** yourself.
4. Open your vault in KeePassXC (**Open in KeePassXC**), then click Connect in the extension.

**What it changes:** two settings in your own home folder. It turns on KeePassXC's browser setting, and adds a small file that lets Brave talk to KeePassXC. It doesn't change your vault, Brave's own settings, or any network or internet settings.

**How to undo it:** click **Turn off autofill setup…** on the Passwords page, or **Undo Everstead's changes for you** in **Settings → Before you uninstall Everstead**. Uninstalling Everstead alone does not undo it.

### Tracker Shield

**What it does:** blocks ads and trackers in your apps and browsers, using a public list of ad and tracker sites. Turn it on with the switch on the **Tracker Shield** page (open **Privacy**, then **Open Tracker Shield**, or type "tracker shield" on Home).

**What it changes:** it changes how your PC looks up websites. When you visit a website, your PC first asks a **DNS** service for the site's address, like looking up a number in a phone book. With Tracker Shield on:

- The first time, Everstead installs a small blocker app called dnscrypt-proxy from your system's own software, and downloads the blocklist from GitHub.
- Ad and tracker sites on the list aren't found, so they don't load.
- Other lookups go encrypted to the provider you choose on the page: Quad9 (the default), Mullvad or AdGuard.
- It doesn't change your Wi-Fi, your VPN or your browsers' settings. While a VPN answers website lookups itself, some ads may get through; the Tracker Shield page says so.

**Browsers with their own secure DNS:** some browsers can look up websites by themselves, in an encrypted way, instead of asking your PC. This is called "secure DNS" (or "DNS over HTTPS"). A browser doing that goes around Tracker Shield, so it still shows ads. To check a browser:

1. Open the **Tracker Shield** page and make sure it says **Tracker Shield is on**.
2. Close the browser completely, then open it again.
3. Type `doubleclick.net` (a well-known ad site on the shield's list) in the address bar and press Enter.
4. If you use an ad blocker such as uBlock Origin, it may show its own block page first. That page says nothing about Tracker Shield. Click **Proceed**, or try again in a private window with extensions turned off.
5. If the browser says it can't find the site, the shield works in that browser.
6. If the page opens, first check that the Tracker Shield page still says **Tracker Shield is on**.
7. If you use a VPN, also check whether the page says "Your VPN is also answering lookups". If it does, the VPN may be letting the site through, not the browser. Try again with the VPN off, or turn on your VPN's own ad blocker if it has one.
8. If the shield is on and no VPN is answering lookups, the browser is using its own secure DNS. Turn that off by typing one of these addresses in the browser's address bar, then try again from step 2:
   - Firefox: `about:preferences#privacy`, then scroll to **DNS over HTTPS** and choose **Off**.
   - LibreWolf: `about:preferences#dnsOverHttps`, then choose **Off**.
   - Chrome: `chrome://settings/security`, then switch off **Use secure DNS**.
   - Brave: `brave://settings/security`, then switch off **Use secure DNS**.

**How to undo it:** turn the switch off. Your PC's DNS goes back to exactly how it was. **Remove Tracker Shield completely…** (on the Tracker Shield page, or in Settings → Before you uninstall Everstead) also removes the blocker app. If websites ever stop loading with the shield on (for example on hotel Wi-Fi with a sign-in page), Everstead turns it off by itself and tells you. It stays off until you turn it back on: the Tracker Shield page shows a **Turn it back on…** button.

## Keeping things up to date

- **Your system's updates:** the **Updates** card on Health shows waiting updates. **Make a restore point, then install updates** makes a restore point, then opens your system's update tool, where you install them. **Open the update tool** skips the restore point.
- **Everstead itself:** Everstead doesn't update itself yet, and it doesn't check for new versions. When a new version comes out, download its `.deb` file from the releases page and install it the same way as the first time. Your settings and vault stay.

## Quitting

Clicking the × at the top of the window only closes the window. If your desktop shows tray icons, Everstead keeps running there, ready when you need it. To stop it completely, use any of these:

- the **Quit Everstead** button at the top right of the window,
- **Settings → Starting and closing → Quit Everstead**,
- the **Quit Everstead** item in the tray icon's menu.

## Uninstalling

1. **First**, open Everstead and go to **Settings → Before you uninstall Everstead**. It tells you whether Everstead has changed your internet settings, and lists the changes Everstead made just for you. Click **Undo Everstead's changes for you** if it's there. This matters because removing the package alone leaves the Brave autofill setup in place. The same goes for the Ctrl+Alt+Del change, if you made it: in **Settings → Keyboard** you can make Ctrl+Alt+Del open Everstead's list of apps to close, like Task Manager on Windows.
2. Quit Everstead.
3. Remove it: open your software app, find Everstead under **Installed** and click remove (on Zorin OS, the trash can). Or in the Terminal:

   ```
   sudo apt remove everstead
   ```

If Tracker Shield was on, it's turned off as Everstead is removed, and your internet settings go back.

**What's left behind:** your vault, your files and Everstead's own settings stay in your home folder (in the hidden `.config/everstead`, `.local/share/everstead`, `.local/state/everstead` and `.cache/everstead` folders). Restore points stay in Timeshift. The blocker app stays installed unless you chose **Remove Tracker Shield completely** first. To also remove the system settings Everstead kept, use `sudo apt purge everstead` instead of `remove`.
