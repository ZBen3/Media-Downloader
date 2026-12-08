"""One test per problem found in the December 2026 independent review."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_app import cand, finish, make, offline, tone, track  # noqa: F401 (fixtures)

from spotify_downloader import engine as engine_mod, files, gui, match, sources, spotify
from spotify_downloader.library import Library
from spotify_downloader.models import Collection
from spotify_downloader.settings import Settings


@pytest.fixture
def api(tmp_path, offline, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gui.Settings, "load", lambda: Settings(folder=str(tmp_path)))
    return gui.Api()


def until(check, seconds=3):
    for _ in range(seconds * 100):
        if check():
            return
        time.sleep(0.01)
    raise TimeoutError


def test_deleted_files_come_back_without_overwriting_each_other(tmp_path):
    new = tmp_path / "new"
    lib = Library(tmp_path / "Mix")
    for id in "ab":
        new.write_text(id)
        lib.add(track(id=id), "mp3", new).chmod(0o644)
    for p in lib.folder.glob("*.mp3"):
        p.unlink()
    lib = Library(tmp_path / "Mix")
    for id in "ba":
        new.write_text(id)
        lib.add(track(id=id), "mp3", new)
    assert {id: lib.find(track(id=id), "mp3").read_text() for id in "ab"} == {"a": "a", "b": "b"}


@pytest.mark.parametrize("want, artist, got, by", [
    ("Hello", "The Cure", "Hello", "The Strokes"), ("Hello", "John Legend", "Hello", "John Mayer"),
    ("Crazy - Skrillex Remix", "Seal", "Crazy (Tiesto Remix)", "Seal"),
    ("Love Story (Taylor's Version)", "Taylor Swift", "Love Story", "Taylor Swift"),
    ("Love Story", "Taylor Swift", "Love Story (Taylor's Version)", "Taylor Swift"),
])
@pytest.mark.parametrize("source", ["ytmusic", "youtube"])
def test_look_alikes_are_not_accepted(want, artist, got, by, source):
    assert match.score(track(want, [artist]), cand(got, by, 200, source)) < match.ACCEPT


def test_being_blocked_during_search_is_not_hidden_by_another_source(monkeypatch):
    def search(source, query, cookies):
        if source == "soundcloud":
            return [cand("Other", "X", 9, source)]
        raise Exception("HTTP Error 429: Too Many Requests")
    monkeypatch.setattr(sources, "_search_one", search)
    with pytest.raises(sources.Blocked):
        sources.find(track())
    assert sources.find(track(), everywhere=True)  # choosing by hand still shows what there is


def test_stop_is_noticed_between_sources(monkeypatch):
    asked = []
    monkeypatch.setattr(sources, "_search_one", lambda s, q, c: asked.append(s) or [])
    with pytest.raises(sources.Cancelled):
        sources.find(track(), cancelled=lambda: bool(asked))
    assert asked == ["ytmusic"]


def test_music_batches_that_worked_are_not_sent_again(tmp_path, offline, monkeypatch):  # noqa: F811
    titles = [f"S{i}" for i in range(60)]
    folder = tmp_path / "My_ Mix"
    folder.mkdir()
    for t in titles:
        (folder / f"{t} - AC_DC.mp3").write_text("x")
    sent = []

    def add(name, paths):
        if len(sent) == 50 and not add.retry:
            raise RuntimeError("Music quit")
        sent.extend(paths)
        return set(paths)
    add.retry = False
    monkeypatch.setattr(engine_mod.apple_music, "add", add)
    for _ in range(2):
        e = make(tmp_path, *titles, apple_music=True)
        e.start([])
        assert e.wait(5)
        add.retry = True
    assert len(sent) == len(set(sent)) == 60


def test_stop_works_while_adding_to_music(tmp_path, offline, monkeypatch):  # noqa: F811
    folder = tmp_path / "My_ Mix"
    folder.mkdir()
    titles = [f"S{i}" for i in range(120)]
    for t in titles:
        (folder / f"{t} - AC_DC.mp3").write_text("x")
    e = make(tmp_path, *titles, apple_music=True)
    sent = []
    monkeypatch.setattr(engine_mod.apple_music, "add", lambda n, p: e.cancel() or sent.extend(p) or set(p))
    e.start([])
    assert e.wait(5)
    assert len(sent) == 50


def test_replacing_a_song_says_the_old_one_is_still_in_music(tmp_path, offline, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engine_mod.apple_music, "add", lambda n, p: set(p))
    e = make(tmp_path, "A", apple_music=True)
    finish(e)
    e.start(["A"], pick="https://x/A")
    assert e.wait(10)
    assert "old version is still in Music" in e.notice


@pytest.mark.parametrize("title, artist, old", [
    ("Losing My Religion", "R.E.M.", "Losing My Religion - R.E.M..mp3"),
    ("...Baby One More Time", "Britney Spears", "...Baby One More Time - Britney Spears.mp3"),
])
def test_version_1_names_with_dots(tmp_path, title, artist, old):
    (tmp_path / old).write_text("x")
    assert Library(tmp_path).find(track(title, [artist]), "mp3")


def test_soundcloud_sets_get_real_names(monkeypatch):
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass

        def extract_info(self, url, download, process=True):
            if url.endswith("/sets/mix"):
                return {"title": "Mix", "entries": [{"id": "1", "url": "https://soundcloud.com/a/1"},
                                                    {"id": "2", "url": "https://soundcloud.com/a/2"}]}
            if url.endswith("2"):
                raise Exception("gone")
            return {"id": "1", "title": "Real Title", "uploader": "Real Artist", "duration": 100}
    monkeypatch.setattr(sources.yt_dlp, "YoutubeDL", FakeYDL)
    c = sources.load_link("https://soundcloud.com/a/sets/mix")
    assert [(t.title, t.artist, t.duration) for t in c.tracks] == [("Real Title", "Real Artist", 100)]
    assert c.tracks[0].source_url == "https://soundcloud.com/a/1"
    assert c.skipped == 1


def test_old_load_error_does_not_hide_a_download_notice(api, monkeypatch):
    monkeypatch.setattr(gui, "load", lambda *a: Collection("A", "playlist", [track("A")]))
    api.open("A")
    until(lambda: api._engine)
    api._error = "Bad link"
    api.download(["A"])
    assert api.poll(0, 0)["error"] == ""
    api._engine.wait(10)


def test_cancel_frees_the_window_at_once(api, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(gui, "load", lambda text, *a: (text == "slow" and release.wait(5), Collection(text, "playlist", [track()]))[1])
    api.open("slow")
    api.cancel_open()
    assert not api.poll(0, 0)["loading"]
    api.open("B")
    until(lambda: api._engine)
    release.set()
    time.sleep(0.1)
    assert api._engine.collection.name == "B"


def test_cancel_stops_reading_a_link_file(tmp_path, monkeypatch):
    p = tmp_path / "l.txt"
    p.write_text("https://a\nnot a link\nhttps://b\n")
    seen = []
    monkeypatch.setattr(files, "load_link", lambda u, *a: seen.append(u) or Collection("x", "track", [track(u)]))
    assert files.load_file(p).skipped == 1
    seen.clear()
    with pytest.raises(sources.SourceError):
        files.load_file(p, cancelled=lambda: bool(seen))
    assert seen == ["https://a"]


def test_closing_the_window_stops_and_cleans_up(api, monkeypatch, offline):  # noqa: F811
    offline["A"] = "slow"
    monkeypatch.setattr(gui, "load", lambda *a: Collection("A", "playlist", [track("A")]))
    api.open("A")
    until(lambda: api._engine and not api._loading)
    api.download(["A"])
    assert api._engine.running
    api._closing()
    assert not api._engine.running


def test_guest_before_the_dash_keeps_the_title():
    want = track("Rain Over Me (feat. Marc Anthony) - Benny Benassi Remix", ["Pitbull", "Marc Anthony"], duration=300)
    assert match.score(want, cand("Pitbull Feat. Marc Anthony - Rain Over Me (Benny Benassi Remix)", "Uploads", 300, "youtube")) >= match.ACCEPT
    assert match.score(want, cand("Pitbull Feat. Marc Anthony - Another Song (Benny Benassi Remix)", "Uploads", 300, "youtube")) < match.ACCEPT
    assert match.clean_title("Ft. Worth Blues (Live)") == "Ft. Worth Blues (Live)"
    assert match.clean_title("Song ft. Someone") == "Song"


def test_set_with_only_blocked_songs_says_why(monkeypatch):
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass

        def extract_info(self, url, download, process=True):
            if url.endswith("/sets/mix"):
                return {"title": "Mix", "entries": [{"id": "1", "url": "https://soundcloud.com/a/1"}]}
            raise Exception("This video is not available from your location due to geo restriction")
    monkeypatch.setattr(sources.yt_dlp, "YoutubeDL", FakeYDL)
    with pytest.raises(sources.SourceError, match="country"):
        sources.load_link("https://soundcloud.com/a/sets/mix")


def soundcloud(monkeypatch, *format_ids):
    """Every link is one SoundCloud song with these streams, handled by the real yt-dlp."""
    info = {"id": "1", "title": "Song", "artists": ["Band"], "duration": 30.0, "extractor": "soundcloud",
            "extractor_key": "Soundcloud", "webpage_url": "https://soundcloud.com/band/song",
            "formats": [{"format_id": f, "url": "http://127.0.0.1:9/x", "ext": "mp3", "acodec": "mp3", "vcodec": "none"}
                        for f in format_ids]}
    monkeypatch.setattr(sources.yt_dlp.YoutubeDL, "extract_info",
                        lambda self, url, download=True, process=True: self.process_ie_result(dict(info), download) if download else info)


def test_preview_only_link_searches_for_the_full_song(monkeypatch):
    soundcloud(monkeypatch, "hls_mp3_preview", "http_mp3_preview")
    t = sources.load_link("https://soundcloud.com/band/song").tracks[0]
    assert (t.title, t.artists, t.source_url, t.duration) == ("Song", ["Band"], "", 0)


def test_link_with_full_audio_is_used_directly(monkeypatch):
    soundcloud(monkeypatch, "http_mp3_preview", "http_mp3")
    t = sources.load_link("https://soundcloud.com/band/song").tracks[0]
    assert (t.source_url, t.duration) == ("https://soundcloud.com/band/song", 30)


@pytest.mark.parametrize("prefer", ["mp3", "m4a", "opus"])
def test_previews_are_never_downloaded(tmp_path, monkeypatch, prefer):
    soundcloud(monkeypatch, "http_mp3_preview")
    with pytest.raises(sources.SourceError, match="full-length"):
        sources.download("https://soundcloud.com/band/song", tmp_path, prefer, "", lambda p: None, lambda: False)


def test_window_is_told_the_version(api):
    assert api.init()["version"] == "1.70.1"


def test_closing_the_window_quits_even_while_something_is_running(tmp_path):
    code = """
import threading, time
from unittest.mock import MagicMock
from spotify_downloader import gui
gui.updates.newer, gui.downloader.update, gui.show_theme = str, str, str
gui.webview = MagicMock()  # start() returns once the window is closed
threading.Thread(target=time.sleep, args=(60,)).start()
gui.run()
"""
    subprocess.run([sys.executable, "-c", code], env=os.environ | {"HOME": str(tmp_path)}, cwd=Path(__file__).parent.parent, check=True, timeout=15)
