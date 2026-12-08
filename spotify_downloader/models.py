"""Data passed between the Spotify reader, the matcher and the download engine."""

import hashlib
from dataclasses import dataclass, field


@dataclass
class Track:
    id: str
    title: str
    artists: list[str]
    album: str = ""
    album_artists: list[str] = field(default_factory=list)
    date: str = ""
    cover: str = ""
    disc: int = 1
    number: int = 0
    duration: float = 0.0  # seconds; 0 when unknown
    explicit: bool | None = None
    source_url: str = ""  # set when the exact audio source is already known

    @property
    def artist(self) -> str:
        return ", ".join(self.artists)


@dataclass
class Collection:
    name: str
    kind: str  # playlist | album | track | liked | search | file | link
    tracks: list[Track]
    cover: str = ""
    skipped: int = 0  # podcast episodes, removed songs, repeats
    link: str = ""  # set for playlists that can be checked for new songs later
    notice: str = ""  # something about the list the user should know

    @property
    def own_folder(self) -> bool:
        return self.kind not in ("track", "search")


@dataclass
class Candidate:
    url: str
    title: str
    artists: list[str]
    duration: float
    source: str  # ytmusic | youtube | soundcloud
    album: str = ""
    cover: str = ""
    explicit: bool | None = None
    score: float = 0.0


def fallback_id(title: str, artists: list[str], duration: float = 0) -> str:
    raw = f"{title}|{'|'.join(artists)}|{round(duration)}".casefold()
    return "x" + hashlib.sha1(raw.encode()).hexdigest()[:21]


def dedupe(tracks: list[Track]) -> list[Track]:
    return list({t.id: t for t in reversed(tracks)}.values())[::-1]
