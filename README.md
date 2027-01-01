# Everstead

**New here?** Read [Getting started with Everstead](docs/SETUP_GUIDE.md) and the [FAQ](docs/FAQ.md). Both are also in Everstead's Help.

Everstead is a plain-language front end for Ubuntu-based Linux (Zorin OS, Linux Mint,
Ubuntu, Pop!_OS and other Ubuntu 24.04-family systems). It is made for people who have
never used Linux, including people coming from Windows: you say what you want in plain
English, and Everstead shows you what it will do before it does it.

Everstead is an app that runs on top of your existing system. It doesn't replace your
desktop, login screen or package system, and it never modifies the operating system
itself. It uses the system's own services (UDisks2, NetworkManager, PackageKit, Flatpak,
polkit, Timeshift and others) and explains them in plain language.

## What it does

- **Home**: one search bar for what you want ("free up space", "why is my PC slow",
  "open Downloads"), with plain-language answers.
- **Health**: disk space, updates, restore points, what's making your PC work hard,
  and fixes that ask before they change anything.
- **My Files** and **Drives**: your folders and USB drives, safely.
- **Install apps**: install and remove apps, including help with Windows programs.
- **Passwords**: an encrypted password vault in the KeePass (KDBX 4) format, so it also
  opens in KeePassXC and KeePass apps on your phone.
- **Privacy**: what can see and reach your things, and **Tracker Shield**, which blocks
  ads and trackers in your apps and browsers.
- **Explain an error**: paste an error message and get a plain-language explanation.

## Safety

- Nothing changes without an approval card that says what will happen and how risky it is.
- Anything that needs administrator rights goes through one small helper, run with
  `pkexec`, that accepts only a fixed list of actions. Everstead never runs commands
  built from what you type.
- No telemetry, no analytics, no accounts, and no network use you didn't ask for.

## Running it from source

Needs Python 3.12 on an Ubuntu 24.04-family system.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest
.venv/bin/python main.py
```

Run the tests with `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q`.

Build the `.deb` with `packaging/build-deb.sh` (from a git checkout, with `.venv` set up).

Some features need the root helper and its polkit policy, which the `.deb` installs.

## Support Everstead

Everstead is free and open source, and it always will be. It's built by one person in his spare
time, on an off-grid homestead in Virginia. If it helps you, or you'd like to see it grow, you can
support the project with a small monthly donation: [Support Everstead](https://honeyhenhomestead.com/membership-checkout/?level=2). Every bit helps cover
development and hosting.

Prefer to help another way? Testing, sharing Everstead with someone leaving Windows, or
[reporting a bug on Codeberg](https://codeberg.org/Everstead/everstead/issues) is just as valuable.

## License

Everstead is free software: GPL-3.0-or-later (see `LICENSE`). Bundled third-party files
keep their own licenses; see `packaging/debian/copyright` and `assets/README.md`.

The Everstead name and logo are trademarks: see `TRADEMARKS.md`.

## Contact

support@honeyhenhomestead.com. To report a security problem, see `SECURITY.md`.
