# SPDX-License-Identifier: GPL-3.0-or-later
"""Install apps step I2: apt install and uninstall through PackageKit,
protections, the settings folders, and "Install missing tools".

PackageKit is never really asked here: a fake answers the Everstead PackageKit
client's command lines with the client's own JSON lines, for pretend Zorin 18,
Linux Mint 22 (Cinnamon) and Pop!_OS 24.04 (COSMIC) computers. Nothing is
installed or removed.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from horizon import apt_apps as apt
from horizon import install_apps as ia
from horizon.system import debian_packages as dp
from horizon.system import missing_tools as mt
from horizon.system import packagekit as pk
from horizon.system import packagekit_client as client

ROOT = Path(__file__).resolve().parent.parent

# ----------------------------------------------------------------------
# Pretend computers
# ----------------------------------------------------------------------

OS_RELEASE = {
    "zorin": {"ID": "zorin", "ID_LIKE": "ubuntu debian"},
    "mint": {"ID": "linuxmint", "ID_LIKE": "ubuntu debian"},
    "pop": {"ID": "pop", "ID_LIKE": "ubuntu debian"},
    "ubuntu": {"ID": "ubuntu", "ID_LIKE": "debian"},
}
DESKTOP = {"zorin": "zorin:GNOME", "mint": "X-Cinnamon", "pop": "COSMIC", "ubuntu": "ubuntu:GNOME"}


def pid(name, version="1.0", data="ubuntu-noble-main"):
    return f"{name};{version};amd64;{data}"


class Machine:
    """What PackageKit would answer on a pretend PC."""

    def __init__(self, distro):
        self.distro = distro
        self.installed: dict[str, str] = {}        # name -> summary
        self.available: dict[str, str] = {}
        self.sizes: dict[str, int] = {}
        self.owners: dict[str, str] = {}           # launcher -> package
        self.install_sims: dict[str, list[tuple[str, str]]] = {}   # package -> [(info, name)]
        self.remove_deps: dict[str, list[tuple[str, str]]] = {}    # allow_deps, no autoremove
        self.remove_auto: dict[str, list[tuple[str, str]]] = {}    # allow_deps and autoremove
        self.status: dict[str, tuple[bool, str]] = {}              # name -> (essential, priority)
        self.authorize = "interactive"
        self.calls: list[list[str]] = []

    def id_of(self, name):
        return pid(name, data="manual:ubuntu-noble-main" if name in self.installed else "ubuntu-noble-main")

    def summary(self, name):
        return self.installed.get(name) or self.available.get(name) or ""

    def line(self, info, name, stage="", data=""):
        entry = {"info": info, "id": pid(name, data=data) if data else self.id_of(name),
                 "summary": self.summary(name)}
        if stage:
            entry["stage"] = stage
        return json.dumps({"package": entry})

    def answer(self, argv):
        """The client's output for a command line."""
        self.calls.append(list(argv))
        assert argv[:3] == ["/usr/bin/python3", "-I", str(pk.CLIENT)]
        command = argv[3]
        args = argv[argv.index("--") + 1:]
        out = []
        if command == "resolve":
            for name in args:
                if name in self.installed:
                    out += [self.line("installed", name)] * 2          # PackageKit repeats some
                elif name in self.available:
                    out.append(self.line("available", name))
        elif command == "owner":
            if args[0] in self.owners:
                out.append(self.line("installed", self.owners[args[0]]))
        elif command == "details":
            for package_id in args:
                name = package_id.split(";")[0]
                # Like the real PackageKit: details name the package without "+auto:".
                plain_id = ";".join(package_id.split(";")[:3] + ["ubuntu-noble-main"])
                out.append(json.dumps({"details": {"package-id": plain_id, "size": self.sizes.get(name, 0)}}))
        elif command == "simulate-install":
            name = args[0].split(";")[0]
            out += [self.line(info, n, data="+auto:ubuntu-noble-main" if info == "installing" else "")
                    for info, n in self.install_sims.get(name, [("installing", name)])]
        elif command == "simulate-remove":
            name = args[0].split(";")[0]
            out += [self.line(i, n, "deps") for i, n in self.remove_deps.get(name, [("removing", name)])]
            out += [self.line(i, n, "auto") for i, n in self.remove_auto.get(name, [("removing", name)])]
        elif command == "can-authorize":
            out.append(json.dumps({"authorize": self.authorize}))
        out.append(json.dumps({"finished": "success"}))
        return "\n".join(out) + "\n"

    def run(self, argv, **kwargs):
        assert isinstance(argv, list) and kwargs["timeout"] > 0 and "shell" not in kwargs
        return subprocess.CompletedProcess(argv, 0, self.answer(argv), "")

    def kit(self):
        return pk.PackageKit(run=self.run, exists=lambda path: True)

    def facts(self, names):
        return {n: dp.PackageFacts(n, True, *self.status.get(n, (False, "optional")))
                for n in names if n in self.installed}

    def protection(self):
        return dp.protection_for(OS_RELEASE[self.distro], {"XDG_CURRENT_DESKTOP": DESKTOP[self.distro]})


def zorin():
    m = Machine("zorin")
    m.installed.update({
        "gnome-calculator": "GNOME desktop calculator", "brave-browser": "The web browser from Brave",
        "zorin-os-desktop": "Zorin OS desktop", "libreoffice-core": "office productivity suite",
        "libreoffice-writer": "office productivity suite -- word processor", "nano": "small, friendly text editor",
        "dash": "POSIX-compliant shell", "gimp": "GNU Image Manipulation Program",
        "libgimp-3.0-0": "Libraries for the GNU Image Manipulation Program",
    })
    m.available.update({"exfatprogs": "exFAT file system utilities", "photoflare": "Quick, simple photo editor",
                        "gimp-data": "Data files for GIMP", "libmypaint-1.5-1": "brush library for mypaint",
                        "libreoffice-core-nogui": "office productivity suite -- no GUI",
                        "oldtool": "An old tool", "conflicting": "Conflicts with nano"})
    m.sizes.update({"photoflare": 2_400_000, "libmypaint-1.5-1": 600_000, "exfatprogs": 80_000})
    m.owners.update({
        "/usr/share/applications/org.gnome.Calculator.desktop": "gnome-calculator",
        "/usr/share/applications/brave-browser.desktop": "brave-browser",
        "/usr/share/applications/libreoffice-startcenter.desktop": "libreoffice-core",
        "/usr/share/applications/gimp.desktop": "gimp",
        "/usr/share/zorin/applications/zorin-appearance.desktop": "zorin-os-desktop",
    })
    m.install_sims["photoflare"] = [("installing", "photoflare"), ("installing", "libmypaint-1.5-1")]
    m.install_sims["conflicting"] = [("installing", "conflicting"), ("removing", "nano")]
    m.install_sims["oldtool"] = [("installing", "oldtool"), ("removing", "dash")]
    m.remove_auto["gimp"] = [("removing", "gimp"), ("removing", "libgimp-3.0-0")]
    m.remove_deps["libreoffice-core"] = [("removing", "libreoffice-core"), ("removing", "libreoffice-writer")]
    m.remove_auto["libreoffice-core"] = [("removing", "libreoffice-core"), ("removing", "libreoffice-writer"),
                                         ("installing", "libreoffice-core-nogui")]
    m.remove_deps["nano"] = [("removing", "nano"), ("removing", "zorin-os-desktop")]
    m.remove_auto["nano"] = [("removing", "nano"), ("removing", "zorin-os-desktop")]
    m.status.update({"dash": (True, "required")})
    return m


