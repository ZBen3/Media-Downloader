"""The optional Spotify login. Everyone uses their own account, and the login stays on their computer.
It opens playlists of any length, private playlists and Liked Songs."""

import base64
import hashlib
import json
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import settings
from .models import Collection, Track, dedupe, fallback_id
from .spotify import SpotifyError

API = "https://api.spotify.com/v1"
TOKEN_URL = "https://accounts.spotify.com/api/token"

# Exportify's public client ID. This redirect address is registered with it, so
# neither can be changed on its own.
CLIENT_ID = "9950ac751e34487dbbe027c4fd7f8e99"
PORT = 3000
REDIRECT = f"http://127.0.0.1:{PORT}/"
SCOPES = "playlist-read-private playlist-read-collaborative user-library-read"

_token_lock = threading.Lock()


class Unavailable(Exception):
    """The login can't be used for this list. Its public page may still work."""


def _file() -> Path:
    return settings.DATA_DIR / "token.json"


def _store(token: dict, refresh: str = "") -> str:
    token.setdefault("refresh_token", refresh)
    token["obtained_at"] = int(time.time())
    settings.write_private(_file(), json.dumps(token))
    return token["access_token"]


def _token_request(**data) -> dict:
    try:
        r = requests.post(TOKEN_URL, data={"client_id": CLIENT_ID, **data}, timeout=30)
    except requests.RequestException as e:
        raise SpotifyError("Couldn't reach Spotify. Check your internet connection.") from e
    if r.status_code >= 500 or r.status_code == 429:
        raise SpotifyError("Spotify is having trouble right now. Try again in a minute.")
    return r.json() if r.ok else {}


def logged_in() -> bool:
    return _file().exists()


def log_out() -> None:
    _file().unlink(missing_ok=True)


