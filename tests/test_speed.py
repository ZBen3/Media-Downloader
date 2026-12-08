"""Downloading as fast as the computer and YouTube allow."""

import os
import threading
from types import SimpleNamespace

import pytest
from test_app import finish, make, offline, tone  # noqa: F401 (fixtures)
from test_review import until

from spotify_downloader import audio, engine, sources
from spotify_downloader.settings import Settings


LIMIT = ("ERROR: [youtube] x: Video unavailable. This content isn't available, try again later. "
         "The current session has been rate-limited by YouTube for up to an hour.")


def test_captcha_stops_the_run():
    assert isinstance(sources.explain(Exception("ERROR: [youtube] x: Unavailable. YouTube is requiring a captcha challenge before playback")), sources.Blocked)


@pytest.fixture
def limit(offline, monkeypatch):  # noqa: F811
    """YouTube's hourly limit, reached at song B. Lifts after a pause if `lifts` is set."""
    site = SimpleNamespace(lifts=True, reached=True, tried=[])
    download = sources.download

    def limited(url, *args):
        site.tried.append(url[-1])
        if site.reached and url[-1] != "A":
            raise sources.explain(Exception(LIMIT))
        return download(url, *args)
    monkeypatch.setattr(sources, "download", limited)
    monkeypatch.setattr(engine, "PAUSE", 0.5)
    return site


def test_continues_by_itself_after_youtubes_limit(tmp_path, limit):
    """The limit used to look like a missing song, so every other song was tried too."""
    e = make(tmp_path, "A", "B", "C", "D", parallel=1)
    e.start(list(e.tracks))
    until(lambda: "Continuing" in e.notice)
    assert limit.tried == ["A", "B"] and e.running
    assert [s.status for s in e.states.values()] == ["done", "queued", "queued", "queued"]
    limit.reached = False
    assert e.wait(10)
    assert {s.status for s in e.states.values()} == {"done"} and e.notice == ""
    assert limit.tried == ["A", "B", "B", "C", "D"]


def test_gives_up_if_the_limit_stays(tmp_path, limit):
    e = make(tmp_path, "A", "B", "C", parallel=1)
    assert finish(e) == {"A": "done", "B": "idle", "C": "idle"}
    assert limit.tried == ["A", "B", "B"] and "later" in e.notice and e.cancelled


def test_abort_works_during_the_pause(tmp_path, limit, monkeypatch):
    monkeypatch.setattr(engine, "PAUSE", 60)
    e = make(tmp_path, "A", "B", parallel=1)
    e.start(list(e.tracks))
    until(lambda: "Continuing" in e.notice)
    e.cancel()
    assert e.wait(2)
    assert e.states["B"].status == "idle" and e.notice == ""


@pytest.mark.parametrize("change, cores, songs", [
    ({}, 8, 4), ({"parallel": 2}, 8, 2),
    ({"accelerate": True}, 8, 16), ({"accelerate": True}, 64, 16), ({"accelerate": True}, 4, 8), ({"accelerate": True}, None, 4),
    ({"accelerate": True, "parallel": 8}, 2, 8),  # never slower
    ({"accelerate": True, "cookies": "/c.txt"}, 8, 4)])  # YouTube bans accounts that go too fast
def test_how_many_songs_at_once(monkeypatch, change, cores, songs):
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    assert engine.songs_at_once(Settings(**change)) == songs


def test_cover_and_lyrics_are_fetched_during_the_download(tmp_path, offline, monkeypatch):  # noqa: F811
    fetched = threading.Barrier(3)
    cover, lyrics, download = audio.fetch_cover, audio.fetch_lyrics, sources.download

    def meanwhile(work):
        def wrapped(*args):
            fetched.wait(5)  # breaks unless all three run at the same time
            return work(*args)
        return wrapped
    monkeypatch.setattr(audio, "fetch_cover", meanwhile(cover))
    monkeypatch.setattr(audio, "fetch_lyrics", meanwhile(lyrics))
    monkeypatch.setattr(sources, "download", meanwhile(download))
    assert finish(make(tmp_path, "One")) == {"One": "done"}
