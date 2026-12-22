# SPDX-License-Identifier: GPL-3.0-or-later
"""Install apps, step I1: search, merging, the safest source, permissions,
install/uninstall cards and commands.

Fixtures are the package tools' own output formats (appstreamcli search
--details, appstreamcli dump XML, flatpak's tab-separated lists, Flatpak
metadata) for Zorin 18, Linux Mint 22 and Pop!_OS 24.04. No real app is
installed or removed: every command goes to a fake runner.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from horizon import install_apps as ia
from horizon.system import software as sw

# ----------------------------------------------------------------------
# Pretend computers
# ----------------------------------------------------------------------


def search_block(app_id, kind, origin, name, summary, package="", icon=""):
    internal = (f"system/package/os/{app_id}/*" if origin == "apt"
                else f"system/flatpak/flatpak/{app_id}/*")
    lines = [f"Identifier: {app_id} [{kind}]", f"Internal ID: {internal}",
             f"Name: {name}", f"Summary: {summary}"]
    if package:
        lines.append(f"Package: {package}")
    if origin == "flatpak":
        lines.append(f"Bundle: flatpak:app/{app_id}/x86_64/stable")
    if icon:
        lines.append(f"Icon: {icon}")
    lines.append("Description: \n  Some text.\n  More text.")
    return "\n".join(lines)


def dump_xml(app_id, name, summary, origin, verified=None, kind="desktop-application",
             developer="Someone", package=""):
    bundle = f'<bundle type="flatpak">app/{app_id}/x86_64/stable</bundle>' if origin == "flatpak" else ""
    pkg = f"<pkgname>{package}</pkgname>" if package else ""
    custom = ""
    if verified is not None:
        custom = ('<custom><value key="flathub::verification::verified">'
                  f'{"true" if verified else "false"}</value></custom>')
    return f"""<?xml version="1.0" encoding="utf-8"?>
<component type="{kind}">
  <id>{app_id}</id>
  <name>{name}</name>
  <name xml:lang="de">Anders</name>
  <summary>{summary}</summary>
  <description><p>First paragraph.</p><p xml:lang="de">Nein</p><ul><li>One</li><li>Two</li></ul></description>
  <developer><name>{developer}</name></developer>
  <project_license>GPL-3.0+</project_license>
  {bundle}{pkg}
  <launchable type="desktop-id">{app_id}.desktop</launchable>
  <url type="homepage">https://example.org/{app_id}</url>
  <categories><category>Graphics</category></categories>
  {custom}
</component>
"""


class Catalog:
    """A pretend PC's catalogs and installed apps."""

    def __init__(self, remotes=(("flathub", "system", "https://dl.flathub.org/repo/"),)):
        self.remotes = list(remotes)
        self.apps: list[tuple] = []             # (id, kind, origin, name, summary, package, verified)
        self.flathub_ids: dict[str, str] = {}
        self.installed_flatpaks: dict[str, str] = {}
        self.installed_debs: set[str] = set()
        self.metadata: dict[str, str] = {}

    def add(self, app_id, name, summary, apt="", flathub=None, kind="desktop-application",
            other_remote=False):
        """flathub: None (not there), True (verified) or False (unverified)."""
        if apt:
            self.apps.append((app_id, kind, "apt", name, summary, apt, None))
        if flathub is not None or other_remote:
            self.apps.append((app_id, kind, "flatpak", name, summary, "", flathub))
            if not other_remote:
                self.flathub_ids[app_id] = "12.5 MB"
        return self

    def search_text(self, words):
        blocks = [search_block(a[0], a[1], a[2], a[3], a[4], a[5], icon=a[0] + ".png")
                  for a in self.apps if any(w.lower() in (a[3] + " " + a[4]).lower() for w in words)]
        return "\n---\n".join(blocks) + ("\n" if blocks else "")

    def dump_text(self, app_id):
        return "".join(dump_xml(a[0], a[3], a[4], a[2], a[6], a[1], package=a[5])
                       for a in self.apps if a[0] == app_id)


