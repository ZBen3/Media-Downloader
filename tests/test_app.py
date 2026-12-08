import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from mutagen import File
from mutagen.id3 import ID3

from spotify_downloader import audio, engine as engine_mod, files, match, settings, sources, spotify
from spotify_downloader.engine import Engine
from spotify_downloader.library import INDEX, Library, safe_name
from spotify_downloader.models import Candidate, Collection, Track
from spotify_downloader.settings import Settings

mac = pytest.mark.skipif(sys.platform != "darwin", reason="needs a Mac")


def track(title="Song", artists=("Band",), duration=200.0, **kw):
    return Track(id=kw.pop("id", title), title=title, artists=list(artists), duration=duration, **kw)


def cand(title, artist, duration, source="ytmusic", **kw):
    return Candidate("https://x/" + title, title, [artist], duration, source, **kw)


# --- Matching ---

@pytest.mark.parametrize("want, got", [
    (track("Bohemian Rhapsody - Remastered 2011", ["Queen"], 354), cand("Bohemian Rhapsody", "Queen", 355)),
    (track("Back In Black", ["AC/DC"], 255), cand("AC/DC - Back In Black (Official 4K Video)", "AC/DC", 254, "youtube")),
    (track("Halo", ["Beyoncé"], 261), cand("Beyonce - Halo (Official Audio)", "beyonceVEVO", 262, "youtube")),
    (track("Stay (with Justin Bieber)", ["The Kid LAROI", "Justin Bieber"], 141), cand("STAY", "The Kid LAROI", 142)),
    (track("夕焼け", ["海の音"], 200), cand("海の音「夕焼け」Music Video", "海の音", 203, "youtube")),
    (track("Hello - Live", ["Adele"], 300), cand("Hello (Live)", "Adele", 301)),
    (track("Live and Let Die", ["Wings"], 192), cand("Live And Let Die", "Wings", 193)),
])
def test_right_song_is_accepted(want, got):
    assert match.score(want, got) >= match.ACCEPT


@pytest.mark.parametrize("want, got", [
    (track("Hello", ["Adele"], 295), cand("Hello (Live at the NRJ Awards)", "Adele", 296)),
    (track("Hello", ["Adele"], 295), cand("Hello", "Lionel Richie", 295)),
    (track("Hello", ["Adele"], 295), cand("Hello (Adele Cover)", "Somebody", 295, "youtube")),
    (track("Hello", ["Adele"], 295), cand("Adele - Hello [1 Hour]", "Adele", 3600, "youtube")),
    (track("Hello", ["Adele"], 295), cand("Hello", "Adele", 30, "soundcloud")),
    (track("Hello", ["Adele"], 295), cand("Skyfall", "Adele", 295)),
    (track("Hello", ["Adele"], 295), cand("Hello (sped up)", "Adele", 290)),
    (track("Hello - Remix", ["Adele"], 295), cand("Hello", "Adele", 295)),
])
def test_wrong_song_is_not(want, got):
    assert match.score(want, got) < match.ACCEPT


def test_explicit_version_wins_over_clean():
    t = track("Song", explicit=True)
    best = match.rank(t, [cand("Song", "Band", 200, explicit=False), cand("Song", "Band", 200, explicit=True)])[0]
    assert best.explicit


# --- Links ---

@pytest.mark.parametrize("text, expected", [
    ("https://open.spotify.com/collection/tracks", ("liked", "")),
    ("https://open.spotify.com/playlist/37i9dQZF1DX?si=abc", ("playlist", "37i9dQZF1DX")),
    ("https://open.spotify.com/intl-de/album/4aawyAB9vmq", ("album", "4aawyAB9vmq")),
    ("open.spotify.com/track/11dFghVXANM", ("track", "11dFghVXANM")),
    ("spotify:track:11dFghVXANM", ("track", "11dFghVXANM")),
    ("https://youtube.com/watch?v=x", None),
    ("https://evil.com/open.spotify.com/track/abc", None),
])
def test_parse_link(text, expected):
    assert spotify.parse_link(text) == expected


def test_unsupported_spotify_link():
    with pytest.raises(spotify.SpotifyError):
        spotify.parse_link("https://open.spotify.com/artist/abc")


# --- Files ---

