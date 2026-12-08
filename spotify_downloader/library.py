"""Remembers which song is which file, so a playlist can be updated later."""

import json
import os
import re
import shutil
import sys
import threading
from pathlib import Path

from .audio import EXTENSION
from .models import Track

INDEX = ".spotify-downloader.json"


def safe_name(name: str) -> str:
    """A file name macOS, Windows and USB sticks all accept."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().lstrip(".").rstrip(". ")
    windows = sys.platform == "win32"
    if windows and re.match(r"(con|prn|aux|nul|com\d|lpt\d) *(\.|$)", name, re.I):  # old names for devices
        name = "_" + name
    limit = 100 if windows else 200  # Windows only allows 260 for the whole path
    return name.encode()[:limit].decode("utf-8", "ignore").strip() or "Untitled"


def folder_name(name: str) -> str:
    # Version 1 wrote one "_" for a run of bad characters in folder names.
    return safe_name(re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", name))


class Library:
    def __init__(self, folder: Path):
        self.folder = folder
        self._lock = threading.RLock()
        self._entries: dict[str, dict] = {}
        try:
            data = json.loads((folder / INDEX).read_text("utf-8"))
            for key, entry in data.items():
                # Only plain names: an index must never point outside its folder.
                if isinstance(entry, dict) and entry.get("file") and Path(entry["file"]).name == entry["file"]:
                    self._entries[key] = entry
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def _save(self) -> None:
        tmp = self.folder / (INDEX + ".tmp")
        tmp.write_text(json.dumps(self._entries, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, self.folder / INDEX)
        if sys.platform == "win32":  # a dot doesn't hide a file there
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(self.folder / INDEX), 2)

    def find(self, track: Track, fmt: str) -> Path | None:
        """The file already saved for this song, including ones from version 1."""
        with self._lock:
            entry = self._entries.get(f"{track.id}:{fmt}")
            if entry:
                path = self.folder / entry["file"]
                return path if path.exists() else None
            # Version 1 only replaced bad characters; it kept leading and trailing dots.
            old = re.sub(r'[<>:"/\\|?*]', "_", f"{track.title} - {track.artist}") + "." + EXTENSION[fmt]
            for name in (self._name(track, fmt), old):
                path = self.folder / name
                if path.exists() and name.casefold() not in self._owned():
                    # Claim it, so another song with the same name doesn't count it too.
                    self._entries[f"{track.id}:{fmt}"] = {"file": name}
                    return path
            return None

    def _owned(self, besides: str = "") -> set[str]:
        return {e["file"].casefold() for key, e in self._entries.items() if key != besides}

    @staticmethod
    def _name(track: Track, fmt: str, n: int = 1) -> str:
        suffix = (f" ({n})" if n > 1 else "") + "." + EXTENSION[fmt]
        base = f"{track.title} - {track.artist}" if track.artists else track.title
        return safe_name(base) + suffix

    def add(self, track: Track, fmt: str, finished: Path) -> Path:
        """Move a finished file into the folder. Replaces this song's own earlier
        file, never anybody else's."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._lock:
            target = self.find(track, fmt)
            if target is None:
                # A name stays reserved for its song even while that file is missing.
                owned, n = self._owned(besides=f"{track.id}:{fmt}"), 1
                while (target := self.folder / self._name(track, fmt, n)).exists() or target.name.casefold() in owned:
                    n += 1
            # Copy next to the target first: the temp folder may be on another disk.
            part = self.folder / f".{safe_name(track.id)}.part"
            try:
                shutil.copyfile(finished, part)
                os.replace(part, target)
            finally:
                part.unlink(missing_ok=True)
            self._entries[f"{track.id}:{fmt}"] = {"file": target.name}
            self._save()
            return target

    def write_playlist(self, name: str, songs: list[tuple[Track, Path]], partial: bool) -> None:
        """Save the order of the songs for other players. A partial list keeps the older entries it doesn't show."""
        target = self.folder / f"{folder_name(name)}.m3u8"
        start = "#EXTM3U\n# Made by Spotify Downloader\n"
        old = target.read_text("utf-8", "replace") if target.exists() else start
        if not old.startswith(start):  # the user's own file
            return
        entries = {}
        for t, path in songs:
            file = "./" * path.name.startswith("#") + path.name  # a line starting with # is a comment
            entries[file] = " ".join(f"#EXTINF:{round(t.duration) or -1},{t.artist} - {t.title}".split())
        if partial:
            lines = old.removeprefix(start).splitlines()
            entries |= {file: info for info, file in zip(lines[::2], lines[1::2])
                        if file not in entries and (self.folder / file).exists()}
        target.write_text(start + "".join(f"{info}\n{file}\n" for file, info in entries.items()), "utf-8")

    def in_music(self, track: Track, fmt: str) -> bool:
        return bool(self._entries.get(f"{track.id}:{fmt}", {}).get("music"))

    def mark_in_music(self, tracks: list[Track], fmt: str) -> None:
        with self._lock:
            for t in tracks:
                if entry := self._entries.get(f"{t.id}:{fmt}"):
                    entry["music"] = True
            self._save()
