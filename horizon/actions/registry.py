# SPDX-License-Identifier: GPL-3.0-or-later
"""The fixed list of things Everstead can change on the computer.

Every change Everstead makes is one of these Actions. Nothing else runs:
not text the user typed, not anything an AI suggests. An AI may only
suggest one of these ids, and the user still sees the approval card.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional


class Risk(Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


RISK_TEXT = {
    Risk.NONE: "No risk",
    Risk.LOW: "Low risk",
    Risk.MEDIUM: "Medium risk",
    Risk.HIGH: "High risk",
}


@dataclass(frozen=True)
class Action:
    """One change Everstead knows how to make, described in plain English."""

    id: str
    title: str                 # "Empty the Trash" (also the Fix button label)
    what_it_does: str          # one or two plain sentences for the approval card
    risk: Risk
    needs_admin: bool          # runs through the root helper (needs a password)
    snapshot_first: bool       # make a restore point first
    undo_hint: str             # how to undo, or "" if there is nothing to say
    estimated_time: str        # "A few seconds"
    progress_text: str         # shown while it runs: "Emptying the Trash…"
    operation: str             # the exact operation, for experts ("Show details")
    uses_internet: bool = False
    # Runs through the helper without a password (Tracker Shield's turn off,
    # reload and count: see helper/com.honeyhenhomestead.everstead.policy).
    password_free: bool = False
    # Why no password is asked, for the card (0.6.43: turning Tracker Shield
    # off is a deliberate safety escape, so a cancel can never be mistaken).
    no_password_why: str = ""
    # The helper's policy asks for the password every time (auth_admin). All
    # other password actions use auth_admin_keep: polkit remembers the password
    # for a few minutes for that same action, so the card says "may" (0.6.44).
    password_every_time: bool = False
    # Name of the function in horizon.actions.local for non-admin actions.
    local_function: Optional[str] = None

    @property
    def needs_card(self) -> bool:
        """An approval card is shown unless the action is risk-free AND needs no password.

        (A password prompt must never appear out of nowhere.)
        """
        return self.risk is not Risk.NONE or self.needs_admin


ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="empty_trash",
            title="Empty the Trash",
            what_it_does="Permanently deletes everything in your Trash to free up space.",
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="This can't be undone. Files emptied from the Trash are gone for good.",
            estimated_time="A few seconds",
            progress_text="Emptying the Trash…",
            operation="gio trash --empty",
            local_function="empty_trash",
        ),
        Action(
            id="clear_thumbnails",
            title="Clear picture previews",
            what_it_does=(
                "Deletes the small preview pictures your file manager saved. "
                "Your own photos and files are not touched."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Nothing to undo: previews are made again as you browse your folders.",
            estimated_time="A few seconds",
            progress_text="Clearing picture previews…",
            operation="Delete the contents of ~/.cache/thumbnails",
            local_function="clear_thumbnails",
        ),
        Action(
            id="clean_package_cache",
            title="Remove downloaded update files",
            what_it_does=(
                "Deletes copies of update files that were already installed. "
                "Your apps keep working."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="Nothing to undo: the files are downloaded again if they're ever needed.",
            estimated_time="A few seconds",
            progress_text="Removing downloaded update files…",
            operation="apt-get clean",
        ),
        Action(
            id="remove_unused_packages",
            password_every_time=True,
            title="Remove software nobody uses any more",
            what_it_does=(
                "Removes old software packages that nothing on your computer needs "
                "any more, such as old system parts left behind by updates."
            ),
            risk=Risk.MEDIUM,
            needs_admin=True,
            snapshot_first=True,
            undo_hint="If anything stops working, go back using the restore point made first.",
            estimated_time="About a minute",
            progress_text="Removing unused software…",
            operation="apt-get autoremove --purge -y",
        ),
        Action(
            id="refresh_software_lists",
            title="Check for new updates",
            what_it_does="Downloads the latest lists of available updates. Nothing is installed.",
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="",
            estimated_time="Up to a minute",
            progress_text="Checking for new updates…",
            operation="apt-get update",
            uses_internet=True,
        ),
        Action(
            id="create_restore_point",
            title="Make a restore point",
            what_it_does=(
                "Saves a copy of your system settings and apps (not your personal files) "
                "so you can go back if something goes wrong."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="You can delete restore points later in Timeshift.",
            estimated_time="A few minutes",
            progress_text="Making a restore point…",
            operation='timeshift --create --comments "Made by Everstead" --scripted',
        ),
        Action(
            id="list_restore_points",
            title="Check restore points",
            what_it_does="Shows the restore points saved on this computer. Nothing is changed.",
            risk=Risk.NONE,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A few seconds",
            progress_text="Checking restore points…",
            operation="timeshift --list --scripted",
        ),
        Action(
            id="vacuum_journal",
            title="Shrink old system logs",
            what_it_does=(
                "Deletes the oldest system log messages so the logs take up no more "
                "than 200 MB. Recent messages are kept."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="This can't be undone, but old log messages are rarely needed.",
            estimated_time="A few seconds",
            progress_text="Shrinking old system logs…",
            operation="journalctl --vacuum-size=200M",
        ),
        Action(
            id="start_print_service",
            title="Start the print service",
            what_it_does=(
                "Starts your computer's print service (CUPS) again, so your printers can print. "
                "Nothing else is changed."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="Nothing to undo: the print service normally runs all the time.",
            estimated_time="A few seconds",
            progress_text="Starting the print service…",
            operation="systemctl start cups.service",
        ),
        Action(
            id="install_recommended_drivers",
            password_every_time=True,
            title="Make a restore point, then install the recommended drivers",
            what_it_does=(
                "Makes a restore point first, then downloads and installs the extra driver your "
                "system recommends for this computer, exactly the version shown here. You'll need "
                "to restart afterwards."
            ),
            risk=Risk.MEDIUM,
            needs_admin=True,
            snapshot_first=True,
            undo_hint=(
                "To go back: open Timeshift, pick the restore point called “Made by Everstead before "
                "installing drivers” and choose Restore. If your PC won't start, see “If your PC won't "
                "start” in Help."
            ),
            estimated_time="Usually 5 to 15 minutes, plus a restart",
            progress_text="Installing the recommended drivers…",
            # The card adds the exact package=version list (0.6.49).
            operation="apt-get install -y",
            uses_internet=True,
        ),
        Action(
            id="open_software_updater",
            title="Open the update tool",
            what_it_does="Opens your system's own update tool, where you can install updates.",
            risk=Risk.NONE,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A moment",
            progress_text="Opening the update tool…",
            operation="update-manager, mintupdate or gnome-software --mode=updates",
            local_function="open_software_updater",
        ),
        Action(
            id="check_restore_point_drive",
            title="Check again",
            what_it_does=(
                "Checks whether Timeshift is open or busy, and whether the drive your restore "
                "points are saved on is connected. Only looks; changes nothing."
            ),
            risk=Risk.NONE,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A moment",
            progress_text="Checking…",
            operation=("read /proc/*/comm for a running timeshift program; read "
                       "/etc/timeshift/timeshift.json and /dev/disk/by-uuid/<its drive>"),
            local_function="check_restore_point_drive",
        ),
        Action(
            id="open_restore_point_setup",
            title="Set up restore points",
            what_it_does=(
                "Opens Timeshift so you can choose where restore points are saved, "
                "or the Software app to install it first."
            ),
            risk=Risk.NONE,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A moment",
            progress_text="Opening restore point setup…",
            operation="timeshift-launcher, or gnome-software --search=timeshift",
            local_function="open_restore_point_setup",
        ),
        Action(
            id="reconnect_network",
            title="Reconnect",
            what_it_does=(
                "Switches your current network connection off and on again, so your "
                "computer asks the router for fresh settings. You'll be offline for a few seconds."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Nothing to undo: the same connection comes back with fresh settings.",
            estimated_time="Up to a minute",
            progress_text="Reconnecting…",
            operation=(
                "NetworkManager ActivateConnection on the current connection and device "
                "(like nmcli connection up)"
            ),
            local_function="reconnect_network",
        ),
        # Ctrl+Alt+Del like Windows' Task Manager (tester, Dec 27, 0.6.38). Opt-in,
        # with "Put Ctrl+Alt+Del back" in Settings (horizon/system/ctrl_alt_del.py).
        Action(
            id="ctrl_alt_del_on",
            title="Make Ctrl+Alt+Del open the close-an-app list",
            what_it_does=(
                "Pressing Ctrl+Alt+Del will open Everstead's list of apps to close, like Task "
                "Manager on Windows. Everstead remembers what Ctrl+Alt+Del does now (usually it "
                "opens the Log Out window), so you can put it back."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Settings → Keyboard → \u201cPut Ctrl+Alt+Del back\u201d.",
            estimated_time="A second",
            progress_text="Changing Ctrl+Alt+Del…",
            operation=("gsettings: take <Control><Alt>Delete out of org.gnome.settings-daemon.plugins."
                       "media-keys (logout); add the custom shortcut everstead-close-app: "
                       "<Control><Alt>Delete runs \u201ceverstead --close-app\u201d"),
            local_function="ctrl_alt_del_on",
        ),
        Action(
            id="ctrl_alt_del_off",
            title="Put Ctrl+Alt+Del back",
            what_it_does="Ctrl+Alt+Del does what it did before Everstead changed it.",
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="You can make Ctrl+Alt+Del open the close-an-app list again at any time.",
            estimated_time="A second",
            progress_text="Putting Ctrl+Alt+Del back…",
            operation=("gsettings: remove the custom shortcut everstead-close-app; put back the "
                       "media-keys shortcuts Everstead remembered"),
            local_function="ctrl_alt_del_off",
        ),
    )
}


# Browser autofill (horizon/system/browser_autofill.py; Dec 11: Everstead
# makes the KeePassXC changes itself, after the approval card). Started only
# from the Passwords page, so they are kept out of ACTIONS (the Health checks'
# fixes, the command bar and the assistant). The generic runner runs them, so
# they get the same card, history and results.
AUTOFILL_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="set_up_browser_autofill",
            title="Set up KeePassXC for Brave",
            what_it_does=(
                "Turns on KeePassXC's browser integration and lets Brave talk to KeePassXC, "
                "so the KeePassXC-Browser extension can fill in your passwords. Your vault "
                "and Brave's own settings aren't changed."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Undo with \u201cTurn off autofill setup\u201d on the Passwords page.",
            estimated_time="A second",
            progress_text="Setting up KeePassXC for Brave…",
            operation=(
                "Set Enabled=true under [Browser] in ~/.config/keepassxc/keepassxc.ini (a copy "
                "is kept as keepassxc.ini.before-everstead), and write "
                "~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts/"
                "org.keepassxc.keepassxc_browser.json pointing at keepassxc-proxy"
            ),
            local_function="set_up_browser_autofill",
        ),
        Action(
            id="turn_off_browser_autofill",
            title="Turn off autofill setup",
            what_it_does=(
                "Puts KeePassXC's browser setting and Brave's connection to KeePassXC back "
                "the way they were before Everstead set them up."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="You can set autofill up again at any time.",
            estimated_time="A second",
            progress_text="Turning off autofill setup…",
            operation=(
                "Put back [Browser] Enabled in ~/.config/keepassxc/keepassxc.ini and remove "
                "the Brave connection file only if Everstead wrote them"
            ),
            local_function="turn_off_browser_autofill",
        ),
        Action(
            id="open_autofill_extension_page",
            title="Open KeePassXC-Browser in Brave",
            what_it_does=(
                "Opens the KeePassXC-Browser page of the Chrome Web Store in Brave. "
                "You click \u201cAdd to Brave\u201d yourself."
            ),
            risk=Risk.NONE,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A few seconds",
            progress_text="Opening Brave…",
            operation="brave-browser https://chromewebstore.google.com/detail/keepassxc-browser/"
                      "oboonakemofpalcgghocfoadofidjkkk",
            uses_internet=True,
            local_function="open_autofill_extension_page",
        ),
    )
}


# Tracker Shield (horizon/system/tracker_shield.py; Dec 12). Started only
# from the Tracker Shield page, so they are kept out of ACTIONS. The helper
# (helper/everstead-helper, SHIELD_HANDLERS) knows exactly these ids.
_SHIELD_DROPIN = "/etc/systemd/resolved.conf.d/90-everstead-shield.conf"


def _use_provider(provider_id: str, name: str) -> "Action":
    return Action(
        id=f"shield_use_{provider_id}",
        password_free=True,
        title=f"Use {name} for Tracker Shield",
        what_it_does=(
            f"Tracker Shield sends the lookups it doesn't block, encrypted, to {name}. "
            "If {name} can't be reached, the shield stays with the provider it has now."
        ).replace("{name}", name),
        risk=Risk.LOW,
        needs_admin=True,
        snapshot_first=False,
        undo_hint="You can switch back at any time.",
        estimated_time="A few seconds",
        progress_text=f"Switching to {name}…",
        operation=(
            f"pkexec everstead-helper shield_use_{provider_id}: rewrite /etc/everstead/shield/"
            "dnscrypt-proxy.toml, restart dnscrypt-proxy, test a lookup (put the old file "
            "back if it fails)"
        ),
    )


SHIELD_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="turn_on_tracker_shield",
            title="Turn on Tracker Shield",
            what_it_does=(
                "Blocks ads and trackers for every app on this PC. The first time, Everstead "
                "installs a small blocker (dnscrypt-proxy) from Ubuntu's own software. It "
                "downloads a blocklist from GitHub, and the lookups it doesn't block go "
                "encrypted to your chosen provider. Firefox, Chrome and Brave get their own "
                "\u201csecure DNS\u201d turned off so they can't skip the shield, so they'll say "
                "they're \u201cmanaged by your organization\u201d: that's Everstead. If websites stop "
                "loading, Everstead puts your normal DNS back by itself."
            ),
            risk=Risk.MEDIUM,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="Turn it off at any time: your DNS goes back to exactly how it was.",
            estimated_time="Up to a minute (longer the first time)",
            progress_text="Turning on Tracker Shield…",
            operation=(
                "Download https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts into "
                "/var/lib/everstead/shield/blocked-names.txt; pkexec everstead-helper "
                "turn_on_tracker_shield: mask dnscrypt-proxy-resolvconf.service, apt-get install "
                "dnscrypt-proxy (first time), write /etc/everstead/shield/dnscrypt-proxy.toml and "
                "a dnscrypt-proxy.service drop-in, write " + _SHIELD_DROPIN + " (DNS=127.0.2.1, "
                "Domains=~.), restart systemd-resolved, test a lookup and undo it all if it fails; "
                "then write Everstead's browser policy files (Firefox DNSOverHTTPS off, locked; "
                "Chrome/Brave DnsOverHttpsMode off) for the browsers on this PC"
            ),
            uses_internet=True,
            local_function="turn_on_tracker_shield",
        ),
        Action(
            id="turn_off_tracker_shield",
            password_free=True,
            no_password_why=("No password needed: turning Tracker Shield off is always allowed, so "
                             "you can get websites working again straight away. It starts as soon "
                             "as you approve."),
            title="Turn off Tracker Shield",
            what_it_does=(
                "Puts your PC's DNS back to exactly how it was before Tracker Shield, stops "
                "the blocker and removes Everstead's browser policies. Today's count of blocked "
                "sites is cleared."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="You can turn it back on at any time.",
            estimated_time="A few seconds",
            progress_text="Turning off Tracker Shield…",
            operation=(
                "pkexec everstead-helper turn_off_tracker_shield: delete " + _SHIELD_DROPIN + ", "
                "restart systemd-resolved, systemctl disable --now dnscrypt-proxy.service "
                "dnscrypt-proxy.socket"
            ),
        ),
        Action(
            id="remove_tracker_shield",
            password_every_time=True,
            title="Remove Tracker Shield completely",
            what_it_does=(
                "Turns the shield off, then removes the blocker (dnscrypt-proxy) and every file "
                "Everstead made for it."
            ),
            risk=Risk.MEDIUM,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="Turning the shield on again installs the blocker again.",
            estimated_time="Up to a minute",
            progress_text="Removing Tracker Shield…",
            operation=(
                "pkexec everstead-helper remove_tracker_shield: turn off, apt-get purge "
                "dnscrypt-proxy (only if Everstead installed it), delete /etc/everstead/shield, "
                "/var/lib/everstead/shield, the dnscrypt-proxy.service drop-in and the "
                "dnscrypt-proxy-resolvconf.service mask"
            ),
        ),
        Action(
            id="update_tracker_blocklist",
            password_free=True,
            title="Update the blocklist",
            what_it_does="Downloads the newest blocklist from GitHub and starts using it.",
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="",
            estimated_time="Up to a minute",
            progress_text="Updating the blocklist…",
            operation=(
                "Download https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts into "
                "/var/lib/everstead/shield/blocked-names.txt; pkexec everstead-helper "
                "reload_tracker_shield"
            ),
            uses_internet=True,
            local_function="update_tracker_blocklist",
        ),
        _use_provider("quad9", "Quad9"),
        _use_provider("mullvad", "Mullvad"),
        _use_provider("adguard", "AdGuard"),
        # Used by Everstead itself, never offered as buttons: no password (see
        # helper/com.honeyhenhomestead.everstead.policy) and nothing on them to approve.
        Action(
            id="reload_tracker_shield",
            password_free=True,
            title="Reload Tracker Shield's lists",
            what_it_does="Lets Tracker Shield use the lists you just changed.",
            risk=Risk.NONE,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="",
            estimated_time="A few seconds",
            progress_text="Reloading the lists…",
            operation="pkexec everstead-helper reload_tracker_shield",
        ),
    )
}


# Install updates with a restore point first (Dec 13): a local step
# checks the restore point drive, the helper's create_update_restore_point
# makes and prunes Everstead's own points, then the update tool opens.
UPDATE_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="install_updates",
            title="Make a restore point, then install updates",
            what_it_does=(
                "Makes a Timeshift restore point first (saved where Timeshift is set up to save "
                "them), then opens your system's update tool, where you install the updates. "
                "Everstead keeps its own last 3 “before updates” restore points and never touches "
                "any others or Timeshift's settings."
            ),
            risk=Risk.MEDIUM,
            needs_admin=True,
            snapshot_first=True,
            undo_hint=(
                "To go back: open Timeshift, pick the restore point called “Everstead: before "
                "updates” and choose Restore. If your PC won't start, see “If your PC won't "
                "start” in Help."
            ),
            estimated_time="Usually a few minutes (the first restore point can take much longer)",
            progress_text="Making a restore point…",
            operation=(
                "pkexec everstead-helper create_update_restore_point: timeshift --create --comments "
                "'Everstead: before updates' --scripted, then timeshift --delete only for Everstead's "
                "own older 'before updates' points beyond the last 3; then open update-manager, "
                "mintupdate or gnome-software --mode=updates. First, without a password: check "
                "the restore point drive is connected"
            ),
            local_function="install_updates",
        ),
        # The helper step of install_updates. Not offered on its own anywhere;
        # registered so Everstead's allow-list lets it reach the helper (Dec 14:
        # left out, so it was refused as "an unknown change").
        Action(
            id="create_update_restore_point",
            title="Make a restore point before updates",
            what_it_does=(
                "Makes a Timeshift restore point called “Everstead: before updates”, then removes "
                "Everstead's own older ones beyond the last 3. Nothing else is touched."
            ),
            risk=Risk.LOW,
            needs_admin=True,
            snapshot_first=False,
            undo_hint="Restore points can be removed in Timeshift.",
            estimated_time="Usually a few minutes (the first restore point can take much longer)",
            progress_text="Making a restore point…",
            operation=(
                "pkexec everstead-helper create_update_restore_point: timeshift --create --comments "
                "'Everstead: before updates' --scripted, then timeshift --delete only for Everstead's "
                "own older 'before updates' points beyond the last 3"
            ),
        ),
    )
}


# Privacy dashboard (horizon/system/privacy.py; Dec 14). Started only
# from the Privacy page, which saves which file first.
PRIVACY_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="trash_password_file",
            title="Move a possible password file to the Trash",
            what_it_does="Moves one file the Privacy page listed to the Trash (the page names it).",
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="You can take it back out of the Trash until you empty it.",
            estimated_time="A moment",
            progress_text="Moving the file to the Trash…",
            operation="gio trash -- <the listed file>; only a file the page listed, never opened",
            local_function="trash_password_file",
        ),
    )
}


# Application recovery (horizon/app_recovery.py). These act on one app the
# user picked, so they have their own card and are kept out of ACTIONS: the
# generic runner, the command bar and any AI can never start them by id.
APP_RECOVERY_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="restore_app_window",
            title="Restore existing window",
            what_it_does="Try to bring the existing application back.",
            risk=Risk.NONE,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="",
            estimated_time="About 10 seconds",
            progress_text="Trying to bring the app back…",
            operation=(
                "D-Bus org.freedesktop.Application.Activate if the app supports it, "
                "otherwise gtk-launch <app>"
            ),
        ),
        Action(
            id="force_restart_app",
            title="Force close and restart",
            what_it_does="May result in loss of unsaved work.",
            risk=Risk.MEDIUM,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Work that wasn't saved can't be brought back.",
            estimated_time="Up to 10 seconds",
            progress_text="Closing the app…",
            operation=(
                "SIGTERM to the app's own processes (yours only), wait up to 5 s, "
                "SIGKILL what is left, then gtk-launch <app>"
            ),
        ),
    )
}


# Close a frozen or stuck app from Home (0.6.29), like Task Manager's "End task".
# Like Application recovery, these only ever act on one of the user's own apps
# that Everstead found running; they're never started by id alone.
APP_CLOSE_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="close_app",
            title="Close the app",
            what_it_does="Asks the app to close, like clicking its × button. Anything you haven't saved may be lost.",
            risk=Risk.MEDIUM,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Open the app again from Applications. Work that wasn't saved can't be brought back.",
            estimated_time="Up to 5 seconds",
            progress_text="Asking the app to close…",
            operation="SIGTERM to the app's own processes (yours only), then wait up to 5 s",
        ),
        Action(
            id="force_close_app",
            title="Force close",
            what_it_does="Stops the app straight away. Anything you haven't saved will be lost.",
            risk=Risk.HIGH,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Open the app again from Applications. Work that wasn't saved can't be brought back.",
            estimated_time="A few seconds",
            progress_text="Forcing the app to close…",
            operation="SIGKILL to the app's processes that are still running (yours only)",
        ),
    )
}

# Which Health checks to run again after each action, so the cards update.
RELATED_CHECKS: dict[str, tuple[str, ...]] = {
    "empty_trash": ("cleanup", "disk_space"),
    "clear_thumbnails": ("cleanup", "disk_space"),
    "clean_package_cache": ("cleanup", "disk_space"),
    "remove_unused_packages": ("cleanup", "disk_space"),
    "vacuum_journal": ("cleanup", "disk_space"),
    "refresh_software_lists": ("updates",),
    "create_restore_point": ("restore_points", "disk_space"),
    "list_restore_points": (),
    "open_software_updater": ("updates",),
    "install_updates": ("updates", "restore_points"),
    "check_restore_point_drive": ("restore_points",),
    "open_restore_point_setup": ("restore_points",),
    "reconnect_network": ("network",),
    "start_print_service": (),
    "install_recommended_drivers": (),
    "ctrl_alt_del_on": (),
    "ctrl_alt_del_off": (),
}


# Settings → "Before you uninstall Everstead" (Dec 14). Removing the .deb undoes
# Everstead's system-wide changes itself; this puts back what it changed for you.
UNINSTALL_ACTIONS: dict[str, Action] = {
    action.id: action
    for action in (
        Action(
            id="undo_my_horizon_changes",
            title="Undo Everstead's changes for you",
            what_it_does=(
                "Puts back what Everstead changed for you: the KeePassXC autofill setup and "
                "Ctrl+Alt+Del. Anything changed by something else since is left alone. Your vault, files and "
                "Everstead's settings stay."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="You can turn each of these on again in Everstead.",
            estimated_time="A few seconds",
            progress_text="Putting your settings back…",
            operation="KeePassXC browser setting back; Ctrl+Alt+Del back",
            local_function="undo_my_horizon_changes",
        ),
        # Horizon was renamed Everstead (0.6.0, Dec 19). Its old folders are
        # kept after the move until the person removes them here.
        Action(
            id="remove_old_horizon_files",
            title="Remove files from an older version (Horizon)",
            what_it_does=(
                "Everstead used to be called Horizon. This deletes Horizon's old folders and "
                "settings, which were copied to Everstead when it was renamed, and Horizon's "
                "old online-AI keys in your keyring. "
                "Everstead keeps its own copies: your vault, history and settings stay."
            ),
            risk=Risk.LOW,
            needs_admin=False,
            snapshot_first=False,
            undo_hint="Can't be undone, but Everstead already has its own copy of everything.",
            estimated_time="A few seconds",
            progress_text="Removing files from the older version…",
            operation=("Delete ~/.config/horizon, ~/.local/share/horizon, ~/.local/state/horizon, "
                       "~/.cache/horizon (only those copied to Everstead), "
                       "~/.config/Project Horizon/Project Horizon.conf and the keyring entries "
                       "for application=horizon"),
            local_function="remove_old_horizon_files",
        ),
    )
}


def get_action(action_id: str) -> Action | None:
    """The registered action with this id, or None. Never builds anything new."""
    if not isinstance(action_id, str):
        return None
    return (ACTIONS.get(action_id) or AUTOFILL_ACTIONS.get(action_id)
            or SHIELD_ACTIONS.get(action_id) or UPDATE_ACTIONS.get(action_id)
            or PRIVACY_ACTIONS.get(action_id) or UNINSTALL_ACTIONS.get(action_id))


PASSWORD_EVERY_TIME = "You'll be asked for your password."
PASSWORD_MAYBE = "You may be asked for your password (not if you entered it in the last few minutes)."


def card_info(action: Action, needs_setup: bool = False) -> dict:
    """Everything the approval card shows, as plain data for QML."""
    notes = []
    if action.snapshot_first:
        notes.append("A restore point is made first.")
    if action.uses_internet:
        notes.append("This uses the internet.")
    if action.needs_admin and not action.password_free and action.password_every_time:
        notes.append(PASSWORD_EVERY_TIME)
    elif action.needs_admin and not action.password_free:
        notes.append(PASSWORD_MAYBE)
    elif action.no_password_why:
        notes.append(action.no_password_why)
    elif action.needs_card:
        notes.append("No password needed.")
    return {
        "id": action.id,
        "title": action.title,
        "whatItDoes": action.what_it_does,
        "risk": action.risk.value,
        "riskText": RISK_TEXT[action.risk],
        "needsAdmin": action.needs_admin,
        "snapshotFirst": action.snapshot_first,
        "usesInternet": action.uses_internet,
        "undoHint": action.undo_hint,
        "estimatedTime": action.estimated_time,
        "operation": action.operation,
        "notes": notes,
        "needsCard": action.needs_card,
        "needsSetup": needs_setup,
    }
