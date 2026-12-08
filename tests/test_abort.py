"""Abort must not wait for the network, and lyrics must survive a busy server."""

import threading
import time
from types import SimpleNamespace

import pytest
from test_app import make, offline, tone, track  # noqa: F401 (fixtures)

from spotify_downloader import audio, settings, sources
from spotify_downloader.settings import Settings


@pytest.fixture
def stuck():
    """A network call that hangs until the test is over."""
    release, reached = threading.Event(), threading.Event()

    def call(*a, **k):
        reached.set()
        release.wait(20)
        return {}
    yield SimpleNamespace(call=call, reached=reached, release=release)
    release.set()


def abort(e, stuck):
    e.start(["One"])
    assert stuck.reached.wait(10)
    e.cancel()
    assert e.wait(1)
    assert e.states["One"].status == "idle"


def test_abort_during_a_slow_download(tmp_path, offline, stuck, monkeypatch):  # noqa: F811
    folders = []
    monkeypatch.setattr(sources.yt_dlp.YoutubeDL, "extract_info", stuck.call)
    monkeypatch.setattr(sources, "download", lambda url, folder, *a: folders.append(folder) or REAL_DOWNLOAD(url, folder, *a))
    abort(make(tmp_path, "One"), stuck)
    folders[0].mkdir()  # what yt-dlp does when it carries on
    (folders[0] / "audio.part").write_text("x")
    stuck.release.set()
    for _ in range(100):
        if not folders[0].exists():
            break
        time.sleep(0.02)
    assert not folders[0].exists()


def test_abort_during_a_slow_search(tmp_path, offline, stuck, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sources, "find", REAL_FIND)
    monkeypatch.setattr(sources, "_search_one", stuck.call)
    abort(make(tmp_path, "One", source="youtube"), stuck)


@pytest.mark.parametrize("step", ["fetch_lyrics", "fetch_cover"])
def test_abort_while_fetching_extras(tmp_path, offline, stuck, monkeypatch, step):  # noqa: F811
    monkeypatch.setattr(audio, step, stuck.call)
    abort(make(tmp_path, "One"), stuck)
    assert not list(tmp_path.rglob("*.mp3"))


def test_lyrics_are_on_by_default():
    assert Settings().lyrics


def test_timed_lyrics_are_off_even_if_version_1_70_saved_them_as_on():
    (settings.DATA_DIR / "settings.json").write_text('{"timed_lyrics": true}')
    assert not Settings.load().lrc_files


def test_lyrics_wait_when_the_server_is_busy(monkeypatch):
    busy = SimpleNamespace(ok=False, status_code=429, headers={"retry-after": "0"})
    good = SimpleNamespace(ok=True, status_code=200, headers={}, json=lambda: {"plainLyrics": "la", "syncedLyrics": "[00:01.00] la"})
    answers = [busy, busy, good]
    monkeypatch.setattr(audio.requests, "get", lambda *a, **k: answers.pop(0))
    assert REAL_LYRICS(track()) == ("la", "[00:01.00] la")


def test_lyrics_give_up_in_the_end(monkeypatch):
    asked = []
    busy = SimpleNamespace(ok=False, status_code=429, headers={"retry-after": "0"})
    monkeypatch.setattr(audio.requests, "get", lambda *a, **k: asked.append(1) or busy)
    assert REAL_LYRICS(track()) == ("", "")
    assert len(asked) == 5


REAL_DOWNLOAD, REAL_FIND, REAL_LYRICS = sources.download, sources.find, audio.fetch_lyrics
