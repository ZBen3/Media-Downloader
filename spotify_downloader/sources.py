"""Search YouTube Music, YouTube and SoundCloud, and download from them."""

import io
import logging
import os
import re
import shutil
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable

import yt_dlp
from ytmusicapi import YTMusic

from . import match
from .models import Candidate, Collection, Track, dedupe, fallback_id

log = logging.getLogger(__name__)
_clients: list[YTMusic] = []  # idle ones; a client is only ever used by one search at a time

ORDER = ("ytmusic", "youtube", "soundcloud")


class SourceError(Exception):
    """A message fit to show the user."""


class Blocked(SourceError):
    """The site is refusing us; carrying on would only make it worse."""


class Limited(Blocked):
    """YouTube only allows so many songs an hour. Unlike other blocks, this one goes away by itself."""


class Cancelled(Exception):
    pass


class _Quiet:
    def debug(self, msg): log.debug(msg)
    info = warning = error = debug


def deno_path() -> str | None:
    """yt-dlp needs a JavaScript runtime for YouTube. Apps opened from Finder
    don't get the shell's PATH, so look for it explicitly."""
    resources = os.environ.get("RESOURCEPATH")  # set inside the built app
    name = "deno.exe" if sys.platform == "win32" else "deno"
    places = [
        Path(resources) / "bin" / name if resources else None,
        Path(sys.executable).with_name(name),
        Path("/opt/homebrew/bin/deno"),
        Path("/usr/local/bin/deno"),
        Path.home() / ".deno" / "bin" / "deno",
    ]
    for p in places:
        if p and os.access(p, os.X_OK):
            return str(p)
    return shutil.which("deno")


def _options(cookies: str = "", **extra) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _Quiet(),
        "socket_timeout": 20,
        "retries": 3,
        "cachedir": str(Path.home() / ".spotify_downloader" / "cache"),
    }
    if deno := deno_path():
        opts["js_runtimes"] = {"deno": {"path": deno}}
    if cookies:
        # yt-dlp writes back to the file it is given, and several run at once.
        try:
            opts["cookiefile"] = io.StringIO(Path(cookies).read_text("utf-8"))
        except (OSError, ValueError) as e:
            raise SourceError("Can't read the cookies file. Choose it again in Settings.") from e
    return opts | extra


def begin(work: Callable, *args) -> Future:
    """Do work(*args) in its own thread."""
    result = Future()

    def run():
        try:
            result.set_result(work(*args))
        except BaseException as e:
            result.set_exception(e)
    threading.Thread(target=run, daemon=True).start()
    return result


def result_of(result: Future, cancelled: Callable[[], bool]):
    """What begin() led to, but stop waiting as soon as the user aborts. A network
    call can't be interrupted, so an unfinished one ends unseen."""
    while not wait([result], 0.1).done:
        if cancelled():
            raise Cancelled
    return result.result()


def explain(error: Exception) -> SourceError:
    """Turn a yt-dlp error into one short sentence."""
    if isinstance(error, SourceError):
        return error
    text = re.sub(r"\x1b\[[\d;]*m", "", str(error))
    low = text.lower()
    if "rate-limited by youtube" in low:
        return Limited("YouTube's hourly limit is reached. Try again in an hour.")
    if "captcha" in low or "not a bot" in low or "confirm you" in low and "human" in low or "http error 429" in low or "too many requests" in low:
        return Blocked("YouTube is limiting this connection. Wait a while, or add a cookies file in Settings.")
    if "confirm your age" in low or "age-restricted" in low:
        return SourceError("Age-restricted. Add a cookies file in Settings to get it.")
    if any(s in low for s in ("resolve", "timed out", "connection", "network is unreachable")):
        return SourceError("Connection problem. Check your internet and try again.")
    if "drm" in low:
        return SourceError("This source is copy-protected.")
    if "geo restriction" in low or "in your country" in low:
        return SourceError("Not available in your country.")
    if "requested format is not available" in low:
        return SourceError("This source has no full-length audio.")
    if "unavailable" in low or "not available" in low or "private" in low or "removed" in low:
        return SourceError("This source is no longer available.")
    text = re.sub(r"^ERROR:\s*", "", text)
    text = re.sub(r"^\[[^\]]+\]\s*(?:[\w-]+:\s*)?", "", text)
    return SourceError(text.split("\n")[0].split("; please report")[0][:200] or "Download failed.")


def _search_ytmusic(query: str, limit: int) -> list[dict]:
    try:
        client = _clients.pop()
    except IndexError:
        client = YTMusic()
    results = client.search(query, filter="songs", limit=limit)
    _clients.append(client)
    return [r for r in results[:limit] if r.get("videoId")]


def _song(r: dict) -> Candidate:
    thumb = (r.get("thumbnails") or [{}])[-1].get("url", "")
    return Candidate(
        url=f"https://music.youtube.com/watch?v={r['videoId']}",
        title=r.get("title") or "",
        artists=[a["name"] for a in r.get("artists") or [] if a.get("name")],
        duration=float(r.get("duration_seconds") or 0),
        source="ytmusic",
        album=(r.get("album") or {}).get("name") or "",
        cover=re.sub(r"=w\d+-h\d+", "=w640-h640", thumb),
        explicit=r.get("isExplicit"),
    )


def _search_one(source: str, query: str, cookies: str) -> list[Candidate]:
    if source == "ytmusic":
        return [_song(r) for r in _search_ytmusic(query, 10)]
    prefix = "ytsearch8:" if source == "youtube" else "scsearch8:"
    with yt_dlp.YoutubeDL(_options(cookies, extract_flat=True)) as ydl:
        info = ydl.extract_info(prefix + query, download=False) or {}
    return [
        Candidate(
            url=e.get("webpage_url") or e["url"],
            title=e.get("title") or "",
            artists=[e.get("channel") or e.get("uploader") or ""],
            duration=float(e.get("duration") or 0),
            source=source,
        )
        for e in info.get("entries") or []
        if e and (e.get("webpage_url") or e.get("url")) and e.get("live_status") != "is_live"
    ]