def zorin_catalog():
    """Zorin 18: Flathub and Zorin's own remote, both system-wide; apt."""
    c = Catalog(remotes=[("flathub", "system", "https://dl.flathub.org/repo/"),
                         ("zorinos", "system", "https://flatpak.zorinos.com/repo/")])
    c.add("org.gimp.GIMP", "GNU Image Manipulation Program", "Photo editor", apt="gimp", flathub=True)
    c.add("io.photoflare.photoflare", "Photoflare", "Simple photo editor", apt="photoflare", flathub=True)
    c.add("org.gnome.Photos", "Photos", "Organise your photos", apt="gnome-photos")
    c.add("com.example.ShadyPhoto", "Shady Photo", "Photo editor of unknown origin", flathub=False)
    c.add("com.zorin.Only", "Zorin Photo Thing", "Only on Zorin's remote", other_remote=True)
    c.add("imagemagick", "ImageMagick photo tools", "Command-line photo tools", apt="imagemagick",
          flathub=True, kind="console-application")
    c.add("gimp-data-extras", "Extras for photo editor GIMP", "Add-on", apt="gimp-data-extras",
          kind="addon")
    c.installed_flatpaks = {"io.gitlab.librewolf-community": "system"}
    return c


def mint_catalog():
    """Linux Mint 22: Flathub system-wide; apt; GIMP installed from apt."""
    c = Catalog()
    c.add("org.gimp.GIMP", "GNU Image Manipulation Program", "Photo editor", apt="gimp", flathub=True)
    c.add("org.kde.krita", "Krita", "Digital painting and photo editor", flathub=True)
    c.installed_debs = {"gimp"}
    return c


def pop_catalog():
    """Pop!_OS 24.04: Flathub for the user and system, plus Pop's own remote."""
    c = Catalog(remotes=[("flathub", "system", "https://dl.flathub.org/repo/"),
                         ("pop-os", "system", "https://apt.pop-os.org/flatpak/"),
                         ("flathub", "user", "https://dl.flathub.org/repo/")])
    c.add("org.gimp.GIMP", "GNU Image Manipulation Program", "Photo editor", apt="gimp", flathub=True)
    c.add("org.inkscape.Inkscape", "Inkscape", "Vector photo editor", flathub=False, apt="inkscape")
    c.installed_flatpaks = {"org.gimp.GIMP": "user"}
    return c


SAFE_META = """[Application]
name=io.photoflare.photoflare

[Context]
shared=network;ipc;
sockets=x11;wayland;pulseaudio;
devices=dri;
filesystems=xdg-pictures;xdg-download:ro;

[Session Bus Policy]
org.freedesktop.Notifications=talk
"""

BROAD_META = """[Application]
name=com.example.ShadyPhoto

[Context]
shared=network;
sockets=x11;session-bus;system-bus;
devices=all;
filesystems=host;home;

[Session Bus Policy]
org.freedesktop.Flatpak=talk
"""


class FakeRunner:
    """Answers the package tools' commands from a Catalog; records every command."""

    def __init__(self, catalog: Catalog):
        self.c = catalog
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        assert isinstance(argv, list) and kwargs["timeout"] > 0 and "shell" not in kwargs
        assert all(isinstance(a, str) for a in argv)
        self.calls.append(argv)
        tool, args = Path(argv[0]).name, argv[1:]
        out, code = "", 0
        if tool == "appstreamcli" and args[0] == "search":
            out = self.c.search_text(args[args.index("--") + 1:])
        elif tool == "appstreamcli" and args[0] == "dump":
            out = self.c.dump_text(args[-1])
        elif tool == "flatpak" and args[0] == "remotes":
            inst = args[1][2:]
            out = "".join(f"{n}\t{u}\n" for n, i, u in self.c.remotes if i == inst)
        elif tool == "flatpak" and args[0] == "remote-ls":
            out = "".join(f"{k}\t{v}\n" for k, v in self.c.flathub_ids.items()) if args[-1] == "flathub" else ""
        elif tool == "flatpak" and args[0] == "list":
            out = "".join(f"{k}\t{v}\n" for k, v in self.c.installed_flatpaks.items())
        elif tool == "flatpak" and args[0] == "--default-arch":
            out = "x86_64\n"
        elif tool == "flatpak" and args[0] in ("remote-info", "info"):
            app_id = args[-1].split("/")[1] if "/" in args[-1] else args[-1]
            out = self.c.metadata.get(app_id, "")
            code = 0 if out else 1
        elif tool == "dpkg-query":
            names = args[args.index("--") + 1:]
            out = "".join(f"{n}\tinstalled\n" for n in names if n in self.c.installed_debs)
            code = 0 if out else 1
        elif tool == "xdg-settings":
            out = "brave-browser.desktop\n"
        return subprocess.CompletedProcess(argv, code, out, "" if code == 0 else "error: no")


def tools_for(catalog: Catalog, missing=()) -> tuple[sw.Tools, FakeRunner]:
    runner = FakeRunner(catalog)
    tools = sw.Tools(which=lambda name: None if name in missing else f"/usr/bin/{name}", run=runner)
    return tools, runner


