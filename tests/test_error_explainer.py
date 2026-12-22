# SPDX-License-Identifier: GPL-3.0-or-later
"""Error explainer: the pattern library, Recent problems, the forum cleaner,
the unknown-error path, and that nothing goes online or is run.

Sample lines: "zorin" ones marked REAL are from a real PC (Zorin OS 18,
Dec 2026); the others are typical messages from Zorin, Linux Mint
(Cinnamon) and Pop!_OS (COSMIC / NVIDIA).
"""

from __future__ import annotations

import builtins
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from horizon.actions.registry import ACTIONS
from horizon.application_launcher import ApplicationLauncher
from horizon.error_explainer import ErrorExplainer, group_problems, times_text
from horizon.system import error_patterns as ep
from horizon.system import forum_copy as fc
from horizon.system import problem_logs as pl

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = ep.load_patterns()

# (distro, line, expected pattern id). REAL = from a real PC.
SAMPLES = [
    ("zorin", "Couldn't reach the drive your restore points are saved on. Check that it's connected "
              "and switched on. No restore point was made.", "restore_point_drive_busy"),    # Everstead's own
    ("zorin", "timeshift is busy", "restore_point_drive_busy"),
    # --- Zorin OS 18 (GNOME) ---------------------------------------------------------
    ("zorin", "ata3.00: failed command: WRITE FPDMA QUEUED", "sata_link"),                         # REAL
    ("zorin", "ata3.00: status: { DRDY }", "sata_link"),                                           # REAL
    ("zorin", "         res 40/00:01:00:00:00/00:00:00:00:00/00 Emask 0x4 (timeout)", "sata_link"),  # REAL
    ("zorin", "ata3.00: exception Emask 0x0 SAct 0x1eff SErr 0x50000 action 0x6 frozen", "sata_link"),  # REAL
    ("zorin", "ata3: SError: { PHYRdyChg CommWake }", "sata_link"),                                # REAL
    ("zorin", "ata3.00: cmd 61/40:f8:50:0e:e0/05:00:d1:01:00/40 tag 31 ncq dma 688128 out", "sata_link"),  # REAL
    ("zorin", "usb 1-12: device descriptor read/64, error -110", "usb_trouble"),                    # REAL
    ("zorin", "usb 1-12: device not accepting address 12, error -71", "usb_trouble"),               # REAL
    ("zorin", "usb usb1-port12: unable to enumerate USB device", "usb_trouble"),                    # REAL
    ("zorin", "sap-server: Operation not permitted (1)", "bluetooth_sap"),                          # REAL
    ("zorin", "profiles/sap/server.c:sap_server_register() Sap driver initialization failed.", "bluetooth_sap"),  # REAL
    ("zorin", "RDSEED32 is broken. Disabling the corresponding CPUID bit.", "cpu_feature_quirk"),  # REAL
    ("zorin", "/var/lib/snapd/snaps/snapd_27738.snap: Can't lookup blockdev", "snap_old_revision"),  # REAL
    ("zorin", "Failed to mount snap-snapd-27738.mount - Mount unit for snapd, revision 27738.", "snap_old_revision"),  # REAL
    ("zorin", "event10: Failed to call EVIOCSKEYCODE with scan code 0x7c, and key code 190: Invalid argument", "input_keycode"),  # REAL
    ("zorin", "gkr-pam: couldn't unlock the login keyring.", "login_keyring"),                     # REAL
    ("zorin", "Gdm: on_display_added: assertion 'GDM_IS_REMOTE_DISPLAY (display)' failed", "gdm_assertion"),  # REAL
    ("zorin", "Failed to start app-gnome-gnome\\x2dkeyring\\x2dssh-1879.scope - Application launched by gnome-session-binary.", "login_keyring"),  # REAL
    ("zorin", "Failed to start app-gnome-user\\x2ddirs\\x2dupdate\\x2dgtk-2285.scope - Application launched by gnome-session-binary.", "session_startup_scope"),  # REAL
    ("zorin", "E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 2211 (unattended-upgr)", "apt_lock"),
    ("zorin", "Waiting for cache lock: Could not get lock /var/lib/dpkg/lock-frontend.", "apt_lock"),
    ("zorin", "E: dpkg was interrupted, you must manually run 'sudo dpkg --configure -a' to correct the problem.", "dpkg_interrupted"),
    ("zorin", "E: Unable to correct problems, you have held broken packages.", "broken_packages"),
    ("zorin", " zoom : Depends: libxcb-xtest0 but it is not installable", "unmet_deps"),
    ("zorin", "E: Unable to locate package spotfy", "package_not_found"),
    ("zorin", "E: The repository 'https://ppa.launchpadcontent.net/x/y/ubuntu noble Release' does not have a Release file.", "repo_missing"),
    ("zorin", "Err:7 http://example.com/apt stable InRelease 404  Not Found [IP: 192.0.2.7 80]", "repo_missing"),
    ("zorin", "write(/home/me/.cache/x): No space left on device", "disk_full"),
    ("zorin", "Error: ENOSPC: System limit for number of file watchers reached, watch '/home/me/src'", "inotify_limit"),
    ("zorin", "ping: example.com: Temporary failure in name resolution", "dns_failure"),
    ("zorin", "curl: (7) Failed to connect to example.com port 443 after 3 ms: Network is unreachable", "network_unreachable"),
    ("zorin", "ssh: connect to host 192.0.2.10 port 22: Connection refused", "connection_refused"),
    ("zorin", "wlp3s0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid=\"Home\" auth_failures=1 duration=10 reason=WRONG_KEY", "wifi_auth"),
    ("zorin", "curl: (60) SSL certificate problem: certificate has expired", "certificate"),
    ("zorin", "systemd-timesyncd[612]: Timed out waiting for reply from 185.125.190.56:123 (ntp.ubuntu.com).", "time_sync"),
    ("zorin", "Out of memory: Killed process 4321 (firefox) total-vm:9876543kB, anon-rss:4567890kB", "oom_killer"),
    ("zorin", "MemoryError", "app_memory"),
    ("zorin", "Process 4242 (Battle.net.exe) of user 1000 dumped core.", "app_crashed"),
    ("zorin", "BUG: unable to handle page fault for address: ffffb1c2c0a8f000", "kernel_crash"),
    ("zorin", "mce: [Hardware Error]: Machine check events logged", "hardware_error"),
    ("zorin", "CPU0: Package temperature above threshold, cpu clock throttled (total events = 1)", "thermal"),
    ("zorin", "EXT4-fs (sdb1): Remounting filesystem read-only", "readonly_fs"),
    ("zorin", "nvme nvme0: I/O 12 QID 3 timeout, reset controller", "nvme_trouble"),
    ("zorin", "Buffer I/O error on dev sdb1, logical block 0, async page read", "disk_io"),
    ("zorin", "Device: /dev/sda [SAT], 8 Currently unreadable (pending) sectors", "smart_failing"),
    ("zorin", "EXT4-fs error (device sda2): ext4_find_entry:1455: inode #2: comm ls: reading directory lblock 0", "fs_needs_check"),
    ("zorin", "The disk contains an unclean file system (0, 0). Metadata kept in Windows cache, refused to mount.", "windows_drive"),
    ("zorin", "mount: /mnt/usb: wrong fs type, bad option, bad superblock on /dev/sdc1, missing codepage or helper program", "mount_failed"),
    ("zorin", "bash: ./install.sh: Permission denied", "permission_denied"),
    ("zorin", "cat: notes.txt: No such file or directory", "file_not_found"),
    ("zorin", "accept: Too many open files", "too_many_files"),
    ("zorin", "./game: error while loading shared libraries: libssl.so.1.1: cannot open shared object file: No such file or directory", "missing_library"),
    ("zorin", "dlopen(): error loading libfuse.so.2", "appimage_fuse"),
    ("zorin", "bash: neofetch: command not found", "command_not_found"),
    ("zorin", "ModuleNotFoundError: No module named 'requests'", "python_module"),
    ("zorin", "error: externally-managed-environment", "pip_managed"),
    ("zorin", "Traceback (most recent call last):", "python_traceback"),
    ("zorin", "error: snap \"spotify\" has \"auto-refresh\" change in progress", "snap_error"),
    ("zorin", "Loading of unsigned module is rejected: Key was rejected by service", "secure_boot"),
    ("zorin", "audit: type=1400 audit(1733400000.123:45): apparmor=\"DENIED\" operation=\"open\" profile=\"snap.firefox.firefox\"", "apparmor"),
    ("zorin", "Error: GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown: The name is not activatable", "dbus_error"),
    ("zorin", "fwupd.service: Main process exited, code=exited, status=1/FAILURE", "service_failed"),
    ("zorin", "Gtk-WARNING **: 21:04:11.123: Theme parsing error: gtk.css:12:3: Expected a valid selector", "toolkit_warning"),
    ("zorin", "pipewire[1650]: spa.alsa: hw:1: snd_pcm_avail after recover: Broken pipe (error)", "sound_trouble"),
    ("zorin", "ALSA lib pcm.c:2675:(snd_pcm_open_noupdate) Unknown PCM cards.pcm.rear", "alsa_probe"),
    ("zorin", "pcieport 0000:00:1c.0: AER: Corrected error message received from 0000:02:00.0", "pcie_corrected"),
    ("zorin", "cupsd[1201]: [Job 14] Filter failed", "printer_trouble"),
    ("zorin", "pam_unix(sudo:auth): authentication failure; logname=me uid=1000 euid=0 tty=/dev/pts/0", "password_wrong"),
    ("zorin", "pkexec: Error executing command as another user: Not authorized", "polkit_cancelled"),
    ("zorin", "usb 2-1: over-current condition", "usb_power"),
    ("zorin", "Bluetooth: hci0: Malformed MSFT vendor event: 0x02", "bluetooth_trouble"),
    ("zorin", "ACPI BIOS Error (bug): Could not resolve symbol [\\_SB.PCI0.GPP0.SWUS], AE_NOT_FOUND (20230628/dswload2-162)", "acpi_bios"),
    ("zorin", "Info: org.gnome.Platform//44 is end-of-life, with reason: The GNOME 44 runtime is no longer supported", "flatpak_eol"),
    ("zorin", "gnome-shell[2201]: JS ERROR: Extension dash-to-panel@jderose9.github.com: TypeError: this._box is null", "gnome_extension"),
    # --- Linux Mint 22 (Cinnamon) ------------------------------------------------------
    ("linuxmint", "mintupdate: E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 2211 (apt-get)", "apt_lock"),
    ("linuxmint", "W: GPG error: http://packages.example.org virginia InRelease: The following signatures couldn't be verified because the public key is not available: NO_PUBKEY A6616109451BBBF2", "repo_unsigned"),
    ("linuxmint", "nemo[3456]: segfault at 0 ip 00007f1c2b3a4d5e sp 00007ffd1e2f3a40 error 4 in libnemo-extension.so.1", "app_crashed"),
    ("linuxmint", "cinnamon.desktop[2345]: JS ERROR: [applet-weather] TypeError: this._icon is null", "gnome_extension"),
    ("linuxmint", "Error: Can't open display: ", "display_connect"),
    ("linuxmint", "iwlwifi 0000:02:00.0: Microcode SW error detected. Restarting 0x0.", "wifi_firmware"),
    ("linuxmint", "snd_hda_intel 0000:00:1f.3: azx_get_response timeout, switching to polling mode", "sound_trouble"),
    ("linuxmint", "nouveau 0000:01:00.0: fifo: SCHED_ERROR 0a [CTXSW_TIMEOUT]", "gpu_hang"),
    ("linuxmint", "csd-printer: Unable to locate printer HP_LaserJet", "printer_trouble"),
    ("linuxmint", "bluetooth hci0: Direct firmware load for rtl_bt/rtl8761bu_fw.bin failed with error -2", "firmware_missing"),
    ("linuxmint", "ntfs3: sdb1: volume is dirty and \"force\" flag is not set!", "windows_drive"),
    ("linuxmint", "Exception in thread \"main\" java.lang.NullPointerException", "java_error"),
    ("linuxmint", "npm ERR! code EACCES", "node_error"),
    ("linuxmint", "GLXBadFBConfig", "opengl"),
    ("linuxmint", "wine: Unhandled page fault on read access to 0000000000000000 at address 00007F1C2B3A4D5E", "wine_error"),
    ("linuxmint", "0024:fixme:ntdll:NtQuerySystemInformation info_class SYSTEM_PERFORMANCE_INFORMATION", "wine_fixme"),
    # --- Pop!_OS 24.04 (COSMIC, NVIDIA) ----------------------------------------------
    ("pop", "kernelstub.Installer : ERROR    OSError: [Errno 28] No space left on device", "disk_full"),
    ("pop", "NVRM: GPU 0000:01:00.0: GPU has fallen off the bus.", "gpu_hang"),
    ("pop", "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.", "gpu_driver"),
    ("pop", "error: No remote refs found for 'com.spotify.Client'", "flatpak_error"),
    ("pop", "E: Sub-process /usr/bin/dpkg returned an error code (1)", "dpkg_interrupted"),
    ("pop", "pressure-vessel-wrap[12345]: E: Failed to run bwrap: error", "proton_error"),
    ("pop", "amdgpu 0000:03:00.0: amdgpu: GPU reset begin!", "gpu_hang"),
    ("pop", "vkCreateInstance failed with VK_ERROR_INCOMPATIBLE_DRIVER", "vulkan"),
    ("pop", "qt.qpa.plugin: Could not load the Qt platform plugin \"wayland\" in \"\" even though it was found.", "display_connect"),
    ("pop", "Out of memory: Killed process 9876 (steam) total-vm:5432100kB", "oom_killer"),
    ("pop", "GPU process isn't usable. Goodbye.", "toolkit_warning"),
    ("pop", "systemd-oomd[901]: Killed /user.slice/user-1000.slice/app-firefox.scope due to memory pressure", "oom_killer"),
]

