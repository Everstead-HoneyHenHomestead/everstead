#!/usr/bin/python3 -I
# SPDX-License-Identifier: GPL-3.0-or-later
"""Everstead's PackageKit client: asks the system's own install service
(PackageKit, over D-Bus) to look up, install or remove apt packages.

Why a separate small program: PackageKit needs one D-Bus connection that
stays open for the whole job, and typed values that PySide6's D-Bus module
can't send. GLib's D-Bus library (python3-gi, part of every Ubuntu-family
desktop) can. Everstead runs this file with the system's own Python:

    /usr/bin/python3 -I packagekit_client.py <command> [--expect A B ...] -- <arguments>

Safety rules (do not loosen them):
- It runs as the user, never as root. PackageKit checks permission itself
  with polkit (the normal system password window).
- Only the fixed commands below. Every argument must look like a package
  name, a PackageKit package id or a system app launcher path; anything
  else is refused before PackageKit is asked.
- `install` and `remove` simulate first and refuse ("changed") unless the
  result is exactly what Everstead showed on the approval card (--expect).
- Never apt or dpkg: only PackageKit's D-Bus API.

Output: one JSON object per line ("package", "details", "progress",
"error", "authorize", "phase", "finished"). Exit codes: 0 done, 1 failed, 2 refused
(bad arguments), 3 PackageKit can't be reached, 4 changed since the card.
"""

import json
import re
import signal
import sys

PK = "org.freedesktop.PackageKit"
PK_PATH = "/org/freedesktop/PackageKit"
TRANSACTION = "org.freedesktop.PackageKit.Transaction"

FILTER_INSTALLED = 1 << 2
FILTER_NEWEST = 1 << 16
FILTER_ARCH = 1 << 18
FLAG_ONLY_TRUSTED = 1 << 1
FLAG_SIMULATE = 1 << 2

DONE, FAILED, REFUSED, UNREACHABLE, CHANGED = 0, 1, 2, 3, 4

NAME = re.compile(r"^[a-z0-9][a-z0-9.+-]{0,127}$")
PACKAGE_ID = re.compile(
    r"^[a-z0-9][a-z0-9.+-]{0,127};[A-Za-z0-9.+~:_-]{1,128};[a-z0-9_]{0,32};[A-Za-z0-9.+~:_@/-]{0,256}$")
EXPECT = re.compile(r"^[a-z-]{1,32}:[a-z0-9][a-z0-9.+-]{0,127}$")
LAUNCHER = re.compile(r"^/usr/share/(?:[a-z0-9-]+/)?applications/[A-Za-z0-9._+-]{1,200}\.desktop$")
ALLOWED_AUTH = ("org.freedesktop.packagekit.package-install", "org.freedesktop.packagekit.package-remove")

INFO = {
    0: "unknown", 1: "installed", 2: "available", 10: "downloading", 11: "updating",
    12: "installing", 13: "removing", 14: "cleanup", 15: "obsoleting", 18: "finished",
    19: "reinstalling", 20: "downgrading", 21: "preparing", 22: "decompressing",
    23: "untrusted", 24: "trusted", 25: "unavailable",
}
EXIT = {0: "unknown", 1: "success", 2: "failed", 3: "cancelled", 4: "key-required", 5: "eula-required",
        6: "killed", 7: "media-change-required", 8: "need-untrusted", 9: "cancelled-priority",
        10: "skip-transaction", 11: "repair-required"}
ERRORS = {
    2: "no-network", 7: "package-not-installed", 8: "package-not-found", 9: "package-already-installed",
    10: "package-download-failed", 13: "dep-resolution-failed", 17: "transaction-cancelled",
    20: "cannot-remove-system-package", 25: "cannot-cancel", 26: "cannot-get-lock",
    30: "bad-gpg-signature", 31: "missing-gpg-signature", 36: "package-conflicts",
    46: "no-space-on-device", 48: "not-authorized", 58: "package-failed-to-install",
    59: "package-failed-to-remove", 60: "failed-due-to-running-process",
}
STATUS = {1: "wait", 2: "setup", 3: "running", 4: "query", 6: "remove", 8: "download", 9: "install",
          10: "update", 11: "cleanup", 13: "dep-resolve", 14: "sig-check", 16: "commit",
          18: "finished", 19: "cancel", 30: "waiting-for-lock", 31: "waiting-for-auth"}
# PackageKit's PkAuthorizeEnum (checked against PackageKitGlib: YES is 1, NO is 2).
AUTHORIZE = {0: "unknown", 1: "yes", 2: "no", 3: "interactive"}