def search(catalog: Catalog, text: str, desktop_ids=()):
    tools, runner = tools_for(catalog)
    entries = sw.parse_search(tools.output(sw.search_argv(tools, text), sw.QUICK))
    ids = list(dict.fromkeys(e.id for e in entries))
    components = {i: sw.parse_dump(tools.output(sw.dump_argv(tools, i), sw.QUICK)) for i in ids}
    flathub = {}
    for remote in sw.remotes(tools):
        if remote.flathub:
            flathub.update(sw.remote_apps(tools, remote))
    packages = sw.installed_packages([e.package for e in entries],
                                     read=lambda names: catalog.installed_debs & set(names))
    apps = ia.merge(entries, components, flathub, sw.installed_flatpaks(tools), packages, desktop_ids)
    return {a.id: a for a in apps}, [a.id for a in apps], runner


# ----------------------------------------------------------------------
# Searching: local only, one result per app
# ----------------------------------------------------------------------


@pytest.mark.parametrize("build", [zorin_catalog, mint_catalog, pop_catalog])
def test_search_never_uses_the_internet(build):
    _, _, runner = search(build(), "photo editor")
    for argv in runner.calls:
        joined = " ".join(argv)
        assert "remote-info" not in joined and " install" not in joined and "update" not in joined
        assert "remote-ls" not in joined or "--cached" in argv


def test_one_result_per_app_merged_by_id():
    apps, order, _ = search(zorin_catalog(), "photo")
    assert order.count("org.gimp.GIMP") == 1
    gimp = apps["org.gimp.GIMP"]
    assert {s.key for s in gimp.sources} == {"flathub", "apt"}
    assert gimp.source("apt").package == "gimp"
    assert gimp.source("flathub").ref == "app/org.gimp.GIMP/x86_64/stable"
    assert gimp.source("flathub").size == "12.5 MB"
    assert gimp.description == ["First paragraph.", "• One", "• Two"]        # no translations
    assert gimp.developer == "Someone" and gimp.license == "GPL-3.0+"


def test_addons_and_other_remotes_are_left_out():
    apps, order, _ = search(zorin_catalog(), "photo")
    assert "gimp-data-extras" not in apps                 # an add-on
    assert "com.zorin.Only" not in apps                   # not Flathub (Zorin's own remote)


def test_search_text_cant_become_an_option():
    tools, _ = tools_for(zorin_catalog())
    argv = sw.search_argv(tools, "--help photo; rm -rf ~")
    assert argv[:4] == ["/usr/bin/appstreamcli", "search", "--details", "--"]
    assert "--help" not in argv[4:] and all(not w.startswith("-") for w in argv[4:])
    assert sw.search_argv(tools, "   ") is None
    with pytest.raises(sw.ToolError):
        sw.dump_argv(tools, "../etc/passwd")


def test_missing_appstream_is_explained():
    tools, _ = tools_for(zorin_catalog(), missing={"appstreamcli"})
    with pytest.raises(sw.ToolError, match="appstream"):
        sw.search_argv(tools, "photo")


# ----------------------------------------------------------------------
# The safest source (decision 2a)
# ----------------------------------------------------------------------


def test_verified_flathub_is_safest_for_desktop_apps():
    apps, _, _ = search(zorin_catalog(), "photo")
    assert ia.recommend(apps["org.gimp.GIMP"]) == ("flathub", "")
    assert apps["org.gimp.GIMP"].sources[0].key == "flathub"          # shown first


def test_apt_when_there_is_no_verified_flatpak():
    apps, _, _ = search(zorin_catalog(), "photo")
    assert ia.recommend(apps["org.gnome.Photos"]) == ("apt", "")
    apps, _, _ = search(pop_catalog(), "photo")
    assert ia.recommend(apps["org.inkscape.Inkscape"]) == ("apt", "")  # Flatpak unverified


def test_command_line_tools_come_from_apt():
    apps, _, _ = search(zorin_catalog(), "photo")
    assert ia.recommend(apps["imagemagick"]) == ("apt", "")


def test_only_unverified_flatpak_is_warned():
    apps, _, _ = search(zorin_catalog(), "photo")
    best, warning = ia.recommend(apps["com.example.ShadyPhoto"])
    assert best == "flathub" and warning == ia.UNVERIFIED_WARNING
    result = ia.as_result(apps["com.example.ShadyPhoto"])
    assert result["warning"] == ia.UNVERIFIED_WARNING
    assert result["sources"][0]["warning"] == ia.UNVERIFIED_WARNING


