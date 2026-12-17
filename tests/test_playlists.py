"""Saved playlists and "Get new songs"."""

import threading
from pathlib import Path

import pytest
from test_app import offline, tone, track  # noqa: F401 (fixtures)
from test_review import until

from spotify_downloader import gui, load, settings, sources, spotify
from spotify_downloader.models import Collection
from spotify_downloader.settings import Settings


@pytest.fixture
def web(monkeypatch):
    """link -> (name, song titles), or an error. Stands in for Spotify."""
    lists = {}

    def fake(link, *a):
        if isinstance(lists[link], Exception):
            raise lists[link]
        name, titles = lists[link]
        return Collection(name, "playlist", [track(t, duration=2) for t in titles], link=link)
    monkeypatch.setattr(gui, "load", fake)
    return lists


@pytest.fixture
def api(tmp_path, offline, web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui.Settings, "load", lambda: Settings(folder=str(tmp_path / "music")))
    return gui.Api()


def idle(api):
    until(lambda: not (p := api.poll(0, 0))["running"] and not p["loading"])


def get(api, link, ids=None):
    """Open a link and download these songs (all by default)."""
    api.open(link)
    idle(api)
    api.download(list(api._engine.tracks) if ids is None else ids)
    idle(api)


def update(api):
    api.update_all()
    idle(api)
    return api.poll(0, 0)["notice"]


def names(api):
    return [p["name"] for p in api.poll(0, 0)["playlists"]]


def saved(tmp_path):
    return sorted(p.relative_to(tmp_path / "music").as_posix() for p in (tmp_path / "music").rglob("*.*") if p.name[0] != "." and p.suffix != ".m3u8")


def test_new_songs_are_fetched_from_every_playlist(api, web, tmp_path):
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four"]))
    assert update(api) == "2 new songs saved."
    assert saved(tmp_path) == ["A/One - Band.mp3", "A/Three - Band.mp3", "B/Four - Band.mp3", "B/Two - Band.mp3"]
    assert update(api) == "No new songs."


def test_playlists_are_remembered_after_a_restart(api, web):
    web["a"] = ("A", ["One"])
    get(api, "a")
    assert names(gui.Api()) == ["A"]


def test_opening_without_downloading_is_not_remembered(api, web):
    web["a"] = ("A", ["One"])
    api.open("a")
    idle(api)
    assert names(api) == []


def test_a_playlist_that_is_already_complete_is_remembered_when_opened(api, web):
    web["a"] = ("A", ["One"])
    get(api, "a")
    api.forget("a")
    assert names(api) == []
    api.open("a")
    idle(api)
    assert names(api) == ["A"]


def test_one_song_from_a_long_playlist_does_not_save_the_playlist(api, web):
    web["a"] = ("A", ["One", "Two", "Three"])
    get(api, "a", ["One"])
    assert names(api) == []


def test_unticked_songs_stay_unticked(api, web, tmp_path):
    web["a"] = ("A", ["One", "Two", "Bad"])
    get(api, "a", ["One", "Two"])
    web["a"] = ("A", ["One", "Two", "Bad", "New"])
    assert update(api) == "1 new song saved."
    assert "A/Bad - Band.mp3" not in saved(tmp_path)
    assert api.poll(0, 0)["collection"]["skip"] == ["Bad"]


def test_changed_settings_do_not_download_everything_again(api, web, tmp_path):
    web["a"] = ("A", ["One"])
    get(api, "a")
    api.update({"format": "flac", "folder": str(tmp_path / "elsewhere")})
    web["a"] = ("A", ["One", "Two"])
    assert update(api) == "1 new song saved."
    assert saved(tmp_path) == ["A/One - Band.mp3", "A/Two - Band.mp3"]
    assert api.poll(0, 0)["folder"] == str(tmp_path / "elsewhere" / "A")  # the window matches its settings again


def test_renamed_playlist_keeps_its_folder(api, web, tmp_path):
    web["a"] = ("A", ["One"])
    get(api, "a")
    web["a"] = ("Renamed", ["One", "Two"])
    update(api)
    assert saved(tmp_path) == ["A/One - Band.mp3", "A/Two - Band.mp3"]


def test_one_broken_playlist_does_not_stop_the_rest(api, web, offline):  # noqa: F811
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    offline["Odd"] = "unsure"
    web.update(a=spotify.SpotifyError("It's gone."), b=("B", ["Two", "Three", "Odd"]))
    assert update(api) == "1 new song saved. Couldn't check A: It's gone. 1 to check in B."