UNKNOWN = [
    "csd-media-keys[1234]: Failed to grab accelerator for keybinding settings:hibernate",
    "system76-power[1123]: [ERROR] could not set graphics profile: hybrid",
    "cosmic-comp[1201]: [ERROR] lost track of output DP-2",
    "Something strange happened to the frobnicator",
]


# ----------------------------------------------------------------------
# The pattern library
# ----------------------------------------------------------------------


def test_library_loads_completely_and_safely():
    data = json.loads((ROOT / "horizon" / "system" / "error_patterns.json").read_text())
    assert len(PATTERNS) == len(data["patterns"]) >= 60
    for entry in data["patterns"]:
        for regex in entry["match"]:
            ep.check_regex(regex)        # raises if unbounded or unsafe
        assert "\n" not in entry["title"]
        words = entry["title"] + entry["explanation"] + " ".join(entry["steps"])
        assert set(re.findall(r"\{(\w+)\}", words)) <= {"thing", "forum", "drivers_tool", "distro"}


def test_offers_only_real_actions_pages_and_panels():
    for pattern in PATTERNS:
        assert not pattern.action or pattern.action in ACTIONS, pattern.id
        assert not pattern.page or pattern.page in ep.PAGES, pattern.id
        assert not pattern.panel or pattern.panel in ApplicationLauncher.SETTINGS_PANELS, pattern.id
        assert pattern.seriousness in ("fine", "look", "attention")


