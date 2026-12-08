"""Read playlists, albums and songs from Spotify's public pages, without a login."""

import json
import re
from urllib.parse import urlparse

import requests

from .models import Collection, Track, dedupe, fallback_id

LOG_IN = "To get them all, log in to Spotify."
EXPORT = "To get them all, export a .csv with Exportify and click Open file."


class SpotifyError(Exception):
    """A message fit to show the user."""


class NeedsLogin(SpotifyError):
    """Logging in to Spotify would probably help."""


def parse_link(text: str) -> tuple[str, str] | None:
    """("playlist", id) and so on, or None if this isn't a Spotify link."""
    text = text.strip()
    if m := re.fullmatch(r"spotify:(playlist|album|track):([A-Za-z0-9]+)", text):
        return m[1], m[2]
    try:
        url = urlparse(text if "://" in text else "https://" + text)
    except ValueError:  # "[untitled]" looks like a broken address
        return None
    if url.hostname not in ("open.spotify.com", "play.spotify.com"):
        return None
    if re.search(r"/collection(?:/tracks)?/?$", url.path):
        return "liked", ""
    if m := re.search(r"/(playlist|album|track)/([A-Za-z0-9]+)", url.path):
        return m[1], m[2]
    raise SpotifyError("That Spotify link isn't a playlist, album or song.")


def expand(link: str) -> str:
    """The full address behind a short spotify.link one."""
    try:
        r = requests.get(link, timeout=20)
    except requests.RequestException as e:
        raise SpotifyError("Couldn't reach Spotify. Check your internet connection.") from e
    m = re.search(r"https://open\.spotify\.com/[\w/-]+", f"{r.url} {r.text}")
    if not m:
        raise SpotifyError("Couldn't follow that short link. Open it in a browser and copy the full one.")
    return m[0]


def _entity(kind: str, id: str) -> dict:
    """What Spotify's player for other websites knows about a playlist, album or song."""
    try:
        r = requests.get(f"https://open.spotify.com/embed/{kind}/{id}", timeout=30)
    except requests.RequestException as e:
        raise SpotifyError("Couldn't reach Spotify. Check your internet connection.") from e
    if r.status_code == 429 or r.status_code >= 500:
        raise SpotifyError("Spotify is having trouble right now. Try again in a minute.")
    r.encoding = "utf-8"
    props = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)[1])["props"]["pageProps"]
    if props.get("status") == 404:
        raise NeedsLogin("Spotify can't find that. If it's your own private playlist, log in to Spotify.")
    return props["state"]["data"]["entity"]


def _song_count(id: str) -> int:
    """How many songs a playlist really has, or 0 if Spotify doesn't say."""
    try:
        m = re.search(r'music:song_count" content="(\d+)"', requests.get(f"https://open.spotify.com/playlist/{id}", timeout=30).text)
    except requests.RequestException:
        return 0
    return int(m[1]) if m else 0


def _track(t: dict, artists: list[str], **album) -> Track:
    kind, _, id = t["uri"].removeprefix("spotify:").partition(":")
    duration = (t.get("duration") or 0) / 1000
    return Track(id=id if kind == "track" else fallback_id(t["title"], artists, duration),  # local files have no id
                 title=t["title"], artists=artists, duration=duration, explicit=t.get("isExplicit"), **album)


def load(kind: str, id: str, logged_in: bool = False) -> Collection:
    if kind == "liked":
        raise NeedsLogin("Your Liked Songs are private. To open them, log in to Spotify.")
    try:
        return _collection(kind, id, _entity(kind, id), EXPORT if logged_in else LOG_IN)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SpotifyError("Spotify changed its pages, so the app can't read them. Look for a new version of the app.") from e


def _collection(kind: str, id: str, entity: dict, advice: str) -> Collection:
    name = entity["name"] or "Playlist"
    images = (entity.get("visualIdentity") or {}).get("image") or []
    cover = max(images, key=lambda i: i.get("maxHeight") or 0)["url"] if images else ""
    if kind == "track":
        date = ((entity.get("releaseDate") or {}).get("isoString") or "")[:10]
        return Collection(name, kind, [_track(entity, [a["name"] for a in entity["artists"]], date=date, cover=cover)], cover)

    found = entity["trackList"]
    tracks = []
    for number, t in enumerate(found, 1):
        if t.get("entityType") == "track" and t.get("title"):
            album = {"album": name, "album_artists": [entity["subtitle"]], "number": number, "cover": cover} if kind == "album" else {}
            tracks.append(_track(t, (t.get("subtitle") or "").split(",\u00a0"), **album))
    tracks = dedupe(tracks)
    if not tracks:
        raise SpotifyError("There are no songs in there.")
    total = _song_count(id) if kind == "playlist" else 0
    result = Collection(name, kind, tracks, cover, skipped=len(found) - len(tracks))
    # Spotify shows about 100 songs to people who aren't logged in.
    if total > 100 or not total and len(found) >= 98:
        result.notice = f"Spotify only shows the first {len(found)}{f' of {total:,}' if total else ''} songs. {advice}"
    else:
        result.skipped = max(total, len(found)) - len(tracks)
    return result