def log_in(cancelled: Callable[[], bool]) -> None:
    """Let the user log in to their own account in their browser. Returns when they have."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    answer: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass

        def do_GET(self):
            query = parse_qs(urlparse(self.path).query)
            if query.get("state") == [state]:
                answer.update({k: v[0] for k, v in query.items()})
            text = ("You're logged in. You can close this tab." if "code" in answer
                    else "Login was cancelled. You can close this tab." if "error" in answer
                    else "Waiting for Spotify…")
            body = (f"<!doctype html><meta charset=utf-8><title>Spotify Downloader</title>"
                    f"<body style='font:17px -apple-system,system-ui;display:grid;place-items:center;height:90vh'>{text}").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class Server(HTTPServer):
        allow_reuse_address = sys.platform != "win32"  # there it would share the port with another program

    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        raise SpotifyError(f"Another program is using port {PORT}, which the Spotify login needs. "
                           "Quit it and try again.") from e
    server.timeout = 0.5
    with server:
        webbrowser.open("https://accounts.spotify.com/authorize?" + urlencode({
            "response_type": "code", "client_id": CLIENT_ID, "scope": SCOPES, "redirect_uri": REDIRECT,
            "state": state, "code_challenge_method": "S256", "code_challenge": challenge,
        }))
        deadline = time.monotonic() + 300
        while not answer and time.monotonic() < deadline:
            if cancelled():
                return
            server.handle_request()
    if "code" not in answer:
        raise SpotifyError("Spotify login was cancelled." if answer else "Spotify login timed out. Try again.")
    token = _token_request(grant_type="authorization_code", code=answer["code"],
                           redirect_uri=REDIRECT, code_verifier=verifier)
    if "access_token" not in token:
        raise SpotifyError("Spotify didn't accept the login. Try again.")
    _store(token)


def _access_token(renew: bool = False) -> str:
    with _token_lock:
        try:
            token = json.loads(_file().read_text("utf-8"))
        except (OSError, ValueError):
            token = {}
        fresh = time.time() < token.get("obtained_at", 0) + int(token.get("expires_in", 3600)) - 60
        if token.get("access_token") and fresh and not renew:
            return token["access_token"]
        if refresh := token.get("refresh_token"):
            renewed = _token_request(grant_type="refresh_token", refresh_token=refresh)
            if "access_token" in renewed:
                return _store(renewed, refresh)
        log_out()  # Spotify no longer accepts it
        raise Unavailable


class _Client:
    def __init__(self, cancelled: Callable[[], bool]):
        self.cancelled = cancelled
        self.token = _access_token()

    def get(self, url: str, **params) -> dict:
        url = url if url.startswith(API + "/") else API + url
        renewed = False
        for attempt in range(6):
            if self.cancelled():
                raise SpotifyError("Cancelled.")
            try:
                r = requests.get(url, params=params or None, timeout=30,
                                 headers={"Authorization": f"Bearer {self.token}"})
            except requests.RequestException as e:
                if attempt < 2:
                    time.sleep(1)
                    continue
                raise SpotifyError("Couldn't reach Spotify. Check your internet connection.") from e
            if r.ok:
                return r.json()
            if r.status_code == 401 and not renewed:
                renewed = True
                self.token = _access_token(renew=True)
            elif r.status_code == 429:
                wait = int(r.headers.get("Retry-After", 1))
                if wait > 60:
                    raise SpotifyError(f"Spotify is limiting requests. Try again in {wait // 60 + 1} minutes.")
                time.sleep(wait + 1)
            elif r.status_code >= 500:
                time.sleep(1 + attempt)
            elif r.status_code in (403, 404):
                raise Unavailable
            else:
                raise SpotifyError(f"Spotify returned an error ({r.status_code}).")
        raise SpotifyError("Spotify isn't responding. Try again in a minute.")

    def pages(self, page: dict):
        while True:
            yield from page.get("items") or []
            if not page.get("next"):
                return
            page = self.get(page["next"])


def _image(album: dict) -> str:
    images = album.get("images") or []
    return images[0]["url"] if images else ""


def to_track(t: dict, album: dict | None = None) -> Track | None:
    """None for podcast episodes and songs Spotify no longer has details for."""
    if not t or t.get("type", "track") != "track" or not t.get("name"):
        return None
    album = album or t.get("album") or {}
    artists = [a["name"] for a in t.get("artists") or [] if a.get("name")]
    duration = (t.get("duration_ms") or 0) / 1000
    return Track(
        id=t.get("id") or fallback_id(t["name"], artists, duration),
        title=t["name"], artists=artists, album=album.get("name") or "",
        album_artists=[a["name"] for a in album.get("artists") or [] if a.get("name")],
        date=album.get("release_date") or "", cover=_image(album),
        disc=t.get("disc_number") or 1, number=t.get("track_number") or 0,
        duration=duration, explicit=t.get("explicit"),
    )


def load(kind: str, id: str, cancelled: Callable[[], bool]) -> Collection:
    api = _Client(cancelled)
    if kind == "track":
        track = to_track(api.get(f"/tracks/{id}"))
        if not track:
            raise SpotifyError("Spotify has no details for that song.")
        return Collection(track.title, "track", [track], track.cover)

    if kind == "album":
        album = api.get(f"/albums/{id}")
        name, cover = album["name"], _image(album)
        found = [to_track(t, album) for t in api.pages(album["tracks"])]
    else:
        if kind == "liked":
            name, cover = "Liked Songs", ""
            page = api.get("/me/tracks", limit=50)
        else:
            playlist = api.get(f"/playlists/{id}")
            name, cover = playlist.get("name") or "Playlist", _image(playlist)
            # Spotify is renaming tracks/track to items/item; accept both.
            page = playlist.get("tracks") or playlist.get("items")
            if not page:
                raise Unavailable
        found = [to_track(i.get("track") or i.get("item") or {}) for i in api.pages(page)]

    tracks = dedupe([t for t in found if t])
    if not tracks:
        raise SpotifyError("There are no songs in there.")
    return Collection(name, kind, tracks, cover or tracks[0].cover, skipped=len(found) - len(tracks))
