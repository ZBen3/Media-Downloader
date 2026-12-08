"""Work out what the user typed, pasted or dropped, and load its songs."""

from pathlib import Path
from typing import Callable

from . import account, files, sources, spotify
from .models import Collection


def _spotify(kind: str, id: str, cancelled: Callable[[], bool]) -> Collection:
    if account.logged_in():
        try:
            return account.load(kind, id, cancelled)
        except account.Unavailable:
            pass
    return spotify.load(kind, id, account.logged_in())


def load(text: str, cookies: str = "", cancelled: Callable[[], bool] = lambda: False) -> Collection:
    text = text.strip()
    if not text:
        raise sources.SourceError("Paste a link or type a song name.")
    if text.lower().endswith((".csv", ".txt")) and Path(text).expanduser().is_file():
        return files.load_file(Path(text).expanduser(), cookies, cancelled)
    if text.startswith("https://spotify.link/"):
        text = spotify.expand(text)
    if " " not in text and (link := spotify.parse_link(text)):
        found = _spotify(*link, cancelled)
        if link[0] in ("playlist", "liked"):
            found.link = "https://open.spotify.com/" + (f"playlist/{link[1]}" if link[1] else "collection/tracks")
        return found
    if text.startswith(("http://", "https://")):
        return sources.load_link(text, cookies)
    try:
        found = sources.search_songs(text)
    except Exception as e:
        raise sources.explain(e) from e
    if not found.tracks:
        raise sources.SourceError(f"No songs found for “{text}”.")
    return found