def mint():
    m = Machine("mint")
    m.installed.update({"cinnamon": "Modern Linux desktop", "nemo": "File manager",
                        "firefox": "Safe and easy web browser from Mozilla", "hexchat": "IRC client",
                        "mintupdate": "Update Manager"})
    m.available.update({"dosfstools": "utilities for making and checking MS-DOS FAT filesystems"})
    m.owners.update({"/usr/share/applications/firefox.desktop": "firefox",
                     "/usr/share/applications/nemo.desktop": "nemo",
                     "/usr/share/applications/mintupdate.desktop": "mintupdate",
                     "/usr/share/applications/io.github.Hexchat.desktop": "hexchat"})
    m.authorize = "interactive"
    return m


def pop():
    m = Machine("pop")
    m.installed.update({"cosmic-files": "COSMIC file manager", "pop-desktop": "Pop!_OS desktop",
                        "gnome-calculator": "GNOME desktop calculator", "appstream": "AppStream tools"})
    m.available.update({"e2fsprogs": "ext2/ext3/ext4 file system utilities"})
    m.owners.update({"/usr/share/applications/com.system76.CosmicFiles.desktop": "cosmic-files",
                     "/usr/share/applications/org.gnome.Calculator.desktop": "gnome-calculator"})
    m.authorize = "yes"
    return m


def app_entry(name, desktop_id, source_file, source="apt", categories=()):
    return {"name": name, "categories": list(categories), "installations": [
        {"desktop_id": desktop_id, "source_file": source_file, "source": source}]}


# ----------------------------------------------------------------------
# The PackageKit client checks its own arguments
# ----------------------------------------------------------------------


@pytest.mark.parametrize("argv", [
    ["resolve", "--", "exfatprogs", "gimp"],
    ["owner", "--", "/usr/share/applications/gimp.desktop"],
    ["owner", "--", "/usr/share/zorin/applications/zorin-appearance.desktop"],
    ["details", "--", pid("gimp")],
    ["simulate-remove", "--", pid("gimp", "2:3.0~rc1+dfsg", "manual:ubuntu-noble-main")],
    ["install", "--expect", "installing:gimp", "--", pid("gimp")],
    ["remove", "--expect", "removing:gimp", "removing:libgimp-3.0-0", "--", pid("gimp")],
    ["can-authorize", "--", "org.freedesktop.packagekit.package-remove"],
])
def test_client_accepts(argv):
    command, expected, args = client.parse_arguments(argv)
    assert command == argv[0] and args


@pytest.mark.parametrize("argv", [
    [], ["resolve"], ["resolve", "gimp"], ["resolve", "--"],
    ["resolve", "--", "--help"], ["resolve", "--", "gimp; rm -rf /"], ["resolve", "--", "GIMP"],
    ["owner", "--", "/etc/passwd"], ["owner", "--", "/usr/share/applications/../../../etc/x.desktop"],
    ["owner", "--", "/usr/share/applications/a.desktop", "/usr/share/applications/b.desktop"],
    ["install", "--", pid("gimp")],                                   # no --expect
    ["remove", "--expect", "rm -rf", "--", pid("gimp")],
    ["install", "--expect", "installing:gimp", "--", "gimp"],         # a name, not an id
    ["resolve", "--expect", "installing:gimp", "--", "gimp"],
    ["can-authorize", "--", "org.freedesktop.packagekit.system-update"],
    ["shell", "--", "ls"], ["remove-everything", "--", pid("gimp")],
])
def test_client_refuses(argv):
    with pytest.raises(client.Refused):
        client.parse_arguments(argv)


def test_client_refuses_before_reaching_packagekit():
    done = subprocess.run(["/usr/bin/python3", "-I", str(pk.CLIENT), "install", "--", pid("gimp")],
                          capture_output=True, text=True, timeout=30) if os.path.exists("/usr/bin/python3") else None
    if done is None:
        pytest.skip("no system Python")
    assert done.returncode == client.REFUSED
    assert json.loads(done.stdout.splitlines()[-1])["error"]["code"] == "refused"


class FakeClient(client.Client):
    """The client's install/remove logic with pretend PackageKit transactions."""

    def __init__(self, simulated, real_outcome="success"):
        self.simulated = simulated
        self.real_outcome = real_outcome
        self.real = []
        self.cancel_asked = False
        self.current = None

    def transaction(self, method, signature, values, stage="", quiet=False):
        flags = values[0]
        if flags & client.FLAG_SIMULATE:
            return "success", [{"info": i, "id": pid(n), "summary": ""} for i, n in self.simulated], None
        self.real.append((method, values))
        return self.real_outcome, [], None


def test_client_installs_only_what_the_card_showed(capsys):
    fake = FakeClient([("installing", "photoflare"), ("installing", "libmypaint-1.5-1")])
    assert fake.run("install", ["installing:libmypaint-1.5-1", "installing:photoflare"], [pid("photoflare")]) == client.DONE
    assert fake.real == [("InstallPackages", (client.FLAG_ONLY_TRUSTED, [pid("photoflare")]))]


def test_client_refuses_when_the_change_grew():
    fake = FakeClient([("installing", "photoflare"), ("removing", "nano")])
    assert fake.run("install", ["installing:photoflare"], [pid("photoflare")]) == client.CHANGED
    assert fake.real == []
    fake = FakeClient([("removing", "gimp"), ("removing", "zorin-os-desktop")])
    assert fake.run("remove", ["removing:gimp"], [pid("gimp")]) == client.CHANGED
    assert fake.real == []


def test_client_removes_with_leftovers_as_shown():
    fake = FakeClient([("removing", "gimp"), ("removing", "libgimp-3.0-0")])
    assert fake.run("remove", ["removing:gimp", "removing:libgimp-3.0-0"], [pid("gimp")]) == client.DONE
    assert fake.real == [("RemovePackages", (0, [pid("gimp")], True, True))]


def test_client_stops_if_cancelled_before_the_change():
    fake = FakeClient([("installing", "photoflare")])
    fake.cancel_asked = True
    assert fake.run("install", ["installing:photoflare"], [pid("photoflare")]) == client.FAILED
    assert fake.real == []


# ----------------------------------------------------------------------
# The package database and what's protected, per distro
# ----------------------------------------------------------------------

STATUS = """Package: dash
Status: install ok installed
Essential: yes
Priority: required
Version: 0.5.12

Package: nano
Status: install ok installed
Priority: important
Description: small editor
 with a second line: Priority: required

Package: gimp
Status: deinstall ok config-files
Priority: optional

Package: brave-browser
Status: install ok installed
Priority: optional
"""


