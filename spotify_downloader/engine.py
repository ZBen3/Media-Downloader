"""Downloads a collection's songs, several at a time."""

import logging
import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import apple_music, audio, match, sources
from .library import Library, folder_name
from .models import Candidate, Collection, Track
from .settings import Settings

log = logging.getLogger(__name__)

BUSY = {"queued", "searching", "downloading", "converting"}
PAUSE = 3600  # YouTube's limit lasts up to an hour


def songs_at_once(s: Settings) -> int:
    """YouTube makes each download wait 5 seconds, so far more songs fit in than the computer has cores."""
    if not s.accelerate or s.cookies:  # YouTube bans accounts that go too fast
        return s.parallel
    return max(s.parallel, min(16, 2 * (os.cpu_count() or 1)))


@contextmanager
def awake():
    """Keep the computer from going to sleep, which would stop the downloads."""
    if sys.platform == "win32":
        from . import windows
        with windows.awake():
            yield
        return
    from Foundation import NSActivityUserInitiated, NSProcessInfo
    mac = NSProcessInfo.processInfo()
    activity = mac.beginActivityWithOptions_reason_(NSActivityUserInitiated, "Downloading songs")
    try:
        yield
    finally:
        mac.endActivity_(activity)


@dataclass
class State:
    """What the window shows for one song."""
    status: str = "idle"  # idle, BUSY..., done, saved (already had it), review, failed
    progress: float = 0.0
    message: str = ""
    path: str = ""
    matched: str = ""
    rev: int = 0