def test_apt_choices_can_be_installed():
    apps, _, _ = search(zorin_catalog(), "photo")
    apt = next(s for s in ia.as_result(apps["org.gnome.Photos"])["sources"] if s["key"] == "apt")
    assert apt["canInstall"] and apt["why"] == ""


@pytest.mark.parametrize("build,app_id,text", [
    (zorin_catalog, "org.gimp.GIMP", ""),
    (mint_catalog, "org.gimp.GIMP", "Installed (your system's software)"),
    (pop_catalog, "org.gimp.GIMP", "Installed (Flathub, for you)"),
])
def test_installed_is_shown(build, app_id, text):
    apps, _, _ = search(build(), "photo")
    assert ia.as_result(apps[app_id])["installedText"] == text


def test_installed_from_the_apps_list():
    apps, _, _ = search(zorin_catalog(), "photo", desktop_ids={"org.gnome.Photos.desktop"})
    assert apps["org.gnome.Photos"].installed == "app"


# ----------------------------------------------------------------------
# Permissions in plain English (decision 4a)
# ----------------------------------------------------------------------


def test_ordinary_permissions():
    items, warnings = ia.describe_permissions(sw.parse_metadata(SAFE_META))
    assert items == ["The internet", "Sound, and your microphone", "Your Pictures folder",
                     "Your Downloads folder (read only)", "Notifications"]
    assert warnings == []


def test_broad_access_is_warned():
    items, warnings = ia.describe_permissions(sw.parse_metadata(BROAD_META))
    assert "Every file on your computer" in items and "Your whole home folder" in items
    assert warnings == [
        "It can talk to any program you're running, without limits.",
        "It can talk to your computer's system services, without limits.",
        "It can use all your devices, including your camera and USB devices.",
        "It can read and change every file on your computer.",
        "It can read and change everything in your home folder.",
        "It can run commands outside its sandbox.",
    ]


@pytest.mark.parametrize("fs,item,warned", [
    ("home:ro", "Your whole home folder (read only)", True),
    ("host-os", "Your system's files", True),
    ("~/Games", "The “Games” folder in your home folder", False),
    ("/run/media", "USB drives and other drives", False),
    ("xdg-documents/Work", "Your Documents folder", False),
    ("!home", None, False),
])
def test_folder_permissions(fs, item, warned):
    items, warnings = ia.describe_permissions({"filesystems": [fs]})
    if item:
        assert item in items
    assert bool(warnings) is warned


def test_nothing_special():
    assert ia.describe_permissions({}) == (["Nothing beyond its own window and settings"], [])


def test_bad_metadata_is_empty():
    assert sw.parse_metadata("not [ an ini") == {}


# ----------------------------------------------------------------------
# Installing: Flathub, for the user only, no password
# ----------------------------------------------------------------------


def test_install_plan_and_card_for_a_verified_app():
    catalog = zorin_catalog()
    apps, _, _ = search(catalog, "photo")
    tools, _ = tools_for(catalog)
    plan, problem = ia.plan_install(apps["io.photoflare.photoflare"], sw.remotes(tools),
                                    sw.parse_metadata(SAFE_META))
    assert problem == "" and plan.add_remote and plan.remote == "flathub"
    card = ia.install_card(plan, tools)
    assert card["title"] == "Install Photoflare?"
    assert card["risk"] == "low" and card["warnings"] == []
    assert "This uses the internet." in card["notes"]
    assert any("No password" in note for note in card["notes"])
    assert "Flathub is added for you first." in card["notes"]
    assert card["details"][0] == "The internet" and "12.5 MB" in card["whatItDoes"]
    assert card["operation"].splitlines() == [
        "/usr/bin/flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo",
        "/usr/bin/flatpak install --user --noninteractive -y -- flathub app/io.photoflare.photoflare/x86_64/stable",
    ]


def test_install_card_warns_for_unverified_and_broad_access():
    catalog = zorin_catalog()
    apps, _, _ = search(catalog, "photo")
    tools, _ = tools_for(catalog)
    plan, _ = ia.plan_install(apps["com.example.ShadyPhoto"], sw.remotes(tools), sw.parse_metadata(BROAD_META))
    card = ia.install_card(plan, tools)
    assert card["risk"] == "medium"
    assert card["warnings"][0] == ia.UNVERIFIED_WARNING
    assert "It can run commands outside its sandbox." in card["warnings"]