def test_status_file():
    facts = dp.parse_status(STATUS)
    assert set(facts) == {"dash", "nano", "brave-browser"}         # gimp's only leftovers are there
    assert facts["dash"].system_needs_it and not facts["nano"].system_needs_it
    assert facts["nano"].priority == "important"                    # not fooled by the description
    assert dp.parse_status(STATUS, ["nano"]).keys() == {"nano"}


def test_installed_packages_from_status_file(tmp_path):
    status = tmp_path / "status"
    status.write_text(STATUS)
    assert dp.installed_packages(["dash", "gimp", "--x", "missing"], status) == {"dash"}
    assert dp.installed_packages(["dash"], tmp_path / "nope") == set()


@pytest.mark.parametrize("distro,package,reason", [
    ("zorin", "zorin-os-desktop", dp.REASON_DESKTOP),
    ("zorin", "gnome-shell", dp.REASON_DESKTOP),
    ("zorin", "nautilus", dp.REASON_DESKTOP),
    ("mint", "cinnamon", dp.REASON_DESKTOP),
    ("mint", "nemo", dp.REASON_DESKTOP),
    ("mint", "mint-meta-cinnamon", dp.REASON_DESKTOP),
    ("mint", "mintupdate", dp.REASON_SYSTEM),
    ("pop", "cosmic-files", dp.REASON_DESKTOP),
    ("pop", "pop-desktop", dp.REASON_DESKTOP),
    ("ubuntu", "ubuntu-desktop", dp.REASON_DESKTOP),
    ("ubuntu", "linux-image-6.8.0-50-generic", dp.REASON_SYSTEM),
    ("zorin", "grub-efi-amd64-signed", dp.REASON_SYSTEM),
    ("mint", "timeshift", dp.REASON_SYSTEM),
    ("pop", "packagekit", dp.REASON_SYSTEM),
    ("zorin", "horizon", dp.REASON_HORIZON),
])
def test_protected_on_each_distro(distro, package, reason):
    protection = dp.protection_for(OS_RELEASE[distro], {"XDG_CURRENT_DESKTOP": DESKTOP[distro]})
    assert protection.reason(package) == reason


@pytest.mark.parametrize("distro", ["zorin", "mint", "pop", "ubuntu"])
def test_ordinary_apps_are_not_protected(distro):
    protection = dp.protection_for(OS_RELEASE[distro], {"XDG_CURRENT_DESKTOP": DESKTOP[distro]})
    for name in ("gimp", "hexchat", "gnome-calculator", "libreoffice-core", "firefox"):
        assert protection.reason(name) == ""


def test_essential_and_required_are_protected():
    protection = dp.protection_for(OS_RELEASE["zorin"], {})
    assert protection.reason("dash", dp.PackageFacts("dash", True, True, "required")) == dp.REASON_SYSTEM
    assert protection.reason("x", dp.PackageFacts("x", True, False, "required")) == dp.REASON_SYSTEM
    assert protection.reason("x", dp.PackageFacts("x", True, False, "optional")) == ""


def test_unknown_desktop_protects_every_desktop():
    protection = dp.protection_for({"ID": "zorin"}, {})
    assert protection.reason("cinnamon") and protection.reason("cosmic-comp") and protection.reason("gnome-shell")


# ----------------------------------------------------------------------
# The PackageKit wrapper
# ----------------------------------------------------------------------


def test_wrapper_command_lines():
    kit = zorin().kit()
    assert kit.install_argv([pid("gimp")], ["installing:gimp"]) == [
        "/usr/bin/python3", "-I", str(pk.CLIENT), "install", "--expect", "installing:gimp", "--", pid("gimp")]
    assert kit.remove_argv([pid("gimp")], ["removing:gimp", "removing:a"])[4:7] == [
        "--expect", "removing:a", "removing:gimp"]


def test_resolve_prefers_installed_and_skips_bad_names():
    m = zorin()
    kit = m.kit()
    found = kit.resolve(["gimp", "photoflare", "not-there", "--help"])
    assert set(found) == {"gimp", "photoflare"}
    assert found["gimp"].info == "installed" and found["photoflare"].info == "available"
    assert m.calls[-1][-3:] == ["--", "gimp", "not-there", "photoflare"][-3:]
    assert "--help" not in m.calls[-1]


def test_no_system_python_or_packagekit_is_explained():
    kit = pk.PackageKit(run=None, exists=lambda path: False)
    with pytest.raises(pk.PackageKitError, match="PackageKit"):
        kit.resolve(["gimp"])
    lines = pk.parse_lines('{"error": {"code": "no-packagekit", "details": "x"}}\n')
    assert pk.error_of(lines) == ("no-packagekit", pk.UNREACHABLE_TEXT)


def test_errors_in_plain_english():
    for code in ("not-authorized", "cannot-get-lock", "no-network", "changed"):
        line = json.dumps({"error": {"code": code, "details": "E: raw text"}})
        assert pk.error_of(pk.parse_lines(line))[1] == pk.ERROR_TEXT[code]
    line = json.dumps({"error": {"code": "error-99", "details": "first\nlast line"}})
    assert pk.error_of(pk.parse_lines(line))[1] == "Your system's software said: last line"


def test_progress_lines():
    assert pk.progress_of({"progress": {"percent": 42, "status": "download", "allow_cancel": True}}) == (42, "download", True)
    assert pk.progress_of({"progress": {"percent": 101, "status": "commit", "allow_cancel": False}}) == (-1, "commit", False)
    assert pk.progress_of({"package": {}}) is None


# ----------------------------------------------------------------------
# Installing from apt
# ----------------------------------------------------------------------


def install_plan(m, package, name="App", tool="", purpose=""):
    kit = m.kit()
    resolved = kit.resolve([package])
    simulation = kit.simulate_install([resolved[package].id]) if package in resolved and resolved[package].info != "installed" else []
    details = kit.details([p.id for p in simulation])
    return apt.plan_install(name, package, resolved, simulation, details, m.protection(),
                            m.facts({p.name for p in simulation}), kit.can_authorize(pk.INSTALL_PERMISSION),
                            tool, purpose)


def test_install_with_what_it_needs():
    m = zorin()
    plan, problem = install_plan(m, "photoflare", "Photoflare")
    assert problem == "" and plan.risk == "low" and not plan.restore_point
    assert plan.changes == ("installing:libmypaint-1.5-1", "installing:photoflare")
    card = apt.install_card(plan, m.kit())
    assert card["title"] == "Install Photoflare?"
    assert "with 1 other piece it needs" in card["whatItDoes"] and "about 3.0 MB" in card["whatItDoes"]
    assert card["notes"] == ["This uses the internet.", "You'll be asked for your password."]
    assert card["details"] == ["Brush library for mypaint (libmypaint-1.5-1)"]
    assert card["warnings"] == [] and card["risk"] == "low"
    assert "install --expect installing:libmypaint-1.5-1 installing:photoflare --" in card["operation"]


