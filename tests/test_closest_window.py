"""Plain-language search in the real window with the real model (0.6.26;
tests/closest_driver.py). Skipped if the model files aren't on this PC."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from horizon.assistant import closest as cl
from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    manifest = cl.load_manifest()
    if not all((cl.model_folder(manifest) / f["name"]).is_file() for f in manifest["files"].values()):
        pytest.skip("the plain-language model isn't on this PC (packaging/fetch-closest-model.sh)")
    folder = tmp_path_factory.mktemp("closest") / "settings"
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "closest_driver.py"), str(folder)],
                            cwd=ROOT, env=page_env(tmp_path_factory, HORIZON_CLOSEST_MODEL_DIR=str(cl.model_folder(manifest))), capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report["steps"]


def test_model_loads(run):
    assert run["status"] == "Plain-language search is on. It runs on this PC only."


def test_sure_answer(run):
    assert run["sure"] == {"intent": "drive_health", "confident": True}


def test_closest_matches_and_clicking_one(run):
    close = run["close"]
    assert close["intent"] == "closest_matches"
    assert close["answer"] == "I'm not completely sure what you mean. Is it one of these?"
    assert 2 <= len(close["labels"]) <= 3 and all(close["buttons"])
    assert run["clicked"]["intent"] == "check_problems"


def test_not_understood_list(run):
    assert run["not_sure"] == {"confident": False}
    assert run["list"] == {"computer weird": True, "clicked": True, "flibbertigibbet": True,
                           "understood kept": False}


def test_about_credits_the_model(run):
    about = run["about"]
    assert "all-MiniLM-L6-v2, by the sentence-transformers project" in about["credit"]
    assert "Apache License 2.0" in about["credit"] and "THIRD_PARTY_NOTICES" in about["credit"]
    assert about["status"].startswith("Plain-language search is on")
    assert about["switch"] is True


def test_windows_look_offers_zorin_appearance_or_settings_never_both(run):
    look = run["windows_look"]
    assert look["intent"] == "windows_like"
    assert look["zorin_appearance"] == look["installed"]
    assert look["settings"] != look["installed"]


def test_close_an_app_card_in_the_window(run):
    assert run["close_list"]["intent"] == "close_app"
    assert run["close_list"]["lead"] in ("These apps are running now. Which one do you want to close?",
                                         "Everstead didn't find any of your apps running.")
    assert run["close_self"].startswith("Everstead can't close itself") and run["close_self_cancel"]
    assert run["close_unknown"].startswith("Everstead couldn't find an app called “flibbertyapp” running.")


def test_usb_and_disc_cards_in_the_window(run):
    """0.6.33: the drive card shows this PC's real drives (none plugged in, or a list)."""
    usb, disc = run["usb_where"], run["disc"]
    assert usb["intent"] == "usb_where" and usb["card"]
    assert usb["rows"] or usb["lead"].startswith("Everstead doesn't see any USB drive"), usb
    assert disc["intent"] == "disc_drive" and disc["card"]
    assert disc["rows"] or disc["lead"].startswith("Everstead doesn't see a CD or DVD drive"), disc


def test_close_everstead_after_another_topic_shows_the_message(run):
    """0.6.48 retest: "close Everstead" right after another answer showed the list of
    running apps, because the panel read its "close an app?" flag before it updated."""
    step = run["close_self_after_other"]
    assert step["message"].startswith("Everstead can't close itself") and "Quit Everstead" in step["message"]
    assert step["list"] is False
