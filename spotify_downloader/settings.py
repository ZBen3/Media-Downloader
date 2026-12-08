"""User settings, saved between launches in ~/.spotify_downloader/settings.json."""

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

DATA_DIR = Path.home() / ".spotify_downloader"

FORMATS = ("m4a", "mp3", "opus", "flac", "alac")
QUALITIES = ("best", "320", "256", "192", "128")
THEMES = ("auto", "light", "dark")
SOURCES = ("auto", "ytmusic", "youtube", "soundcloud")


def write_private(path: Path, text: str) -> None:
    """Replace `path` in one step, readable only by this user."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


@dataclass
class Settings:
    format: str = "mp3"
    quality: str = "best"  # MP3 only
    source: str = "auto"
    folder: str = str(Path.home() / "Downloads")
    at_once: int = 0  # 0 is as fast as possible. Called parallel before 1.80, when 4 was the default
    lyrics: bool = True
    lrc_files: bool = False  # called timed_lyrics in 1.70, which turned it on for everyone
    apple_music: bool = False
    cookies: str = ""
    theme: str = "auto"
    update_ytdlp: bool = True

    def update(self, values: dict) -> None:
        """Apply known keys, ignoring anything invalid."""
        choices = {"format": FORMATS, "quality": QUALITIES, "source": SOURCES, "theme": THEMES}
        for f in fields(self):
            if f.name not in values:
                continue
            value = values[f.name]
            if f.name in choices:
                if value not in choices[f.name]:
                    continue
            elif f.name == "at_once":
                try:
                    value = min(8, max(0, int(value)))
                except (TypeError, ValueError):
                    continue
            elif not isinstance(value, type(f.default)):
                continue
            setattr(self, f.name, value)

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            data = json.loads((DATA_DIR / "settings.json").read_text("utf-8"))
            if isinstance(data, dict):
                if data.get("parallel") in (1, 2, 3):  # lowered on purpose
                    data.setdefault("at_once", data["parallel"])
                s.update(data)
        except (OSError, ValueError):
            pass
        return s

    def save(self) -> None:
        write_private(DATA_DIR / "settings.json", json.dumps(asdict(self), indent=2))


def load_playlists() -> dict[str, dict]:
    """Playlists to check for new songs, by link. Each keeps the folder and format
    it was saved with, the songs the user left out, and the songs it had last time."""
    try:
        data = json.loads((DATA_DIR / "playlists.json").read_text("utf-8"))
        return {link: {"name": str(p["name"]), "folder": str(p["folder"]), "skip": list(p["skip"]),
                       "seen": list(p.get("seen", [])),  # not in lists saved before 1.6
                       "format": p["format"] if p["format"] in FORMATS else Settings.format}
                for link, p in data.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save_playlists(playlists: dict[str, dict]) -> None:
    write_private(DATA_DIR / "playlists.json", json.dumps(playlists, indent=2))
