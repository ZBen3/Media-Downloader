"""Reading Spotify's public pages. There is no login."""

import json
from types import SimpleNamespace

import pytest
from test_app import finish, make, offline, tone  # noqa: F401 (fixtures)

from spotify_downloader import engine as engine_mod, settings, sources, spotify
from spotify_downloader.models import Candidate, Collection
from spotify_downloader.engine import Engine


def song(id, artists="AC/DC", **kw):
    return {"uri": f"spotify:track:{id}", "title": id.upper(), "subtitle": artists, "duration": 61000,
            "isExplicit": True, "entityType": "track"} | kw


@pytest.fixture
def site(monkeypatch):
    """Serves one entity on the embed page and a song count on the normal page."""
    web = SimpleNamespace(entity=None, count=None, html=None, asked=[])

    def get(url, **k):
        web.asked.append(url)
        if "/embed/" in url:
            props = {"state": {"data": {"entity": web.entity}}} if web.entity else {"status": 404}
            body = json.dumps({"props": {"pageProps": props}})
            return SimpleNamespace(text=web.html or f'<script id="__NEXT_DATA__" type="application/json">{body}</script>', status_code=200)
        return SimpleNamespace(text=f'<meta name="music:song_count" content="{web.count}"/>' if web.count else "", status_code=200)
    monkeypatch.setattr(spotify.requests, "get", get)
    return web


IMAGES = {"image": [{"url": "small", "maxHeight": 64}, {"url": "big", "maxHeight": 640}, {"url": "mid", "maxHeight": 300}]}


def test_playlist(site):
    site.entity = {"name": "Mix", "visualIdentity": IMAGES, "trackList": [
        song("a", "Tyler, The Creator,\u00a0Kali Uchis"), song("e", entityType="episode"), song("a"), song("b")]}
    site.count = 4
    c = spotify.load("playlist", "p")
    assert (c.name, c.kind, c.cover, c.skipped, c.notice) == ("Mix", "playlist", "big", 2, "")
    a = c.tracks[0]
    assert [t.id for t in c.tracks] == ["a", "b"]
    assert (a.title, a.artists, a.duration, a.explicit, a.album) == ("A", ["Tyler, The Creator", "Kali Uchis"], 61, True, "")


def test_album_songs_know_their_album(site):
    site.entity = {"name": "LP", "subtitle": "Band", "visualIdentity": IMAGES, "trackList": [song("a"), song("b")]}
    t = spotify.load("album", "x").tracks[1]
    assert (t.album, t.album_artists, t.number, t.cover) == ("LP", ["Band"], 2, "big")


def test_single_song(site):
    site.entity = {"name": "Hit", "title": "Hit", "uri": "spotify:track:h", "artists": [{"name": "A"}, {"name": "B"}], "duration": 2000,
                   "isExplicit": False, "releaseDate": {"isoString": "2020-03-20T00:00:00Z"}, "visualIdentity": IMAGES}
    c = spotify.load("track", "h")
    t = c.tracks[0]
    assert (c.kind, t.id, t.title, t.artists, t.duration, t.date, t.cover) == ("track", "h", "Hit", ["A", "B"], 2, "2020-03-20", "big")


def test_long_playlist_says_what_is_missing(site):
    site.entity = {"name": "Long", "visualIdentity": {}, "trackList": [song(f"s{i}") for i in range(100)]}
    site.count = 743
    c = spotify.load("playlist", "p")
    assert c.skipped == 0
    assert "first 100" in c.notice and "743" in c.notice and ".csv" in c.notice


def test_long_playlist_without_a_count(site):
    site.entity = {"name": "Long", "visualIdentity": {}, "trackList": [song(f"s{i}") for i in range(100)]}
    assert "first 100" in spotify.load("playlist", "p").notice


def test_the_notice_reaches_the_window(tmp_path, site):
    site.entity = {"name": "Long", "visualIdentity": {}, "trackList": [song(f"s{i}") for i in range(100)]}
    assert "first 100" in Engine(spotify.load("playlist", "p"), settings.Settings(folder=str(tmp_path))).notice


def test_private_or_missing(site):
    with pytest.raises(spotify.SpotifyError, match="private"):
        spotify.load("playlist", "p")


def test_changed_page_is_explained(site):
    site.html = "<html>something new</html>"
    with pytest.raises(spotify.SpotifyError, match="new version"):
        spotify.load("playlist", "p")


def test_album_comes_from_the_match_when_spotify_gives_none(tmp_path, offline, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(sources, "find", lambda t, *a, **k: [Candidate("https://x/One", "One", ["AC/DC"], 2, "ytmusic", album="LP", score=1)])
    monkeypatch.setattr(engine_mod.audio, "tag", lambda file, track, *a: seen.append(track.album))
    finish(make(tmp_path, "One"))
    assert seen == ["LP"]


def test_login_kept_by_older_versions_is_deleted():
    (settings.DATA_DIR / "token.json").write_text("{}")
    settings.Settings.load()
    assert not (settings.DATA_DIR / "token.json").exists()


def test_playlist_without_a_name(site):
    site.entity = {"name": "", "trackList": [song("a")]}
    assert spotify.load("playlist", "p").name == "Playlist"