@pytest.mark.parametrize("regex", [
    r"(a+)+$", r"error.*failed", r"\w+ crashed", r"x{1,}", r"x{1,999}", r"(a)\1", r"(?=foo)bar",
    r"(?<!a)b", "", "a" * 201,
])
def test_unsafe_regexes_are_refused(regex):
    with pytest.raises(ep.PatternError):
        ep.check_regex(regex)


def test_safe_regexes_are_accepted():
    for regex in (r"[\w.+-]{1,60}", r"ata\d{1,3}(\.\d{1,3})?: x", r"[^)]{1,60}", r"\[Firmware Bug\]", r"a{3}"):
        ep.check_regex(regex)


def test_broken_or_unsafe_files_are_refused(tmp_path):
    bad = {"patterns": [{"id": "x1", "title": "t", "explanation": "e", "seriousness": "look",
                         "steps": ["s"], "match": [r"error.*"]}]}
    with pytest.raises(ep.PatternError):
        ep.parse_patterns(bad)
    for change in ({"seriousness": "scary"}, {"steps": []}, {"page": "nowhere"}, {"id": "Bad Id"}):
        entry = {"id": "x1", "title": "t", "explanation": "e", "seriousness": "look", "steps": ["s"],
                 "match": ["error"]}
        entry.update(change)
        with pytest.raises(ep.PatternError):
            ep.parse_patterns({"patterns": [entry]})
    broken = tmp_path / "p.json"
    broken.write_text("{not json")
    assert ep.load_patterns(broken) == []