def find(track: Track, source: str = "auto", cookies: str = "", everywhere: bool = False,
         cancelled: Callable[[], bool] = lambda: False) -> list[Candidate]:
    """Search results for `track`, best first. "auto" stops at the first source
    with a sure match unless `everywhere` is set."""
    query = f"{track.artists[0] if track.artists else ''} {match.clean_title(track.title)}".strip()
    found: list[Candidate] = []
    failure: SourceError | None = None
    for name in ORDER if source == "auto" or everywhere else (source,):
        if cancelled():
            raise Cancelled
        try:
            found += result_of(begin(_search_one, name, query, cookies), cancelled)
        except Cancelled:
            raise
        except Exception as e:  # one source being down shouldn't stop the others
            log.info("search on %s failed: %s", name, e)
            failure = failure if isinstance(failure, Blocked) else explain(e)
            continue
        found = match.rank(track, found)
        if found and found[0].score >= match.SURE and not everywhere:
            break
    blocked = isinstance(failure, Blocked) and not everywhere and found and found[0].score < match.ACCEPT
    if failure and (not found or blocked):
        raise failure
    return found


def search_songs(query: str) -> Collection:
    """Free-text search, for when there is no Spotify link."""
    tracks = []
    for r in _search_ytmusic(query, 20):
        c = _song(r)
        tracks.append(Track(
            id="yt" + r["videoId"], title=c.title, artists=c.artists, album=c.album,
            album_artists=c.artists[:1], duration=c.duration, explicit=c.explicit,
            cover=c.cover, source_url=c.url,
        ))
    return Collection(name=f"Results for “{query}”", kind="search", tracks=dedupe(tracks))


def _details(entry: dict, cookies: str) -> dict | SourceError | None:
    """SoundCloud lists sets without names, so ask for each song's."""
    if not entry or entry.get("title"):
        return entry
    try:
        with yt_dlp.YoutubeDL(_options(cookies)) as ydl:
            info = ydl.extract_info(entry["url"], download=False, process=False)
        return {**info, "webpage_url": entry["url"]}
    except Exception as e:
        log.info("no details for %s: %s", entry.get("url"), e)
        return explain(e)


def load_link(url: str, cookies: str = "") -> Collection:
    """A YouTube or SoundCloud link: one song or a whole playlist."""
    try:
        with yt_dlp.YoutubeDL(_options(cookies, extract_flat="in_playlist", noplaylist=True)) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        raise explain(e) from e
    if not info:
        raise SourceError("Nothing to download at that link.")
    many = info.get("entries") is not None
    entries = [info]
    if many:
        with ThreadPoolExecutor(4) as pool:
            entries = list(pool.map(lambda e: _details(e, cookies), info["entries"]))
    tracks = []
    for e in entries:
        if not e or isinstance(e, SourceError):
            continue
        link = e.get("webpage_url") or e.get("url")
        if not link:
            continue
        by = e.get("artists") or [re.sub(r" - Topic$", "", e.get("channel") or e.get("uploader") or "Unknown")]
        title = e.get("track") or e.get("title") or "Untitled"
        thumbs = e.get("thumbnails") or []
        cover = e.get("thumbnail") or (thumbs[-1].get("url", "") if thumbs else "")
        # SoundCloud gives only 30 seconds of some songs: search for the full one instead.
        formats = e.get("formats") or []
        preview = bool(formats) and all("preview" in f.get("format_id", "") for f in formats)
        tracks.append(Track(
            id="u" + str(e.get("id") or fallback_id(title, by)), title=title, artists=list(by),
            album=e.get("album") or "", cover=cover,
            duration=0.0 if preview else float(e.get("duration") or 0), source_url="" if preview else link,
        ))
    if not tracks:
        raise next((e for e in entries if isinstance(e, SourceError)), SourceError("Nothing to download at that link."))
    return Collection(
        name=(info.get("title") if many else tracks[0].title) or "Playlist",
        kind="link" if many else "track", tracks=dedupe(tracks), cover=tracks[0].cover,
        skipped=len(entries) - len(dedupe(tracks)), link=(info.get("webpage_url") or url) if many else "",
    )


def download(url: str, folder: Path, prefer: str, cookies: str,
             on_progress: Callable[[float], None], cancelled: Callable[[], bool]) -> Path:
    """Fetch the best audio stream, untouched, into `folder`."""

    def hook(d: dict) -> None:
        if cancelled():
            raise Cancelled
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d["status"] == "downloading" and total:
            on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))

    # Taking the stream that already is AAC (or Opus) avoids a second lossy encode.
    first = {"m4a": "bestaudio[acodec^=mp4a]{0}/", "opus": "bestaudio[acodec=opus]{0}/"}.get(prefer, "")
    opts = _options(cookies, format=(first + "bestaudio{0}/best{0}").format("[format_id!*=preview]"), outtmpl=str(folder / "audio.%(ext)s"),
                    progress_hooks=[hook], noplaylist=True, overwrites=True)

    def fetch() -> None:
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.extract_info(url, download=True)
        finally:
            if cancelled():  # nobody is waiting any more, so clean up here
                shutil.rmtree(folder, ignore_errors=True)

    try:
        result_of(begin(fetch), cancelled)
    except Exception as e:
        if cancelled():
            raise Cancelled from None
        raise explain(e) from e
    files = [p for p in folder.glob("audio.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise SourceError("The source returned no audio.")
    return files[0]
