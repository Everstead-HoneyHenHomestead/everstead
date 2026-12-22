# SPDX-License-Identifier: GPL-3.0-or-later
"""The eight Home tiles in the real window (off-screen, tests/home_tiles_driver.py):
only as big as their words need plus padding, all the same size, centred in the
free space, with the icon and text sizes unchanged (Dec 21, 0.6.3)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.page_env import page_env

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    env = page_env(tmp_path_factory)
    settings = tmp_path_factory.mktemp("settings")
    result = subprocess.run([sys.executable, str(ROOT / "tests" / "home_tiles_driver.py"), str(settings)],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines, result.stderr[-2000:]
    report = json.loads(lines[-1])
    assert report["errors"] == []
    return report


@pytest.fixture(scope="module")
def sizes(report):
    return report["sizes"]


def test_eight_tiles_same_size_with_unchanged_text(sizes):
    for name, size in sizes.items():
        tiles = size["tiles"]
        assert len(tiles) == 8, name
        assert {(t["tile"]["w"], t["tile"]["h"]) for t in tiles} == {(tiles[0]["tile"]["w"], tiles[0]["tile"]["h"])}
        assert all(t["fonts"] == [30, 19, 13] for t in tiles), name


def test_tiles_fit_their_words_with_comfortable_padding(sizes):
    for name in ("1280x800", "1920x1080"):
        tiles = sizes[name]["tiles"]
        widest = max(max(t["label_widths"]) for t in tiles)
        tallest = max(t["content"]["h"] for t in tiles)
        for t in tiles:
            assert t["tile"]["w"] == pytest.approx(widest + 48, abs=1), name
            assert t["tile"]["h"] == pytest.approx(tallest + 40, abs=1), name
        # No more empty space than that: the old tiles were about 280 x 158 here.
        assert tiles[0]["tile"]["h"] < 140 and tiles[0]["tile"]["w"] < 265


def test_words_stay_inside_their_tile_at_every_size(sizes):
    for name, size in sizes.items():
        for t in size["tiles"]:
            tile, content = t["tile"], t["content"]
            assert content["x"] - tile["x"] >= 12 - 0.5, name
            assert tile["x"] + tile["w"] - (content["x"] + content["w"]) >= 12 - 0.5, name
            assert content["y"] - tile["y"] >= 14 - 0.5, name
            assert tile["y"] + tile["h"] - (content["y"] + content["h"]) >= 14 - 0.5, name


def test_grid_centred_so_the_scenery_shows(sizes):
    for name in ("1280x800", "1920x1080"):
        grid, area = sizes[name]["grid"], sizes[name]["area"]
        left = grid["x"] - area["x"]
        right = area["x"] + area["w"] - (grid["x"] + grid["w"])
        assert left == pytest.approx(right, abs=1) and left > 40, name


def test_smallest_window_keeps_both_rows_on_screen(sizes):
    size = sizes["900x650"]
    assert size["grid"]["y"] + size["grid"]["h"] <= size["window"]["h"]


# "Show off my wallpaper" (Dec 21, 0.6.3) -----------------------------

@pytest.fixture(scope="module")
def fade(report):
    return report["fade"]


def test_tiles_fade_slowly_after_a_quiet_spell(fade):
    assert fade["off"] == 1
    assert fade["idle"] is True
    assert 0.15 < fade["mid_fade"] < 1          # a gentle fade, not a jump
    assert fade["faded"] == pytest.approx(0.15, abs=0.01)


def test_search_bar_thermometer_and_notifications_stay(fade):
    assert fade["header_faded"] == {"search": 1, "notifications": 1, "thermometer": 1}


def test_a_mouse_move_brings_the_tiles_back_at_once(fade):
    assert fade["after_move"] == 1 and fade["idle_after_move"] is False


def test_reduced_motion_fades_without_animation_and_off_restores(fade):
    assert fade["reduced_at_once"] == pytest.approx(0.15, abs=0.01)
    assert fade["after_off"] == 1


@pytest.mark.parametrize("key", ["resting", "resting_reduced"])
def test_fades_with_the_cursor_resting_still_over_the_window(fade, key):
    """the 0.6.4 retest: hover events and redraws under a still cursor aren't input."""
    resting = fade[key]
    assert resting["idle"] is True
    assert resting["opacity"] == pytest.approx(0.15, abs=0.01)
    assert resting["after_real_move"] == 1


# Suggestion chips (Dec 21, 0.6.6) ---------------------------------------

CHIPS = ["Why is my PC slow?", "Free up space", "Check for problems", "Make a restore point", "Explain an error"]


@pytest.mark.parametrize("name", ["1280x800", "1920x1080", "900x650"])
def test_all_five_chips_on_one_centred_line(sizes, name):
    size = sizes[name]
    chips = size["chips"]
    assert [chip["text"] for chip in chips] == CHIPS
    assert len({chip["box"]["y"] for chip in chips}) == 1, name          # one line
    assert all(chip["font"] == 14 for chip in chips)                     # text size unchanged
    area = size["chip_area"]
    left = chips[0]["box"]["x"] - area["x"]
    right = area["x"] + area["w"] - (chips[-1]["box"]["x"] + chips[-1]["box"]["w"])
    assert left == pytest.approx(right, abs=1.5), name                   # centred
    # The line may be wider than the search bar (it is at today's chip sizes).
    line = chips[-1]["box"]["x"] + chips[-1]["box"]["w"] - chips[0]["box"]["x"]
    assert line > size["search_bar"]["w"] or name == "900x650"


