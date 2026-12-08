"""One test per problem found in the December 2026 audit."""

import threading
import time
from types import SimpleNamespace

import pytest
import yt_dlp
from test_app import cand, finish, make, offline, tone, track  # noqa: F401 (fixtures)

from spotify_downloader import engine as engine_mod, gui, load, match, sources, spotify
from spotify_downloader.models import Collection
from spotify_downloader.settings import Settings


def test_cookies_file_survives_parallel_use(tmp_path):
    p = tmp_path / "cookies.txt"
    p.write_text("# Netscape HTTP Cookie File\n" + "".join(
        f".example.com\tTRUE\t/\tTRUE\t2000000000\tn{i}\tv{i}\n" for i in range(200)))
    before, counts = p.read_text(), []

    def use():
        for _ in range(5):
            with yt_dlp.YoutubeDL(sources._options(str(p))) as ydl:
                counts.append(len(ydl.cookiejar))
    threads = [threading.Thread(target=use) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert counts == [200] * 20
    assert p.read_text() == before


def test_missing_cookies_file_is_explained():
    with pytest.raises(sources.SourceError, match="cookies file"):
        sources._options("/nope/cookies.txt")


@pytest.mark.parametrize("want, got", [
    ("Love Me", "Love Me Not"), ("Home", "Home Alone"), ("The One", "One"), ("Hello (Reprise)", "Hello"),
    ("Runaway, Pt. 1", "Runaway, Pt. 2"), ("Runaway", "Runaway (Pt. 2)"), ("Symphony No. 5", "Symphony No. 6"),
])
def test_similar_titles_are_not_accepted(want, got):
    assert match.score(track(want), cand(got, "Band", 200)) < match.ACCEPT


@pytest.mark.parametrize("want, got", [
    ("Runaway, Pt. 1", "Runaway (Part 1)"), ("Song - Single Version", "Song"), ("Song", "Song (2011 Remaster)"),
    ("Song", "Band - Song (Official Video) [HD]"), ("Ft. Worth Blues", "Ft. Worth Blues"),
])
def test_same_song_written_differently_is_accepted(want, got):
    assert match.score(track(want), cand(got, "Band", 200)) >= match.ACCEPT


def test_title_starting_with_ft_is_kept():
    assert match.clean_title("Ft. Worth Blues") == "Ft. Worth Blues"


def test_429_inside_a_video_id_does_not_stop_the_run():
    assert not isinstance(sources.explain(Exception("ERROR: [youtube] x429abcdefg: Video unavailable")), sources.Blocked)
    assert isinstance(sources.explain(Exception("HTTP Error 429: Too Many Requests")), sources.Blocked)


def test_text_in_square_brackets_is_a_search():
    assert spotify.parse_link("[untitled]") is None
    assert spotify.parse_link("[intro") is None


@pytest.mark.parametrize("final, body", [
    ("https://open.spotify.com/track/abc123?si=1", ""),
    ("https://spotify.link/xyz", '<a href="https://open.spotify.com/track/abc123?si=1">'),
])
def test_short_spotify_links(monkeypatch, final, body):
    monkeypatch.setattr(spotify.requests, "get", lambda url, **k: SimpleNamespace(url=final, text=body))
    monkeypatch.setattr(spotify, "load", lambda kind, id, *a: (kind, id))
    assert load.load("https://spotify.link/xyz") == ("track", "abc123")


@pytest.mark.parametrize("outcome, notice", [("slow", ""), (sources.SourceError("Gone."), "Gone.")])
def test_unfinished_replacement_keeps_the_song_saved(tmp_path, offline, outcome, notice):  # noqa: F811
    e = make(tmp_path, "A")
    finish(e)
    offline["pick"] = outcome
    e.start(["A"], pick="https://x/pick")
    time.sleep(0.1)
    e.cancel()
    assert e.wait(5)
    assert e.states["A"].status == "saved"
    assert notice in e.notice


def test_apple_music_can_be_turned_on_after_downloading(tmp_path, offline, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(engine_mod.apple_music, "add", lambda name, paths: sent.extend(paths) or set(paths))
    finish(make(tmp_path, "A"))
    for _ in range(2):
        e = make(tmp_path, "A", apple_music=True)
        e.start([])
        assert e.wait(5)
    assert len(sent) == 1
    assert "already in Music" in e.notice


def test_no_download_starts_while_another_list_loads(tmp_path, offline, monkeypatch):  # noqa: F811
    release = threading.Event()

    def fake_load(text, *a):
        if text == "B":
            release.wait(5)
        return Collection(text, "playlist", [track(text)])
    monkeypatch.setattr(gui, "load", fake_load)
    monkeypatch.setattr(gui.Settings, "load", lambda: Settings(folder=str(tmp_path)))
    offline["A"] = "slow"
    api = gui.Api()

    def loaded(name):
        for _ in range(200):
            if api._engine and api._engine.collection.name == name and not api._loading:
                return api._engine
            time.sleep(0.01)
        raise TimeoutError(name)
    api.open("A")
    first = loaded("A")
    api.open("B")
    api.download(["A"])
    assert not first.running
    release.set()
    loaded("B")


def test_search_moves_on_until_it_is_sure(monkeypatch):
    asked = []
    results = {"ytmusic": [cand("Wrong", "Band", 200)], "youtube": [cand("Song", "Band", 200, "youtube")]}

    def search(source, query, cookies):
        asked.append(source)
        return results[source]
    monkeypatch.setattr(sources, "_search_one", search)
    assert sources.find(track())[0].source == "youtube"
    assert asked == ["ytmusic", "youtube"]
