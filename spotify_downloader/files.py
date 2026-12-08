"""Read song lists from CSV exports (Exportify, TuneMyMusic, Chosic, plain) and link lists."""

import csv
import re
from pathlib import Path
from typing import Callable

from .models import Collection, Track, dedupe, fallback_id
from .sources import SourceError, load_link

_COLUMNS = {
    "title": ("track name", "title", "song", "name", "track"),
    "artists": ("artist name(s)", "artist name", "artists", "artist"),
    "album": ("album name", "album"),
    "album_artists": ("album artist name(s)", "album artist", "album artists"),
    "date": ("album release date", "release date", "year"),
    "cover": ("album image url", "cover art url", "image url", "cover"),
    "disc": ("disc number", "disc"),
    "number": ("track number",),
    "duration": ("track duration (ms)", "duration (ms)", "duration", "time", "length"),
    "id": ("track uri", "spotify - id", "spotify id", "spotify track id", "track id"),
}


def _split(names: str) -> list[str]:
    return [n.strip() for n in re.split(";" if ";" in names else ",", names) if n.strip()]


def _seconds(value: str) -> float:
    try:
        if ":" in value:
            total = 0.0
            for part in value.split(":"):
                total = total * 60 + float(part)
            return total
        n = float(value or 0)
        return n / 1000 if n > 10_000 else n
    except ValueError:
        return 0.0


def _int(value: str, default: int) -> int:
    return int(value) if value.isdigit() else default


def load_csv(path: Path) -> Collection:
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise SourceError(f"Couldn't read {path.name}.") from e

    headers = {(h or "").strip().lower(): h for h in (rows[0] if rows else {})}
    column = {key: next((headers[n] for n in names if n in headers), None) for key, names in _COLUMNS.items()}
    if not column["title"]:
        raise SourceError(f"{path.name} needs a header row with a name column, and ideally an artist column.")

    tracks = []
    for row in rows:
        v = {key: (row.get(col) or "").strip() if col else "" for key, col in column.items()}
        if not v["title"]:
            continue
        artists, duration = _split(v["artists"]), _seconds(v["duration"])
        spotify_id = re.search(r"([A-Za-z0-9]{22})$", v["id"])
        tracks.append(Track(
            id=spotify_id[1] if spotify_id else fallback_id(v["title"], artists, duration),
            title=v["title"], artists=artists, album=v["album"], album_artists=_split(v["album_artists"]),
            date=v["date"], cover=v["cover"] if v["cover"].startswith("https://") else "",
            disc=_int(v["disc"], 1), number=_int(v["number"], 0), duration=duration,
        ))
    if not tracks:
        raise SourceError(f"There are no songs in {path.name}.")
    unique = dedupe(tracks)
    return Collection(path.stem, "file", unique, unique[0].cover, skipped=len(rows) - len(unique))


def load_file(path: Path, cookies: str = "", cancelled: Callable[[], bool] = lambda: False) -> Collection:
    if path.suffix.lower() != ".txt":
        return load_csv(path)
    try:
        links = [line.strip() for line in path.read_text("utf-8-sig").splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError) as e:
        raise SourceError(f"Couldn't read {path.name}.") from e
    tracks, bad = [], 0
    for link in links:
        if cancelled():
            raise SourceError("Cancelled.")
        try:
            if not link.startswith(("http://", "https://")):
                raise SourceError("Not a link.")
            tracks += load_link(link, cookies).tracks
        except SourceError:
            bad += 1
    if not tracks:
        raise SourceError(f"There are no working YouTube or SoundCloud links in {path.name}.")
    return Collection(path.stem, "file", dedupe(tracks), tracks[0].cover, skipped=bad)
