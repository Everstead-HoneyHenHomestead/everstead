# SPDX-License-Identifier: GPL-3.0-or-later
"""Health → "Don't remind me about this" (0.6.49): a dismissal is tied to what was
dismissed, not only to the wording, so a new problem never hides behind an old one."""

from horizon.health import checks
from horizon.health.checks import FailedUnit
from horizon.health.dismissals import GB, Dismissals, can_dismiss
from horizon.health.models import CheckResult, Status


def entry(result: CheckResult) -> dict:
    return result.to_dict()


def dismissed(tmp_path, first: CheckResult, later: CheckResult) -> bool:
    store = Dismissals(tmp_path / "d.json")
    assert store.dismiss(entry(first))
    return store.still_dismissed(entry(later))


def services(*units):
    return checks.assess_services([FailedUnit(u, u.split(".")[0]) for u in units], [])


def test_a_different_service_failing_brings_it_back(tmp_path):
    # Same words ("1 background service has stopped working"), different service.
    assert services("cups.service").summary == services("bluetooth.service").summary
    assert not dismissed(tmp_path, services("cups.service"), services("bluetooth.service"))


def test_one_to_three_services_brings_it_back(tmp_path):
    assert not dismissed(tmp_path, services("cups.service"), services("cups.service", "a.service", "b.service"))


def test_the_same_service_or_fewer_stays_dismissed(tmp_path):
    assert dismissed(tmp_path, services("cups.service"), services("cups.service"))
    store = Dismissals(tmp_path / "e.json")
    store.dismiss(entry(services("cups.service", "a.service")))
    assert store.still_dismissed(entry(services("cups.service", "a.service")))


SNAP_LIST = "Name Version Rev Tracking Publisher Notes\n{name} 1 {rev} latest/stable x broken\n"


def damaged(name, rev="10"):
    return checks.assess_services([], [], checks.parse_snap_list(SNAP_LIST.format(name=name, rev=rev)))


def test_a_different_damaged_snap_brings_it_back(tmp_path):
    assert damaged("firefox").facts == {"items": ["snap:firefox"]}
    assert dismissed(tmp_path, damaged("firefox"), damaged("firefox", rev="11"))


def test_a_different_damaged_snap_with_the_same_words(tmp_path):
    assert not dismissed(tmp_path, damaged("firefox"), damaged("thunderbird"))


def disk(free_gb, total_gb=500, mount="/"):
    return checks.assess_disk([checks.DriveSpace("main drive", mount, int(total_gb * GB), int(free_gb * GB), True)])


def test_disk_space_dropping_clearly_brings_it_back(tmp_path):
    first = disk(40)                          # 92% full: needs a look
    assert first.status is Status.ATTENTION
    assert not dismissed(tmp_path, first, disk(30))          # 10 GB less, same status
    store = Dismissals(tmp_path / "e.json")
    store.dismiss(entry(first))
    assert store.still_dismissed(entry(disk(39.99)))         # a few MB: stays dismissed
    assert store.still_dismissed(entry(disk(39.2)))          # under 1 GB less: stays
    assert store.still_dismissed(entry(disk(45)))            # more space: stays


def test_small_drives_need_a_tenth_less(tmp_path):
    first = disk(4, total_gb=40)              # 90% full
    store = Dismissals(tmp_path / "d.json")
    store.dismiss(entry(first))
    assert store.still_dismissed(entry(disk(3.7, total_gb=40)))   # 0.3 GB less: stays
    assert not store.still_dismissed(entry(disk(2.9, total_gb=40)))


def updates(count, security):
    return checks.assess_updates((count, security), False, None)


def test_security_updates_are_never_hidden(tmp_path):
    plain = updates(4, 0)
    assert can_dismiss(entry(plain))
    assert not can_dismiss(entry(updates(4, 1)))             # no "Don't remind me" button
    assert not dismissed(tmp_path, plain, updates(5, 1))     # a security update arrives: back
    store = Dismissals(tmp_path / "e.json")
    store.dismiss(entry(plain))
    assert store.still_dismissed(entry(updates(9, 0)))       # only more ordinary updates: stays


def test_a_new_busy_app_brings_it_back(tmp_path):
    def busy(*apps):
        return CheckResult("busy_apps", "Busy", Status.ATTENTION, "An app is busy.", facts={"items": list(apps)})
    assert dismissed(tmp_path, busy("Firefox"), busy("Firefox"))
    store = Dismissals(tmp_path / "e.json")
    store.dismiss(entry(busy("Firefox")))
    assert not store.still_dismissed(entry(busy("Firefox", "Steam")))


def test_a_temperature_changing_a_little_stays_dismissed(tmp_path):
    def warm(celsius):
        return CheckResult("temperatures", "Temperatures", Status.ATTENTION, f"Your processor is warm ({celsius}°C).")
    assert dismissed(tmp_path, warm(81), warm(83))


def test_a_failing_drive_is_never_dismissed():
    failing = CheckResult("drive_health:sda", "Drive health", Status.PROBLEM, "This drive may fail soon.")
    assert not can_dismiss(entry(failing))