def test_users_own_flathub_is_used_when_there():
    catalog = pop_catalog()
    apps, _, _ = search(catalog, "photo")
    tools, _ = tools_for(catalog)
    apps["org.gimp.GIMP"].installed = ""
    plan, _ = ia.plan_install(apps["org.gimp.GIMP"], sw.remotes(tools), {})
    assert not plan.add_remote and plan.remote == "flathub"


@pytest.mark.parametrize("change,problem", [
    (lambda a: setattr(a, "installed", "apt"), "already installed"),
    (lambda a: setattr(a, "sources", [s for s in a.sources if s.key != "flathub"]), "isn't on Flathub"),
    (lambda a: setattr(a.source("flathub"), "ref", "app/other.App/x86_64/stable"), "isn't an app Everstead knows"),
    (lambda a: setattr(a.source("flathub"), "ref", "runtime/x;rm/x86_64/stable"), "isn't on Flathub"),
])
def test_install_refusals(change, problem):
    apps, _, _ = search(zorin_catalog(), "photo")
    app = apps["io.photoflare.photoflare"]
    change(app)
    plan, why = ia.plan_install(app, [], {})
    assert plan is None and problem in why


def test_no_install_without_reading_permissions():
    apps, _, _ = search(zorin_catalog(), "photo")
    plan, why = ia.plan_install(apps["io.photoflare.photoflare"], [], None)
    assert plan is None and "couldn't ask Flathub" in why


def test_install_command_is_user_only_with_checked_arguments():
    tools, _ = tools_for(zorin_catalog())
    assert sw.install_argv(tools, "flathub", "app/org.gimp.GIMP/x86_64/stable") == [
        "/usr/bin/flatpak", "install", "--user", "--noninteractive", "-y", "--",
        "flathub", "app/org.gimp.GIMP/x86_64/stable"]
    for remote, ref in [("flathub", "org.gimp.GIMP"), ("-v", "app/a/x86_64/stable"),
                        ("flathub", "app/a b/x86_64/stable"), ("flathub", "runtime/a/x86_64/stable")]:
        with pytest.raises(sw.ToolError):
            sw.install_argv(tools, remote, ref)


def test_missing_flatpak_is_explained():
    tools, _ = tools_for(zorin_catalog(), missing={"flatpak"})
    assert sw.remotes(tools) == [] and sw.installed_flatpaks(tools) == {}
    with pytest.raises(sw.ToolError, match="Flatpak isn't installed"):
        sw.install_argv(tools, "flathub", "app/org.gimp.GIMP/x86_64/stable")


def test_progress_is_read_from_flatpak_output():
    assert sw.progress_of("Installing 1/2… ████████      45%  3.2 MB/s  00:12") == 45
    assert sw.progress_of("Installing app/org.gimp.GIMP") is None
    assert sw.progress_of("100%") == 100


# ----------------------------------------------------------------------
# Uninstalling: Flatpak and Snap apps from Applications
# ----------------------------------------------------------------------


def app_entry(name, source, source_file, desktop_id):
    return {"name": name, "installations": [
        {"desktop_id": desktop_id, "source_file": source_file, "source": source}]}


def test_uninstall_flatpak_for_everyone_asks_for_password(tmp_path):
    exported = tmp_path / "org.gimp.GIMP.desktop"
    exported.write_text("[Desktop Entry]\nName=GIMP\nX-Flatpak=org.gimp.GIMP\n")
    app = app_entry("GIMP", "flatpak", str(exported), "org.gimp.GIMP.desktop")
    plan, why = ia.uninstall_target(app, "brave-browser.desktop",
                                    installation_of=lambda path: "system")
    assert why == "" and plan == ia.UninstallPlan("GIMP", "flatpak", "org.gimp.GIMP", "system")
    tools, _ = tools_for(zorin_catalog())
    card = ia.uninstall_card(plan, tools)
    assert card["optionText"] == "Also remove its settings and data"
    assert "You'll be asked for your password" in card["notes"][0]
    assert "kept" in card["whatItDoes"]
    assert card["operation"] == "/usr/bin/flatpak uninstall --system -y -- org.gimp.GIMP"
    assert card["operationWithOption"] == "/usr/bin/flatpak uninstall --system -y --delete-data -- org.gimp.GIMP"


def test_uninstall_users_own_flatpak_needs_no_password():
    plan = ia.UninstallPlan("Krita", "flatpak", "org.kde.krita", "user")
    tools, _ = tools_for(mint_catalog())
    assert not plan.needs_password
    assert ia.uninstall_argv(tools, plan, False) == [
        "/usr/bin/flatpak", "uninstall", "--user", "-y", "--noninteractive", "--", "org.kde.krita"]
    assert ia.uninstall_card(plan, tools)["notes"] == ["No password needed."]