def test_being_blocked_stops_the_whole_run(api, web, offline):  # noqa: F811
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    offline["Three"] = sources.Blocked("Wait a while.")
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four"]))
    assert "Wait a while." in update(api)
    assert api._engine.collection.name == "A"


def test_stop_ends_the_whole_run(api, web, offline):  # noqa: F811
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    offline["Three"] = "slow"
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four"]))
    api.update_all()
    until(lambda: api._engine.collection.name == "A" and api._engine.running)
    api.download(["One"])  # ignored
    api.open("b")  # ignored
    api.stop()
    idle(api)
    assert api._engine.collection.name == "A"
    assert api._engine.states["Three"].status == "idle"


def test_cancel_while_checking_frees_the_window(api, web, monkeypatch):
    web["a"] = ("A", ["One"])
    get(api, "a")
    release = threading.Event()
    monkeypatch.setattr(gui, "load", lambda *a: release.wait(5) and Collection("A", "playlist", [track("New")], link="a"))
    api.update_all()
    until(lambda: api.poll(0, 0)["loading"])
    assert api.poll(0, 0)["step"] == "Checking A (1 of 1)…"
    api.cancel_open()
    p = api.poll(0, 0)
    assert not p["running"] and not p["loading"]
    release.set()
    assert "New" not in api._engine.tracks


def test_playlists_that_could_only_be_partly_checked_are_named(api, web, monkeypatch):
    web["a"] = ("A", ["One"])
    get(api, "a")
    monkeypatch.setattr(gui, "load", lambda *a: Collection("A", "playlist", [track("One", duration=2)], link="a", notice="Only 100."))
    assert update(api) == "No new songs. A: Only 100."


def test_damaged_list_file_is_ignored(api):
    for text in ("{", "[1]", '{"a": 1}', '{"a": {"name": "A"}}'):
        Path(settings.DATA_DIR / "playlists.json").write_text(text)
        assert names(gui.Api()) == []


def test_every_form_of_a_link_is_the_same_playlist(monkeypatch):
    monkeypatch.setattr(spotify, "load", lambda kind, id, *a: Collection("A", kind, [track()]))
    forms = ("https://open.spotify.com/playlist/abc?si=1", "https://open.spotify.com/intl-de/playlist/abc", "spotify:playlist:abc")
    assert {load.load(f).link for f in forms} == {"https://open.spotify.com/playlist/abc"}
    assert load.load("https://open.spotify.com/album/abc").link == ""  # albums don't change


def at_launch(api):
    api._check_playlists()
    return api.poll(0, 0)["notice"]


def test_new_songs_are_announced_at_launch_but_not_downloaded(api, web, tmp_path):
    web.update(a=("A", ["One"]), b=("B", ["Two"]), c=("C", ["Six"]))
    for link in "abc":
        get(api, link)
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four", "Five"]))
    before = saved(tmp_path)
    assert at_launch(gui.Api()) == "New songs: 1 in A, 2 in B."
    assert saved(tmp_path) == before


def test_nothing_is_said_at_launch_without_new_songs(api, web):
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    web["b"] = sources.SourceError("offline")
    assert at_launch(gui.Api()) == ""


def test_songs_that_could_not_be_found_are_not_announced_as_new(api, web, monkeypatch):
    web["a"] = ("A", ["One", "Two", "Three"])
    real = sources.find
    monkeypatch.setattr(sources, "find", lambda t, *a, **k: [] if t.title in ("Three", "Four") else real(t, *a, **k))
    get(api, "a")
    assert at_launch(gui.Api()) == ""
    web["a"] = ("A", ["One", "Two", "Three", "Four"])
    again = gui.Api()
    assert at_launch(again) == "New songs: 1 in A."
    update(again)
    assert at_launch(gui.Api()) == ""


def test_launch_check_gives_way_to_the_user(api, web):
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    web["a"] = ("A", ["One", "Three"])
    again = gui.Api()
    again.open("b")
    idle(again)
    assert at_launch(again) == ""


def test_dock_icon_bounces_once_when_everything_is_done(api, web, monkeypatch):
    bounces = []
    monkeypatch.setattr(gui, "bounce", lambda: bounces.append(api._busy()))
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    until(lambda: bounces == [False])
    get(api, "b")
    until(lambda: bounces == [False] * 2)
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four"]))
    update(api)
    until(lambda: bounces == [False] * 3)


def refresh(api, monkeypatch, newest=""):
    monkeypatch.setattr(gui.updates, "newer", lambda: newest)
    api.refresh()
    idle(api)
    return api.poll(0, 0)["notice"]