def say(**data):
    print(json.dumps(data), flush=True)


class Refused(Exception):
    pass


def parse_arguments(argv):
    """(command, expected, arguments). Raises Refused for anything not allowed."""
    if not argv:
        raise Refused("no command")
    command, rest = argv[0], argv[1:]
    expected = []
    if rest[:1] == ["--expect"]:
        rest = rest[1:]
        while rest and rest[0] != "--":
            expected.append(rest.pop(0))
    if rest[:1] != ["--"]:
        raise Refused("missing --")
    args = rest[1:]
    if not args:
        raise Refused("nothing to do")
    check = {
        "resolve": NAME, "details": PACKAGE_ID, "simulate-install": PACKAGE_ID,
        "simulate-remove": PACKAGE_ID, "install": PACKAGE_ID, "remove": PACKAGE_ID,
        "owner": LAUNCHER,
    }
    if command == "can-authorize":
        if len(args) != 1 or args[0] not in ALLOWED_AUTH:
            raise Refused("unknown permission")
    elif command in check:
        if len(args) > 64 or not all(check[command].match(a) and ".." not in a for a in args):
            raise Refused("bad argument")
        if command == "owner" and len(args) != 1:
            raise Refused("one launcher only")
    else:
        raise Refused("unknown command")
    if command in ("install", "remove"):
        if not expected or not all(EXPECT.match(e) for e in expected):
            raise Refused("install and remove need --expect")
    elif expected:
        raise Refused("--expect is only for install and remove")
    return command, sorted(set(expected)), args