@pytest.mark.parametrize("distro, line, expected", SAMPLES)
def test_sample_lines(distro, line, expected):
    found = ep.match_line(line, PATTERNS)
    assert found is not None and found.pattern.id == expected, (line, found and found.pattern.id)


def test_every_pattern_has_a_sample():
    covered = {expected for _d, _l, expected in SAMPLES}
    assert covered == {pattern.id for pattern in PATTERNS}
    assert {d for d, _l, _e in SAMPLES} == {"zorin", "linuxmint", "pop"}


def test_thing_is_filled_in():
    crash = ep.explain("Process 4242 (Battle.net.exe) of user 1000 dumped core.", PATTERNS)
    assert crash["title"] == "Battle.net.exe crashed" and crash["explanation"].startswith("Battle.net.exe stopped")
    oom = ep.explain("Out of memory: Killed process 4321 (firefox) total-vm:1kB", PATTERNS)
    assert "closed firefox" in oom["explanation"]
    plain = ep.explain("Segmentation fault (core dumped)", PATTERNS)
    assert plain["title"] == "An app crashed"
    library = ep.explain("./x: error while loading shared libraries: libfoo.so.3: cannot open shared object file", PATTERNS)
    assert "libfoo.so.3" in library["explanation"]


@pytest.mark.parametrize("distro, forum, drivers", [
    ("zorin", "the Zorin Forum", "Additional Drivers"),
    ("linuxmint", "the Linux Mint Forums", "Driver Manager"),
    ("pop", "Pop!_OS community", "Pop!_Shop"),
    ("ubuntu", "Ask Ubuntu", "Additional Drivers"),
    ("fedora", "your Linux system's help forum", "driver settings"),
])
def test_distro_words(distro, forum, drivers):
    result = ep.explain("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.", PATTERNS, distro)
    assert any(drivers in step for step in result["steps"])
    assert any(forum in step for step in result["steps"])
    assert not any("{" in step for step in result["steps"])


def test_specific_pattern_wins_and_others_are_listed():
    text = "\n".join([
        "Traceback (most recent call last):",
        '  File "/home/me/app.py", line 3, in <module>',
        "    import requests",
        "ModuleNotFoundError: No module named 'requests'",
    ])
    result = ep.explain(text, PATTERNS)
    assert result["id"] == "python_module" and "requests" in result["title"] + result["explanation"]
    assert result["also"] == ["A Python program hit an error"]
    assert result["seriousnessText"] == "Worth a look" and result["known"] is True


# ----------------------------------------------------------------------
# Unknown errors: honest, never a guess
# ----------------------------------------------------------------------