def test_uninstall_snap(tmp_path):
    desktop = tmp_path / "spotify_spotify.desktop"
    desktop.write_text("[Desktop Entry]\nName=Spotify\nX-SnapInstanceName=spotify\n")
    plan, why = ia.uninstall_target(app_entry("Spotify", "snap", str(desktop), "spotify_spotify.desktop"))
    assert plan == ia.UninstallPlan("Spotify", "snap", "spotify")
    removed = []
    tools, runner = tools_for(zorin_catalog())
    ia.run_uninstall(tools, plan, True, snapd_remove=lambda name, purge: removed.append((name, purge)))
    assert removed == [("spotify", True)] and runner.calls == []


@pytest.mark.parametrize("app,browser,reason", [
    (app_entry("Brave", "flatpak", "/x/com.brave.Browser.desktop", "brave-browser.desktop"),
     "brave-browser.desktop", "default web browser"),
    (app_entry("Snap Store", "snap", "/var/lib/snapd/desktop/applications/snap-store_snap-store.desktop",
               "snap-store_snap-store.desktop"), "", "Your system needs"),
    (app_entry("Everstead", "flatpak", "/x/horizon.desktop", "horizon.desktop"), "", "can't uninstall itself"),
    ({"name": "Odd", "installations": []}, "", "doesn't know"),
])
def test_uninstall_never_offered(app, browser, reason):
    plan, why = ia.uninstall_target(app, browser, flatpak_id_of=lambda p: "com.x.Y",
                                    installation_of=lambda p: "system")
    assert plan is None and reason in why


def test_uninstall_commands_check_their_arguments():
    tools, _ = tools_for(zorin_catalog())
    for app_id in ("--help", "a b", "../x", ""):
        with pytest.raises(sw.ToolError):
            sw.uninstall_flatpak_argv(tools, app_id, "user", False)
    with pytest.raises(sw.ToolError):
        sw.uninstall_flatpak_argv(tools, "org.gimp.GIMP", "everyone", False)
    with pytest.raises(sw.ToolError):
        sw.snapd_remove("Bad Name", False, connect=lambda *a: None)


def test_desktop_file_facts(tmp_path):
    flat = tmp_path / "x.desktop"
    flat.write_text("[Desktop Entry]\nX-Flatpak=org.gimp.GIMP\n")
    assert sw.flatpak_id_of(str(flat)) == "org.gimp.GIMP"
    assert sw.flatpak_id_of(str(tmp_path / "missing.desktop")) == ""
    assert sw.snap_name_of(str(tmp_path / "firefox_firefox.desktop")) == "firefox"
    assert sw.flatpak_installation_of("/var/lib/flatpak/exports/share/applications/a.desktop") == "system"
    assert sw.flatpak_installation_of("/home/alex/.local/share/flatpak/exports/share/applications/a.desktop") == "user"