def test_install_that_removes_something_is_medium_with_restore_point():
    plan, _ = install_plan(zorin(), "conflicting", "Conflicting")
    assert plan.risk == "medium" and plan.restore_point
    card = apt.install_card(plan, zorin().kit())
    assert card["warnings"] == ["To make room, it removes: Small, friendly text editor (nano)"]
    assert "A restore point is made first, so you can go back." in card["notes"]


def test_install_that_removes_a_system_package_is_refused():
    plan, problem = install_plan(zorin(), "oldtool", "Old tool")
    assert plan is None and "POSIX-compliant shell (dash)" in problem and "won't" in problem


@pytest.mark.parametrize("package,problem", [("gimp", "already installed"), ("nothing-like-it", "isn't in your system's software lists")])
def test_install_refusals(package, problem):
    plan, why = install_plan(zorin(), package)
    assert plan is None and problem in why


def test_restore_point_always_means_a_password():
    m = pop()
    m.owners["/usr/share/applications/org.gnome.Calculator.desktop"] = "gnome-calculator"
    plan, _ = remove_plan(m, "/usr/share/applications/org.gnome.Calculator.desktop", "Calculator")
    assert plan.authorize == "yes"
    assert apt.remove_card(plan, m.kit())["notes"][0] == "You'll be asked for your password once, for the restore point."


def test_pop_needs_no_password():
    plan, _ = install_plan(pop(), "e2fsprogs", "Linux drive tools", tool="e2fsprogs", purpose="Lets Everstead format drives for Linux (ext4).")
    card = apt.install_card(plan, pop().kit())
    assert card["id"] == "tool_install"
    assert "No password needed" in card["notes"][1]
    assert card["whatItDoes"].startswith("Lets Everstead format drives for Linux (ext4). Installs Linux drive tools")


# ----------------------------------------------------------------------
# Removing apt apps
# ----------------------------------------------------------------------


def remove_plan(m, launcher, name, folders=(), browser_note=""):
    kit = m.kit()
    owner = kit.owner(launcher)
    simulation = kit.simulate_remove([owner.id]) if owner else []
    names = {p.name for p in simulation} | ({owner.name} if owner else set())
    return apt.plan_remove(name, owner, simulation, m.protection(), m.facts(names), folders,
                           browser_note, kit.can_authorize(pk.REMOVE_PERMISSION))


def test_remove_simple_app():
    m = zorin()
    plan, problem = remove_plan(m, "/usr/share/applications/org.gnome.Calculator.desktop", "Calculator")
    assert problem == "" and plan.package == "gnome-calculator"
    assert plan.risk == "medium" and plan.restore_point
    card = apt.remove_card(plan, m.kit())
    assert card["optionText"] == "Also remove its settings and data"
    assert card["notes"] == ["You'll be asked for your password twice: first for the restore point, then to uninstall it.",
                             "A restore point is made first, so you can go back."]
    assert card["details"] == [] and card["warnings"] == []


def test_remove_lists_leftovers():
    plan, _ = remove_plan(zorin(), "/usr/share/applications/gimp.desktop", "GIMP")
    assert plan.leftovers == ("Libraries for the GNU Image Manipulation Program (libgimp-3.0-0)",)
    assert plan.dependents == () and plan.risk == "medium"
    assert plan.changes == ("removing:gimp", "removing:libgimp-3.0-0")


def test_remove_that_takes_other_software_lists_every_one():
    m = zorin()
    plan, problem = remove_plan(m, "/usr/share/applications/libreoffice-startcenter.desktop", "LibreOffice")
    assert problem == "" and plan.risk == "high"
    assert plan.dependents == ("Office productivity suite -- word processor (libreoffice-writer)",)
    assert plan.replacements == ("Office productivity suite -- no GUI (libreoffice-core-nogui)",)
    card = apt.remove_card(plan, m.kit())
    assert "Also removed: Office productivity suite -- word processor (libreoffice-writer)" in card["details"]
    assert "Installed instead: Office productivity suite -- no GUI (libreoffice-core-nogui)" in card["details"]
    assert any("1 other program" in w for w in card["warnings"])


def test_remove_that_would_take_the_desktop_is_refused():
    m = zorin()
    m.owners["/usr/share/applications/nano.desktop"] = "nano"
    plan, problem = remove_plan(m, "/usr/share/applications/nano.desktop", "Nano")
    assert plan is None and "Zorin OS desktop (zorin-os-desktop)" in problem and "part of your desktop" in problem


@pytest.mark.parametrize("build,launcher,name,why", [
    (zorin, "/usr/share/zorin/applications/zorin-appearance.desktop", "Zorin Appearance", "part of your desktop"),
    (mint, "/usr/share/applications/nemo.desktop", "Files", "part of your desktop"),
    (mint, "/usr/share/applications/mintupdate.desktop", "Update Manager", "needs it to start up"),
    (pop, "/usr/share/applications/com.system76.CosmicFiles.desktop", "COSMIC Files", "part of your desktop"),
])
def test_system_apps_are_never_removed(build, launcher, name, why):
    plan, problem = remove_plan(build(), launcher, name)
    assert plan is None and why in problem


def test_unknown_owner():
    plan, problem = remove_plan(zorin(), "/usr/share/applications/nowhere.desktop", "Nowhere")
    assert plan is None and "couldn't tell" in problem


# ----------------------------------------------------------------------
# Default browser, Everstead, and who gets an apt plan
# ----------------------------------------------------------------------

BRAVE = app_entry("Brave Web Browser", "brave-browser.desktop", "/usr/share/applications/brave-browser.desktop",
                  categories=("Network", "WebBrowser"))
FIREFOX = app_entry("Firefox", "firefox.desktop", "/usr/share/applications/firefox.desktop",
                    categories=("Network", "WebBrowser"))
LIBREWOLF = app_entry("LibreWolf", "io.gitlab.librewolf-community.desktop",
                      "/var/lib/flatpak/exports/share/applications/io.gitlab.librewolf-community.desktop",
                      source="flatpak", categories=("Network", "WebBrowser"))


def test_default_browser_matches_launcher_without_desktop_ending():
    brave = app_entry("Brave Web Browser", "brave-browser", "/usr/share/applications/brave-browser.desktop",
                      categories=("WebBrowser",))
    plan, why = ia.uninstall_target(brave, "brave-browser.desktop", applications=[brave])
    assert plan is None and "default web browser" in why


@pytest.mark.parametrize("distro", ["zorin", "mint", "pop", "ubuntu"])
def test_terminal_and_software_app_stay(distro):
    protection = dp.protection_for(OS_RELEASE[distro], {"XDG_CURRENT_DESKTOP": DESKTOP[distro]})
    for name in ("gnome-terminal", "cosmic-term", "gnome-software", "mintinstall", "pop-shop"):
        assert protection.reason(name) in (dp.REASON_TERMINAL, dp.REASON_SOFTWARE)
    assert protection.reason("gnome-terminal") == dp.REASON_TERMINAL


def test_a_shortcut_isnt_a_replacement_browser():
    shortcut = app_entry("Browsers", "browsers", str(Path.home() / ".local/share/applications/browsers.desktop"),
                         source="user", categories=("WebBrowser",))
    plan, why = ia.uninstall_target(BRAVE, "brave-browser.desktop", applications=[BRAVE, shortcut])
    assert plan is None and "only one" in why