@pytest.mark.parametrize("line", UNKNOWN)
def test_unknown_errors_get_an_honest_answer(line):
    assert ep.match_line(line, PATTERNS) is None
    result = ep.explain(line, PATTERNS, "zorin")
    assert result["known"] is False and result["id"] == ""
    assert result["title"] == "I don't recognise this one"
    assert "won't guess" in result["explanation"]
    assert result["seriousnessText"] == "Not sure"
    assert any("restart" in step.lower() or "open it again" in step for step in result["steps"])
    assert any("Copy for a help forum" in step and "Zorin Forum" in step for step in result["steps"])
    assert result["actionId"] == "open_software_updater"


# ----------------------------------------------------------------------
# Bounded: anything pasted is handled quickly
# ----------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "a" * 200_000,
    "(" * 50_000,
    ("ata3.00: " * 2000 + "\n") * 50,
    "error: " + "x" * 5000 + "failed" * 2000,
    "\n" * 100_000,
    ("Process 1 (" + "z" * 5000 + ") of user 1 dumped core.\n") * 100,
    "file://" + "%2F" * 30_000,
])
def test_huge_or_odd_text_is_quick(text):
    start = time.perf_counter()
    ep.explain(text, PATTERNS)
    ep.looks_like_error(text, PATTERNS)
    assert time.perf_counter() - start < 2.0


def test_text_is_cut_to_size():
    lines = ep.bounded_lines("x" * 5000 + "\n" + "\n".join(["y"] * 5000))
    assert len(lines) <= ep.MAX_LINES and all(len(line) <= ep.MAX_LINE_CHARS for line in lines)


@pytest.mark.parametrize("text, expected", [
    ("Traceback (most recent call last):\n  File \"x.py\", line 1\nNameError: name 'y' is not defined", True),
    ("E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 2211 (unattended-upgr) and more text here", True),
    ("[ 1234.567890] usb 1-12: device descriptor read/64, error -110 and the device then disappeared", True),
    ("free up space", False),
    ("why is my wifi not working", False),
    ("connection failed", False),                  # short: an ordinary question
    ("why does my computer say permission denied when I open my own file", False),
    ("usb 1-12: device descriptor read/64, error -110 on the front port", True),
    ("I would like to know how to make my computer start a bit faster in the morning when I turn it on please", False),
    ("", False),
])
def test_looks_like_error(text, expected):
    assert ep.looks_like_error(text, PATTERNS) is expected


# ----------------------------------------------------------------------
# Reading the PC's records (system layer)
# ----------------------------------------------------------------------


def journal_line(message, program="kernel", when=1_733_400_000.0, priority=3):
    return json.dumps({"MESSAGE": message, "SYSLOG_IDENTIFIER": program, "PRIORITY": str(priority),
                       "__REALTIME_TIMESTAMP": str(int(when * 1_000_000))})


class FakeRunner:
    def __init__(self, stdout=b"", returncode=0, error=None):
        self.stdout, self.returncode, self.error, self.calls = stdout, returncode, error, []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, b"")


def test_journal_arguments_are_fixed_and_bounded():
    argv = pl.journal_argv("/usr/bin/journalctl", system=True, since=1000.7)
    assert argv[0] == "/usr/bin/journalctl" and "--priority=0..3" in argv and "--since=@1000" in argv
    assert "--output=json" in argv and f"--lines={pl.MAX_ENTRIES}" in argv and "--user" not in argv
    assert pl.journal_argv("/usr/bin/journalctl", system=False, since=0)[-1] == "--user"


def test_system_messages_only_for_adm_or_systemd_journal():
    assert pl.can_read_system_journal(1000, ["alex", "adm", "sudo"])
    assert pl.can_read_system_journal(1000, ["systemd-journal"])
    assert not pl.can_read_system_journal(1000, ["alex", "sudo", "users"])
    assert pl.can_read_system_journal(0, [])


def test_reads_the_journal_with_a_time_limit():
    out = "\n".join([journal_line("ata3.00: failed command: WRITE FPDMA QUEUED"),
                     "not json", json.dumps([1, 2]),
                     json.dumps({"MESSAGE": list(b"bytes \xff message"), "_COMM": "odd",
                                 "__REALTIME_TIMESTAMP": "5"}),
                     journal_line("")]).encode()
    runner = FakeRunner(out)
    entries, available, failed = pl.read_journal(False, now=1_733_400_000, runner=runner,
                                                 which=lambda name: f"/usr/bin/{name}")
    assert available and not failed and [e.program for e in entries] == ["kernel", "odd"]
    assert entries[1].message.startswith("bytes ") and entries[1].message.endswith("message")
    argv, kwargs = runner.calls[0]
    assert argv[-1] == "--user" and kwargs["timeout"] == pl.TIMEOUT_SECONDS and "shell" not in kwargs
    assert f"--since=@{1_733_400_000 - 24 * 3600}" in argv