class Client:
    def __init__(self, Gio, GLib):
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.loop = GLib.MainLoop()
        self.current = None
        self.cancel_asked = False

    def call(self, path, interface, method, signature, values, reply=None):
        args = self.GLib.Variant(signature, values) if signature else None
        result = self.bus.call_sync(PK, path, interface, method, args,
                                    self.GLib.VariantType(reply) if reply else None,
                                    self.Gio.DBusCallFlags.NONE, 120000, None)
        return result.unpack() if result is not None else ()

    def can_authorize(self, action):
        value = self.call(PK_PATH, PK, "CanAuthorize", "(s)", (action,), "(u)")[0]
        say(authorize=AUTHORIZE.get(value, "unknown"))
        return DONE

    def transaction(self, method, signature, values, stage="", quiet=False):
        """Run one PackageKit transaction to the end. Returns (exit name, packages, error)."""
        path = self.call(PK_PATH, PK, "CreateTransaction", None, None, "(o)")[0]
        self.current = path
        found, state = [], {"exit": "unknown", "error": None, "percent": -1, "status": "", "cancel": False}

        def on_signal(connection, sender, object_path, interface, name, parameters, *data):
            values = parameters.unpack()
            if interface == "org.freedesktop.DBus.Properties":
                changed = values[1]
                update = False
                if "Percentage" in changed:
                    state["percent"] = changed["Percentage"] if changed["Percentage"] <= 100 else -1
                    update = True
                if "Status" in changed:
                    state["status"] = STATUS.get(changed["Status"], "")
                    update = True
                if "AllowCancel" in changed:
                    state["cancel"] = bool(changed["AllowCancel"])
                    update = True
                if update and not quiet:
                    say(progress={"percent": state["percent"], "status": state["status"],
                                  "allow_cancel": state["cancel"]})
            elif name == "Package":
                info, package_id, summary = values
                entry = {"info": INFO.get(info, "unknown"), "id": package_id, "summary": summary}
                if stage:
                    entry["stage"] = stage
                found.append(entry)
            elif name == "Details":
                detail = values[0]
                say(details={key: detail.get(key) for key in
                             ("package-id", "summary", "description", "url", "license", "size",
                              "download-size") if key in detail})
            elif name == "ErrorCode":
                state["error"] = {"code": ERRORS.get(values[0], "error-%d" % values[0]), "details": values[1]}
            elif name == "Finished":
                state["exit"] = EXIT.get(values[0], "unknown")
                self.loop.quit()

        subscriptions = [
            self.bus.signal_subscribe(PK, TRANSACTION, None, path, None, self.Gio.DBusSignalFlags.NONE, on_signal),
            self.bus.signal_subscribe(PK, "org.freedesktop.DBus.Properties", "PropertiesChanged", path, None,
                                      self.Gio.DBusSignalFlags.NONE, on_signal),
        ]
        try:
            # interactive=true: PackageKit may show the system's password window.
            self.call(path, TRANSACTION, "SetHints", "(as)", (["interactive=true", "background=false"],))
            self.call(path, TRANSACTION, method, signature, values)
            self.loop.run()
        except self.GLib.Error as error:
            state["exit"] = "failed"
            state["error"] = {"code": "dbus", "details": error.message}
        finally:
            for subscription in subscriptions:
                self.bus.signal_unsubscribe(subscription)
            self.current = None
        if state["error"]:
            say(error=state["error"])
        return state["exit"], found, state["error"]

    def cancel(self):
        """Ctrl-C / terminate from Everstead: ask PackageKit to stop (only works before
        the changes start; PackageKit refuses later, and the job finishes)."""
        self.cancel_asked = True
        if self.current:
            try:
                self.call(self.current, TRANSACTION, "Cancel", None, None)
            except self.GLib.Error:
                pass
        return True

    def simulate_remove(self, ids):
        packages = []
        for stage, autoremove in (("deps", False), ("auto", True)):
            outcome, found, _ = self.transaction(
                "RemovePackages", "(tasbb)", (FLAG_SIMULATE, ids, True, autoremove), stage, quiet=True)
            if outcome != "success":
                return outcome, packages
            packages += found
        return "success", packages

    def changes(self, found):
        return sorted({"%s:%s" % (p["info"], p["id"].split(";")[0]) for p in found})

    def run(self, command, expected, args):
        if command == "can-authorize":
            return self.can_authorize(args[0])
        if command == "resolve":
            outcome, found, _ = self.transaction("Resolve", "(tas)", (FILTER_ARCH, args), quiet=True)
        elif command == "owner":
            outcome, found, _ = self.transaction("SearchFiles", "(tas)", (FILTER_INSTALLED, args), quiet=True)
        elif command == "details":
            outcome, found, _ = self.transaction("GetDetails", "(as)", (args,), quiet=True)
        elif command == "simulate-install":
            outcome, found, _ = self.transaction(
                "InstallPackages", "(tas)", (FLAG_ONLY_TRUSTED | FLAG_SIMULATE, args), quiet=True)
        elif command == "simulate-remove":
            outcome, found = self.simulate_remove(args)
        elif command == "install":
            say(phase="checking")                    # is it still exactly what the card showed?
            outcome, found, _ = self.transaction(
                "InstallPackages", "(tas)", (FLAG_ONLY_TRUSTED | FLAG_SIMULATE, args), quiet=True)
            if outcome != "success":
                say(finished=outcome)
                return FAILED
            if self.changes(found) != expected:
                say(error={"code": "changed", "details": " ".join(self.changes(found))})
                say(finished="refused")
                return CHANGED
            if self.cancel_asked:
                say(finished="cancelled")
                return FAILED
            say(phase="changing")                    # PackageKit may ask for the password now
            outcome, found, _ = self.transaction("InstallPackages", "(tas)", (FLAG_ONLY_TRUSTED, args))
        elif command == "remove":
            say(phase="checking")                    # is it still exactly what the card showed?
            outcome, found, _ = self.transaction(
                "RemovePackages", "(tasbb)", (FLAG_SIMULATE, args, True, True), quiet=True)
            if outcome != "success":
                say(finished=outcome)
                return FAILED
            if self.changes(found) != expected:
                say(error={"code": "changed", "details": " ".join(self.changes(found))})
                say(finished="refused")
                return CHANGED
            if self.cancel_asked:
                say(finished="cancelled")
                return FAILED
            say(phase="changing")                    # PackageKit may ask for the password now
            outcome, found, _ = self.transaction("RemovePackages", "(tasbb)", (0, args, True, True))
        else:                                   # parse_arguments already refused it
            return REFUSED
        for package in found:
            say(package=package)
        say(finished=outcome)
        return DONE if outcome == "success" else FAILED


def main(argv):
    try:
        command, expected, args = parse_arguments(argv)
    except Refused as why:
        say(error={"code": "refused", "details": str(why)})
        return REFUSED
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        say(error={"code": "no-gi", "details": "python3-gi is missing"})
        return UNREACHABLE
    try:
        client = Client(Gio, GLib)
        client.call(PK_PATH, "org.freedesktop.DBus.Peer", "Ping", None, None)
    except GLib.Error as error:
        say(error={"code": "no-packagekit", "details": error.message})
        return UNREACHABLE
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, client.cancel)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, client.cancel)
    return client.run(command, expected, args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
