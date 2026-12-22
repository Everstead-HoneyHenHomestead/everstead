# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for turning Qt screen records into Devices page cards."""

from horizon.device_discovery import describe_displays, screen_records


def test_primary_display_with_maker_and_model():
    devices = describe_displays([{
        "connector": "DP-1", "manufacturer": "Dell", "model": "U2720Q",
        "width": 3840, "height": 2160, "refresh_rate": 59.95, "primary": True,
    }])
    assert devices == [{
        "name": "Dell U2720Q",
        "description": "Connected display · 3840x2160 · 60 Hz",
        "status": "Primary display",
        "kind": "display",
    }]


def test_model_already_contains_maker_is_not_repeated():
    device = describe_displays([{"manufacturer": "LG", "model": "LG ULTRAGEAR"}])[0]
    assert device["name"] == "LG ULTRAGEAR"


def test_maker_codes_become_brand_names():
    devices = describe_displays([
        {"manufacturer": "SAM", "model": "LS32FG51x"},
        {"manufacturer": "ACR", "model": "ACER KA220HQ"},
        {"manufacturer": "XYZ", "model": "Mystery 1"},
    ])
    assert [d["name"] for d in devices] == [
        "Samsung LS32FG51x", "ACER KA220HQ", "XYZ Mystery 1",
    ]


def test_falls_back_to_connector_then_generic_name():
    devices = describe_displays([
        {"connector": "eDP-1", "manufacturer": "", "model": ""},
        {},
    ])
    assert [d["name"] for d in devices] == ["eDP-1", "Display"]
    assert devices[1]["description"] == "Connected display"
    assert devices[1]["status"] == "Connected"


def test_no_screens():
    assert describe_displays([]) == []


def test_screen_records_without_an_app_is_empty():
    # No QGuiApplication exists in the test run.
    assert screen_records() == []