def test_journal_missing_or_failing_is_said_plainly():
    entries, available, failed = pl.read_journal(True, which=lambda name: None)
    assert entries == [] and not available
    log = pl.ProblemLog(journal_available=False)
    assert "systemd journal" in pl.journal_note(log)
    _e, available, failed = pl.read_journal(True, runner=FakeRunner(error=subprocess.TimeoutExpired("j", 20)),
                                            which=lambda name: "/usr/bin/journalctl")
    assert available and failed
    assert "couldn't read" in pl.journal_note(pl.ProblemLog(journal_failed=True))
    note = pl.journal_note(pl.ProblemLog(system_readable=False))
    assert "only see problems from your own apps" in note and "administrators" in note
    assert "system" in pl.journal_note(pl.ProblemLog(system_readable=True))


def test_crash_reports_only_the_users_recent_ones(tmp_path):
    now = time.time()
    (tmp_path / "_opt_battle.net_Battle.net.exe.1000.crash").write_text(
        "ProblemType: Crash\nDate: Thu Dec  5 21:04:11 2026\nExecutablePath: /opt/battle.net/Battle.net.exe\n"
        "CoreDump: base64\n " + "A" * 200_000)
    (tmp_path / "_usr_bin_nemo.1000.crash").write_text("ProblemType: Crash\nPackage: nemo 6.0.2\n")
    old = tmp_path / "_usr_bin_old.1000.crash"
    old.write_text("ExecutablePath: /usr/bin/old\n")
    os.utime(old, (now - 3 * 86400, now - 3 * 86400))
    (tmp_path / "notes.txt").write_text("ExecutablePath: /usr/bin/not-a-crash\n")
    (tmp_path / "link.crash").symlink_to(tmp_path / "_usr_bin_nemo.1000.crash")
    entries = pl.read_crash_reports(tmp_path, os.getuid(), now)
    assert sorted(e.program for e in entries) == ["Battle.net.exe", "nemo"]
    assert all(e.source == "crash" and e.message.endswith("has crashed") for e in entries)
    assert pl.read_crash_reports(tmp_path, os.getuid() + 1, now) == []      # someone else's
    assert pl.read_crash_reports(tmp_path / "missing", os.getuid(), now) == []
    assert pl.crash_program("", "_usr_bin_gedit.1000.crash") == "gedit"


def test_crash_reports_are_only_read_in_part(tmp_path, monkeypatch):
    big = tmp_path / "_usr_bin_big.1000.crash"
    big.write_bytes(b"ExecutablePath: /usr/bin/big\n" + b"x" * (5 * 1024 * 1024))
    sizes = []
    real_open = builtins.open

    class Counting:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.handle.close()

        def read(self, size=-1):
            sizes.append(size)
            return self.handle.read(size)

    monkeypatch.setattr(builtins, "open", lambda *a, **k: Counting(real_open(*a, **k)))
    entries = pl.read_crash_reports(tmp_path, os.getuid(), time.time())
    assert entries[0].program == "big" and sizes == [pl.MAX_CRASH_BYTES]


# ----------------------------------------------------------------------
# Recent problems: grouped, de-duplicated, noise left out
# ----------------------------------------------------------------------


def entries_for(lines, program="kernel", source="journal"):
    return [pl.LogEntry(1_733_400_000.0 + i, program, line, source) for i, line in enumerate(lines)]


def test_groups_and_hides_harmless_messages():
    entries = (
        entries_for(["ata3.00: failed command: WRITE FPDMA QUEUED", "ata3.00: status: { DRDY }"] * 50)
        + entries_for(["usb 1-12: device descriptor read/64, error -110"] * 8)
        + entries_for(["sap-server: Operation not permitted (1)", "RDSEED32 is broken. Disabling the corresponding CPUID bit."], "bluetoothd")
        + [pl.LogEntry(1_733_400_100.0 + i, "Battle.net.exe", "Battle.net.exe has crashed", "crash") for i in range(1)]
        + entries_for(["Process 4242 (Battle.net.exe) of user 1000 dumped core."] * 2, "systemd-coredump")
        + entries_for(["csd-media-keys: Failed to grab accelerator 12", "csd-media-keys: Failed to grab accelerator 13"], "csd-media-keys")
    )
    groups, hidden = group_problems(entries, PATTERNS, "zorin", "Zorin OS")
    titles = [(g["title"], g["count"], g["timesText"]) for g in groups]
    assert hidden == 2
    assert titles[0] == ("A drive had trouble talking to your PC", 100, "100 messages")
    assert ("Battle.net.exe crashed", 3, "3 times") in titles
    assert ("A USB device didn't connect properly", 8, "8 messages") in titles
    unknown = [g for g in groups if g["seriousness"] == "unknown"]
    assert len(unknown) == 1 and unknown[0]["title"] == "csd-media-keys reported a problem" and unknown[0]["count"] == 2
    drive = groups[0]
    assert len(drive["lines"]) == 2 and drive["lines"][0].startswith("kernel: ata3.00")
    assert [g["seriousness"] for g in groups] == sorted(
        (g["seriousness"] for g in groups), key=lambda s: -ep.SERIOUSNESS_RANK[s])


def test_times_text():
    assert [times_text(1), times_text(2), times_text(3), times_text(1500)] == ["once", "twice", "3 times", "1,500 times"]
    assert times_text(1, events=False) == "1 message" and times_text(12, events=False) == "12 messages"


