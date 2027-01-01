# Contributing to Everstead

Thank you for helping. Everstead is for people who have never used Linux, so every change
is judged by one test: **can someone who has never used Linux understand it, get done what
they need, and feel confident doing it, without learning Linux first?**

## Before you start

For anything bigger than a small fix, please open an issue first to agree on the idea.

## Rules every change follows

- **Plain language** in everything the user sees. Technical details only behind
  "Show details" or "Advanced".
- **Privacy by default**: no telemetry, no analytics, no network use the user didn't ask
  for. A feature that uses the internet says so first.
- **Ask first**: every change to the system is an Action in the registry
  (`horizon/actions/registry.py`) with an approval card. No shell commands built from user
  text, and no `shell=True`.
- **Admin actions** go only through the root helper (`helper/everstead-helper`) and its
  fixed allow-list, and need a matching polkit action.
- **Never freeze the window**: disk, network and subprocess work runs off the GUI thread.
- **Works on any Ubuntu-family system**: anything that differs between distros or
  desktops goes through `horizon/system/`, with test fixtures for Zorin, Mint, Ubuntu
  and Pop!_OS.
- **No home-made cryptography**: use established formats and tools.

## Code

- Python 3.12 and PySide6. Logic in Python, presentation in QML; QML never runs commands.
- Type hints on public functions and plain-language docstrings.
- Subprocesses: argument lists, absolute paths from `shutil.which`, always a timeout,
  and a plain-language message when the tool is missing.
- Add or update tests in `tests/`. Run them with
  `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q`.
- New source files start with `SPDX-License-Identifier: GPL-3.0-or-later`.

## Licence

By contributing, you agree that your contribution is released under GPL-3.0-or-later.
Please don't submit code you didn't write unless its licence is GPL-3.0 compatible, and
say where it came from.