class Engine:
    def __init__(self, collection: Collection, settings: Settings):
        self.collection = collection
        self.tracks = {t.id: t for t in collection.tracks}
        self.states = {t.id: State() for t in collection.tracks}
        self.notice = collection.notice  # something about the whole run the user should know
        self.rev = 0
        self._lock = threading.RLock()
        self._idle = threading.Event()
        self._idle.set()
        self._cancel = threading.Event()
        self._limited = threading.Event()
        self._found: dict[str, list[Candidate]] = {}
        self.prepare(settings)

    @property
    def running(self) -> bool:
        return not self._idle.is_set()

    def prepare(self, settings: Settings) -> None:
        """Take the current settings and mark the songs already on disk."""
        with self._lock:
            if self.running:
                return
            self.settings = replace(settings)
            folder = Path(settings.folder).expanduser()
            self.folder = folder / folder_name(self.collection.name) if self.collection.own_folder else folder
            self.library = Library(self.folder)
            for id, track in self.tracks.items():
                path = self.library.find(track, settings.format)
                if path:
                    self._set(id, status="saved", path=str(path), message="")
                elif self.states[id].status in ("saved", "done"):
                    self._set(id, status="idle", path="", message="", matched="")

    def _set(self, id: str, **values) -> None:
        with self._lock:
            self.rev += 1
            state = self.states[id]
            for key, value in values.items():
                setattr(state, key, value)
            state.rev = self.rev

    def changes(self, since: int) -> dict[str, dict]:
        with self._lock:
            return {id: asdict(s) for id, s in self.states.items() if s.rev > since}

    # --- Control ---

    def start(self, ids: list[str], pick: str = "") -> None:
        """Download these songs, then add to Music if that's on. `pick` is a
        source the user chose by hand."""
        with self._lock:
            if self.running:
                return
            ids = [i for i in dict.fromkeys(ids) if i in self.tracks]
            if not pick:
                ids = [i for i in ids if self.states[i].status not in ("done", "saved")]
            if not ids and not self.settings.apple_music:
                return
            self.notice = ""
            self._cancel = threading.Event()
            self._idle.clear()
            for id in ids:
                self._set(id, status="queued", progress=0.0, message="")
        threading.Thread(target=self._run, args=(ids, pick), daemon=True).start()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def candidates(self, id: str) -> list[Candidate]:
        """Everything that might be this song, for choosing by hand."""
        found = sources.find(replace(self.tracks[id], source_url=""), "auto", self.settings.cookies, everywhere=True)
        self._found[id] = found[:12]
        return self._found[id]

    def choose(self, id: str, index: int) -> None:
        self.start([id], pick=self._found[id][index].url)

    # --- Work ---

    @awake()
    def _run(self, ids: list[str], pick: str) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._download_all(ids, pick)
            songs = [(t, Path(s.path)) for t in self.collection.tracks if (s := self.states[t.id]).status in ("done", "saved")]
            if self.collection.own_folder and songs:
                self.library.write_playlist(self.collection.name, songs, partial=bool(self.collection.notice))
            if self.settings.apple_music and not self._cancel.is_set():
                self._send_to_music()
        except Exception as e:
            log.exception("run failed")
            self.notice = f"Can't save to {self.folder}." if isinstance(e, OSError) else str(e)
        finally:
            with self._lock:
                for id in ids:
                    state = self.states[id]
                    if state.status in BUSY:
                        self._set(id, status="idle", progress=0.0)
                    if pick and state.status != "done" and self.library.find(self.tracks[id], self.settings.format):
                        if state.message:
                            self.notice = f"Kept the file you had. {state.message}"
                        self._set(id, status="saved", message="")
                self._idle.set()

    def _download_all(self, ids: list[str], pick: str) -> None:
        """Download these songs. At YouTube's hourly limit, wait and then go on with the rest."""
        paused = False
        while True:
            self._limited.clear()
            with ThreadPoolExecutor(songs_at_once(self.settings)) as pool:
                list(pool.map(lambda id: self._job(id, pick), ids))
            left = [i for i in ids if self.states[i].status == "queued"]
            if not self._limited.is_set() or self._cancel.is_set():
                return
            if paused and len(left) == len(ids):  # the pause didn't help
                self.notice = "YouTube is still limiting this connection. Try again later."
                self._cancel.set()
                return
            until = (datetime.now() + timedelta(seconds=PAUSE)).strftime("%I:%M %p").lstrip("0")
            self.notice = f"YouTube's hourly limit is reached. Continuing by itself at {until} if you leave the app open."
            self._cancel.wait(PAUSE)
            self.notice, ids, paused = "", left, True

    def _job(self, id: str, pick: str) -> None:
        track = self.tracks[id]
        try:
            if not self._cancel.is_set() and not self._limited.is_set():
                self._download(track, pick)
        except sources.Cancelled:
            self._set(id, status="idle", progress=0.0)
        except sources.Limited:
            self._set(id, status="queued", progress=0.0)
            self._limited.set()
        except sources.Blocked as e:
            self.notice = str(e)
            self._set(id, status="failed", message=str(e))
            self._cancel.set()
        except sources.SourceError as e:
            self._set(id, status="failed", message=str(e))
        except OSError as e:
            log.exception("could not save %s", track.title)
            self._set(id, status="failed", message=f"Couldn't save the file: {e.strerror or e}")
        except Exception as e:
            log.exception("unexpected error on %s", track.title)
            self._set(id, status="failed", message=f"Unexpected error: {e}"[:200])

    def _download(self, track: Track, pick: str) -> None:
        s, id = self.settings, track.id
        if pick or track.source_url:
            options = [Candidate(pick or track.source_url, "", [], 0, "")]
        else:
            self._set(id, status="searching")
            found = sources.find(track, s.source, s.cookies, cancelled=self._cancel.is_set)
            options = [c for c in found if c.score >= match.ACCEPT][:3]
            if not options:
                self._set(id, status="review", message="No sure match"
                          if found else "Nothing found")
                return

        error: Exception | None = None
        for option in options:
            if self._cancel.is_set():
                raise sources.Cancelled
            try:
                self._fetch(track, option)
                return
            except sources.Blocked:
                raise
            except sources.SourceError as e:
                error = e
        raise error or sources.SourceError("Download failed.")

    def _fetch(self, track: Track, option: Candidate) -> None:
        s, id = self.settings, track.id
        with tempfile.TemporaryDirectory(prefix="spotify-downloader-", ignore_cleanup_errors=True) as tmp:
            self._set(id, status="downloading", progress=0.0)
            words = sources.begin(audio.fetch_lyrics, track) if s.lyrics or s.lrc_files else None
            art = sources.begin(audio.fetch_cover, track.cover or option.cover)
            raw = sources.download(option.url, Path(tmp), s.format, s.cookies,
                                   lambda p: self._set(id, progress=round(p, 3)), self._cancel.is_set)
            self._set(id, status="converting", progress=1.0)
            file = audio.convert(raw, s.format, s.quality, self._cancel.is_set)
            # Some sources only hand out a 30-second preview.
            if option.title and track.duration and audio.length(file) < track.duration - 20:
                raise sources.SourceError("The source only had part of the song.")
            stopped = self._cancel.is_set
            lyrics, timed = sources.result_of(words, stopped) if words else ("", "")
            cover = sources.result_of(art, stopped)
            audio.tag(file, replace(track, album=track.album or option.album), cover, lyrics if s.lyrics else "")
            if self._cancel.is_set():
                raise sources.Cancelled
            if self.library.in_music(track, s.format):
                self.notice = f"The old version is still in Music. Delete it there if you don't want it: {track.title}."
            path = self.library.add(track, s.format, file)
            if s.lrc_files and timed and not (lrc := path.with_suffix(".lrc")).exists():  # it may be the user's own
                lrc.write_text(timed, "utf-8")
        matched = f"{option.title} – {', '.join(option.artists)}" if option.title else ""
        self._set(id, status="done", path=str(path), matched=matched, message="")

    def _send_to_music(self) -> None:
        fmt, waiting = self.settings.format, []
        if fmt in ("opus", "flac"):
            self.notice = f"The Music app can't play {fmt.upper()}, so nothing was added to it."
            return
        for t in self.collection.tracks:  # keeps the playlist's order
            path = self.library.find(t, fmt)
            if path and self.states[t.id].status in ("done", "saved") and not self.library.in_music(t, fmt):
                waiting.append((t, path))
        if not waiting:
            self.notice = self.notice or "Every saved song is already in Music."
            return
        name = self.collection.name if self.collection.own_folder else "Spotify Downloader"
        count = 0
        for start in range(0, len(waiting), 50):
            if self._cancel.is_set():
                break
            batch = waiting[start:start + 50]
            try:
                added = apple_music.add(name, [p for _, p in batch])
            except Exception as e:
                self.notice = f"Songs are saved, but adding them to Music failed. {e}"
                return
            self.library.mark_in_music([t for t, p in batch if p in added], fmt)
            count += len(added)
        self.notice = f"Added {count} of {len(waiting)} songs to Music. {self.notice}".strip()