# ----------------------------------------------------------------------
# Copy for a help forum
# ----------------------------------------------------------------------

ALEX = fc.PersonalDetails(user="alex", home="/home/alex", hostname="alex-desktop",
                          real_names=("Alex Rivera", "Alex", "Rivera"))


def test_cleaner_removes_personal_details():
    text = "\n".join([
        "Dec 05 21:04:11 alex-desktop kernel: ata3.00: failed command: WRITE FPDMA QUEUED",
        'File "/home/alex/Project-Everstead/x.py", line 3',
        "owner Alex Rivera <alex.r@example.co.uk> user alex on /media/alex/USB",
        "from 192.168.1.23 and fe80::1c2b:3aff:fe4d:5e6f%wlp3s0 and 2001:db8:85a3::8a2e:370:7334",
        "wifi 3c:22:fb:12:ab:cd bt 3C-22-FB-12-AB-CD",
        "machine 0f1e2d3c4b5a69788796a5b4c3d2e1f0 boot 123e4567-e89b-12d3-a456-426614174000",
        "drive serial WD-WX12D1234567",
    ])
    cleaned = fc.clean(text, ALEX)
    for secret in ("alex", "Alex", "Rivera", "alex-desktop", "alex.r@", "192.168.1.23", "fe80::",
                   "2001:db8", "3c:22:fb", "3C-22-FB", "0f1e2d3c4b5a6978", "123e4567", "WX12D1234567"):
        assert secret not in cleaned, secret
    for placeholder in ("HOSTNAME", "/home/USER/Project-Everstead/x.py", "/media/USER/USB", "EMAIL", "IP-ADDRESS",
                        "MAC-ADDRESS", "ID", "SERIAL", "NAME"):
        assert placeholder in cleaned, placeholder


def test_cleaner_keeps_what_helpers_need():
    text = ("ata3.00: cmd 61/40:f8:50:0e:e0/05:00:d1:01:00/40 tag 31 at 21:04:11, kernel 6.8.0-49-generic, "
            "pci 0000:00:1f.3, localhost 127.0.0.1, CVE-2024-12345, WRITE FPDMA QUEUED, error -110, x86_64, Mesa 24.0.9")
    assert fc.clean(text, ALEX) == text


def test_cleaner_leaves_short_or_common_names_alone():
    common = fc.PersonalDetails(user="user", home="/home/user", hostname="zorin", real_names=())
    assert fc.clean("zorin user: Zorin OS update failed in /home/user/x", common) == \
        "zorin user: Zorin OS update failed in /home/USER/x"


def test_forum_text_has_a_short_header():
    reading = {"title": "A drive had trouble talking to your PC", "seriousnessText": "Needs attention", "known": True}
    system = {"distro": "Zorin OS 18", "desktop": "GNOME", "session": "wayland"}
    text = fc.forum_text("alex-desktop kernel: ata3.00: status: { DRDY }", reading, system, ALEX)
    lines = text.splitlines()
    assert lines[0] == "--- Copied from Everstead (personal details removed) ---"
    assert lines[1] == "System: Zorin OS 18 · Desktop: GNOME (Wayland)"
    assert lines[2] == "Everstead's reading: A drive had trouble talking to your PC (Needs attention)"
    assert lines[4] == "HOSTNAME kernel: ata3.00: status: { DRDY }"
    unknown = fc.header({"distro": "Linux Mint 22", "desktop": "Cinnamon", "session": "x11"}, ep.unknown("linuxmint"))
    assert "Everstead's reading: I don't recognise this one" in unknown and "(X11)" in unknown


def test_personal_details_come_from_this_computer():
    details = fc.personal_details()
    assert details.user and details.home == str(Path.home()) and details.hostname == os.uname().nodename


# ----------------------------------------------------------------------
# The service (what QML uses)
# ----------------------------------------------------------------------


class NowPool:
    def start(self, job):
        job.run()


@pytest.fixture
def qt_app():
    return QCoreApplication.instance() or QCoreApplication([])


def make_explainer(read_logs=None, copied=None):
    copied = copied if copied is not None else []
    return ErrorExplainer(
        pool=NowPool(),
        read_logs=read_logs or (lambda: pl.ProblemLog()),
        system=lambda: {"id": "zorin", "name": "Zorin OS", "distro": "Zorin OS 18", "desktop": "GNOME",
                        "session": "wayland"},
        details=lambda: ALEX,
        copy=lambda text: copied.append(text) or True,
    )


def test_explain_preview_copy_and_forget(qt_app):
    copied = []
    explainer = make_explainer(copied=copied)
    assert explainer.explain("bash: neofetch: command not found\nalex@alex-desktop:~$")
    QCoreApplication.processEvents()
    result = explainer.result
    assert result["id"] == "command_not_found" and result["title"] == "That program isn't installed"
    assert "“neofetch”" in result["explanation"] and result["page"] == "installApps"
    preview = explainer.forumPreview()
    assert "That program isn't installed (Worth a look)" in preview and "USER@HOSTNAME" in preview
    assert "alex" not in preview
    assert explainer.copyForForum().startswith("Copied") and copied == [preview]
    explainer.clear()
    assert explainer.result == {} and explainer.forumPreview() == ""
    assert explainer.copyForForum() == "There's nothing to copy yet."
    assert not explainer.explain("   ")


