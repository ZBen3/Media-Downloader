"""The optional Spotify login, which opens long and private playlists."""

import json
import sys
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from spotify_downloader import account, gui, load, settings, spotify
from spotify_downloader.models import Collection, Track

PLAYLIST = "https://open.spotify.com/playlist/p"


def answer(data, status=200):
    return SimpleNamespace(json=lambda: data, status_code=status, ok=status < 400, headers={})


def save_token(**changes):
    settings.write_private(settings.DATA_DIR / "token.json", json.dumps(
        {"access_token": "old", "refresh_token": "r", "expires_in": 3600, "obtained_at": int(time.time())} | changes))


def song(n, **changes):
    return {"track": {"id": f"s{n}", "name": f"Song {n}", "artists": [{"name": "A"}], "duration_ms": 1000, "type": "track",
                      "album": {"name": "LP", "images": [{"url": "c"}], "release_date": "2020"}} | changes}


@pytest.fixture
def public(monkeypatch):
    """Spotify's public page, which says whether it was read by someone logged in."""
    seen = []

    def read(kind, id, logged_in=False):
        seen.append(logged_in)
        return Collection("Public", kind, [Track("x", "X", ["A"])])
    monkeypatch.setattr(spotify, "load", read)
    return seen


@pytest.fixture
def api(monkeypatch):
    """Spotify's API, with a playlist of 250 songs, one podcast episode and one repeat."""
    items = [song(n) for n in range(250)] + [song(900, type="episode"), song(3)]

    def get(url, params=None, headers=None, **k):
        assert headers["Authorization"] in ("Bearer old", "Bearer new")
        start = int(parse_qs(urlparse(url).query).get("offset", ["0"])[0])
        page = {"items": items[start:start + 100],
                "next": f"{account.API}/playlists/p/tracks?offset={start + 100}" if start + 100 < len(items) else None}
        return answer(page if start else {"name": "Long", "images": [], "tracks": page})
    monkeypatch.setattr(account.requests, "get", get)


def test_whole_playlist_is_read_when_logged_in(api, public):
    save_token()
    c = load.load(PLAYLIST)
    assert (c.name, len(c.tracks), c.skipped, c.notice, c.link) == ("Long", 250, 2, "", PLAYLIST)
    assert (c.tracks[0].album, c.tracks[0].cover) == ("LP", "c")
    assert public == []


def test_public_page_is_used_without_a_login(public):
    assert load.load(PLAYLIST).name == "Public"
    assert public == [False]


def test_public_page_is_used_for_lists_the_login_cannot_read(public, monkeypatch):
    save_token()
    monkeypatch.setattr(account.requests, "get", lambda *a, **k: answer({}, 404))
    assert load.load(PLAYLIST).name == "Public"
    assert public == [True]


def test_old_login_is_renewed_without_asking(api, public, monkeypatch):
    save_token(obtained_at=0)
    monkeypatch.setattr(account.requests, "post", lambda *a, **k: answer({"access_token": "new", "expires_in": 3600}))
    assert len(load.load(PLAYLIST).tracks) == 250
    kept = json.loads((settings.DATA_DIR / "token.json").read_text())
    assert (kept["access_token"], kept["refresh_token"]) == ("new", "r")


def test_a_login_spotify_no_longer_accepts_is_dropped(public, monkeypatch):
    save_token(obtained_at=0)
    monkeypatch.setattr(account.requests, "post", lambda *a, **k: answer({}, 400))
    assert load.load(PLAYLIST).name == "Public"
    assert public == [False] and not account.logged_in()


def test_liked_songs_ask_for_a_login():
    with pytest.raises(spotify.SpotifyError, match="log in to Spotify"):
        load.load("https://open.spotify.com/collection/tracks")


def test_starting_the_app_keeps_the_login():
    save_token()
    settings.Settings.load()
    assert account.logged_in()


def wait(api):
    for _ in range(100):
        if not api.poll(0, 0)["login"]:
            return api.poll(0, 0)
        time.sleep(0.05)
    raise TimeoutError


