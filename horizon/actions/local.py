# SPDX-License-Identifier: GPL-3.0-or-later
"""Actions that run as the user, without a password.

Each one does a single fixed thing with fixed arguments. Nothing here
takes a path, command or argument from the user or from an AI.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from horizon.health.checks import dir_size, format_size


@dataclass(frozen=True)
class ActionOutcome:
    """How an action ended, in plain language."""

    status: str        # "done", "failed" or "cancelled"
    message: str       # one or two sentences for the user
    details: str = ""  # raw output for experts ("Show details"); never secrets
    restore_point: bool = False   # a restore point was made (for History)
    # A choice offered with the result, such as "Install updates anyway".
    next_action: str = ""
    next_label: str = ""


@dataclass
class ActionContext:
    """Where actions look and which tools they use. Tests replace these."""

    home: Path = field(default_factory=Path.home)
    which: Callable[[str], "str | None"] = shutil.which
    distro_id: Callable[[], str] = lambda: _system_distro_id()
    # Runs a command to completion: (argv, timeout, stop event) -> (code, output) or None.
    run: Callable[[Sequence[str], float, threading.Event], "tuple[int, str] | None"] = (
        lambda argv, timeout, stop: _run_stoppable(argv, timeout, stop)
    )
    # Starts an app and returns at once (it keeps running after Everstead).
    launch: Callable[[Sequence[str]], bool] = lambda argv: _launch_detached(argv)
    # Re-activates the current network connection: (report, stop) -> ReconnectResult.
    reconnect: Callable[[Callable[[str], None], threading.Event], object] = (
        lambda report, stop: _reconnect(report, stop)
    )
    # Runs one admin action through the root helper: (action id, report) ->
    # (ActionOutcome, restore point made). The runner fills in its own.
    admin: Callable[[str, Callable[[str], None]], tuple] = (
        lambda action_id, report: _run_admin(action_id, report)
    )
    # Downloads one fixed URL the user asked for (Tracker Shield's blocklist).
    fetch: Callable[[str], bytes] = lambda url: _fetch(url)
    shield_paths: object = None   # tracker_shield.ShieldPaths; None means the real ones
    timeshift_config: Path = Path("/etc/timeshift/timeshift.json")
    disks_by_uuid: Path = Path("/dev/disk/by-uuid")
    clock: Callable[[], float] = time.monotonic
    proc: Path = Path("/proc")
    ctrl_alt_del: object = None   # a ctrl_alt_del.CtrlAltDel; None means the real one


def _run_admin(action_id: str, report: Callable[[str], None]) -> tuple:
    from horizon.actions.runner import run_admin_via_helper

    return run_admin_via_helper(action_id, report)


def _fetch(url: str) -> bytes:
    from horizon.system.tracker_shield import fetch_url

    return fetch_url(url)


def _reconnect(report, stop):
    from horizon.system import network

    return network.reconnect(report=report, stop=stop)


def _system_distro_id() -> str:
    from horizon.system import system_info

    try:
        return system_info().distro.id
    except Exception:
        return ""


def _run_stoppable(
    argv: Sequence[str], timeout: float, stop: threading.Event
) -> tuple[int, str] | None:
    """Run a tool; kill it if Everstead is closing. None if missing or it timed out."""
    executable = shutil.which(argv[0])
    if not executable:
        return None
    try:
        process = subprocess.Popen(
            [executable, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
    except OSError:
        return None
    waited = 0.0
    while True:
        try:
            output, _ = process.communicate(timeout=0.2)
            return process.returncode, output or ""
        except subprocess.TimeoutExpired:
            waited += 0.2
            if stop.is_set() or waited >= timeout:
                process.kill()
                process.communicate()
                return None


def _launch_detached(argv: Sequence[str]) -> bool:
    executable = shutil.which(argv[0])
    if not executable:
        return False
    try:
        subprocess.Popen(
            [executable, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True


Report = Callable[[str], None]


# ----------------------------------------------------------------------
# Empty the Trash
# ----------------------------------------------------------------------


def empty_trash(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    trash = Path(ctx.home) / ".local" / "share" / "Trash"
    before = dir_size(trash) or 0
    result = ctx.run(["gio", "trash", "--empty"], 300.0, stop)
    if stop.is_set():
        return ActionOutcome("cancelled", "Everstead was closed before the Trash finished emptying.")
    if result is None:
        if ctx.which("gio") is None:
            return ActionOutcome(
                "failed",
                "Couldn't empty the Trash: a tool it needs (gio) isn't installed. Nothing was changed.",
            )
        return ActionOutcome("failed", "Emptying the Trash took too long and was stopped.")
    code, output = result
    if code != 0:
        return ActionOutcome(
            "failed",
            "The Trash couldn't be emptied. Some files may still be there.",
            output.strip(),
        )
    after = dir_size(trash) or 0
    freed = max(before - after, 0)
    message = "The Trash is now empty."
    if freed:
        message += f" {format_size(freed)} freed."
    return ActionOutcome("done", message, output.strip())


# ----------------------------------------------------------------------
# Clear picture previews
# ----------------------------------------------------------------------


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(folder)
        return True
    except ValueError:
        return False


def remove_old_horizon_files(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Settings → Files from an older version: delete Horizon's old copies (Dec 19)."""
    from horizon import migration
    from horizon.system.key_store import SecretServiceStore

    real_home = Path(ctx.home) == Path.home()
    keys = SecretServiceStore() if real_home and os.environ.get("HORIZON_NO_KEYRING") != "1" else None
    done, message = migration.remove_old_files(home=None if real_home else Path(ctx.home), keys=keys)
    return ActionOutcome("done" if done else "failed", message)