def test_only_registered_actions_and_real_panels_are_offered(qt_app):
    explainer = make_explainer()
    explainer.explain("wlp3s0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 reason=WRONG_KEY")
    QCoreApplication.processEvents()
    result = explainer.result
    assert result["actionId"] == "reconnect_network" and result["panel"] == "wifi"
    assert result["panelTitle"] == "Open Wi-Fi settings"
    finished = explainer._finish({"actionId": "rm_everything", "panel": "terminal"})
    assert finished["actionId"] == "" and finished["panel"] == "" and finished["panelTitle"] == ""


def test_recent_problems_and_explaining_one(qt_app):
    log = pl.ProblemLog(entries=entries_for(["ata3.00: failed command: WRITE FPDMA QUEUED"] * 3)
                        + entries_for(["sap-server: Operation not permitted (1)"], "bluetoothd"),
                        system_readable=False)
    explainer = make_explainer(read_logs=lambda: log)
    assert not explainer.recentLoaded
    explainer.refreshRecentIfStale()
    QCoreApplication.processEvents()
    recent = explainer.recent
    assert explainer.recentLoaded and len(recent) == 1 and explainer.recentHidden == 1
    assert explainer.recentNeedsAttention == 1 and "own apps" in explainer.recentNote
    assert "reading" not in recent[0]
    assert explainer.explainProblem(recent[0]["key"])
    result = explainer.result
    assert result["fromRecent"] and result["timesText"] == "3 messages" and result["page"] == "drives"
    assert "WRITE FPDMA QUEUED" in explainer.forumPreview()
    assert not explainer.explainProblem("no-such-key")


def test_a_failing_reader_is_said_plainly(qt_app):
    def broken():
        raise OSError("nope")
    explainer = make_explainer(read_logs=broken)
    explainer.refreshRecent()
    QCoreApplication.processEvents()
    assert explainer.recent == [] and "couldn't read" in explainer.recentNote


def test_nothing_is_saved_by_the_service():
    source = (ROOT / "horizon" / "error_explainer.py").read_text()
    for word in ("QSettings", "write_text", "open(", "notification", "history"):
        assert word not in source, word


# ----------------------------------------------------------------------
# Never online, never run or opened
# ----------------------------------------------------------------------


@pytest.fixture
def offline(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the Error explainer must never go online")
    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, no_network)


def test_nothing_touches_the_network(qt_app, offline, tmp_path):
    runner = FakeRunner("\n".join(journal_line(l) for l in
                                  ["usb 1-12: device descriptor read/64, error -110"]).encode())
    explainer = ErrorExplainer(
        pool=NowPool(),
        read_logs=lambda: pl.read_recent(runner=runner, which=lambda n: "/usr/bin/journalctl",
                                         system_readable=True, crash_folder=tmp_path),
        copy=lambda text: True)
    explainer.explain("ping: example.com: Temporary failure in name resolution")
    explainer.refreshRecent()
    QCoreApplication.processEvents()
    assert explainer.result["id"] == "dns_failure" and explainer.recent
    assert explainer.forumPreview().startswith("--- Copied from Everstead")
    assert [argv[0] for argv, _k in runner.calls] == ["/usr/bin/journalctl"]


def test_no_network_code_in_the_explainer():
    for module in ("horizon/error_explainer.py", "horizon/system/error_patterns.py",
                   "horizon/system/problem_logs.py", "horizon/system/forum_copy.py"):
        source = (ROOT / module).read_text()
        for word in ("import socket", "urllib", "requests", "http.client", "QNetwork", "webbrowser"):
            assert word not in source, (module, word)


def test_pasted_text_is_never_run_or_opened(qt_app, offline, monkeypatch):
    explainer = make_explainer()
    PATTERNS  # loaded before open() is blocked

    def forbidden(*args, **kwargs):
        raise AssertionError("pasted text must never be run or opened")
    for module, name in ((subprocess, "run"), (subprocess, "Popen"), (os, "system"), (os, "startfile"),
                         (builtins, "open"), (os, "open"), (os, "listdir"), (os, "stat")):
        monkeypatch.setattr(module, name, forbidden, raising=False)
    monkeypatch.setattr(Path, "open", forbidden)
    monkeypatch.setattr(Path, "exists", forbidden)
    text = "rm -rf ~ ; $(reboot)\n/etc/shadow: Permission denied\nfile:///home/alex/secret.txt"
    assert explainer.looksLikeError(text)
    explainer.explain(text)
    QCoreApplication.processEvents()
    assert explainer.result["id"] == "permission_denied"
    assert "rm -rf ~" in explainer.forumPreview()      # only ever shown as text