def test_csv_formats(tmp_path):
    p = tmp_path / "Mix.csv"
    p.write_text("﻿Track Name,Artist Name(s),Track Duration (ms),Track URI\n"
                 "One,A;B,61000,spotify:track:" + "a" * 22 + "\n,,,\n", "utf-8")
    c = files.load_csv(p)
    assert (c.name, c.tracks[0].artists, c.tracks[0].duration, c.tracks[0].id) == ("Mix", ["A", "B"], 61, "a" * 22)
    p.write_text("name,artist,time\nTwo,C,3:20\n", "utf-8")
    assert files.load_csv(p).tracks[0].duration == 200
    p.write_text("foo,bar\n1,2\n", "utf-8")
    with pytest.raises(sources.SourceError):
        files.load_csv(p)


# --- Library ---

def test_safe_name():
    assert safe_name("AC/DC: Live?") == "AC_DC_ Live_"
    assert safe_name("../..") == "_"
    assert len(safe_name("é" * 400).encode()) <= 200


def test_library_never_overwrites_other_songs(tmp_path):
    new = tmp_path / "new"
    new.write_text("new")
    folder = tmp_path / "Mix"
    lib = Library(folder)
    first = lib.add(track(id="1"), "mp3", new)
    second = lib.add(track(id="2"), "mp3", new)
    assert (first.name, second.name) == ("Song - Band.mp3", "Song - Band (2).mp3")
    assert Library(folder).find(track(id="2"), "mp3") == second
    assert lib.add(track(id="1"), "mp3", new) == first
    first.unlink()
    assert lib.find(track(id="1"), "mp3") is None


def test_library_recognises_version_1_files_and_bad_index(tmp_path):
    (tmp_path / "Back in Black - AC_DC.mp3").write_text("x")
    assert Library(tmp_path).find(track("Back in Black", ["AC/DC"]), "mp3")
    (tmp_path / INDEX).write_text(json.dumps({"Song:mp3": {"file": "../secret"}}))
    assert Library(tmp_path).find(track(), "mp3") is None
    (tmp_path / INDEX).unlink()  # Windows doesn't write to hidden files
    (tmp_path / INDEX).write_text("[1")
    Library(tmp_path)


# --- Settings ---

def test_theme_follows_the_mac_until_chosen():
    s = settings.Settings()
    assert s.theme == "auto"
    s.update({"theme": "dark"})
    s.update({"theme": "purple"})
    assert s.theme == "dark"


