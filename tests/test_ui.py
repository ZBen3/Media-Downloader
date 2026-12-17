import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
MAC = sys.platform == "darwin"


@pytest.fixture(scope="module")
def page():
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "ui_probe.py")], cwd=ROOT, capture_output=True,
                       text=True, timeout=60, env=os.environ | {"PYTHONPATH": str(ROOT)})
    assert r.returncode == 0 and r.stdout, r.stderr
    return json.loads(r.stdout)


def test_failure_reason_is_readable_in_full(page):
    assert "Add a cookies file in Settings to get it." in page["plain"]["bad_text"]
    assert not page["plain"]["bad_cut_off"]


def test_download_is_the_only_main_button_once_a_list_is_open(page):
    assert not page["plain"]["open_is_primary"]
    assert page["plain"]["go"] == "Download 3 songs"


def test_keyboard_focus_moves_to_download_after_loading(page):
    assert page["plain"]["focused"] == "go"


def test_saved_songs_have_no_empty_checkbox(page):
    assert page["plain"]["new_checkbox_visible"]
    assert not page["plain"]["have_checkbox_visible"]


def test_cover_column_only_when_there_are_covers(page):
    assert not page["plain"]["art_shown"]
    assert page["covers"]["art_shown"]


def test_summary_line(page):
    assert page["plain"]["meta"] == "4 songs · 1 hr 7 min · 1 saved · 2 to check"


def test_progress_is_announced(page):
    assert page["plain"]["progress_role"] == "progressbar"


def test_nothing_spills_out_of_the_smallest_window(page):
    assert not page["plain"]["overflow"]


def test_only_the_reason_is_coloured(page):
    assert page["plain"]["artist_matches_other_rows"]


def test_download_waits_while_another_list_loads(page):
    assert page["loading"]["go_disabled"]


def test_saved_songs_can_still_be_sent_to_music(page):
    assert page["all_saved"] == {"go": "Add to Music", "go_disabled": False}


def test_select_all_only_touches_visible_songs(page):
    assert page["select_all_in_problems"] == "bad,odd"


def test_a_list_file_can_be_opened_at_any_time(page):
    assert page["file_button"]


def test_saved_playlists_are_on_the_start_screen(page):
    assert page["playlists"] == {"shown": "Road TripRemove", "updated": 1, "opened": ["a"], "after_remove": True}
    assert page["home"] == [False, True, "query"]


def test_left_out_songs_start_unticked(page):
    assert page["covers"]["picked"] == "bad,odd"


def test_abort_button_stands_out_while_downloading(page):
    assert page["running"] == {"go": "Abort", "red": True, "disabled": False}


def test_dark_and_light_can_be_chosen(page):
    assert page["dark"] == {"page": "rgb(11, 23, 36)", "title_bar": "NSAppearanceNameDarkAqua" if MAC else True}
    assert page["light"] == {"page": "rgb(243, 248, 252)", "title_bar": "NSAppearanceNameAqua" if MAC else False}


def test_version_is_shown_in_settings(page):
    assert page["plain"]["version"] == "v9.8 · © 2026 Azure Innovation by Benjamin Zheng"


def test_new_version_is_offered(page):
    assert "Version 9.9 is available." in page["plain"]["newer"]
    assert page["newer"] == {"opened": 1, "text": "Downloading version 9.9… 40%", "hidden_by_not_now": True}


def test_login_button(page):
    assert page["login"] == ["Log in", 1, "Log out"]


def test_login_button_next_to_the_message(page):
    assert page["ask"] == [False, True, 1]


def test_login_button_on_the_start_screen_goes_away_after_login(page):
    assert page["start_login"] == [False, 1, True]


def test_turning_off_downloader_updates_asks_first(page):
    off, on = {"update_ytdlp": False}, {"update_ytdlp": True}
    assert page["sure"] == {"asked": True, "changed_before_answer": [], "kept": [True, []],
                            "off": [False, False, [off]], "on_again": [False, [on]]}


@pytest.mark.skipif(not MAC, reason="drags like a Mac does")
def test_a_dropped_link_opens_as_a_list_and_never_as_a_page(page):
    # Any page in the window can use the app's controls.
    d, here = page["drop"], "about:blank"
    opened, ignored = [here, [d["link"]]], [here, []]
    assert d == {"link": d["link"], "box": opened, "page": opened, "busy_box": ignored, "busy_page": ignored, "file": ignored}


def test_songs_can_be_found_in_the_list(page):
    # The artist is A. A new list starts without the old search.
    assert page["find"] == [["odd", ""], ["", "No songs match."], [4, ""]]


def test_refresh_button(page):
    # It brings back an update put off with Not now, sits left of the search box, and is off during downloads.
    assert page["refresh"] == [1, False, "Check for new songs and app updates", "query", True]


def test_start_screen_says_whether_you_are_logged_in(page):
    before, after = page["start_text"]
    assert "Log in for" in before and "logged in" not in before
    assert "You're logged in to Spotify" in after and "Log in for" not in after


def test_progress_bar_says_how_many_songs_are_finished(page):
    during, after = page["progress"]
    assert during == ["2 of 3 songs finished", True, True, "82", "2 of 3 songs finished"]
    assert after[1:] == [False, False, None, None]


def test_apple_music_is_only_offered_on_a_mac(page):
    assert page["music"] is not MAC


@pytest.mark.skipif(MAC, reason="needs Windows")
def test_paste_reads_the_windows_clipboard(page):
    assert page["paste"] == ["https://open.spotify.com/track/1", ""]


def test_acceleration_takes_over_from_songs_at_once(page):
    assert page["accelerate"] == [[[{"accelerate": True}], True], [[{"accelerate": False}], False]]


def test_top_button_fits_what_is_on_screen(page):
    assert page["top"] == ["Paste", "Search", "Clear"]


def test_clear_goes_back_to_the_start_screen(page):
    label, by_enter, by_click, screen, then, opened, reopened = page["clear"]
    assert label == "Clear" and not by_enter and by_click
    assert screen == [False, True, "query"]
    assert then == "Paste" and opened == ["https://open.spotify.com/track/1"]
    assert reopened == [True, False, "go"]
