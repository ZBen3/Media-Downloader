"""The .m3u8 file that keeps a playlist's order for other players."""

import os
import stat
import sys

from test_app import offline, tone, track  # noqa: F401 (fixtures)

from spotify_downloader.engine import Engine
from spotify_downloader.library import INDEX, Library
from spotify_downloader.models import Collection
from spotify_downloader.settings import Settings


def run(tmp_path, titles, only=None, **kw):
    c = Collection("Mix", kw.pop("kind", "playlist"), [track(t, duration=2) for t in titles], **kw)
    e = Engine(c, Settings(folder=str(tmp_path), lyrics=False))
    e.start([i for i, t in e.tracks.items() if only is None or t.title in only])
    assert e.wait(60)


def files(tmp_path):
    return [line for line in (tmp_path / "Mix" / "Mix.m3u8").read_text("utf-8").splitlines() if line[0] != "#"]


def test_songs_are_in_playlist_order(tmp_path, offline):  # noqa: F811
    run(tmp_path, ["B", "A", "C"], only=["A", "B"])
    text = (tmp_path / "Mix" / "Mix.m3u8").read_text("utf-8")
    assert text.startswith("#EXTM3U\n") and "#EXTINF:2,Band - B\nB - Band.mp3\n" in text
    assert files(tmp_path) == ["B - Band.mp3", "A - Band.mp3"]
    run(tmp_path, ["C", "B", "A"])
    assert files(tmp_path) == ["C - Band.mp3", "B - Band.mp3", "A - Band.mp3"]


def test_names_starting_with_a_hash_are_not_comments(tmp_path, offline):  # noqa: F811
    run(tmp_path, ["#1"])
    assert files(tmp_path) == ["./#1 - Band.mp3"]


def test_a_list_cut_short_keeps_the_songs_it_does_not_show(tmp_path, offline):  # noqa: F811
    run(tmp_path, ["A", "B", "C"])
    (tmp_path / "Mix" / "C - Band.mp3").unlink()
    run(tmp_path, ["D", "A"], notice="Only the first songs.")
    assert files(tmp_path) == ["D - Band.mp3", "A - Band.mp3", "B - Band.mp3"]


def test_someone_elses_playlist_file_is_left_alone(tmp_path, offline):  # noqa: F811
    (tmp_path / "Mix").mkdir()
    (tmp_path / "Mix" / "Mix.m3u8").write_text("mine")
    run(tmp_path, ["A"])
    assert (tmp_path / "Mix" / "Mix.m3u8").read_text() == "mine"


def test_single_songs_get_none(tmp_path, offline):  # noqa: F811
    run(tmp_path, ["A"], kind="track")
    assert not list(tmp_path.rglob("*.m3u8"))


def hidden(path):
    s = os.stat(path)
    return s.st_file_attributes & 6 == 6 if sys.platform == "win32" else bool(s.st_flags & stat.UF_HIDDEN)


def test_the_apps_own_files_are_hidden(tmp_path, offline):  # noqa: F811
    for titles in (["A"], ["A", "B"]):  # the second time they are replaced, which Windows makes harder for hidden files
        run(tmp_path, titles)
        assert files(tmp_path) == [f"{t} - Band.mp3" for t in titles]
        assert {p.name for p in (tmp_path / "Mix").iterdir() if hidden(p)} == {"Mix.m3u8", INDEX}


def test_files_from_older_versions_are_hidden_once_the_playlist_is_opened(tmp_path):
    (tmp_path / "Mix.m3u8").write_text("#EXTM3U\n# Made by Spotify Downloader\n", "utf-8")
    (tmp_path / "Mine.m3u8").write_text("#EXTM3U\n", "utf-8")
    (tmp_path / INDEX).write_text("{}")
    Library(tmp_path)
    assert {p.name for p in tmp_path.iterdir() if hidden(p)} == {"Mix.m3u8", INDEX}