def clear_thumbnails(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Delete the contents of ~/.cache/thumbnails, and nothing outside it."""
    folder = Path(ctx.home) / ".cache" / "thumbnails"
    if folder.is_symlink():
        return ActionOutcome(
            "failed",
            "The picture previews folder points somewhere else, so Everstead left it alone. "
            "Nothing was changed.",
        )
    if not folder.is_dir():
        return ActionOutcome("done", "There were no picture previews to clear.")

    real = folder.resolve()
    before = dir_size(folder) or 0
    problems = []
    try:
        entries = list(os.scandir(folder))
    except OSError as error:
        return ActionOutcome("failed", "Couldn't open the picture previews folder.", str(error))

    for entry in entries:
        if stop.is_set():
            break
        path = Path(entry.path)
        try:
            if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                # Only the link itself is removed, never what it points to.
                path.unlink()
            elif _inside(path, real):
                shutil.rmtree(path)
        except OSError as error:
            problems.append(f"{entry.name}: {error.strerror or error}")

    freed = max(before - (dir_size(folder) or 0), 0)
    if stop.is_set():
        return ActionOutcome("cancelled", "Everstead was closed before all previews were cleared.")
    if problems:
        return ActionOutcome(
            "failed",
            f"Most picture previews were cleared ({format_size(freed)} freed), "
            "but a few couldn't be removed.",
            "\n".join(problems),
        )
    message = "Picture previews cleared."
    if freed:
        message += f" {format_size(freed)} freed."
    return ActionOutcome("done", message + " They'll be made again as you browse.")


# ----------------------------------------------------------------------
# Open the update tool
# ----------------------------------------------------------------------


def updater_command(distro_id: str, which: Callable[[str], "str | None"]) -> list[str] | None:
    """The distribution's own update tool, or None if none is installed."""
    if distro_id == "linuxmint" and which("mintupdate"):
        return ["mintupdate"]
    if which("update-manager"):
        return ["update-manager"]
    if which("mintupdate"):
        return ["mintupdate"]
    if which("gnome-software"):
        return ["gnome-software", "--mode=updates"]
    return None


def open_software_updater(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    try:
        distro = ctx.distro_id()
    except Exception:
        distro = ""
    command = updater_command(distro, ctx.which)
    if command is None:
        return ActionOutcome("failed", "Couldn't find an update tool on this computer.")
    if not ctx.launch(command):
        return ActionOutcome("failed", "The update tool couldn't be opened.")
    return ActionOutcome("done", "The update tool is open in its own window.")


def install_updates(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Make a restore point through the helper, then open the update tool.

    If no restore point can be made, nothing is installed: the result offers
    "Install updates anyway" (the user chooses; never skipped silently)."""
    from horizon.system import restore_points as points

    anyway = dict(next_action="open_software_updater", next_label="Install updates anyway")
    again = dict(next_action="install_updates", next_label="Try again")
    # Timeshift's own window holds the drive (Dec 14): not a missing drive.
    if points.timeshift_running(ctx.proc):
        return ActionOutcome("failed", points.TIMESHIFT_BUSY + " Nothing was installed.", **again)
    if points.backup_drive_present(ctx.timeshift_config, ctx.disks_by_uuid) is False:
        return ActionOutcome(
            "failed",
            "The drive your restore points are saved on isn't connected or switched on, so no "
            "restore point was made and nothing was installed. Connect it and try again, or "
            "install updates without a restore point.", **anyway)
    times = points.times_file(ctx.home)
    started = ctx.clock()
    outcome, made = ctx.admin("create_update_restore_point", report)
    if outcome.status == "cancelled":
        return ActionOutcome("cancelled", outcome.message + " No updates were installed.",
                             outcome.details)
    if outcome.message.startswith(points.TIMESHIFT_BUSY):
        return ActionOutcome("failed", points.TIMESHIFT_BUSY + " Nothing was installed.",
                             outcome.details, **again)
    if outcome.status != "done":
        return ActionOutcome("failed", outcome.message + " Nothing was installed. You can install "
                             "updates without a restore point, or cancel.", outcome.details, **anyway)
    points.remember_seconds(times, ctx.clock() - started)
    opened = open_software_updater(ctx, report, stop)
    if opened.status != "done":
        return ActionOutcome("failed", outcome.message + " " + opened.message
                             + " " + points.HOW_TO_GO_BACK, outcome.details, restore_point=True)
    return ActionOutcome(
        "done",
        outcome.message + " The update tool is open: install your updates there. "
        + points.HOW_TO_GO_BACK, outcome.details, restore_point=True)


def check_restore_point_drive(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Read-only: is Timeshift busy, and is the restore point drive there? ("Check again")"""
    from horizon.system import restore_points as points

    state, message = points.drive_check(ctx.proc, ctx.timeshift_config, ctx.disks_by_uuid)
    if state == "ok":
        return ActionOutcome("done", message)
    if state == "not_set_up":
        return ActionOutcome("failed", message, next_action="open_restore_point_setup",
                             next_label="Set up restore points")
    return ActionOutcome("failed", message, next_action="check_restore_point_drive",
                         next_label="Check again")


def restore_point_setup_command(which: Callable[[str], "str | None"]) -> tuple[list[str], str] | None:
    """How to set up restore points: open Timeshift, or the Software app to install it.

    Returns (argv, what_opened) or None if neither is available.
    """
    if which("timeshift"):
        # timeshift-launcher asks for the password itself, as Timeshift always does.
        for name in ("timeshift-launcher", "timeshift-gtk"):
            if which(name):
                return [name], "timeshift"
        return None
    if which("gnome-software"):
        return ["gnome-software", "--search=timeshift"], "software"
    if which("mintinstall"):
        return ["mintinstall"], "software"
    if which("snap-store"):
        return ["snap-store", "--search=timeshift"], "software"
    return None


def open_restore_point_setup(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    choice = restore_point_setup_command(ctx.which)
    if choice is None:
        return ActionOutcome(
            "failed",
            "Couldn't find Timeshift or a Software app on this computer. "
            "Timeshift can be installed from your distribution's Software app.",
        )
    command, opened = choice
    if not ctx.launch(command):
        return ActionOutcome("failed", "Couldn't open it. Nothing was changed.")
    if opened == "timeshift":
        return ActionOutcome(
            "done",
            "Timeshift is opening and will ask for your password. Choose where to save "
            "restore points, then come back to Everstead.",
        )
    return ActionOutcome(
        "done",
        "The Software app is opening. Install Timeshift, open it once to choose where "
        "to save restore points, then come back to Everstead.",
    )


# ----------------------------------------------------------------------
# Reconnect the network
# ----------------------------------------------------------------------


def reconnect_network(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Re-activate the current connection through NetworkManager (no password)."""
    result = ctx.reconnect(report, stop)
    return ActionOutcome(result.status, result.message, result.details)


# ----------------------------------------------------------------------
# Browser autofill (KeePassXC + Brave)
# ----------------------------------------------------------------------


def _autofill_parts(ctx: ActionContext):
    from horizon.system import browser_autofill, keepassxc

    program = keepassxc.find(ctx.which)
    return browser_autofill, (program.kind if program else ""), browser_autofill.find_browsers(ctx.which)


def set_up_browser_autofill(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    autofill, kind, browsers = _autofill_parts(ctx)
    try:
        result = autofill.set_up(ctx.home, kind, browsers, ctx.which)
    except OSError as error:
        return ActionOutcome("failed", "Couldn't change KeePassXC's settings. Nothing was "
                             "turned on.", f"{type(error).__name__}: {error}")
    return ActionOutcome("done" if result.ok else "failed", result.message)


def turn_off_browser_autofill(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    from horizon.system import browser_autofill

    try:
        result = browser_autofill.turn_off(ctx.home)
    except OSError as error:
        return ActionOutcome("failed", "Couldn't put KeePassXC's settings back.",
                             f"{type(error).__name__}: {error}")
    return ActionOutcome("done" if result.ok else "failed", result.message)


def open_autofill_extension_page(ctx: ActionContext, report: Report,
                                 stop: threading.Event) -> ActionOutcome:
    autofill, _kind, browsers = _autofill_parts(ctx)
    brave = next((b for b in browsers if b.info.id == "brave" and b.can_set_up), None)
    if brave is None:
        return ActionOutcome("failed", autofill.NO_BRAVE)
    if not autofill.open_store_page(brave, ctx.launch):
        return ActionOutcome("failed", "Brave didn't start. Nothing was changed.")
    return ActionOutcome("done", "Brave is opening the KeePassXC-Browser page. Click "
                                 "\u201cAdd to Brave\u201d, then \u201cAdd extension\u201d.")


# Tracker Shield (horizon/system/tracker_shield.py). These download or write
# the user's own lists, then ask the root helper to use them.
# ----------------------------------------------------------------------


def _shield(ctx: ActionContext):
    from horizon.system import tracker_shield

    return tracker_shield, (ctx.shield_paths or tracker_shield.ShieldPaths())


BLOCKLIST_FAILED = (
    "Couldn't download the blocklist. Check that you're online, then try again. "
    "Nothing was changed."
)


def turn_on_tracker_shield(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    shield, paths = _shield(ctx)
    report("Downloading the blocklist…")
    try:
        blocked = shield.download_blocklist(ctx.fetch)
    except shield.DownloadFailed as error:
        return ActionOutcome("failed", BLOCKLIST_FAILED, str(error))
    state = shield.load_state(paths)
    # Once set up, the blocker's own config is the only record of the
    # provider (Dec 12: a choice made with the shield off was undone here).
    first_time = not shield.config_provider(paths)
    written = False
    if shield.lists_writable(paths):
        shield.write_lists(paths, blocked)
        written = True
    outcome, _ = ctx.admin("turn_on_tracker_shield", report)
    if outcome.status != "done":
        return outcome
    message = outcome.message
    if not written:
        # First time: the helper has just made the list folder.
        try:
            shield.write_lists(paths, blocked)
        except OSError as error:
            return ActionOutcome("failed", "Tracker Shield is on, but its blocklist couldn't be "
                                 "saved, so nothing is blocked yet. Try “Update the "
                                 "blocklist”.", str(error))
        reloaded, _ = ctx.admin("reload_tracker_shield", report)
        if reloaded.status != "done":
            return reloaded
    if first_time and state.provider != shield.config_provider(paths):
        switched, _ = ctx.admin("shield_use_" + state.provider, report)
        if switched.status != "done":
            message += " " + switched.message
    state.fell_back = ""
    shield.save_state(paths, state)
    return ActionOutcome("done", message)


def update_tracker_blocklist(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    shield, paths = _shield(ctx)
    report("Downloading the blocklist…")
    try:
        blocked = shield.download_blocklist(ctx.fetch)
        shield.write_lists(paths, blocked)
    except shield.DownloadFailed as error:
        return ActionOutcome("failed", BLOCKLIST_FAILED, str(error))
    except OSError as error:
        return ActionOutcome("failed", "Couldn't save the blocklist. Nothing was changed.", str(error))
    outcome, _ = ctx.admin("reload_tracker_shield", report)
    if outcome.status == "done":
        return ActionOutcome("done", f"The blocklist is up to date ({len(blocked):,} sites).")
    return outcome


# ----------------------------------------------------------------------
# Privacy: possible password files (Dec 14). The page saves which file;
# it's checked against the list again here.
# ----------------------------------------------------------------------


def trash_password_file(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Move one listed possible password file to the Trash (never opened, never deleted for good)."""
    import json as _json

    from horizon import file_operations
    from horizon.system import privacy

    changes = privacy.ChangePaths(home=ctx.home)
    try:
        path = str(_json.loads(changes.trash_request.read_text(encoding="utf-8")).get("path", ""))
    except (OSError, ValueError, AttributeError):
        path = ""
    listed = {f["path"]: f for f in privacy.password_files(ctx.home)}
    if path not in listed:
        return ActionOutcome("failed", "That file isn't there any more. Nothing was moved.")
    name = listed[path]["name"]

    def run(argv):
        result = ctx.run(argv, 30, stop)
        return result[0] if result else 1

    done, problems = file_operations.trash([path], [ctx.home], which=ctx.which, run=run)
    if not done:
        return ActionOutcome("failed", (problems or ["Nothing was moved."])[0])
    return ActionOutcome(
        "done", f"“{name}” is in the Trash. Empty the Trash when you're sure you don't need it: "
        "until then, anyone using this PC could still open it.")


def undo_my_horizon_changes(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    """Before uninstalling: put back every per-user change Everstead made. Each part
    checks that nothing else changed it since; those are left alone and named."""
    from horizon.system import browser_autofill

    done, left = [], []
    # KeePassXC autofill setup.
    if browser_autofill.was_set_up_by_horizon():
        try:
            result = browser_autofill.turn_off(ctx.home)
        except OSError:
            result = None
        if result is not None and result.ok:
            done.append("the autofill setup")
        else:
            left.append("the autofill setup" + (f" ({result.message})" if result else ""))
    # 4. Ctrl+Alt+Del (0.6.38): only when Everstead remembers changing it.
    shortcut = _ctrl_alt_del(ctx)
    if shortcut.remembered():
        result = shortcut.turn_off()
        (done if result.ok else left).append("Ctrl+Alt+Del")
    if not done and not left:
        return ActionOutcome("done", "Everstead hadn't changed anything for you. Nothing was changed.")
    message = ("Put back: " + ", ".join(done) + "." if done else "")
    if left:
        message += (" " if message else "") + "Left alone: " + "; ".join(left) + "."
    return ActionOutcome("done" if not left else "failed", message)


def _ctrl_alt_del(ctx: ActionContext):
    from horizon import brand
    from horizon.system import ctrl_alt_del

    return ctx.ctrl_alt_del or ctrl_alt_del.CtrlAltDel(state_dir=brand.config_dir(ctx.home))


def ctrl_alt_del_on(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    result = _ctrl_alt_del(ctx).turn_on()
    return ActionOutcome("done" if result.ok else "failed", result.message)


def ctrl_alt_del_off(ctx: ActionContext, report: Report, stop: threading.Event) -> ActionOutcome:
    result = _ctrl_alt_del(ctx).turn_off()
    return ActionOutcome("done" if result.ok else "failed", result.message)


LOCAL_FUNCTIONS: dict[str, Callable[[ActionContext, Report, threading.Event], ActionOutcome]] = {
    "empty_trash": empty_trash,
    "clear_thumbnails": clear_thumbnails,
    "remove_old_horizon_files": remove_old_horizon_files,
    "open_software_updater": open_software_updater,
    "install_updates": install_updates,
    "check_restore_point_drive": check_restore_point_drive,
    "trash_password_file": trash_password_file,
    "open_restore_point_setup": open_restore_point_setup,
    "reconnect_network": reconnect_network,
    "set_up_browser_autofill": set_up_browser_autofill,
    "turn_off_browser_autofill": turn_off_browser_autofill,
    "open_autofill_extension_page": open_autofill_extension_page,
    "turn_on_tracker_shield": turn_on_tracker_shield,
    "update_tracker_blocklist": update_tracker_blocklist,
    "undo_my_horizon_changes": undo_my_horizon_changes,
    "ctrl_alt_del_on": ctrl_alt_del_on,
    "ctrl_alt_del_off": ctrl_alt_del_off,
}