def test_only_browser_is_never_removed():
    plan, why = ia.uninstall_target(BRAVE, "brave-browser.desktop", applications=[BRAVE])
    assert plan is None and "only one" in why


def test_default_browser_with_a_replacement_can_go_with_a_note():
    plan, why = ia.uninstall_target(BRAVE, "brave-browser.desktop", applications=[BRAVE, LIBREWOLF])
    assert why == "" and plan.kind == "apt"
    assert "choose LibreWolf as your default browser" in plan.browser_note


def test_flatpak_default_browser_with_replacement(tmp_path):
    exported = tmp_path / "x.desktop"
    exported.write_text("[Desktop Entry]\nX-Flatpak=io.gitlab.librewolf-community\n")
    entry = app_entry("LibreWolf", "io.gitlab.librewolf-community.desktop", str(exported), "flatpak", ("WebBrowser",))
    plan, why = ia.uninstall_target(entry, "io.gitlab.librewolf-community.desktop",
                                    installation_of=lambda p: "system", applications=[entry, FIREFOX])
    assert plan.kind == "flatpak" and "Firefox" in plan.browser_note
    tools = ia.sw.Tools(which=lambda n: f"/usr/bin/{n}", run=None)
    assert ia.uninstall_card(plan, tools)["warnings"] == [plan.browser_note]


def test_apt_apps_get_an_apt_plan_only_from_system_folders():
    calc = app_entry("Calculator", "org.gnome.Calculator.desktop", "/usr/share/applications/org.gnome.Calculator.desktop")
    plan, _ = ia.uninstall_target(calc)
    assert plan.kind == "apt" and plan.target.endswith("org.gnome.Calculator.desktop")
    assert plan.app_names == ("Calculator", "org.gnome.Calculator") and plan.needs_password
    odd = app_entry("Odd", "odd.desktop", "/opt/odd/odd.desktop")
    assert ia.uninstall_target(odd)[0] is None


# ----------------------------------------------------------------------
# The user's own settings folders
# ----------------------------------------------------------------------


def test_settings_folders(tmp_path):
    home = tmp_path / "home"
    for folder in (".config/GIMP", ".cache/gimp", ".local/share/gimp", ".config/autostart",
                   ".config/gtk-3.0", ".mozilla", "elsewhere"):
        (home / folder).mkdir(parents=True)
    (home / ".config" / "gnome-calculator").mkdir()
    (home / ".config" / "linked").symlink_to(home / "elsewhere")
    found = apt.settings_folders(home, "gimp", ["GIMP", "org.gimp.GIMP"])
    assert sorted(found) == sorted([str(home / ".cache/gimp"), str(home / ".local/share/gimp"),
                                    str(home / ".config/GIMP")])
    assert apt.settings_folders(home, "linked") == []                       # links aren't followed
    assert apt.settings_folders(home, "gtk-3.0") == []                      # shared folders never
    assert apt.settings_folders(home, "firefox", ["Firefox"]) == [str(home / ".mozilla")]
    assert apt.settings_folders(home, "x", ["Files", "Settings"]) == []


def test_option_hint_lists_folders(tmp_path):
    m = zorin()
    plan, _ = remove_plan(m, "/usr/share/applications/gimp.desktop", "GIMP",
                          folders=[str(tmp_path / ".config/GIMP")])
    card = apt.remove_card(plan, m.kit(), home=tmp_path)
    assert card["optionHint"] == "These folders are moved to the Trash: ~/.config/GIMP."
    assert card["operationWithOption"].endswith("Then move to the Trash: ~/.config/GIMP")


# ----------------------------------------------------------------------
# Install missing tools
# ----------------------------------------------------------------------


def test_missing_tools_list():
    assert mt.tool("exfatprogs").title == "exFAT drive tools"
    assert mt.tool("appstream") and mt.tool("dosfstools") and mt.tool("e2fsprogs")
    assert mt.tool("rm") is None and mt.tool("gimp") is None


# ----------------------------------------------------------------------
# The service QML uses
# ----------------------------------------------------------------------


def wait_until(app, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def qapp():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])


class Stream:
    def __init__(self, lines, code):
        self._lines = list(lines)
        self.stdout = self
        self.returncode = None
        self._code = code
        self.signals = []

    def readline(self):
        return self._lines.pop(0) + "\n" if self._lines else ""

    def poll(self):
        return self.returncode

    def wait(self):
        self.returncode = self._code
        return self._code

    def send_signal(self, number):
        self.signals.append(number)

    def terminate(self):
        self.signals.append("terminate")


def ok_run(percent_lines=True):
    lines = []
    if percent_lines:
        lines.append(json.dumps({"progress": {"percent": 30, "status": "download", "allow_cancel": True}}))
        lines.append(json.dumps({"progress": {"percent": 80, "status": "install", "allow_cancel": False}}))
    lines.append(json.dumps({"finished": "success"}))
    return Stream(lines, 0)


class Setup:
    def __init__(self, helper="ready", timeshift="ready"):
        self.helper, self.timeshift = helper, timeshift


def make_service(m, tmp_path, stream=None, setup=None, restore=(True, False, ""), can_act="interactive"):
    from PySide6.QtCore import QThreadPool

    from horizon.actions.history import ActionHistory
    from horizon.software_service import SoftwareService
    from tests.test_install_apps import tools_for, zorin_catalog
    tools, _ = tools_for(zorin_catalog())
    events = []

    def popen(argv, **kwargs):
        events.append(("run", argv))
        return stream or ok_run()

    def restore_point(report):
        events.append(("restore point",))
        return restore

    def trash(paths):
        events.append(("trash", tuple(paths)))
        return list(paths), []

    history = ActionHistory(tmp_path / "history.jsonl")
    service = SoftwareService(
        tools=tools, history=history, pool=QThreadPool(), popen=popen, kit=m.kit(),
        package_facts=m.facts, protection=m.protection(), setup_state=lambda: setup or Setup(),
        restore_point=restore_point, trash=trash, home=tmp_path, os_release=OS_RELEASE[m.distro],
        installed_debs=lambda names: set(m.installed) & set(names),
        can_act=lambda action: can_act)
    return service, events, history


