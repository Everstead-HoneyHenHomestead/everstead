# Everstead release notes

## 0.6.54 (Jan 1, 2027): Zorin OS 18 colors for light, and clearer words

- **Light follows Zorin OS 18's own colors:** its light blue-gray window, white cards, dark blue text and Zorin blue, with darker shades where text needs them, so all text is easy to read (at least 4.5:1), with or without a background picture. Dark is unchanged.
- **Chosen buttons are easy to spot:** in Settings, the option you've chosen (Light or Dark, On or Off, and so on) is solid blue with white text.
- **The Everstead name on Home** has a soft light glow in light mode, so the gold name and the line under it read over any background picture.
- **"What's making my PC work hard?"** says when it alerts you (when an app stays busy while you're away from the PC, or for 15 minutes in a row while you're using it). It names an app only when it's really busy, at or above the level you chose in Settings → Health; otherwise it says "Nothing is working your PC hard right now." Smaller users stay in Show details. It has an **Open Settings → Health** button, and Settings → Health describes the watch in the same words.
- **Processor:** the card counts real cores: "12 cores (24 threads)" instead of "24 cores".
- **Updates:** the Health card's link now says **Open the update tool**, as the guide and the FAQ do.
- **Settings → Asking Everstead** uses the same three names as the welcome and the guide: "Explain and ask first", "Explain, and show me the details" and "I know Linux".
- **FAQ:** "Is Everstead available in other languages?" (English only for now; tell us which language you'd like).
- **Words:** "plain language" instead of "plain English", and American spelling (color, maximized, license) everywhere you read it. Typing "plain English" or "colour" on Home still works.
- The Terminal install command in the guide names 0.6.54.

## 0.6.53 (Dec 31, 2026): one alert per busy episode

- **No more stacks of "working hard" notifications.** When an app keeps the processor busy, Everstead now sends one alert per episode instead of a new one every 15 minutes. While it lasts, the alert's text is refreshed every 30 minutes, silently: on desktops that would pop a refreshed notification up again (such as GNOME, on Zorin OS and Ubuntu), the desktop notification isn't refreshed, only Everstead's own notification panel. Once the app has been calm for 5 minutes, the desktop notification goes away and the panel entry says it has calmed down. The next alert about the same app waits at least 60 minutes after that.
- If you dismiss the alert, it isn't brought back during that episode.
- **Processor temperature** alerts work the same way. One exception: if the processor reaches its safe limit during an episode, you get one more alert straight away.
- **Sleep:** time the PC spends asleep never counts as busy time, and waking up doesn't send a burst of alerts.
- **Tracker Shield with a VPN:** while your VPN also answers website lookups, the Tracker Shield page and Privacy no longer say ads "are blocked"; they say some may get through. The guide's and Help's browser check steps mention VPNs.
- The Terminal install command in the guide names 0.6.53.

## 0.6.52 (Dec 30, 2026): setup guide corrections

- **Installing in the Terminal:** the guide gives the full command with the version, ready to copy (the Tab-key way failed on a real PC with "E: Unsupported file"). It says the number must match your file, and what that error means. A test checks that the command names the version being built.
- The harmless "unsandboxed" note ends in "Permission denied"; the guide now says so.
- **About** is at Settings → System → About on Zorin OS 18 and Ubuntu 24.04.
- **Checking Tracker Shield in a browser:** short numbered steps in the guide and in Help (make sure it's on, restart the browser, visit doubleclick.net, get past an ad blocker's own page, then check the shield before the browser's secure DNS). Addresses to type for the secure DNS setting in Firefox, LibreWolf, Chrome and Brave.

## 0.6.51 (Dec 30, 2026): clearer setup guide and FAQ

- **Installing:** the Terminal command works for any version (type `sudo apt install ./everstead`, then press Tab). The guide explains the "[Y/n]" question, the harmless "unsandboxed" note, and how to tell it worked. Double-click install is marked as checked on Zorin OS only.
- **What you need:** how to check your system's version and processor, and the Ubuntu 26.04 note.
- **Restore points:** each Timeshift setup screen, with a safe choice for each.
- **Plain words:** Flathub, Snap, Secure Boot and the Ctrl+Alt+Del change are explained where they first appear. The Quit path is the real one (Settings → Starting and closing → Quit Everstead).
- **Tracker Shield** stays off after turning itself off, until you turn it back on; the guide and FAQ now say so.
- **FAQ:** "Safety features stay free."
- **Tracker Shield no longer claims "every app and browser".** A browser using its own secure DNS goes around it. The guide, the FAQ, Help and the Tracker Shield page now say so and show how to check (type doubleclick.net with the shield on).

## 0.6.50 (Dec 30, 2026): setup guide and FAQ

- **Getting started with Everstead**, a step-by-step guide for people coming from Windows: what you need, downloading, installing, the first start, restore points, the optional extras (Passwords, Brave autofill, Tracker Shield: what each changes and how to undo it), updating, quitting and uninstalling.
- **Everstead FAQ**: short answers to the questions people ask most.
- Both are in Help (the new "Getting started guide" and "FAQ" buttons, and searchable), on Home (type "getting started" or "faq"), and at the end of the welcome. They're the same text as docs/SETUP_GUIDE.md and docs/FAQ.md.
- Help topics brought up to date: the tiles on Home, the one thing that happens by itself, dismissing Health reminders, and skipping restore points.
- The Tracker Shield approval card no longer says browsers will show "managed by your organization": this version doesn't change browser settings.

## 0.6.49 (Dec 30, 2026): beta feedback

- **No keyring prompt at start:** Everstead only looks for old Horizon keys when old Horizon files are there, never creates a keyring at start, and remembers when nothing was found.
- **Settings → Before you uninstall** says whether Everstead has changed your internet settings: not if Tracker Shield is off; if it's on, uninstalling turns it off and puts them back.
- **Drivers:** the approval card shows the exact package and version, and the driver each device uses now. If the version can't be found it says so and offers no install. The helper installs only what the card showed, or stops and says why.
- **Privacy → What Everstead itself can see:** what it reads and why, what stays on this PC, and every feature that uses the internet (only when you click it).
- **Health → Don't remind me about this:** dismissed items leave the count and are listed under Dismissed, where you can bring them back. They come back by themselves if the problem changes or gets worse: a different or extra service or snap, clearly less free space, or security updates (which are never hidden). A failing drive can't be dismissed.
- **Background services** you turned off (disabled or masked) are no longer counted as stopped working; Details lists them as "Turned off, so not a problem" and shows each service's state.
- **Scrolling:** Home and Back stay visible and clickable at the top of every page. The round button only goes back to the top.
- **Quit Everstead** is a button at the top right of the main window.
- **KeePassXC for Brave autofill:** "Get KeePassXC" recommends your system's software (apt) version and says why; the Snap message no longer sends you to the Flatpak; the autofill card is marked optional and says it doesn't change network settings.
- **Tour and Welcome:** "Nothing changes without asking" names the one exception (Tracker Shield turning itself off); the Restore points and Privacy cards are marked optional.
- **Password prompts** for look-only steps say nothing will be changed.

## 0.6.48 (Dec 28, 2026): "close Everstead" always says how to quit

- **"close Everstead"**, "quit everstead", "exit Everstead", "shut down everstead" or "how do I close everstead", in any capitals, now always say to choose Quit Everstead in Settings or the tray icon's menu. Straight after a different answer, Home showed the list of running apps instead: it checked the new answer before it had caught up. The "app won't open" card had the same slip and is fixed too.
- "shut down" on its own, and "turn off <a setting>", are unchanged.

## 0.6.47 (Dec 28, 2026): the tester's guide for the beta

- **Tester's guide, beta** (everstead --tester): new groups for words and spelling, coming from Windows (C: drive, dual boot, games and anti-cheat, a Windows 11 look, "download firefox"), Notifications, closing a frozen app and Ctrl+Alt+Del, and USB drives (optional: safely remove with something open, Format refusing a drive in use). Home now asks you to type 10 questions in your own words, and shows how to see the questions Everstead didn't understand.
- **Safer steps:** the optional groups that change system settings, and installing updates, are for a virtual machine with a snapshot only; on a real PC, read the card and click Cancel.
- **"ctrl alt delete"** typed on Home now gives the close-an-app answer, with the offer to make Ctrl+Alt+Del open it. Before, it gave Free up space, because of the word "delete".
- **"safely remove"** says to click Safely remove (Eject for a CD or DVD), matching the buttons.
- **"close Everstead"** says to choose Quit Everstead in Settings or the tray icon's menu. It said to use the ×, which only hides the window.

## 0.6.46 (Dec 27, 2026): browsers are offered Tracker Shield by themselves

- Fixes in features that aren't part of the free version. No changes here.

## 0.6.45 (Dec 27, 2026): the riskiest changes ask for your password every time

- **Password every time** for installing recommended drivers, removing software nobody uses and removing Tracker Shield completely. Their cards say "You'll be asked for your password." Everything else still remembers your password for a few minutes for the same change.

## 0.6.44 (Dec 27, 2026): warnings stay in sight; honest password notes

- **Notification History** lists failures and warnings first, then everything else, newest first, with a scroll bar whenever there's more below and a line saying how many need a look. A kept warning could sit below newer successes, out of view, and look gone; it never was deleted. Failures and warnings still stay until you delete them, across restarts and reinstalls.
- **Password notes on approval cards:** your computer remembers your password for a few minutes for the same change, so cards now say "You may be asked for your password (not if you entered it in the last few minutes)." Changes that ask every time still say "You'll be asked for your password."

## 0.6.43 (Dec 27, 2026): turning Tracker Shield off says why it needs no password

- **Turning Tracker Shield off** never asks for a password: it's a deliberate safety escape so you can get websites working again straight away. Its approval card now says so plainly ("No password needed: turning Tracker Shield off is always allowed…"), so it can't be mistaken for an action that was cancelled. Every action that asks for a password still stops completely if you cancel, and the automatic "turned off by itself" fallback never asks for a password and does nothing if it can't run.

## 0.6.42 (Dec 27, 2026): a cancelled action is a warning

- **Cancelled actions:** when you cancel the password prompt (or an action stops before it finishes), Notifications shows a warning that says plainly it didn't happen, for example "Tracker Shield wasn't turned on: you cancelled the password prompt, so nothing was changed." It stays in Notification History until you delete it and counts on the badge. Successes and plain info still clear after 10 minutes.

## 0.6.41 (Dec 27, 2026): successes don't need clearing

- **Notifications:** the Notifications badge counts only things that went wrong or need a look, not successes. Successes leave Notification History by themselves 10 minutes after they appear (Health → What Everstead changed keeps the lasting record); failures and warnings stay until you delete them. History still keeps 100 entries, and when it's full the oldest successes go first, never a failure you haven't deleted.

## 0.6.40 (Dec 27, 2026): pages stay readable on wide screens

- **Wide screens:** Home answers, Settings, Devices, Drives, Health and the other pages stay at most about 980 pixels wide, centred like Home's search box, so buttons like "Do this…", Open and More… sit next to their text instead of at the far edge. Smaller screens look the same as before.

## 0.6.39 (Dec 27, 2026): Safely remove double-checks; games with anti-cheat

- **Safely remove** (Drives, Devices → Storage and Home) now also reads the computer's own list of open drives, not only the drive service's, before checking whether anything is using the drive. A drive that has only just been opened is never missed. Each Safely remove writes one line to the system log saying what it checked and found. It still never forces a drive closed.
- **Games with anti-cheat:** the games answers say plainly that some popular online games don't work on Linux right now (Fortnite, Valorant, League of Legends, Call of Duty, Apex Legends, Rainbow Six Siege, PUBG, Destiny 2), that this changes, and link Are We Anti-Cheat Yet to check a game. Asking about one of them ("can I play Fortnite") says so first.

## 0.6.39 (Dec 27, 2026): Safely remove double-checks; games with anti-cheat

- **Safely remove** (Drives, Devices → Storage and Home) now also reads the computer's own list of open drives, not only the drive service's, before checking whether anything is using the drive. A drive that has only just been opened is never missed. Each Safely remove writes one line to the system log saying what it checked and found. It still never forces a drive closed.
- **Games with anti-cheat:** the games answers say plainly that some popular online games don't work on Linux right now (Fortnite, Valorant, League of Legends, Call of Duty, Apex Legends, Rainbow Six Siege, PUBG, Destiny 2), that this changes, and link Are We Anti-Cheat Yet to check a game. Asking about one of them ("can I play Fortnite") says so first.

## 0.6.38 (Dec 27, 2026): fixes from the first newcomer test

- **Ctrl+Alt+Del like Task Manager (opt-in):** the frozen-app answer and Settings → Keyboard offer "Make Ctrl+Alt+Del open the close-an-app list". It shows an approval card first, and "Put Ctrl+Alt+Del back" in Settings restores what it did before (on Zorin OS, the Log Out window). GNOME-based desktops only for now; elsewhere Everstead says so and changes nothing.
- **Closing Brave closes all of it:** Everstead didn't recognise Brave's processes (it runs from its own folder and files itself under "Chromium"), so Brave could keep running in the background with its tray icon. Apps are now also recognised by their own install folder.
- **Spelling:** "how do you spell definitely" answers "That's spelled correctly: definitely" before the dictionary button.
- **Games from other stores:** "how do I play a non-Steam game", Epic, GOG, Battle.net or "Windows game not on Steam" explain Heroic, Lutris and Bottles, with Get buttons, the ProtonDB check and a note about anti-cheat.
- **Safely remove everywhere:** a removable drive in Devices → Storage has its own Safely remove button, and Home's USB button now says Safely remove too (discs keep Eject).
- **Windows security programs:** Malwarebytes, Norton, McAfee, Avast, AVG, Kaspersky, Bitdefender and Windows Defender go straight to the antivirus answer.
- **"Where's my C: drive?"** Linux has no drive letters: your files are in your Home folder, and other drives are in Files' sidebar. Also "D drive", "My Computer" and "This PC".
- **Dual boot:** a short answer (back up first, choose the installer's "alongside Windows" option, pick Windows or Zorin OS at startup) with a button to the official installation guide.

## 0.6.37 (Dec 27, 2026): no left-over "safe to unplug", friendly app names

- **No left-over popups:** a "… is safe to unplug" popup could wait while Everstead's window was hidden and appear minutes later, even while the drive was in use. Popups now go after 5 seconds of real time, and any "safe to unplug" popup still on screen is taken down when you check a drive again or it turns out to be busy.
- **Friendly names** in "Something is still using this drive": a Files window showing this drive, a Terminal window, or the app's own name (Text Editor, LibreOffice, VLC…) instead of program names like "nautilus".

## 0.6.36 (Dec 27, 2026): Format and Safely remove never touch a drive in use

- **Format** checks again whether anything is using the drive (a Terminal in its folder, an open file) when you continue to the approval card, and again just before erasing. If something is, it says so plainly and nothing is changed. Busy drives are never formatted.
- **Safely remove** (Drives page) and **Eject** (Home) always take a fresh look at your drives first, instead of a list remembered from earlier.
- Tested on a real USB stick with a Terminal open in it: Safely remove, Eject and Format all refused; with the Terminal closed, Eject closed the stick and switched it off before saying it was safe to unplug.

## 0.6.35 (Dec 27, 2026): Look up a word

- **Dictionary questions in Home search:** "define serendipity", "what does ubiquitous mean", "meaning of ephemeral" show a **Look up "…" in the dictionary** button next to Search the web. It opens Wiktionary, a free dictionary, in your browser, only when you click it (the button says it uses the internet).
- **Spelling, offline:** "how do you spell necesary" answers "Did you mean "necessary"?" using your computer's own spell checker, with nothing sent anywhere. The dictionary button then looks up the right spelling.
- Linux words ("what does sudo mean") and Everstead's own answers ("what does Wi-Fi mean") still come first.

## 0.6.34 (Dec 27, 2026): Eject never says "safe" while a drive is in use

- **Eject and Safely remove** (Home and the Drives page) now check first whether anything is using the drive: an open file, a Terminal in its folder, or a program running from it. If so, Everstead says so plainly, names the app when it can, and doesn't touch the drive.
- **"Safe to unplug" only when it's true:** Everstead checks again that the drive really closed, switches it off, and confirms it has gone. If it can't switch the drive off, it says to wait for the light to stop blinking instead. It never forces a drive closed.
- The app using a drive is named correctly (a Terminal showed up as another app's name).
- **Format from Home** (the "format usb" answer) now opens the Format window. Before, the Drives page opened without it.

## 0.6.33 (Dec 27, 2026): USB drives and discs in Home

- **"Where's my USB?"** Ask about a USB stick, flash drive, thumb drive, memory card, external drive or "E: drive", and Home lists the ones plugged in, with name, size and free space, and Open and Eject buttons. If there are none, it says so and suggests another port or cable.
- **Eject:** "eject usb" or "safely remove" gives an Eject button for each drive. If a copy is still running or a file is open, Everstead says so plainly and never forces it.
- **Can't save to a USB drive:** Everstead spots read-only drives. For a Windows drive, it explains Windows Fast Startup and how to fix it on Windows. It never repairs the drive itself.
- **USB not showing:** says whether the drive is seen at all, and whether it's blank, locked with BitLocker or a password, or unreadable, with Open Disks.
- **Format a USB drive:** opens the Drives page's own checks and confirmation (exFAT recommended, with FAT32 and ext4 explained). Never for your computer's own drives.
- **CDs and DVDs:** "my cd drive", "play a dvd", "burn a cd" or "open the tray" shows the drive and what's in it (files, music CD, movie DVD, blank or empty), with Open, Play, Copy songs to my computer, Burn a disc and Eject (Eject works with no disc in). For movie DVDs, Everstead explains copy protection and doesn't install anything for it.

## 0.6.32 (Dec 27, 2026): tester's Finish page

- **Finish always there:** the Finish page no longer covers the bottom bar, so "Finish and save the results" stays on screen after saving, ready to save again after more steps.
- **Solid Finish page:** the guide's text no longer shows through behind it.
- **Checkbox label wraps:** "Include the questions Everstead didn't understand" is no longer cut off.

## 0.6.31 (Dec 27, 2026): notifications, pausing updates, Brave found

- **Notifications:** "stop notifications", "turn off pop-ups", "too many alerts" or "do not disturb" explains Do Not Disturb, and how to turn off one app's alerts, with an Open Notifications settings button.
- **Pausing updates:** "stop updates" or "pause updates" explains that it's safer to pause or delay updates than to turn them off, with a button to your system's update settings.
- **The updates answer** now matches what Everstead found: "Your computer is up to date" when nothing is waiting, "Updates are waiting" when something is.
- **Unclear noise:** "stop the noise" or "it's so loud" offers two choices: "Quiet a loud fan" and "Turn the sound down or mute". "The fan is loud" and "mute sound" still go straight to their answer.
- **Stop sharing:** a short answer for screen sharing in calls, Settings → Sharing, and Privacy.
- **Apps found however they were installed:** Brave (and other apps) installed as a .deb, Flatpak or snap now counts as installed, so "open brave" no longer offers "Get Brave".
- **Tester's guide:** "Finish and save the results" is always on screen, at the bottom with Pass / Fail / Skip, and the question box is now "Ask a question".

## 0.6.30 (Dec 27, 2026): close-app fixes, Everstead everywhere

- **Close an app:** no more process counts (Firefox with 3 windows said "2 copies"). The card now says Everstead will close all of the app's windows.
- **"stop updates"** and other "stop <something>" phrases (notifications, sharing, the noise) give their usual answers again instead of the list of running apps.
- **Notification History** now records every close and force close, as well as Health → What Everstead changed.
- **Opening apps** now says "Opening <app>." instead of "Launch request sent: <app>".
- The tester kit's Finish review now says "Everstead <version>" instead of "Horizon".

## 0.6.29 (Dec 27, 2026): close a frozen app

- **Close an app from Home**, like Task Manager's "End task" on Windows: type "close Firefox", "force quit Spotify", "kill Zoom", "Firefox is frozen" or "please close Text Editor". An approval card names the app, says how many copies are running, and warns that unsaved work may be lost. Everstead asks the app to close first; if it's still running after about 5 seconds, you can choose Force close (a second click). Then it checks that the app is gone.
- **Not sure which app?** "app frozen", "not responding", "program stuck" or "end task" lists the apps running now, each with a Close button.
- Works for Flatpak apps and apps with several windows. Only your own apps are ever closed: never your desktop, system services, Everstead's helper or Everstead itself (Home explains why instead). If the app isn't running, Everstead says so. Every close is in History.
- "end task" now opens this instead of System Monitor ("task manager" still opens System Monitor).

## 0.6.28 (Dec 27, 2026): Linux words defined first, a Windows 11 look

- **"What does … mean?":** every Linux word's answer now starts with a one-sentence plain definition, then the longer explanation. For example, "what is a distro" starts "A distro (short for distribution) is one complete version of Linux…", then explains Zorin OS. The same goes for sudo, root, Terminal, Proton, drivers, firmware and the rest.
- **Looks like Windows 11:** "Which Linux distro looks and feels the most like Windows 11?" now says you're already using one, and how Zorin Appearance → Layout gives a Windows-style taskbar and Start menu. Button: Open Zorin Appearance (or Appearance settings if it isn't installed).
- Fixed: an answer's "Open <app>" button now finds the app.

## 0.6.27 (Dec 27, 2026): answers for people coming from Windows

- **Games and Discord:** "Can I still run my Steam games and use Discord?" explains that both run here, that many Windows games work through Steam's built-in Proton, and that some don't (especially ones with anti-cheat). It offers Get Steam and Get Discord (with the usual approval) and a link to check a game on ProtonDB.
- **No Terminal needed:** "Do I have to use the terminal for everything?" now says no: everyday things are done by clicking, in Everstead, Settings, Software and Files. It no longer just offers Open Terminal. ("open terminal" still opens it.)
- **Passwords and sudo:** "What does sudo mean, and why does it keep asking for my password?" explains it's like Windows asking "Do you want to allow this app to make changes?", and that Everstead's approval cards work the same way.
- **"What does … mean?":** questions about Linux words (sudo, distro, Flatpak, apt, kernel, repository, Terminal and more) get a plain answer instead of "not sure".

## 0.6.26 (Dec 27, 2026): Home understands plain language

- **Plain-language search:** Home now understands questions in your own words, such as "my computer is soooo slow", "computer acting strange" or "hard drive making clicking noise". A small model on your PC finds the closest Everstead answer and shows it with its usual buttons and approval cards. It only picks from Everstead's own answers: it never writes text and never runs anything. When it isn't sure, you see "Closest matches" with up to three buttons, or Search the web. Nothing leaves your PC.
- **Questions Everstead didn't understand:** an optional list in Settings → Privacy, off by default. It's kept on this PC only, with personal details removed, and you can show or clear it. Testers can tick a box at Finish to add it to their results.
- **Credits:** About (in Settings) credits the model, all-MiniLM-L6-v2 by the sentence-transformers project (Apache License 2.0). The full list is in /usr/share/doc/everstead/THIRD_PARTY_NOTICES.md.
- The package is larger (about 92 MB) and now needs python3-numpy, which apt installs with it. Plain-language search works on Python 3.12 (Zorin 18, Linux Mint 22, Ubuntu 24.04, Pop!_OS 24.04); on other versions Home uses its older matching, and About says so.

## 0.6.25 (Dec 27, 2026): fixes from the 0.6.24 retest, "download <app>"

- **Open buttons in Home answers work again:** "Move it to another folder on this PC", "Download something from the internet" and every task-word button (email, music, photos, notes, calculator, contacts…) said "This application is not in the approved application list". Home named the apps one way ("…desktop") and the app list another. Both work now, and an app installed twice (for example a deb and a Flatpak Firefox) can be opened by either name.
- **Send a big file opens at its question:** a quick second click (or a double click) on Home's "Send it to another device or person" could land on "Here, on the same Wi-Fi" as the page opened. The two choices now ignore clicks for a moment after the page appears.
- **"download <app>":** "download firefox", "get vlc", "install gimp", "add steam" (with or without "how do I…") offer that app in Install apps with a "Get" button, which asks before installing. Everstead checks the name against the app catalogs already on your computer, so nothing is sent anywhere, then against Zorin's list of Windows apps. Anything that isn't an app gets the same answer as before, and "where are my downloads" still opens Downloads.

## 0.6.24 (Dec 27, 2026): Home understands more ways to say "send a file"

- **Home search → Send a big file:** many more phrasings now open it, such as "send video", "transfer photos", "send to my phone", "share a file", "file to another computer" and "get photos off my phone". Size words all count the same (big, large, huge, giant, massive, heavy, oversized, or a size like "4GB"), so "send a huge video", "transfer a 4GB file" and "video too big for email" work too, as do "how do I…", "how to…", "I want to…" and "can I…" in front.
- **Unclear words ask first:** "move file", "copy file", "transfer", "download" or "upload" on their own answer "What would you like to do?" with three buttons: Send it to another device or person, Move it to another folder on this PC (opens your file manager), Download something from the internet (opens your web browser).
- **Contacts:** "contacts", "address book", "rolodex", "phone numbers" or "my contacts" open your contacts app (GNOME Contacts, or Thunderbird's Address Book). If there isn't one, Home offers GNOME Contacts to get from Install apps, which asks before installing. The answer also says Settings → Online Accounts can keep your contacts in sync with a Google or Nextcloud account.

## 0.6.23 (Dec 26, 2026): Send a big file, other ways if LocalSend doesn't open

- **Send a big file → Here, on the same Wi-Fi:** a line under LocalSend: "If LocalSend doesn't open, try Zorin Connect (for your phone) or Warp instead." It names your system's own phone link, or only Warp when there isn't one.

## 0.6.22 (Dec 26, 2026): No second copies, busy-app watch, Before you uninstall, VPN note

- **Opening an app twice no longer starts a second copy.** If an app Everstead opened is still running, "Open" says it's already open instead of starting another. If it seems stuck (it has kept a processor core busy for minutes), "Open" says so and how to close it. Apps that bring their own window to the front when opened again still open as usual.
- **The busy-app watch** now names an app that stays busy for 15 minutes even while you're using the PC (before, it waited for you to step away). It also names an app Everstead opened that keeps a processor core busy for 3 minutes ("LocalSend may be stuck… If you can't see its window…").
- **Settings → Before you uninstall** says "Checking what Everstead changed just for you…" while it looks.
- **Send a big file:** while a VPN is on, the same-Wi-Fi choice notes that a VPN, or its kill switch, can stop devices finding each other, and suggests allowing local network access. Everstead only reads whether a VPN is on.

## 0.6.21 (Dec 26, 2026): Send a big file, fixes from the retest

- **Send a big file** now finds Zorin Connect (and GSConnect or KDE Connect) whenever it's installed. If no phone is paired yet, it says so, and **Pair your phone first** opens its settings.
- After installing LocalSend or Warp (from Install apps or elsewhere), the page shows **Open LocalSend** / **Open Warp** straight away. It looks again when you come back to the page and when the Everstead window comes back into focus. Apps installed as system or per-user Flatpaks, or as Snaps, are all found.

## 0.6.20 (Dec 26, 2026): Send a big file

- New: **Send a big file** (from Home search: "send a big file", "send files to my phone", "file too big for email", "WeTransfer", "AirDrop", "Nearby Share"…). Everstead doesn't send files itself: it asks where the other person is and points to a free app that does.
  - **Same Wi-Fi:** LocalSend sends to phones and computers (Windows, Mac, Android, iPhone), with no internet or account. If your phone is paired with Zorin Connect (or GSConnect / KDE Connect), you can use that too. If the firewall is on, the page says it can stop LocalSend finding devices; Everstead never changes the firewall.
  - **Somewhere else:** Warp sends with a short code phrase. The page says plainly that it uses the internet, and that an interrupted transfer starts again from the beginning.
  - Not installed yet? "Get LocalSend…" / "Get Warp…" opens Install apps on that app, with the usual approval card.
- **Pages that scroll:** once you scroll down, a small round button appears at the bottom right. It opens "Back to top", "Back" and "Home". It sits in a strip kept free at the bottom, so it never covers the page, even in the smallest window. Keys: **Home** goes to the top of the page (in a text box it still moves to the start of the line), **Alt+Home** goes Home, **Alt+Left** goes back.
- **Settings → Before you uninstall** now names each change Everstead made for you ("Zoom: you stopped it opening everything in your home folder"), not just what kind of change it is.

## 0.6.19 (Dec 26, 2026): Firmware updates

- **Drivers** is now **Drivers & firmware** (in Devices, and from Home search: "firmware", "bios update", "update firmware"…).
- It lists firmware updates for your devices in plain words ("Your computer's main firmware (BIOS)", "Your drive", "Your dock"), with the version change, what's new, and whether it installs at restart. It reads the list your system already has, so it doesn't go online. "Check online for firmware updates" downloads the latest list from fwupd.org when you ask.
- Updates install one device at a time, only after you approve each one, never automatically. Everstead makes a restore point first, and tells you honestly that a restore point can't undo firmware. It asks you to keep the computer plugged in, and won't start while a laptop is on its battery.
- Only upgrades from the signed, trusted list: never older firmware, unsigned firmware, BIOS settings or sending reports.

## 0.6.18 (Dec 26, 2026): Recommended drivers

- New: **Drivers** (in Devices, and from Home search: "update drivers", "nvidia", "graphics driver", "install drivers"…). Most drivers come with your normal updates; Everstead checks whether a device, like an NVIDIA graphics card or some Wi-Fi cards, needs an extra driver your system recommends, and says so in plain words.
- Installing it asks first, makes a restore point, says it uses the internet, and tells you to restart afterwards.
- With Secure Boot on, a driver that needs a Secure Boot password is left to your system's own drivers tool (Everstead opens it), which asks for that password.

## 0.6.17 (Dec 26, 2026): Fix my printer

- New: **Fix my printer**. It checks that your computer's print service is running, which printers are set up, whether one is paused, whether print jobs are stuck, whether the printer is plugged in or reachable, and whether a printer lost its driver (this can happen after an update).
- Each fix asks first: switch a paused printer back on, clear waiting print jobs, start the print service, make a printer your main printer, or set up a printer again without a separate driver (most printers from the last ten years can print that way, over USB too). It also offers a test page.
- Printers that can't print without their maker's driver: Fix my printer says so plainly, points to Printers settings, and offers the free driver where your system has one (for example HPLIP for HP, or the Brother laser driver), through the usual install approval. Where there isn't one, it says the maker provides it on its website.
- Open it from Home search ("printer not working", "can't print", "printer offline", "print jobs stuck"…) or from the Printers card in Devices.

## 0.6.16 (Dec 26, 2026): The window opens the way you left it

- The first time, Everstead opens maximised: it fills the screen, and your taskbar stays visible. After that it opens the way you left it, maximised or at the size you made it.
- New: Settings → Appearance → "When Everstead opens": Maximised, or As I left it (the default).

## 0.6.15 (Dec 26, 2026): Plain words in Home search

- Typing a general install request in Home search, such as "install software", "install apps", "get apps", "add software" or "app store", now opens Install apps straight away, instead of showing an answer about it. Naming an app ("install Spotify", "install Photoshop") still answers as before.
- Everyday words now open the right app on your computer: email, internet or browser, music, photos, videos, documents, spreadsheet, PDF, calculator, camera, screenshot, files, notes or Notepad (Text Editor), sticky notes and backup. Everstead uses the apps your system has chosen as its defaults. If you don't have one, it suggests a free app, and nothing is installed until you approve it in Install apps.
- Names Windows users know get a useful answer too: Control Panel, Task Manager (and Ctrl+Alt+Delete), File Explorer, This PC, Device Manager, Command Prompt, Recycle Bin, Start menu, Microsoft Store, Windows Defender, Registry Editor, Defragment, shut down and restart.
- "Windows Media Player" and other names starting with "Windows" now get their Linux answer, instead of an explanation of what Linux is.
- New: "Search the web for …" under Home search answers, and first when Everstead isn't sure. It only searches when you click it, in your web browser, and says it uses the internet. DuckDuckGo is the default; change it in Settings → Privacy → Web search engine (DuckDuckGo, Startpage, Brave Search or Google).

## 0.6.14 (Dec 26, 2026): Windows apps, answered

- Type the name of a Windows app in Home search ("Microsoft Word", "Photoshop", "I need Outlook") and Everstead tells you what to use on Linux. Each app has a button: **Open** if it's already installed, or **Get** to see it in Install apps, where nothing is installed until you approve it.
- On Zorin OS, Everstead also reads Zorin's own list of about 430 Windows apps, right where Zorin keeps it. On other systems it uses Everstead's own list, which now has 78 programs and more of the names people type (Word, Excel, PowerPoint, Acrobat, Premiere Pro and others). New: Slack, Evernote, OneNote, Publisher and InDesign, AutoCAD, Windows Photos, Movie Maker, Sticky Notes, Access and Kindle.
- When a Windows app has no Linux app at all, Everstead offers its website instead. It says first that this opens a website and uses the internet.

## 0.6.13 (Dec 26, 2026): Your wallpaper, clearly

- With "My desktop wallpaper" as the background, Home now shows your wallpaper almost exactly as it is, instead of heavily blurred and dimmed. The title and greeting keep a soft glow and shadow of their own, and the search bar, suggestions and tiles keep their frosted look, so everything stays easy to read.
- New: Settings → Appearance → Wallpaper clarity: Clear (the new default), Balanced or Soft. Soft is the look from earlier versions, for busy pictures.
- When "Show off my wallpaper" fades the tiles, your wallpaper now shows fully clear.

## 0.6.12 (Dec 23, 2026): Works on Ubuntu 26.04

- Everstead now installs and runs on Ubuntu 26.04 and other systems with a newer Python. It uses your system's own lxml and cffi libraries instead of copies built for one Python version, so the same package works on Ubuntu 24.04 and 26.04.
- A success now clears that action's earlier error message from the screen (for example "Couldn't install the blocker" after Tracker Shield turns on). Both stay in Notifications.
- Settings → Before you uninstall names only the changes Everstead really made for you, and says so when there's nothing to undo.
- When a page is scrolled, text fades out under a soft band at the top instead of running under the Notifications button.
- Preview mode shows Everstead's real file and helper names in every approval card (some still showed names from before the rename).
- New safety copies Everstead keeps are named after Everstead (for example keepassxc.ini.before-everstead). Copies you already have keep their names and still count.
- Coming in 0.7.0: the old `horizon` command and `man horizon` will be removed. Use `everstead`.

## 0.6.11 (Dec 22, 2026): Clearer clean-up of the old Horizon files

- Settings' "Remove old Horizon files" is now "Remove files from an older version (Horizon)", with a one-line explanation: Everstead used to be called Horizon, and its old copies of your settings aren't used any more. The section shows only while an old file is really on your PC (empty old folders alone no longer count).
- The approval card's exact operation (Preview mode) now names the old Horizon settings file it removes, instead of wrongly naming Everstead's own.

## 0.6.10 (Dec 22, 2026): Home's title and greeting on other desktops

- On desktops that name a font your system doesn't have (such as XFCE on Wayland, which asks for Cantarell), Home's tagline under the gold title no longer comes out huge and clipped, and the greeting no longer comes out tiny and off-centre. Both now always use a font that's really installed, at their own sizes.

## 0.6.9 (Dec 22, 2026): Safer on other desktops

- On a desktop Everstead doesn't recognise (such as XFCE on Zorin OS Lite, Xubuntu or Linux Mint XFCE), "My desktop's" background no longer risks showing GNOME's old picture. Everstead shows its own scenery and says why.
- The password vault now also locks when XFCE's screen locker locks the screen. If Everstead can't tell when the screen locks on your desktop, Settings and the Passwords page say so: the vault then locks itself after the time you choose, and still locks when the PC sleeps or you log out.

## 0.6.8 (Dec 22, 2026): Home's search sits with the tiles

- The greeting, search bar and suggestions now sit just above the tiles, and the whole group is centred up and down in the window, so a big window no longer has a gap between the search bar and the tiles. The tiles keep their size; the title stays top left and the buttons top right. On the smallest window nothing moves.
- Help topics about something with its own page now have a button to open it, next to "Read more": for example "Open Tracker Shield", where the on/off switch is.

## 0.6.7 (Dec 21, 2026): A greeting on Home

- Home greets you above the search bar: "Good morning", "Good afternoon" or "Good evening" with your first name from your account (just "Good evening" if your account has no name), and "Your computer, made simpler." beneath. It reads on any picture without a box, and fades with the tiles in "Show off my wallpaper". Your name is read on this PC only and never sent anywhere.
- The small "Welcome to Everstead…" line at the bottom of Home is gone.

## 0.6.6 (Dec 21, 2026): Suggestions on one line, a new Home title

- Home's title has the Everstead sunrise logo beside it, "Everstead" in Mulish ExtraBold with a warm gold-to-orange gradient (deeper amber to bronze in Light mode, so it reads on bright pictures), and the tagline smaller beneath. The grey box is gone; a soft shadow keeps it readable on any picture. It fades with the tiles in "Show off my wallpaper". Mulish is included with Everstead under the SIL Open Font License 1.1.
- Home's five suggestions (Why is my PC slow?, Free up space, Check for problems, Make a restore point, Explain an error) now sit on one centred line under the search bar, which may be wider than the search bar. The text size is unchanged.
- On a window too narrow for one line, they split into even, centred rows (for example 3 + 2), never leaving one suggestion on its own.
- With "Show off my wallpaper" on, the suggestions now fade together with the tiles; the search bar stays.

## 0.6.5 (Dec 21, 2026): Your own wallpaper behind Everstead

- Settings → Appearance → Background: "My desktop wallpaper" or "Everstead scenery". New installs start with your desktop wallpaper. If you're upgrading, Everstead keeps its scenery and shows a one-time tip pointing to the new choice. With "My desktop wallpaper", Everstead shows the picture you chose for your desktop, with your light or dark wallpaper to match Everstead's theme, softened with a light blur and a slightly stronger veil so text stays easy to read on busy pictures.
- Everstead only reads your wallpaper setting; it never changes it. When you pick a new wallpaper, Everstead follows within a moment.
- If the wallpaper can't be shown (the file is missing, it's a slideshow or a moving picture, or your desktop doesn't share it), Everstead shows its own scenery and Settings says why in one line.
- On a PC without graphics acceleration (some virtual machines) the wallpaper shows without the blur.

## 0.6.3 (Dec 21, 2026): Smaller Home tiles and "Show off my wallpaper"

- The eight Home tiles are now only as big as their words need, with comfortable padding, and sit centred on the page, so more of the scenery shows. Icons and text are the same size as before.
- On a small window the padding gets smaller before the words wrap, and every description now stays inside its tile (before, "What can see and reach your things" could run past the Privacy tile's edges).
- New in Settings → Appearance: "Show off my wallpaper" (Off unless you turn it on). When you leave Everstead alone for 30 seconds, Home's tiles slowly fade so the picture shows; move the mouse or press a key and they're back at once. The search bar, thermometer and Notifications stay. If your desktop is set to reduce animation, the tiles fade without the slow animation. Everstead only notices movement and key presses in its own window, and records nothing.

## 0.6.2 (Dec 20, 2026): Tray click fixes

- While an alert is showing, every way of bringing Everstead forward from the tray opens Health, whatever page Everstead was on: a click, a double-click or a middle-click on the tray icon, or "Open Everstead" in its menu. Starting Everstead again from the menu does the same.
- Everstead writes one short line to the system log each time the tray brings it forward, so tray problems on a particular desktop can be traced. The line never includes personal details, and there are at most 30 lines an hour.
- A pinned taskbar launcher only brings the open window forward, and Everstead isn't told about that click. To get Health during an alert, use the tray icon or the notification.

## 0.6.1 (Dec 20, 2026): What's making my PC work hard?

- Health has a new card, "What's making my PC work hard?". Everstead checks once a minute which apps are keeping the processor busy (browsers are grouped: Chrome, Brave, Chromium, Edge, Vivaldi, Opera, Firefox, LibreWolf). If one stays busy for several minutes while you're not using the PC, Everstead tells you in plain English, for example "Chrome has been using about 2 processor cores for 3 minutes", with a "Show me how to find the tab" help page. Then it stays quiet about that app for 15 minutes.
- Settings → Health: choose Off, Low, Normal (default) or High.
- Temperatures now show the processor's reading from the right sensor, with what's normal for it, e.g. "78 °C, normal for this processor (safe up to 95 °C)". It only warns when the processor stays near its limit while you're idle, and names the busy app.
- A small thermometer next to Notifications shows the processor temperature: green when normal, yellow when near this processor's limit, red at the limit. Click it to open Health. The tray icon turns yellow or red only when the processor is warm or hot, and its tooltip shows the temperature.
- Clicking Everstead's desktop notification (or its "Open Health" button) opens Health. While the tray icon shows its red dot, clicking the tray icon (or "Open Everstead" in its menu) opens Health too, whatever page Everstead was on.
- Apps that run several worker processes are named after the app itself (for example "stress-ng", not "stress-ng-cpu").
- Everything stays on this PC. Free, like every Health check.

## 0.6.0 (Dec 19, 2026): Horizon is now Everstead

- New name: Everstead (website honeyhenhomestead.com/everstead). The old name clashed with another company's product.
- Installing it replaces Horizon. Your settings, vault, history, restore-point records and saved keys are copied to Everstead the first time it starts, and History says so. The old Horizon files stay until you remove them in Settings → Old Horizon files.
- Start it from the menu or by typing `everstead`. `horizon` still works in 0.6.x.
- Restore points that Horizon made before updates still count towards "keep the last 3".

### Known issues

- Installing Everstead removes the horizon package, and Horizon's own uninstall switches Tracker Shield off (with a "Horizon is uninstalled" message). If the shield was on, Everstead's Tracker Shield page offers to turn it back on.
- Software may need restarting to show newly installed apps (see 0.5.2).

## 0.5.3 (tester build, Dec 14, 2026)

- Tester's guide: start Horizon with `horizon --tester` for a step-by-step test beside the normal app. Results, questions and screenshots go to a hand-off folder (for example an encrypted USB stick). Nothing is sent anywhere.
- `tester/START HERE.html` explains setting up a Zorin test VM on Windows.

## 0.5.2 (tester build, Dec 14, 2026)

- Horizon installs from a .deb file: double-click it, then Install.
- It shows in the Software app's Installed list, and Software's Uninstall button removes it.
- Uninstalling switches Tracker Shield off and puts your internet settings back. Your vault, files and settings are kept.
- Tested on Zorin OS 18.

### Known issues

- Software may need restarting to show newly installed apps. If Horizon isn't under Installed right after installing, close Software and open it again. If it still isn't there, type `gnome-software --quit` in Terminal, then open Software. (Software keeps running in the background and only rereads its list when restarted.)