def test_settings_reject_nonsense(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    s = Settings()
    s.update({"format": "exe", "parallel": 99, "lyrics": "yes", "folder": "/x", "junk": 1})
    assert (s.format, s.parallel, s.lyrics, s.folder) == ("mp3", 8, True, "/x")
    s.save()
    assert Settings.load() == s
    if sys.platform != "win32":  # there the home folder itself is private
        assert (tmp_path / "settings.json").stat().st_mode & 0o777 == 0o600


# --- Audio and engine, with ffmpeg but no network ---

@pytest.fixture(scope="module")
def tone(tmp_path_factory):
    p = tmp_path_factory.mktemp("tone") / "tone.webm"
    subprocess.run([audio.ffmpeg_path(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "libopus", str(p)], check=True)
    return p


@pytest.fixture
def offline(monkeypatch, tone):
    """Replaces the network; returns the dict that controls each song."""
    plan = {}

    def find(t, *a, **k):
        return [cand(t.title, t.artists[0], t.duration)] if plan.get(t.title) != "unsure" else [cand("Other", "X", 9)]

    def download(url, folder, prefer, cookies, progress, cancelled):
        what = plan.get(url.rsplit("/", 1)[1])
        if isinstance(what, Exception):
            raise what
        if what == "slow":
            while not cancelled():
                time.sleep(0.01)
            raise sources.Cancelled
        out = folder / "audio.webm"
        out.write_bytes(tone.read_bytes())
        return out

    def rank_passthrough(t, *a, **k):
        return match.rank(t, find(t))

    monkeypatch.setattr(sources, "find", rank_passthrough)
    monkeypatch.setattr(sources, "download", download)
    monkeypatch.setattr(audio, "fetch_cover", lambda url: b"\xff\xd8\xff" + b"0" * 50)
    monkeypatch.setattr(audio, "fetch_lyrics", lambda t: ("words", "[00:01.00] words"))
    return plan


def make(tmp_path, *titles, **kw):
    c = Collection("My: Mix", "playlist", [track(t, ["AC/DC"], 2) for t in titles])
    return Engine(c, Settings(folder=str(tmp_path), **kw))


def finish(e, ids=None):
    e.start(ids or list(e.tracks))
    assert e.wait(30)
    return {id: s.status for id, s in e.states.items()}


@pytest.mark.parametrize("fmt, codec", [("mp3", "mp3"), ("m4a", "aac"), ("opus", "opus"), ("flac", "flac"), ("alac", "alac")])
def test_formats_and_tags(tmp_path, offline, fmt, codec):
    e = make(tmp_path, "One", format=fmt)
    assert finish(e) == {"One": "done"}
    path = Path(e.states["One"].path)
    assert path.parent.name == "My_ Mix"
    assert audio._codec(path) == codec
    assert audio.length(path) == pytest.approx(2, abs=0.2)
    if fmt == "mp3":
        tags = ID3(path)
        assert tags["TPE1"].text == ["AC/DC"] and tags.getall("APIC") and tags.getall("USLT")
    else:
        f = File(path)
        key = "\xa9ART" if path.suffix == ".m4a" else "artist"
        assert f[key] == ["AC/DC"]
        assert f.get("covr") or getattr(f, "pictures", None) or f.get("metadata_block_picture")


def make_media(path, *args):
    subprocess.run([audio.ffmpeg_path(), "-loglevel", "error", *args, str(path)], check=True)
    return path


SINE, PICTURE = ("-f", "lavfi", "-i", "sine=d=2"), ("-f", "lavfi", "-i", "testsrc=d=2:s=64x64")


@pytest.mark.parametrize("name, args", [
    ("a.mp4", (*PICTURE, *SINE, "-c:v", "libx264", "-c:a", "aac")), ("a.webm", (*PICTURE, *SINE, "-c:v", "libvpx", "-c:a", "libvorbis")),
    ("a.ts", (*SINE, "-c:a", "aac")), ("a.aac", SINE), ("a.mp3", SINE), ("a.ogg", (*SINE, "-c:a", "libopus")), ("a.flac", SINE),
    ("a.wav", SINE), ("b.wav", (*SINE, "-c:a", "pcm_s24le")), ("b.mp4", (*SINE, "-c:a", "eac3"))])
def test_what_sites_offer_can_be_converted(tmp_path, name, args):
    out = audio.convert(make_media(tmp_path / name, *args), "mp3", "best", lambda: False)
    assert audio.length(out) == pytest.approx(2, abs=0.2)


def test_converter_refuses_what_songs_never_use(tmp_path):
    """Most of ffmpeg's security holes are in its hundreds of rare formats."""
    song = make_media(tmp_path / "song.mp3", *SINE)
    (tmp_path / "list.webm").write_text(f"ffconcat version 1.0\nfile {song.name}\n")  # reads other files
    for src in (tmp_path / "list.webm", make_media(tmp_path / "rare.mka", *SINE, "-c:a", "wavpack")):
        with pytest.raises(sources.SourceError):
            audio.convert(src, "mp3", "best", lambda: False)


def test_covers(tmp_path, monkeypatch):
    def fetch(name, *args):
        data = make_media(tmp_path / name, *PICTURE, "-frames:v", "1", *args).read_bytes()
        monkeypatch.setattr(audio.requests, "get", lambda url, timeout: SimpleNamespace(content=data, raise_for_status=lambda: None))
        return audio.fetch_cover("https://x/")

    assert fetch("a.webp", "-c:v", "libwebp")[:3] == b"\xff\xd8\xff"
    assert fetch("a.gif") is None


def test_timed_lyrics_go_next_to_the_song(tmp_path, offline):
    e = make(tmp_path, "One", "Two", lyrics=False, lrc_files=True)
    e.folder.mkdir()
    (e.folder / "Two - AC_DC.lrc").write_text("my own")
    finish(e)
    assert (e.folder / "One - AC_DC.lrc").read_text() == "[00:01.00] words"
    assert (e.folder / "Two - AC_DC.lrc").read_text() == "my own"
    assert not ID3(e.states["One"].path).getall("USLT")


def test_no_lyrics_files_unless_asked(tmp_path, offline):
    finish(make(tmp_path, "One"))
    assert not list(tmp_path.rglob("*.lrc"))


@mac
def test_mac_stays_awake_only_while_downloading(tmp_path, offline):
    def awake():
        held = subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True, errors="replace", check=True).stdout
        return any(f"pid {os.getpid()}(" in line and "PreventUserIdleSystemSleep" in line for line in held.splitlines())

    offline["One"] = "slow"
    e = make(tmp_path, "One")
    assert not awake()
    e.start(["One"])
    time.sleep(0.5)
    during = awake()
    e.cancel()
    assert e.wait(10)
    time.sleep(0.5)
    assert during and not awake()


def test_mixed_results_then_rerun_only_fetches_missing(tmp_path, offline):
    offline.update({"Bad": sources.SourceError("gone"), "Odd": "unsure"})
    assert finish(make(tmp_path, "Good", "Bad", "Odd")) == {"Good": "done", "Bad": "failed", "Odd": "review"}
    offline.clear()
    again = make(tmp_path, "Good", "Bad", "Odd")
    assert again.states["Good"].status == "saved"
    assert finish(again) == {"Good": "saved", "Bad": "done", "Odd": "done"}
    assert len(list(again.folder.glob("*.mp3"))) == 3


def test_stop_leaves_nothing_behind(tmp_path, offline):
    offline.update({"A": "slow", "B": "slow"})
    e = make(tmp_path, "A", "B", "C", parallel=2)
    e.start(list(e.tracks))
    time.sleep(0.2)
    e.cancel()
    assert e.wait(5)
    assert {s.status for s in e.states.values()} == {"idle"}
    assert list(e.folder.iterdir()) == []


def test_being_blocked_stops_the_run(tmp_path, offline):
    offline["A"] = sources.Blocked("slow down")
    e = make(tmp_path, "A", "B", "C", parallel=1)
    assert finish(e) == {"A": "failed", "B": "idle", "C": "idle"}
    assert e.notice == "slow down"


def test_preview_clips_are_refused(tmp_path, offline):
    e = make(tmp_path, "A")
    e.tracks["A"].duration = 200
    assert finish(e) == {"A": "failed"}


def test_apple_music_gets_each_song_once(tmp_path, offline, monkeypatch):
    calls = []
    monkeypatch.setattr(engine_mod.apple_music, "add", lambda name, paths: calls.append((name, [p.stem for p in paths])) or set(paths))
    finish(make(tmp_path, "B", "A", apple_music=True))
    finish(make(tmp_path, "B", "A", "C", apple_music=True))
    assert calls == [("My: Mix", ["B - AC_DC", "A - AC_DC"]), ("My: Mix", ["C - AC_DC"])]


@mac
def test_apple_music_script_compiles(tmp_path):
    src = tmp_path / "s.applescript"
    src.write_text(engine_mod.apple_music.SCRIPT)
    r = subprocess.run(["osacompile", "-o", str(tmp_path / "s.scpt"), str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_error_messages():
    assert isinstance(sources.explain(Exception("ERROR: [youtube] x: Sign in to confirm you’re not a bot")), sources.Blocked)
    assert isinstance(sources.explain(Exception("ERROR: [youtube] x: Sign in to confirm you're human. This helps protect our community")), sources.Blocked)
    assert not isinstance(sources.explain(Exception("ERROR: [youtube] x: Sign in to confirm your age")), sources.Blocked)
    assert str(sources.explain(Exception("ERROR: [youtube] abc: Odd thing"))) == "Odd thing"


def test_one_old_file_counts_for_only_one_of_two_songs_with_the_same_name(tmp_path):
    (tmp_path / "Song - Band.mp3").write_text("x")
    lib = Library(tmp_path)
    assert lib.find(track(id="1"), "mp3")
    assert lib.find(track(id="2"), "mp3") is None
    assert lib.find(track(id="1"), "mp3")


def test_big_playlists_are_checked_quickly(tmp_path):
    many = [track(f"Song {i}") for i in range(5000)]
    (tmp_path / INDEX).write_text(json.dumps({f"old{i}:mp3": {"file": f"old{i}.mp3"} for i in range(5000)}))
    lib = Library(tmp_path)
    start = time.perf_counter()
    for t in many:
        lib.find(t, "mp3")
    assert time.perf_counter() - start < 1