class FakeSnapd:
    """snapd's REST answers, for snapd_remove."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, path, timeout):
        snapd = self

        class Connection:
            def request(self, method, url, body=None, headers=None):
                snapd.requests.append((method, url, body, headers))

            def getresponse(self):
                reply = snapd.replies.pop(0)

                class Response:
                    def read(self):
                        return json.dumps(reply).encode()
                return Response()

            def close(self):
                pass
        return Connection()


def test_snapd_remove_asks_snapd_with_password_window():
    snapd = FakeSnapd([{"type": "async", "change": "42"},
                       {"result": {"ready": False}},
                       {"result": {"ready": True, "status": "Done"}}])
    sw.snapd_remove("spotify", False, connect=snapd, sleep=lambda s: None)
    method, url, body, headers = snapd.requests[0]
    assert (method, url) == ("POST", "/v2/snaps/spotify")
    assert json.loads(body) == {"action": "remove", "purge": False}
    assert headers["X-Allow-Interaction"] == "true"
    assert [r[1] for r in snapd.requests[1:]] == ["/v2/changes/42", "/v2/changes/42"]


def test_snapd_remove_cancelled_and_failed():
    snapd = FakeSnapd([{"type": "error", "status-code": 403, "result": {"kind": "auth-cancelled"}}])
    with pytest.raises(sw.ToolError, match="Cancelled"):
        sw.snapd_remove("spotify", True, connect=snapd)
    snapd = FakeSnapd([{"type": "async", "change": "7"},
                       {"result": {"ready": True, "status": "Error", "err": "snap is busy"}}])
    with pytest.raises(sw.ToolError, match="busy"):
        sw.snapd_remove("spotify", True, connect=snapd, sleep=lambda s: None)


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
    """The running Qt application, or a new off-screen one."""
    import os

    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QGuiApplication
    existing = QCoreApplication.instance()
    if existing is not None:
        return existing
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QGuiApplication([])


class FakeProcess:
    def __init__(self, lines, code=0):
        self.stdout = iter_lines(lines)
        self.returncode = None
        self._code = code
        self.terminated = False

    def poll(self):
        return self.returncode

    def wait(self):
        self.returncode = self._code
        return self._code

    def terminate(self):
        self.terminated = True

    def kill(self):
        pass


class iter_lines:
    def __init__(self, lines):
        self._lines = list(lines)

    def readline(self):
        return self._lines.pop(0) if self._lines else ""


def make_service(catalog, tmp_path, popen=None):
    from PySide6.QtCore import QThreadPool

    from horizon.actions.history import ActionHistory
    from horizon.software_service import SoftwareService
    tools, runner = tools_for(catalog)
    launched = []

    def fake_popen(argv, **kwargs):
        launched.append(argv)
        return popen(argv) if popen else FakeProcess(["Installing 1/1… 50%\n", "Installing 1/1… 100%\n"])

    history = ActionHistory(tmp_path / "history.jsonl")
    service = SoftwareService(tools=tools, history=history, pool=QThreadPool(), popen=fake_popen,
                              installed_debs=lambda names: catalog.installed_debs & set(names),
                              os_release={"ID": "zorin"}, can_act=lambda action: "interactive")
    return service, runner, launched, history


def test_service_search_details_and_install(qapp, tmp_path):
    catalog = zorin_catalog()
    catalog.metadata["io.photoflare.photoflare"] = SAFE_META
    service, runner, launched, history = make_service(catalog, tmp_path)
    service.search("photo")
    assert wait_until(qapp, lambda: service.results and not service.searching)
    names = [r["name"] for r in service.results]
    assert "Photoflare" in names and "Extras for photo editor GIMP" not in names
    assert not any("remote-info" in " ".join(c) for c in runner.calls)       # no internet yet

    details = service.details("io.photoflare.photoflare")
    assert details["recommended"] == "flathub" and details["access"] == {}

    ready = []
    service.installReady.connect(ready.append)
    assert service.prepareInstall("io.photoflare.photoflare")
    assert wait_until(qapp, lambda: ready)
    card = ready[0]
    assert card["problem"] == "" and card["details"][0] == "The internet"
    assert any("remote-info" in " ".join(c) for c in runner.calls)           # asked Flathub now

    finished = []
    service.installFinished.connect(finished.append)
    assert not service.install("made-up")
    assert service.install(card["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert finished[0]["ok"]
    assert launched == [["/usr/bin/flatpak", "install", "--user", "--noninteractive", "-y", "--",
                         "flathub", "app/io.photoflare.photoflare/x86_64/stable"]]
    assert any(c[1:3] == ["remote-add", "--user"] for c in runner.calls)
    entry = history.entries()[0]
    assert entry.action_id == "app_install" and entry.result == "done"
    assert not service.install(card["token"])                              # single use


def test_service_install_cancel(qapp, tmp_path):
    catalog = zorin_catalog()
    catalog.metadata["io.photoflare.photoflare"] = SAFE_META
    holder = {}

    class CancelledMidway(FakeProcess):
        """The user presses Cancel while it downloads."""

        def __init__(self):
            super().__init__([], code=1)
            self.stdout = self

        def readline(self):
            if not self.terminated:
                holder["service"].cancelInstall()
                return "Installing 1/1… 20%\n"
            return ""

    service, _, _, history = make_service(catalog, tmp_path, popen=lambda argv: CancelledMidway())
    holder["service"] = service
    service.search("photoflare")
    assert wait_until(qapp, lambda: service.results and not service.searching)
    ready, finished = [], []
    service.installReady.connect(ready.append)
    service.installFinished.connect(finished.append)
    service.prepareInstall("io.photoflare.photoflare")
    assert wait_until(qapp, lambda: ready)
    assert service.install(ready[0]["token"])
    assert wait_until(qapp, lambda: finished and not service.working)
    assert not finished[0]["ok"] and finished[0]["cancelled"]
    assert history.entries()[0].result == "cancelled"


def test_service_refuses_install_when_flathub_cant_be_asked(qapp, tmp_path):
    service, _, launched, _ = make_service(zorin_catalog(), tmp_path)     # no metadata answer
    service.search("photoflare")
    assert wait_until(qapp, lambda: service.results and not service.searching)
    ready = []
    service.installReady.connect(ready.append)
    service.prepareInstall("io.photoflare.photoflare")
    assert wait_until(qapp, lambda: ready)
    assert "couldn't ask Flathub" in ready[0]["problem"] and launched == []


def test_service_installed_app_access_is_read_locally(qapp, tmp_path):
    catalog = pop_catalog()
    catalog.metadata["org.gimp.GIMP"] = SAFE_META
    service, runner, _, _ = make_service(catalog, tmp_path)
    service.search("photo")
    assert wait_until(qapp, lambda: service.results and not service.searching)
    access = []
    service.accessReady.connect(access.append)
    service.checkAccess("org.gimp.GIMP")
    assert wait_until(qapp, lambda: access)
    assert access[0]["ok"] and "The internet" in access[0]["items"]
    assert any(c[1:3] == ["info", "--user"] for c in runner.calls)
    assert not any("remote-info" in " ".join(c) for c in runner.calls)


def test_service_uninstall(qapp, tmp_path):
    folder = tmp_path / ".local/share/flatpak/exports/share/applications"     # installed for the user
    folder.mkdir(parents=True)
    exported = folder / "org.kde.krita.desktop"
    exported.write_text("[Desktop Entry]\nX-Flatpak=org.kde.krita\n")
    service, runner, _, history = make_service(mint_catalog(), tmp_path)
    service.set_applications([app_entry("Krita", "flatpak", str(exported), "org.kde.krita.desktop")])
    ready, finished = [], []
    service.uninstallReady.connect(ready.append)
    service.uninstallFinished.connect(finished.append)
    assert service.prepareUninstall("org.kde.krita.desktop")
    assert wait_until(qapp, lambda: ready)
    assert not service.prepareUninstall("not-in-the-list.desktop")
    card = ready[0]
    assert card["problem"] == "" and card["notes"] == ["No password needed."]
    assert service.uninstall(card["token"], True)
    assert wait_until(qapp, lambda: finished and not service.working)
    assert finished[0]["ok"] and "settings and data were removed" in finished[0]["message"]
    assert ["/usr/bin/flatpak", "uninstall", "--user", "-y", "--noninteractive",
            "--delete-data", "--", "org.kde.krita"] in runner.calls
    assert history.entries()[0].action_id == "app_uninstall"


# ----------------------------------------------------------------------
# The Home command bar
# ----------------------------------------------------------------------


def test_home_bar_opens_install_apps():
    from horizon.assistant.assistant import install_search_for
    from horizon.assistant.matcher import PAGES
    assert "installApps" in PAGES
    assert install_search_for("how do I install Chrome") == "chrome"
    assert install_search_for("install an app") == ""
    intents = json.loads((Path(__file__).resolve().parent.parent / "horizon/assistant/intents.json").read_text())
    intent = next(i for i in intents["intents"] if i["id"] == "install_app")
    assert intent["page"] == "installApps" and "install an app" in intent["phrases"]


# ----------------------------------------------------------------------
# After installing or uninstalling, Applications gets the new list
# ----------------------------------------------------------------------


REFRESH_CHECK = """
import os, sys, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tempfile.mkdtemp())
from horizon.application_groups import ApplicationGroups
from horizon.application_icons import ApplicationIconProvider
from PySide6.QtGui import QIcon, QPixmap
pixmap = QPixmap(16, 16); pixmap.fill()
old = [{"name": "Krita", "group": "photos_video", "icon": "krita"}]
new = [{"name": "Writer", "group": "office", "icon": "writer"}]
icons = ApplicationIconProvider(old, icon_for_name=lambda name: QIcon(pixmap))
first_url = old[0]["icon_url"]
icons.set_applications(new)
assert new[0]["icon_url"] != first_url, "cached icon address reused"
groups = ApplicationGroups(old)
groups.select("photos_video")
groups.set_applications(new)
assert [g["id"] for g in groups.groups] == ["all", "office"], groups.groups
assert groups.selectedGroup == "all", groups.selectedGroup
print("REFRESH OK")
"""


def test_new_app_list_reaches_groups_and_icons():
    """Icons need a GUI application of their own, so this runs in a new process."""
    import subprocess as sp
    import sys
    root = Path(__file__).resolve().parent.parent
    done = sp.run([sys.executable, "-c", REFRESH_CHECK], cwd=root, capture_output=True,
                  text=True, timeout=60)
    assert "REFRESH OK" in done.stdout, done.stdout + done.stderr