def test_refresh_finds_new_songs_without_downloading(api, web, tmp_path, monkeypatch):
    web.update(a=("A", ["One"]), b=("B", ["Two"]))
    get(api, "a")
    get(api, "b")
    before, shown = saved(tmp_path), api._generation
    assert refresh(api, monkeypatch) == "No new songs. The app is up to date."
    assert api._generation == shown  # nothing changed, so ticks in the window are kept
    web.update(a=("A", ["One", "Three"]), b=("B", ["Two", "Four", "Five"]))
    assert refresh(api, monkeypatch) == "New songs: 1 in A, 2 in B. The app is up to date."
    assert list(api._engine.tracks) == ["Two", "Four", "Five"] and saved(tmp_path) == before


def test_refresh_reloads_an_open_playlist_that_is_not_saved(api, web, monkeypatch):
    web["a"] = ("A", ["One"])
    api.open("a")
    idle(api)
    web["a"] = ("Renamed", ["One", "Two"])
    assert refresh(api, monkeypatch) == "New songs: 1 in A. The app is up to date."
    assert list(api._engine.tracks) == ["One", "Two"] and api._engine.folder.name == "A" and names(api) == []


def test_refresh_notices_deleted_files(api, web, monkeypatch):
    web["a"] = ("A", ["One"])
    get(api, "a")
    Path(api._engine.states["One"].path).unlink()
    refresh(api, monkeypatch)
    assert api._engine.states["One"].status == "idle"


def test_refresh_checks_the_app_itself(api, monkeypatch):
    assert refresh(api, monkeypatch, "9.0") == ""
    assert api.poll(0, 0)["update"] == "9.0"
    assert refresh(api, monkeypatch, None) == "Couldn't check for a new version of the app."
    assert api.poll(0, 0)["update"] == "9.0"


def test_refresh_says_what_it_could_not_check(api, web, monkeypatch):
    web["a"] = ("A", ["One"])
    get(api, "a")
    web["a"] = spotify.NeedsLogin("Log in.")
    assert refresh(api, monkeypatch) == "Couldn't check A: Log in. The app is up to date."
    assert api.poll(0, 0)["ask_login"] and list(api._engine.tracks) == ["One"]


def test_refresh_waits_its_turn_and_can_be_cancelled(api, web, offline, monkeypatch):  # noqa: F811
    web["a"] = ("A", ["One", "Two"])
    offline["Two"] = "slow"
    api.open("a")
    idle(api)
    api.download(["One", "Two"])
    api.refresh()  # ignored
    assert not api._loading
    api.stop()
    idle(api)
    release = threading.Event()
    monkeypatch.setattr(gui.updates, "newer", lambda: "")
    monkeypatch.setattr(gui, "load", lambda *a: release.wait(5) and Collection("A", "playlist", [track("New")], link="a"))
    api.refresh()
    until(lambda: api.poll(0, 0)["step"] == "Checking A (1 of 1)…")
    api.cancel_open()
    release.set()
    idle(api)
    assert "New" not in api._engine.tracks


def test_clearing_the_screen_keeps_files_and_saved_playlists(api, web, tmp_path):
    web["a"] = ("A", ["One"])
    get(api, "a")
    before, shown = saved(tmp_path), api.poll(0, 0)["generation"]
    api._error = api._report = "Something."
    api.clear()
    p = api.poll(shown, 0)
    assert p["generation"] != shown and "collection" not in p and not p["running"] and p["notice"] == p["error"] == ""
    assert saved(tmp_path) == before and [x["link"] for x in p["playlists"]] == ["a"]


def test_nothing_is_cleared_while_downloading(api, web, offline):  # noqa: F811
    web["a"], offline["One"] = ("A", ["One"]), "slow"
    api.open("a")
    idle(api)
    api.download(["One"])
    api.clear()
    assert api._engine
    api.stop()
    idle(api)


def test_saved_playlists_keep_their_cover(api, web, monkeypatch):
    real = gui.load
    monkeypatch.setattr(gui, "load", lambda *a, **k: (c := real(*a), setattr(c, "cover", "https://i/cover"))[0])
    web["a"] = ("A", ["One"])
    get(api, "a")
    assert gui.Api().poll(0, 0)["playlists"] == [{"link": "a", "name": "A", "cover": "https://i/cover"}]
    settings.save_playlists({"a": {"name": "A", "folder": "/x", "format": "mp3", "skip": []}})  # as saved by 1.81, which had no covers
    assert gui.Api().poll(0, 0)["playlists"] == [{"link": "a", "name": "A", "cover": ""}]
