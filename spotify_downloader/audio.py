"""Convert downloaded audio and write tags, cover art and lyrics."""

import base64
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable

import requests
from mutagen import File as open_audio
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, USLT
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus

from .models import Track
from .sources import Cancelled, SourceError

EXTENSION = {"mp3": "mp3", "m4a": "m4a", "alac": "m4a", "flac": "flac", "opus": "opus"}

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows would show a black window for each song

# Files come from strangers, and most of ffmpeg's security holes are in formats songs never use.
ONLY_SONGS = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,mp3,aac,ogg,flac,wav,mpegts",
              "-codec_whitelist", "aac,mp3float,opus,vorbis,flac,alac,ac3,eac3,pcm_s16le,pcm_s24le"]
ONLY_WEBP = ["-protocol_whitelist", "pipe", "-format_whitelist", "webp_pipe", "-codec_whitelist", "webp"]


def ffmpeg_path() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        for p in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
            if p and Path(p).exists():
                return p
    raise SourceError("ffmpeg is missing. Reinstall the app.")


def _codec(path: Path) -> str:
    out = subprocess.run([ffmpeg_path(), "-hide_banner", *ONLY_SONGS, "-i", str(path)], capture_output=True, text=True, errors="replace", creationflags=HIDDEN)
    m = re.search(r"Audio: (\w+)", out.stderr)
    return m.group(1) if m else ""


def _encoder_args(fmt: str, quality: str, codec: str) -> list[str]:
    if fmt == "m4a":
        return ["-c:a", "copy"] if codec == "aac" else ["-c:a", "aac", "-b:a", "256k"]
    if fmt == "opus":
        return ["-c:a", "copy"] if codec == "opus" else ["-c:a", "libopus", "-b:a", "160k"]
    if fmt == "mp3":
        if quality == "best":
            return ["-c:a", "copy"] if codec == "mp3" else ["-c:a", "libmp3lame", "-q:a", "0"]
        return ["-c:a", "libmp3lame", "-b:a", f"{quality}k"]
    if fmt == "flac":
        return ["-c:a", "flac", "-sample_fmt", "s16"]
    return ["-c:a", "alac", "-sample_fmt", "s16p"]


def convert(src: Path, fmt: str, quality: str, cancelled: Callable[[], bool]) -> Path:
    dst = src.with_name(f"final.{EXTENSION[fmt]}")
    args = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *ONLY_SONGS, "-i", str(src),
            "-map", "0:a:0", "-map_metadata", "-1", *_encoder_args(fmt, quality, _codec(src))]
    if dst.suffix == ".m4a":
        args += ["-movflags", "+faststart"]
    errors = src.with_name("ffmpeg.log")
    with errors.open("wb") as err:
        proc = subprocess.Popen([*args, str(dst)], stdout=subprocess.DEVNULL, stderr=err, creationflags=HIDDEN)
        while proc.poll() is None:
            if cancelled():
                proc.kill()
                proc.wait()
                raise Cancelled
            time.sleep(0.05)
    if proc.returncode or not dst.exists():
        last = errors.read_text("utf-8", "replace").strip().splitlines()[-1:] or ["unknown error"]
        raise SourceError(f"Could not convert the audio: {last[0][:150]}")
    return dst


def length(path: Path) -> float:
    audio = open_audio(path)
    return float(audio.info.length) if audio and audio.info else 0.0


def fetch_cover(url: str) -> bytes | None:
    """Cover art as JPEG or PNG; None when there isn't a usable one."""
    if not url:
        return None
    try:
        r = requests.get(url, timeout=20)
        r.raise_for_status()
    except requests.RequestException:
        return None
    if r.content[:3] == b"\xff\xd8\xff" or r.content[:4] == b"\x89PNG":
        return r.content
    # YouTube often serves WebP, which music players don't accept.
    out = subprocess.run([ffmpeg_path(), "-loglevel", "error", *ONLY_WEBP, "-i", "pipe:0", "-frames:v", "1",
                          "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "2", "pipe:1"],
                         input=r.content, capture_output=True, creationflags=HIDDEN)
    return out.stdout if out.returncode == 0 and out.stdout else None


def fetch_lyrics(track: Track) -> tuple[str, str]:
    """Plain and timed lyrics from lrclib.net. Either is "" if it has none."""
    if not track.artists:
        return "", ""
    params = {"track_name": track.title, "artist_name": track.artists[0]}
    if track.album:
        params["album_name"] = track.album
    if track.duration:
        params["duration"] = str(round(track.duration))
    try:
        for _ in range(5):
            r = requests.get("https://lrclib.net/api/get", params=params, timeout=10)
            if r.status_code != 429:
                break
            time.sleep(min(10, int(r.headers.get("retry-after", 1))))  # it asks for a second or so
        found = r.json() if r.ok else {}
        return found.get("plainLyrics") or "", found.get("syncedLyrics") or ""
    except (requests.RequestException, ValueError):
        return "", ""


def tag(path: Path, track: Track, cover: bytes | None, lyrics: str = "") -> None:
    mime = "image/png" if cover and cover[:4] == b"\x89PNG" else "image/jpeg"
    album_artist = ", ".join(track.album_artists) or track.artist

    if path.suffix == ".mp3":
        tags = ID3()
        tags.add(TIT2(encoding=3, text=track.title))
        tags.add(TPE1(encoding=3, text=track.artist))
        tags.add(TPE2(encoding=3, text=album_artist))
        if track.album:
            tags.add(TALB(encoding=3, text=track.album))
        if track.date:
            tags.add(TDRC(encoding=3, text=track.date))
        if track.number:
            tags.add(TRCK(encoding=3, text=str(track.number)))
            tags.add(TPOS(encoding=3, text=str(track.disc)))
        if lyrics:
            tags.add(USLT(encoding=3, lang="und", desc="", text=lyrics))
        if cover:
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover))
        tags.update_to_v23()  # 2.3 is what Finder and older players read
        tags.save(path, v2_version=3)
        return

    if path.suffix == ".m4a":
        audio = MP4(path)
        audio["\xa9nam"], audio["\xa9ART"], audio["aART"] = [track.title], [track.artist], [album_artist]
        if track.album:
            audio["\xa9alb"] = [track.album]
        if track.date:
            audio["\xa9day"] = [track.date]
        if track.number:
            audio["trkn"], audio["disk"] = [(track.number, 0)], [(track.disc, 0)]
        if lyrics:
            audio["\xa9lyr"] = [lyrics]
        if cover:
            kind = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio["covr"] = [MP4Cover(cover, kind)]
        audio.save()
        return

    audio = FLAC(path) if path.suffix == ".flac" else OggOpus(path)
    audio["title"], audio["artist"], audio["albumartist"] = track.title, track.artists or [""], album_artist
    if track.album:
        audio["album"] = track.album
    if track.date:
        audio["date"] = track.date
    if track.number:
        audio["tracknumber"], audio["discnumber"] = str(track.number), str(track.disc)
    if lyrics:
        audio["lyrics"] = lyrics
    if cover:
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, mime, "Cover", cover
        if isinstance(audio, FLAC):
            audio.add_picture(pic)
        else:
            audio["metadata_block_picture"] = base64.b64encode(pic.write()).decode()
    audio.save()