def test_service_installs_a_missing_tool(qapp, tmp_path):
    m = zorin()
    service, events, history = make_service(m, tmp_path)
    ready, finished = [], []
    service.toolInstallReady.connect(ready.append)
    service.toolInstallFinished.connect(finished.append)
    assert not service.prepareToolInstall("gimp")                # not a missing tool
    assert service.prepareToolInstall("exfatprogs")
    assert wait_until(qapp, lambda: ready)
    card = ready[0]
    assert card["problem"] == "" and card["package"] == "exfatprogs" and card["risk"] == "low"
    assert card["title"] == "Install exFAT drive tools?"
    assert not any(c[3] in ("install", "remove") for c in m.calls)   # only questions so far
    assert service.install(card["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert finished[0] == {"ok": True, "message": "exFAT drive tools is installed.", "package": "exfatprogs",
                           "restorePoint": False}
    assert events[0][1][3:6] == ["install", "--expect", "installing:exfatprogs"]
    assert ("restore point",) not in events                       # low risk: no restore point
    assert history.entries()[0].action_id == "tool_install"


def test_service_cancel_only_while_packagekit_allows(qapp, tmp_path):
    m = zorin()
    hold = Stream([json.dumps({"progress": {"percent": 10, "status": "download", "allow_cancel": False}})], 1)
    service, events, _ = make_service(m, tmp_path, stream=hold)
    ready = []
    service.toolInstallReady.connect(ready.append)
    service.prepareToolInstall("exfatprogs")
    assert wait_until(qapp, lambda: ready)
    service._apt_running, service._can_cancel = True, False
    service._process = hold
    service.cancelInstall()
    assert hold.signals == []                                     # never stopped part-way
    service._can_cancel = True
    hold.returncode = None
    service.cancelInstall()
    assert hold.signals == [15]                                   # SIGTERM: the client asks PackageKit


def test_service_removes_with_restore_point_first_and_trashes_folders(qapp, tmp_path):
    m = zorin()
    (tmp_path / ".config" / "GIMP").mkdir(parents=True)
    service, events, history = make_service(m, tmp_path)
    service.set_applications([app_entry("GIMP", "gimp.desktop", "/usr/share/applications/gimp.desktop")])
    ready, finished = [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    assert service.prepareUninstall("gimp.desktop")
    assert wait_until(qapp, lambda: ready)
    card = ready[0]
    assert card["problem"] == "" and card["canApprove"] and card["risk"] == "medium"
    assert "~/.config/GIMP" in card["optionHint"]
    assert service.uninstall(card["token"], True)
    assert wait_until(qapp, lambda: finished and not service.working)
    assert finished[0]["ok"] and "settings folders are in the Trash" in finished[0]["message"]
    assert [e[0] for e in events] == ["restore point", "run", "trash"]
    assert events[1][1][3:4] == ["remove"]
    assert events[2] == ("trash", (str(tmp_path / ".config" / "GIMP"),))
    assert history.entries()[0].action_id == "app_uninstall"
    assert history.entries()[0].restore_point                   # history says a restore point was made


def test_service_keeps_folders_when_not_ticked(qapp, tmp_path):
    m = zorin()
    (tmp_path / ".config" / "GIMP").mkdir(parents=True)
    service, events, _ = make_service(m, tmp_path)
    service.set_applications([app_entry("GIMP", "gimp.desktop", "/usr/share/applications/gimp.desktop")])
    ready, finished = [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    service.prepareUninstall("gimp.desktop")
    assert wait_until(qapp, lambda: ready)
    service.uninstall(ready[0]["token"], False)
    assert wait_until(qapp, lambda: finished and not service.working)
    assert [e[0] for e in events] == ["restore point", "run"]


@pytest.mark.parametrize("setup,key", [(Setup(timeshift="not_set_up"), "restoreBlocked"),
                                       (Setup(timeshift="not_installed"), "restoreBlocked"),
                                       (Setup(helper="missing"), "needsSetup")])
def test_no_restore_point_no_removal(qapp, tmp_path, setup, key):
    m = zorin()
    service, events, history = make_service(m, tmp_path, setup=setup)
    service.set_applications([app_entry("GIMP", "gimp.desktop", "/usr/share/applications/gimp.desktop")])
    ready, finished = [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    service.prepareUninstall("gimp.desktop")
    assert wait_until(qapp, lambda: ready)
    card = ready[0]
    assert card[key] and card["canApprove"] is False
    if key == "restoreBlocked":
        assert card["alternativeId"] == "open_restore_point_setup"
    # Even if QML approved anyway, nothing runs.
    assert service.uninstall(card["token"], False)
    assert wait_until(qapp, lambda: finished and not service.working)
    assert not finished[0]["ok"] and "nothing was changed" in finished[0]["message"]
    assert events == []


def test_restore_point_cancelled_or_failed_changes_nothing(qapp, tmp_path):
    for restore, cancelled in (((False, True, "cancelled"), True), ((False, False, "Disk full."), False)):
        m = zorin()
        service, events, _ = make_service(m, tmp_path, restore=restore)
        service.set_applications([app_entry("GIMP", "gimp.desktop", "/usr/share/applications/gimp.desktop")])
        ready, finished = [], []
        service.uninstallReady.connect(ready.append)
        service.uninstallFinished.connect(finished.append)
        service.prepareUninstall("gimp.desktop")
        assert wait_until(qapp, lambda: ready)
        service.uninstall(ready[0]["token"], True)
        assert wait_until(qapp, lambda: finished and not service.working)
        assert not finished[0]["ok"] and bool(finished[0].get("cancelled")) is cancelled
        assert [e[0] for e in events] == ["restore point"]


def test_service_refusals_reach_the_card(qapp, tmp_path):
    m = mint()
    service, events, _ = make_service(m, tmp_path)
    service.set_applications([app_entry("Files", "nemo.desktop", "/usr/share/applications/nemo.desktop")])
    ready = []
    service.uninstallReady.connect(ready.append)
    service.prepareUninstall("nemo.desktop")
    assert wait_until(qapp, lambda: ready)
    assert "part of your desktop" in ready[0]["problem"] and "token" not in ready[0]


@pytest.mark.parametrize("lines,code,cancelled,text", [
    ([{"error": {"code": "not-authorized", "details": ""}}, {"finished": "failed"}], 1, True, "password"),
    ([{"finished": "cancelled"}], 1, True, "Cancelled"),
    ([{"error": {"code": "changed", "details": ""}}, {"finished": "refused"}], 4, False, "changed since"),
    ([{"error": {"code": "cannot-get-lock", "details": ""}}, {"finished": "failed"}], 1, False, "Another program"),
])
def test_service_install_outcomes(qapp, tmp_path, lines, code, cancelled, text):
    m = zorin()
    stream = Stream([json.dumps(line) for line in lines], code)
    service, _, history = make_service(m, tmp_path, stream=stream)
    ready, finished = [], []
    service.toolInstallReady.connect(ready.append)
    service.toolInstallFinished.connect(finished.append)
    service.prepareToolInstall("exfatprogs")
    assert wait_until(qapp, lambda: ready)
    service.install(ready[0]["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert not finished[0]["ok"] and bool(finished[0].get("cancelled")) is cancelled
    assert text in finished[0]["message"]
    assert history.entries()[0].result == ("cancelled" if cancelled else "failed")


def test_service_apt_install_for_an_app(qapp, tmp_path):
    from tests.test_install_apps import Catalog
    m = zorin()
    service, events, _ = make_service(m, tmp_path)
    catalog = Catalog()
    catalog.add("io.photoflare.photoflare", "Photoflare", "Photo editor", apt="photoflare")
    apps = ia.merge(ia.sw.parse_search(catalog.search_text(["photo"])), {}, {}, {}, set(), set())
    service._apps = {a.id: a for a in apps}
    ready, finished = [], []
    service.installReady.connect(ready.append)
    service.installFinished.connect(finished.append)
    assert service.prepareAptInstall("io.photoflare.photoflare")
    assert wait_until(qapp, lambda: ready)
    assert ready[0]["id"] == "io.photoflare.photoflare" and ready[0]["details"]
    service.install(ready[0]["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert finished[0]["ok"] and finished[0]["id"] == "io.photoflare.photoflare"
    assert "You'll find it in Applications" in finished[0]["message"]


def test_installing_and_removing_never_run_apt_or_dpkg():
    for path in ("horizon/apt_apps.py", "horizon/software_service.py", "horizon/system/packagekit.py",
                 "horizon/system/packagekit_client.py", "horizon/system/software.py"):
        text = (ROOT / path).read_text()
        for word in ('"apt"', '"apt-get"', '"dpkg"', '"dpkg-query"', "/usr/bin/apt", "/usr/bin/dpkg"):
            assert f"[{word}" not in text and f"program({word}" not in text, (path, word)


# ----------------------------------------------------------------------
# Uninstall is never hidden or greyed out silently (the I2 test)
# ----------------------------------------------------------------------

CALCULATOR = app_entry("Calculator", "org.gnome.Calculator", "/usr/share/applications/org.gnome.Calculator.desktop")
FILES = app_entry("Files", "org.gnome.Nautilus", "/usr/share/applications/org.gnome.Nautilus.desktop")
SETTINGS = app_entry("Settings", "org.gnome.Settings", "/usr/share/applications/org.gnome.Settings.desktop")


def checked(qapp, service, desktop_id):
    answers = []
    service.uninstallChecked.connect(answers.append)
    first = service.checkUninstall(desktop_id)
    if not first.get("checking"):
        return first
    assert wait_until(qapp, lambda: answers)
    return answers[-1]


def test_check_says_checking_then_answers(qapp, tmp_path):
    m = zorin()
    m.installed.update({"nautilus": "File manager", "gnome-control-center": "Settings"})
    m.owners.update({"/usr/share/applications/org.gnome.Nautilus.desktop": "nautilus",
                     "/usr/share/applications/org.gnome.Settings.desktop": "gnome-control-center"})
    service, events, _ = make_service(m, tmp_path)
    service.set_applications([CALCULATOR, FILES, SETTINGS])
    assert service.checkUninstall("org.gnome.Calculator") == {"desktopId": "org.gnome.Calculator", "checking": True}
    calculator = checked(qapp, service, "org.gnome.Calculator")
    assert calculator == {"desktopId": "org.gnome.Calculator", "ok": True, "reason": ""}
    files = checked(qapp, service, "org.gnome.Nautilus")
    assert not files["ok"] and files["reason"] == "Everstead won't uninstall Files: it's part of your desktop."
    settings = checked(qapp, service, "org.gnome.Settings")
    assert not settings["ok"] and "won't uninstall Settings: it's part of your desktop" in settings["reason"]
    # Asked again: answered at once from what's known.
    assert service.checkUninstall("org.gnome.Nautilus") == files
    assert not any(c[3] == "simulate-remove" for c in m.calls)          # the quick check never simulates
    assert events == []


def test_check_is_forgotten_when_apps_change(qapp, tmp_path):
    m = zorin()
    service, _, _ = make_service(m, tmp_path)
    service.set_applications([CALCULATOR])
    checked(qapp, service, "org.gnome.Calculator")
    service.set_applications([CALCULATOR])
    assert service.checkUninstall("org.gnome.Calculator").get("checking")


@pytest.mark.parametrize("entry,reason", [
    (app_entry("Browsers", "browsers", "/home/alex/.local/share/applications/browsers.desktop", "user"),
     "shortcut, not an installed app"),
    (app_entry("Battle.net", "battle", "/home/alex/.local/share/applications/wine/battle.desktop", "wine"),
     "Windows program"),
    (app_entry("Odd", "odd", "/opt/odd/odd.desktop", "unknown"), "doesn't know how Odd was installed"),
    (app_entry("Brave Web Browser", "brave-browser", "/usr/share/applications/brave-browser.desktop",
               categories=("WebBrowser",)), "only one"),
])
def test_every_refusal_has_a_reason(qapp, tmp_path, entry, reason):
    m = zorin()
    service, _, _ = make_service(m, tmp_path)
    service._tools.which = lambda name: f"/usr/bin/{name}"
    service.set_applications([entry])
    import horizon.software_service as module
    original = module.sw.default_browser
    module.sw.default_browser = lambda tools: "brave-browser.desktop"
    try:
        answer = checked(qapp, service, entry["installations"][0]["desktop_id"])
    finally:
        module.sw.default_browser = original
    assert not answer["ok"] and reason in answer["reason"]


def test_unknown_app_gets_a_reason_at_once(qapp, tmp_path):
    service, _, _ = make_service(zorin(), tmp_path)
    answer = service.checkUninstall("gone")
    assert not answer["ok"] and "doesn't know that app" in answer["reason"]


def test_packagekit_missing_is_a_reason(qapp, tmp_path):
    m = zorin()
    service, _, _ = make_service(m, tmp_path)
    service._kit = pk.PackageKit(run=None, exists=lambda path: False)
    service.set_applications([CALCULATOR])
    answer = checked(qapp, service, "org.gnome.Calculator")
    assert not answer["ok"] and "PackageKit" in answer["reason"]


def test_menu_and_details_never_hide_uninstall():
    menu = (ROOT / "qml" / "AppMenu.qml").read_text()
    item = menu[menu.index('objectName: "uninstallItem"'):]
    item = item[:item.index("}")]
    assert "visible:" not in item                              # always shown
    assert '"Checking…"' in item and "detailText: appMenu.uninstallDetail()" in item
    details = (ROOT / "qml" / "AppDetailsPage.qml").read_text()
    assert 'objectName: "uninstallReason"' in details and '"Checking…"' in details


# ----------------------------------------------------------------------
# After Approve: never silent, and the password step as early as is safe
# (a test: the password window came ~10 s after Approve, nothing shown)
# ----------------------------------------------------------------------

def test_client_authorize_numbers_match_packagekit():
    # PkAuthorizeEnum: UNKNOWN 0, YES 1, NO 2, INTERACTIVE 3 (checked against PackageKitGlib).
    assert client.AUTHORIZE == {0: "unknown", 1: "yes", 2: "no", 3: "interactive"}


def test_client_says_when_it_checks_and_when_it_changes(capsys):
    fake = FakeClient([("removing", "gnome-calculator")])
    assert fake.run("remove", ["removing:gnome-calculator"], [pid("gnome-calculator")]) == client.DONE
    phases = [json.loads(l)["phase"] for l in capsys.readouterr().out.splitlines() if '"phase"' in l]
    assert phases == ["checking", "changing"]


def test_client_never_reaches_the_password_step_when_changed(capsys):
    fake = FakeClient([("removing", "gnome-calculator"), ("removing", "nano")])
    assert fake.run("remove", ["removing:gnome-calculator"], [pid("gnome-calculator")]) == client.CHANGED
    assert '"changing"' not in capsys.readouterr().out and fake.real == []


def client_lines(*extra):
    return Stream([json.dumps({"phase": "checking"}), json.dumps({"phase": "changing"}),
                   json.dumps({"progress": {"percent": -1, "status": "waiting-for-auth", "allow_cancel": True}}),
                   json.dumps({"progress": {"percent": 50, "status": "remove", "allow_cancel": False}}),
                   *extra, json.dumps({"finished": "success"})], 0)


def approve_calculator_removal(qapp, service):
    ready, finished, texts = [], [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    service.set_applications([CALCULATOR])
    service.prepareUninstall("org.gnome.Calculator")
    assert wait_until(qapp, lambda: ready)
    service._progress.connect(lambda percent, text: texts.append(text))
    assert service.uninstall(ready[0]["token"], False)
    first = list(texts)                                     # said at once, before any work runs
    assert wait_until(qapp, lambda: finished and not service.working)
    return first, texts, finished[0]


def test_progress_is_shown_at_once_and_in_order(qapp, tmp_path):
    m = zorin()
    service, events, _ = make_service(m, tmp_path, stream=client_lines())
    first, texts, result = approve_calculator_removal(qapp, service)
    assert result["ok"]
    assert first == ["Checking everything is still the same…"]
    shown = [t for i, t in enumerate(texts) if t and (i == 0 or texts[i - 1] != t)]
    assert shown[:5] == ["Checking everything is still the same…",      # before the restore point
                         "Waiting for your password…",                   # the restore point's
                         "Checking everything is still the same…",      # the client, again, after it
                         "Waiting for your password…",                   # PackageKit's
                         "Removing…"], shown
    assert [e[0] for e in events] == ["restore point", "run"]


def test_changed_before_the_restore_point_asks_no_password(qapp, tmp_path):
    m = zorin()
    service, events, history = make_service(m, tmp_path)
    ready, finished = [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    service.set_applications([CALCULATOR])
    service.prepareUninstall("org.gnome.Calculator")
    assert wait_until(qapp, lambda: ready)
    m.remove_auto["gnome-calculator"] = [("removing", "gnome-calculator"), ("removing", "nano")]  # grew
    assert service.uninstall(ready[0]["token"], False)
    assert wait_until(qapp, lambda: finished and not service.working)
    assert not finished[0]["ok"] and "changed since Everstead checked" in finished[0]["message"]
    assert events == []                                     # no password, no restore point, no change
    assert history.entries()[0].result == "failed"


def test_install_with_restore_point_checks_first_too(qapp, tmp_path):
    m = zorin()
    m.available["photoflare"] = "Photo editor"
    m.install_sims["photoflare"] = [("installing", "photoflare"), ("removing", "nano")]
    service, events, _ = make_service(m, tmp_path)
    ready, finished = [], []
    service.toolInstallReady.connect(ready.append)
    service.installReady.connect(ready.append)
    service.installFinished.connect(finished.append)
    plan_card = service._apt_install_card("Photoflare", "photoflare", {"id": "photoflare"})
    assert plan_card["risk"] == "medium"
    assert plan_card["notes"][1] == ("You'll be asked for your password twice: first for the restore point, "
                                     "then to install it.")
    m.install_sims["photoflare"] = [("installing", "photoflare")]                  # changed
    assert service.install(plan_card["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert not finished[0]["ok"] and events == []


def test_plain_install_says_password_when_packagekit_asks(qapp, tmp_path):
    m = zorin()
    m.available["photoflare"] = "Photo editor"
    service, events, _ = make_service(m, tmp_path, stream=client_lines())
    texts, finished = [], []
    service.installFinished.connect(finished.append)
    card = service._apt_install_card("Photoflare", "photoflare", {"id": "photoflare"})
    assert card["notes"][1] == "You'll be asked for your password."
    service._progress.connect(lambda percent, text: texts.append(text))
    assert service.install(card["token"])
    assert texts[0] == "Checking everything is still the same…"
    assert wait_until(qapp, lambda: finished and not service.working)
    assert "Waiting for your password…" in texts and [e[0] for e in events] == ["run"]   # no extra check


@pytest.mark.parametrize("answer,note,first", [
    ("yes", "No password needed: your computer allows you to do this.", "Uninstalling Photoflare…"),
    ("interactive", "You'll be asked for your password (it was installed for everyone on this computer).",
     "Waiting for your password…"),
])
def test_system_flatpak_uses_polkits_answer(qapp, tmp_path, monkeypatch, answer, note, first):
    m = zorin()
    monkeypatch.setattr(ia, "uninstall_target", lambda app, browser, **kw: (
        ia.UninstallPlan("Photoflare", "flatpak", "io.photoflare.photoflare", "system"), ""))
    service, events, _ = make_service(m, tmp_path, can_act=answer)
    service._snapd_remove = lambda *a: None
    entry = {"name": "Photoflare", "categories": [], "installations": [
        {"desktop_id": "io.photoflare.photoflare", "source": "flatpak", "installation": "system",
         "source_file": "/var/lib/flatpak/exports/share/applications/io.photoflare.photoflare.desktop"}]}
    service.set_applications([entry])
    ready, texts = [], []
    service.uninstallReady.connect(ready.append)
    service.prepareUninstall("io.photoflare.photoflare")
    assert wait_until(qapp, lambda: ready)
    assert ready[0]["problem"] == ""
    assert ready[0]["notes"][0] == note
    service._progress.connect(lambda percent, text: texts.append(text))
    service._tools.run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", "")
    finished = []
    service.uninstallFinished.connect(finished.append)
    service._after_change = lambda: None
    assert service.uninstall(ready[0]["token"], False)
    assert texts[0] == first
    assert wait_until(qapp, lambda: finished and not service.working)     # nothing left running
    assert finished[0]["ok"]


def test_polkit_lookup_never_shows_a_window():
    from horizon.system import polkit
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 2, "", "")

    assert polkit.can_act("org.freedesktop.Flatpak.app-uninstall", 42, run=run,
                          which=lambda name: "/usr/bin/pkcheck") == "interactive"
    assert seen == [["/usr/bin/pkcheck", "--action-id", "org.freedesktop.Flatpak.app-uninstall", "--process", "42"]]
    assert "--allow-user-interaction" not in seen[0]
    assert polkit.can_act("x", 1, which=lambda name: None) == "unknown"
    for code, answer in ((0, "yes"), (1, "no"), (127, "unknown")):
        assert polkit.can_act("x", 1, run=lambda argv, **kw: subprocess.CompletedProcess(argv, code, "", ""),
                              which=lambda name: "/usr/bin/pkcheck") == answer


def test_activity_and_restore_point_text(qapp, tmp_path):
    m = zorin()
    service, events, _ = make_service(m, tmp_path, stream=client_lines())

    def restore_point(report):
        report("Making a restore point. This can take a few minutes…")
        return True, False, ""

    service._restore_point = restore_point
    first, texts, result = approve_calculator_removal(qapp, service)
    assert result["ok"] and service.activity == "Uninstalling Calculator"
    assert "Making a restore point… This can take a minute." in texts
    assert "Making a restore point. This can take a few minutes…" not in texts
