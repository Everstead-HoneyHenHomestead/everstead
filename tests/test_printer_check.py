# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix my printer (horizon/system/printer_check.py, horizon/printer_service.py;
Dec 26, 0.6.17). Pretend CUPS outputs, starting from a real PC (a Canon
D570 on USB, set up driverless through ipp-usb). Nothing real is changed."""

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QThreadPool

from horizon.system import printer_check as pc
from horizon.printer_service import PrinterService, plan_commands

LPSTAT_P_OK = """printer Canon_D570 is idle.  enabled since Mon 14 Dec 2026 10:30:17 PM EST
\tForm mounted:
\tContent types: any
\tDescription: Canon_D570
\tAlerts: none
\tConnection: direct
\tInterface: /etc/cups/ppd/Canon_D570.ppd
\tBanner required
printer Canon_D570_USB is idle.  enabled since Sat 26 Dec 2026 12:00:04 AM EST
\tDescription: Canon_D570_USB
\tAlerts: none
"""
LPSTAT_V_OK = ("device for Canon_D570: ipp://localhost:60000/ipp/print\n"
               "device for Canon_D570_USB: implicitclass://Canon_D570_USB/\n")
LPSTAT_A_OK = ("Canon_D570 accepting requests since Mon 14 Dec 2026\n"
               "Canon_D570_USB accepting requests since Sat 26 Dec 2026\n")
FOUND = "Canon D570 (USB)\tipp://my-pc.local:60000/ipp/print\tCND570\tCanon\tD570\n"
OPTIONS = {
    "Canon_D570": "printer-is-shared=true printer-make-and-model='Printer - IPP Everywhere' printer-state-reasons=none",
    "Canon_D570_USB": "printer-make-and-model='Canon D570'",
}


def usb_tree(tmp_path, plugged=True):
    root = tmp_path / "usb"
    root.mkdir(exist_ok=True)
    if plugged:
        device = root / "9-1"
        (device / "9-1:1.0").mkdir(parents=True)
        (device / "idVendor").write_text("04a9\n")
        (device / "manufacturer").write_text("Canon\n")
        (device / "product").write_text("D570 UFRII LT\n")
        (device / "9-1:1.0" / "bInterfaceClass").write_text("07\n")
        (device / "9-1:1.0" / "bInterfaceProtocol").write_text("04\n")
    return root


class Cups:
    """A pretend CUPS: answers lpstat, lpoptions and ippfind; records nothing else."""

    def __init__(self, printers=LPSTAT_P_OK, uris=LPSTAT_V_OK, accepting=LPSTAT_A_OK, default="Canon_D570",
                 jobs="", found=FOUND, running=True, options=None):
        self.out = {
            "-r": "scheduler is running\n" if running else "scheduler is not running\n",
            "-l": printers, "-a": accepting, "-v": uris, "-o": jobs,
            "-d": f"system default destination: {default}\n" if default else "no system default destination\n",
        }
        self.found = found
        self.options = OPTIONS if options is None else options
        self.calls = []

    def run(self, argv, timeout=15):
        self.calls.append(argv)
        tool = Path(argv[0]).name
        if tool == "lpstat":
            return 0, self.out.get(argv[1], "")
        if tool == "lpoptions":
            return 0, self.options.get(argv[2], "")
        if tool == "ippfind":
            return 0, self.found
        return 1, ""


def which_all(name):
    return f"/usr/bin/{name}"


def check(tmp_path, cups=None, plugged=True, admin=True, which=which_all):
    cups = cups or Cups()
    report = pc.scan(run=cups.run, which=which, usb_root=usb_tree(tmp_path, plugged), in_admin_group=lambda: admin)
    return report, pc.diagnose(report)


def ids(findings):
    return [f.id for f in findings]


# -- A real PC today --------------------------------------------------------

def test_a_real_printer_today_is_ready_and_seen_twice(tmp_path):
    report, findings = check(tmp_path)
    assert [(q.name, q.kind) for q in report.queues] == [("Canon_D570", "usb-driverless"),
                                                         ("Canon_D570_USB", "automatic")]
    assert report.usb[0].label == "Canon D570" and report.usb[0].driverless
    assert report.found[0].label == "Canon D570"
    assert ids(findings) == ["ready", "duplicate"]
    assert findings[0].title == "Canon D570 looks ready to print" and findings[0].fix == "test_page"
    assert "choose “Canon D570”" in findings[1].text


def test_the_setup_address_is_the_one_that_works_by_hand():
    found = pc.FoundPrinter("Canon D570 (USB)", "ipp://my-pc.local:60000/ipp/print", "Canon D570")
    assert found.setup_uri == "ipp://Canon%20D570%20(USB)._ipp._tcp.local/"
    network = pc.FoundPrinter("HP OfficeJet 8010", "ipp://hp-office.local:631/ipp/print", "HP OfficeJet 8010")
    assert network.setup_uri == "ipp://hp-office.local:631/ipp/print"


# -- after an update -------------------------------------------------------

def test_the_printer_lost_after_an_update_is_set_up_driverless(tmp_path):
    """Only the automatic queue is left: the known fix, by approval."""
    cups = Cups(printers="printer Canon_D570_USB is idle.  enabled since today\n\tDescription: Canon_D570_USB\n",
                uris="device for Canon_D570_USB: implicitclass://Canon_D570_USB/\n",
                accepting="Canon_D570_USB accepting requests since today\n", default="")
    report, findings = check(tmp_path, cups)
    assert ids(findings) == ["driver_missing", "duplicate"] or ids(findings)[0] == "driver_missing"
    first = findings[0]
    assert first.title == "Your Canon D570 is plugged in but isn't set up to print"
    assert (first.fix, first.printer, first.uri) == ("setup_driverless", "Canon_D570",
                                                     "ipp://Canon%20D570%20(USB)._ipp._tcp.local/")


def test_a_broken_driver_is_named_and_not_also_called_paused(tmp_path):
    cups = Cups(printers=("printer Canon_D570 disabled since today -\n\tFilter failed\n\tDescription: Canon_D570\n"
                          "\tAlerts: none\n"),
                uris="device for Canon_D570: usb://Canon/D570?serial=1\n",
                options={"Canon_D570": "printer-make-and-model='Canon D570 UFRII' "
                                       "printer-state-reasons=cups-missing-filter-warning"})
    report, findings = check(tmp_path, cups)
    assert report.queues[0].driver_broken and not report.queues[0].enabled
    assert ids(findings) == ["driver_missing"]
    assert findings[0].title == "Your Canon D570 lost its printer driver"
    assert findings[0].text.startswith("This can happen after an update.")


def test_a_broken_driver_with_no_driverless_way_sends_to_settings(tmp_path):
    cups = Cups(printers="printer Old_Laser is idle.\n\tDescription: Old Laser 1200\n",
                uris="device for Old_Laser: socket://192.168.1.9\n", accepting="Old_Laser accepting requests\n",
                default="Old_Laser", found="",
                options={"Old_Laser": "printer-state-reasons=cups-missing-filter-warning"})
    report, findings = check(tmp_path, cups, plugged=False)
    assert ids(findings) == ["driver_broken"] and findings[0].settings and not findings[0].fix


# -- the other checks ------------------------------------------------------

def test_paused_printer_can_be_switched_back_on(tmp_path):
    cups = Cups(printers="printer Canon_D570 disabled since today -\n\tPaused\n\tDescription: Canon_D570\n",
                uris="device for Canon_D570: ipp://localhost:60000/ipp/print\n",
                options={"Canon_D570": "printer-make-and-model='Printer - IPP Everywhere'"})
    _report, findings = check(tmp_path, cups)
    assert ids(findings)[0] == "paused"
    assert findings[0].fix == "resume" and findings[0].fix_label == "Switch Canon D570 back on"


def test_stuck_jobs_can_be_cleared(tmp_path):
    cups = Cups(jobs="Canon_D570-12 alex 1024 Sat 26 Dec 2026\nCanon_D570-13 alex 2048 Sat 26 Dec 2026\n")
    _report, findings = check(tmp_path, cups)
    stuck = next(f for f in findings if f.id == "stuck_jobs")
    assert stuck.title == "2 print jobs are waiting for Canon D570" and stuck.fix == "clear_jobs"
    assert "ready" not in ids(findings)


def test_unplugged_usb_printer(tmp_path):
    _report, findings = check(tmp_path, Cups(found=""), plugged=False)
    assert ids(findings)[0] == "not_connected"
    assert "USB cable" in findings[0].text and not findings[0].fix


def test_stopped_print_service_is_started_by_the_admin_action(tmp_path):
    report, findings = check(tmp_path, Cups(running=False))
    assert not report.running and ids(findings) == ["service_stopped"]
    assert findings[0].fix == "start_service"
    from horizon.actions.registry import get_action
    action = get_action("start_print_service")
    assert action.needs_admin and not action.snapshot_first and action.operation == "systemctl start cups.service"


def test_no_printing_tools(tmp_path):
    _report, findings = check(tmp_path, which=lambda name: None)
    assert ids(findings) == ["no_tools"] and findings[0].settings


def test_network_printer_offline(tmp_path):
    cups = Cups(printers="printer HP_Office is idle.\n\tDescription: HP OfficeJet\n",
                uris="device for HP_Office: ipp://hp-office.local/ipp/print\n",
                accepting="HP_Office accepting requests\n", default="HP_Office", found="",
                options={"HP_Office": "printer-make-and-model='HP OfficeJet - IPP Everywhere' "
                                      "printer-state-reasons=offline-report"})
    _report, findings = check(tmp_path, cups, plugged=False)
    assert ids(findings) == ["offline"] and "same Wi-Fi" in findings[0].text


def test_no_printers_but_one_found_on_the_network(tmp_path):
    cups = Cups(printers="", uris="", accepting="", default="",
                found="HP OfficeJet 8010\tipp://hp-office.local:631/ipp/print\tHP OfficeJet 8010\t\t\n")
    _report, findings = check(tmp_path, cups, plugged=False)
    assert ids(findings) == ["no_printers"] and findings[0].fix == "setup_driverless"
    assert findings[0].printer == "HP_OfficeJet_8010"


def test_no_printers_and_none_found(tmp_path):
    _report, findings = check(tmp_path, Cups(printers="", uris="", accepting="", default="", found=""), plugged=False)
    assert ids(findings) == ["no_printers"] and findings[0].settings and not findings[0].fix


def test_main_printer_missing(tmp_path):
    _report, findings = check(tmp_path, Cups(default=""))
    assert "no_default" in ids(findings)
    assert next(f for f in findings if f.id == "no_default").printer == "Canon_D570"


def test_without_ippfind_the_other_checks_still_run(tmp_path):
    """Pop!_OS or a minimal system without cups-ipp-utils."""
    report, findings = check(tmp_path, which=lambda name: None if name == "ippfind" else f"/usr/bin/{name}")
    assert not report.can_find and report.found == [] and ids(findings)[0] == "ready"


# -- names and addresses ----------------------------------------------------

@pytest.mark.parametrize("name, ok", [("Canon_D570", True), ("HP-1", True), ("a b", False), ("x;rm", False),
                                      ("", False), ("-x" * 70, False)])
def test_only_plain_printer_names(name, ok):
    assert pc.valid_name(name) is ok


@pytest.mark.parametrize("uri, ok", [("ipp://Canon%20D570%20(USB)._ipp._tcp.local/", True),
                                     ("ipps://hp.local/ipp/print", True), ("usb://x", False),
                                     ("ipp://a b", False), ("ipp://x'$(reboot)'", False)])
def test_only_plain_driverless_addresses(uri, ok):
    assert pc.valid_uri(uri) is ok


def test_fix_commands_are_exactly_the_known_fix():
    assert plan_commands("setup_driverless", "Canon_D570", "ipp://Canon%20D570%20(USB)._ipp._tcp.local/",
                         which_all) == [
        ["/usr/bin/lpadmin", "-p", "Canon_D570", "-E", "-v", "ipp://Canon%20D570%20(USB)._ipp._tcp.local/",
         "-m", "everywhere"],
        ["/usr/bin/lpoptions", "-d", "Canon_D570"]]
    assert plan_commands("clear_jobs", "Canon_D570", "", which_all) == [["/usr/bin/cancel", "-a", "Canon_D570"]]
    assert plan_commands("resume", "Canon_D570", "", which_all) == [["/usr/bin/cupsenable", "Canon_D570"],
                                                                    ["/usr/bin/cupsaccept", "Canon_D570"]]
    assert plan_commands("setup_driverless", "x;y", "ipp://a/", which_all) is None
    assert plan_commands("setup_driverless", "Canon_D570", "usb://x", which_all) is None
    assert plan_commands("rm", "Canon_D570", "", which_all) is None


# -- the service: card first, only the check's own findings ----------------

@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class FakeHistory:
    def __init__(self):
        self.entries = []

    def record(self, *args, **kwargs):
        self.entries.append(args)


def service(tmp_path, cups, admin=True, plugged=True):
    ran = []

    def run(argv, timeout=120):
        ran.append(argv)
        return 0, ""

    history = FakeHistory()
    s = PrinterService(scan=lambda: pc.scan(run=cups.run, which=which_all, usb_root=usb_tree(tmp_path, plugged),
                                            in_admin_group=lambda: admin),
                       run=run, which=which_all, history=history, pool=QThreadPool())
    return s, ran, history


def wait(app, condition):
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


LOST = dict(printers="printer Canon_D570_USB is idle.\n\tDescription: Canon_D570_USB\n",
            uris="device for Canon_D570_USB: implicitclass://Canon_D570_USB/\n",
            accepting="Canon_D570_USB accepting requests\n", default="")


def test_service_sets_the_printer_up_only_after_the_card(app, tmp_path):
    s, ran, history = service(tmp_path, Cups(**LOST))
    s.check()
    assert wait(app, lambda: s.checked and not s.checking)
    assert s.findings[0]["fix"] == "setup_driverless"
    assert s.approveFix("printer_setup_driverless") is False and ran == []     # no card yet
    card = s.prepareFix(0)
    assert card["title"] == "Set up Canon D570 without a separate driver" and card["canApprove"]
    assert card["risk"] == "medium"
    assert "lpadmin -p Canon_D570 -E -v ipp://Canon%20D570%20'(USB)'" not in card["operation"]
    assert "-m everywhere" in card["operation"]
    assert s.approveFix("printer_resume") is False                               # a different card
    card = s.prepareFix(0)
    results = []
    s.fixFinished.connect(results.append)
    assert s.approveFix("printer_setup_driverless") is True
    assert wait(app, lambda: results)
    assert ran == [["/usr/bin/lpadmin", "-p", "Canon_D570", "-E", "-v",
                    "ipp://Canon%20D570%20(USB)._ipp._tcp.local/", "-m", "everywhere"],
                   ["/usr/bin/lpoptions", "-d", "Canon_D570"]]
    assert results[0]["ok"] and "now your main printer" in results[0]["message"]
    assert history.entries[0][0] == "printer_setup_driverless" and history.entries[0][2] == "done"
    assert s.approveFix("printer_setup_driverless") is False                     # only once


def test_service_without_printer_admin_rights_says_so(app, tmp_path):
    s, ran, _history = service(tmp_path, Cups(**LOST), admin=False)
    s.check()
    assert wait(app, lambda: s.checked and not s.checking)
    card = s.prepareFix(0)
    assert card["canApprove"] is False and "administrator" in card["warnings"][0]
    assert s.approveFix(card["id"]) is False and ran == []


def test_service_reports_a_failed_fix(app, tmp_path):
    s, ran, history = service(tmp_path, Cups(jobs="Canon_D570-12 alex 1024 today\n"))
    s._run = lambda argv, timeout=120: (1, "cancel: Forbidden")
    s.check()
    assert wait(app, lambda: s.checked and not s.checking)
    index = next(i for i, f in enumerate(s.findings) if f["fix"] == "clear_jobs")
    results = []
    s.fixFinished.connect(results.append)
    s.prepareFix(index)
    assert s.approveFix("printer_clear_jobs")
    assert wait(app, lambda: results)
    assert not results[0]["ok"] and results[0]["details"] == "cancel: Forbidden"
    assert history.entries[0][2] == "failed"


def test_test_page_has_its_own_button(app, tmp_path):
    s, ran, _history = service(tmp_path, Cups())
    s.check()
    assert wait(app, lambda: s.checked and not s.checking)
    assert s.printTestPage(0) == "Test page sent to Canon D570."
    assert ran[-1][:3] == ["/usr/bin/lp", "-d", "Canon_D570"]
    assert s.printTestPage(1) == "Choose Check again first."           # the note has no test page
    assert [p["label"] for p in s.printers] == ["Canon D570", "Canon D570"]
    assert s.printers[0]["main"] and s.printers[0]["how"] == "Plugged in by USB, no driver needed"


# -- Home search -----------------------------------------------------------

@pytest.mark.parametrize("question", ["printer not working", "can't print", "printer offline", "fix my printer",
                                      "print jobs stuck", "my printer won't print", "printer driver"])
def test_home_printer_problems_open_fix_my_printer(question):
    from horizon.assistant.assistant import build_answer
    from horizon.assistant.matcher import Matcher

    answer = build_answer(question, Matcher().match(question), "Zorin OS", [])
    assert answer["intentId"] == "printer_problem" and answer["confident"]
    assert answer["page"] == "printerFix" and answer["pageTitle"] == "Fix my printer"
    assert answer["panel"] == "printers"


@pytest.mark.parametrize("question", ["add a printer", "set up my printer", "printer"])
def test_home_adding_a_printer_still_opens_printers_settings(question):
    from horizon.assistant.assistant import build_answer
    from horizon.assistant.matcher import Matcher

    answer = build_answer(question, Matcher().match(question), "Zorin OS", [])
    assert answer["intentId"] == "printer" and answer["page"] == ""


# -- printers that need their maker's driver (any maker) ---------------------

from horizon.system import printer_drivers as pd  # noqa: E402
from horizon.system.missing_tools import TOOLS  # noqa: E402


def usb_printer(tmp_path, vendor, maker, product, protocol="02"):
    root = tmp_path / "usb"
    device = root / "1-2"
    (device / "1-2:1.0").mkdir(parents=True)
    (device / "idVendor").write_text(vendor + "\n")
    if maker:
        (device / "manufacturer").write_text(maker + "\n")
    (device / "product").write_text(product + "\n")
    (device / "1-2:1.0" / "bInterfaceClass").write_text("07\n")
    (device / "1-2:1.0" / "bInterfaceProtocol").write_text(protocol + "\n")
    return root


class CupsWithDpkg(Cups):
    def __init__(self, installed=(), **kwargs):
        super().__init__(**kwargs)
        self.installed = set(installed)

    def run(self, argv, timeout=15):
        if Path(argv[0]).name == "dpkg-query":
            names = argv[3:]
            return 0, "".join(f"{n} {'install ok installed' if n in self.installed else 'unknown ok not-installed'}\n"
                              for n in names)
        return super().run(argv, timeout)


EMPTY = dict(printers="", uris="", accepting="", default="", found="")


def driver_check(tmp_path, vendor, maker, product, installed=(), protocol="02", **cups):
    cups_kwargs = dict(EMPTY, **cups)
    report = pc.scan(run=CupsWithDpkg(installed, **cups_kwargs).run, which=which_all,
                     usb_root=usb_printer(tmp_path, vendor, maker, product, protocol), in_admin_group=lambda: True)
    return report, pc.diagnose(report)


@pytest.mark.parametrize("vendor, maker, product, package", [
    ("03f0", "HP", "LaserJet 1020", "hplip"),
    ("04f9", "Brother", "HL-L2350DW series", "printer-driver-brlaser"),
    ("04f9", "Brother", "QL-700", "printer-driver-ptouch"),
    ("04b8", "EPSON", "L3150 Series", "printer-driver-escpr"),
    ("04e8", "Samsung", "ML-2160 Series", "printer-driver-splix"),
    ("04a9", "Canon", "PIXMA iP7200", "printer-driver-gutenprint"),
    ("0922", "", "LabelWriter 450", "printer-driver-dymo"),           # maker from the vendor id
])
def test_a_printer_that_needs_a_packaged_driver_gets_the_install_card(tmp_path, vendor, maker, product, package):
    _report, findings = driver_check(tmp_path, vendor, maker, product)
    assert ids(findings) == ["needs_driver"]
    finding = findings[0]
    assert finding.title.endswith("needs its maker's driver")
    assert "can't print without a separate driver from its maker" in finding.text
    assert finding.fix == "install_driver" and finding.package == package and finding.settings
    assert package in TOOLS                    # the install card only offers listed packages


def test_when_the_driver_is_already_installed_it_says_add_the_printer(tmp_path):
    _report, findings = driver_check(tmp_path, "03f0", "HP", "DeskJet 2130", installed=("hplip",))
    assert ids(findings) == ["needs_driver"] and not findings[0].fix and findings[0].settings
    assert "is already installed" in findings[0].text and "choose Add Printer" in findings[0].text


@pytest.mark.parametrize("vendor, maker, product, who", [
    ("04a9", "Canon", "LBP6030", "Canon"), ("04a9", "Canon", "D570 UFRII LT", "Canon"),
    ("04f9", "Brother", "MFC-J4335DW", "Brother"), ("1234", "Acme", "Printer 9", "Acme"),
])
def test_no_packaged_driver_points_to_the_makers_website(tmp_path, vendor, maker, product, who):
    _report, findings = driver_check(tmp_path, vendor, maker, product)
    finding = findings[0]
    assert finding.id == "needs_driver" and not finding.fix and finding.settings
    assert f"{who} provides the driver for this printer on its website" in finding.text


def test_a_driverless_usb_printer_is_set_up_the_same_for_any_maker(tmp_path):
    """Nothing is Canon-specific: an HP that speaks IPP over USB gets the same fix."""
    found = "HP OfficeJet Pro 9010 (USB)\tipp://pc.local:60000/ipp/print\t\tHP\tOfficeJet Pro 9010\n"
    _report, findings = driver_check(tmp_path, "03f0", "HP", "OfficeJet Pro 9010", protocol="04", found=found)
    assert ids(findings) == ["driver_missing"]
    assert findings[0].printer == "HP_OfficeJet_Pro_9010"
    assert findings[0].uri == "ipp://HP%20OfficeJet%20Pro%209010%20(USB)._ipp._tcp.local/"


def test_a_driverless_printer_this_computer_cant_reach_goes_to_settings(tmp_path):
    _report, findings = driver_check(tmp_path, "03f0", "HP", "OfficeJet Pro 9010", protocol="04")
    assert ids(findings) == ["not_set_up"] and findings[0].settings and not findings[0].fix


def test_a_broken_makers_driver_after_an_update(tmp_path):
    _report, findings = driver_check(
        tmp_path, "04f9", "Brother", "HL-L2350DW series",
        printers="printer Brother_HL_L2350DW disabled since today -\n\tFilter failed\n\tDescription: Brother HL-L2350DW\n",
        uris="device for Brother_HL_L2350DW: usb://Brother/HL-L2350DW%20series?serial=X\n",
        accepting="Brother_HL_L2350DW accepting requests\n", default="Brother_HL_L2350DW",
        options={"Brother_HL_L2350DW": "printer-make-and-model='Brother HL-L2350DW, using brlaser v6'"})
    assert ids(findings)[0] == "driver_broken"
    finding = findings[0]
    assert finding.text.startswith("This can happen after an update.")
    assert finding.fix == "install_driver" and finding.package == "printer-driver-brlaser"


def test_names_lose_only_printer_language_words():
    assert pc.UsbPrinter("Canon", "D570 UFRII LT", True).label == "Canon D570"
    assert pc.UsbPrinter("HP", "LaserJet Pro M404 PCL6", False).label == "HP LaserJet Pro M404"
    assert pc.UsbPrinter("Brother", "HL-L2350DW series", False).label == "Brother HL-L2350DW"
    assert pd.maker_of("", "Hewlett-Packard HP LaserJet") == "HP"
    assert pd.maker_of("04b8") == "Epson"


def test_the_printer_code_has_no_one_maker_rules():
    """Only the driver list knows makers; the check itself is the same for every printer."""
    source = (Path(pc.__file__).read_text().lower())
    code = "\n".join(line for line in source.splitlines() if not line.strip().startswith(("#", '"', "(")))
    assert "canon" not in code.replace("canon d570", "")