def test_chips_fade_with_the_tiles(fade):
    """Dec 21: the suggestion chips fade with the tiles; the search bar stays."""
    assert fade["chips_follow"] and all(fade["chips_follow"])
    assert fade["header_faded"]["search"] == 1


# The title block (Dec 21, 0.6.6) -------------------------------------------

def test_title_block_has_no_box_and_fits(sizes):
    for name, size in sizes.items():
        title, text = size["title"], size["title_text"]
        assert text["boxed"] is False, name                 # the grey box is gone
        assert text["w"] > 200 and text["h"] >= 40 + 14, name
        assert title["x"] >= 0 and title["y"] >= 0, name
        # The logo, title and tagline sit left of the search bar's area, above the chips.
        assert title["y"] + title["h"] <= size["chip_area"]["y"], name


def test_title_fades_with_the_tiles(fade):
    assert fade["title_follows"] and all(fade["title_follows"])


def test_title_drawn_in_light_and_dark(report):
    assert report["title_closeups"] == ["light", "dark"]


# The greeting (Dec 21, 0.6.7) ----------------------------------------------

def test_welcome_pill_is_gone(sizes):
    assert not any(size["footer_pill"] for size in sizes.values())


@pytest.mark.parametrize("name", ["1280x800", "1920x1080", "900x650"])
def test_greeting_centred_above_the_search_bar(sizes, name):
    size = sizes[name]
    hello, bar = size["greeting"], size["search_bar"]
    assert size["greeting_text"] == ["Good evening, Sam", "Your computer, made simpler."]
    assert hello["y"] + hello["h"] <= bar["y"] + 1, name                     # above it
    centre = hello["x"] + hello["w"] / 2
    assert centre == pytest.approx(bar["x"] + bar["w"] / 2, abs=1.5), name  # centred on it
    assert hello["y"] >= size["title"]["y"], name


def test_greeting_fades_with_the_tiles(fade):
    assert fade["greeting_follows"] and all(fade["greeting_follows"])


# One centred group (Dec 22, 0.6.8): greeting → search → chips → tiles ---------

def group_edges(size):
    """From the greeting's top to the tiles' bottom, in the window."""
    return size["greeting"]["y"], size["grid"]["y"] + size["grid"]["h"]


@pytest.mark.parametrize("name", ["1280x800", "1920x1080"])
def test_the_whole_group_is_centred_up_and_down(sizes, name):
    size = sizes[name]
    top, bottom = group_edges(size)
    assert top == pytest.approx(size["window"]["h"] - bottom, abs=1.5), name
    assert top >= size["title"]["y"] + size["title"]["h"], name     # under the title row


@pytest.mark.parametrize("name", ["1280x800", "1920x1080", "900x650"])
def test_greeting_search_and_chips_sit_just_above_the_tiles(sizes, name):
    size = sizes[name]
    hello, bar, chips, grid = size["greeting"], size["search_bar"], size["chip_area"], size["grid"]
    assert hello["y"] + hello["h"] <= bar["y"] + 1 < chips["y"] < grid["y"], name
    gap = grid["y"] - (chips["y"] + chips["h"])
    if name == "900x650":
        assert 18 <= gap <= 32, name                                    # as much as fits
    else:
        assert gap == pytest.approx(32, abs=1), name                     # comfortable, not a void


def test_tiles_keep_their_size(sizes):
    big, bigger = sizes["1280x800"]["tiles"][0]["tile"], sizes["1920x1080"]["tiles"][0]["tile"]
    assert (big["w"], big["h"]) == (bigger["w"], bigger["h"])
    assert big["h"] < 140 and big["w"] < 265


@pytest.mark.parametrize("name", ["1280x800", "1920x1080", "900x650"])
def test_title_top_left_and_buttons_top_right_stay(sizes, name):
    size = sizes[name]
    width = size["window"]["w"]
    assert size["title"]["x"] < 60 and size["title"]["y"] < 80, name
    for key in ("thermometer", "notifications"):
        item = size[key]
        assert item["y"] < 40 and item["x"] > width / 2, (name, key)
    card = size["health_card"]
    assert card["x"] + card["w"] > width - 60 and card["y"] < size["greeting"]["y"], name


def test_smallest_window_fits_the_whole_group(sizes):
    size = sizes["900x650"]
    top, bottom = group_edges(size)
    assert top >= size["title"]["y"] and bottom <= size["window"]["h"]


def test_an_open_answer_still_fills_the_page(report):
    answer = report["answer"]
    assert answer["visible"] == [True, True]
    panel, compact, chips = answer["panel"], answer["compact"], answer["chips"]
    assert chips["y"] + chips["h"] <= panel["y"] < panel["y"] + panel["h"] <= compact["y"]
    assert panel["h"] >= 140                                           # room for the answer (900x650)
    assert compact["y"] + compact["h"] <= answer["window"]["h"] - 40   # the usual bottom margin