def test_logging_in_from_the_window(monkeypatch):
    """The real login, with a stand-in for the browser and Spotify's answer."""
    sent = {}

    def browser(url):
        q = parse_qs(urlparse(url).query)
        sent.update(q)
        get = requests.Session().get
        assert "Waiting" in get(account.REDIRECT, params={"code": "evil", "state": "wrong"}, timeout=5).text
        get(account.REDIRECT, params={"code": "good", "state": q["state"][0]}, timeout=5)

    def post(url, data, **k):
        assert data["code"] == "good" and data["code_verifier"]
        return answer({"access_token": "new", "refresh_token": "r", "expires_in": 3600})
    monkeypatch.setattr(account.webbrowser, "open", lambda url: __import__("threading").Thread(target=browser, args=(url,)).start())
    monkeypatch.setattr(account.requests, "post", post)
    api = gui.Api()
    assert api.poll(0, 0)["account"] is False
    api.log_in()
    state = wait(api)
    assert (state["account"], state["login_error"]) == (True, "")
    assert sent["code_challenge_method"] == ["S256"]
    if sys.platform != "win32":
        assert (settings.DATA_DIR / "token.json").stat().st_mode & 0o777 == 0o600
    api.log_out()
    assert api.poll(0, 0)["account"] is False


def test_cancelled_login_can_be_started_again(monkeypatch):
    monkeypatch.setattr(account.webbrowser, "open", lambda url: None)
    api = gui.Api()
    api.log_in()
    time.sleep(0.2)
    api.cancel_log_in()
    api.log_in()
    time.sleep(1)
    state = api.poll(0, 0)
    api.cancel_log_in()
    assert (state["login"], state["login_error"]) == (True, "")


def test_failed_login_is_explained(monkeypatch):
    def refuse(cancelled):
        raise spotify.SpotifyError("Spotify login timed out. Try again.")
    monkeypatch.setattr(account, "log_in", refuse)
    api = gui.Api()
    api.log_in()
    assert wait(api)["login_error"] == "Spotify login timed out. Try again."


def settled(api):
    for _ in range(100):
        state = api.poll(0, 0)
        if not (state["loading"] or state["login"] or state["running"]):
            return state
        time.sleep(0.05)
    raise TimeoutError


@pytest.fixture
def lists(monkeypatch):
    """Long playlists are cut short, and private ones refused, until the user logs in."""
    opened = []

    def read(text, *a):
        opened.append(text)
        if text == "private" and not account.logged_in():
            raise spotify.NeedsLogin("Private.")
        notice = "Only 100." if text == "long" and not account.logged_in() else ""
        return Collection(text, "playlist", [Track("x", "X", ["A"])], notice=notice, link=text)
    monkeypatch.setattr(gui, "load", read)
    monkeypatch.setattr(account, "log_in", lambda cancelled: save_token())
    return opened


@pytest.mark.parametrize("link", ["long", "private"])
def test_login_is_offered_and_reloads_the_list(lists, link):
    api = gui.Api()
    api.open(link)
    assert settled(api)["ask_login"] is True
    api.log_in()
    time.sleep(0.2)
    state = settled(api)
    assert lists == [link, link]
    assert (state["ask_login"], state["notice"], state["error"]) == (False, "", "")


def test_login_is_not_offered_when_it_would_not_help(lists):
    api = gui.Api()
    api.open("long")
    settled(api)
    api.open("short")
    assert settled(api)["ask_login"] is False
    api.log_in()  # from Settings
    time.sleep(0.2)
    settled(api)
    assert lists == ["long", "short"]


def test_login_is_offered_when_a_saved_playlist_is_cut_short(lists, tmp_path):
    api = gui.Api()
    api._playlists = {"long": {"name": "Long", "folder": str(tmp_path), "skip": ["x"], "format": "mp3"}}
    api.update_all()
    state = settled(api)
    assert state["ask_login"] is True and "Only 100." in state["notice"]
    api.log_in()
    time.sleep(0.2)
    assert settled(api)["notice"] == ""  # it no longer applies


def test_private_playlist_needs_a_login(monkeypatch):
    page = '<script id="__NEXT_DATA__">{"props": {"pageProps": {"status": 404}}}</script>'
    monkeypatch.setattr(spotify.requests, "get", lambda *a, **k: SimpleNamespace(text=page, status_code=200))
    for link in (PLAYLIST, "https://open.spotify.com/collection/tracks"):
        with pytest.raises(spotify.NeedsLogin):
            load.load(link)
