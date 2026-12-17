"""The app window. The page in ui/index.html calls the public methods of Api."""

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import asdict, replace
from importlib.resources import files as resources
from pathlib import Path

import webview

from . import __version__, account, downloader, spotify, updates
from .engine import Engine, awake
from .load import load
from .settings import DATA_DIR, Settings, load_playlists, save_playlists
from .sources import SourceError

if sys.platform == "win32":
    from . import windows

log = logging.getLogger(__name__)


class Api:
    def __init__(self):
        self._window = None
        self._settings = Settings.load()
        self._engine: Engine | None = None
        self._generation = 0  # goes up whenever a different list is shown
        self._playlists = load_playlists()
        self._loading = self._login = self._updating = False
        self._login_error = self._error = self._report = self._step = self._update = self._update_step = ""
        self._ask: str | None = None  # set when a login would help: the link to open after it, if any
        self._cancel_load, self._cancel_login = threading.Event(), threading.Event()
        self._login_port = threading.Lock()  # only one login can listen for the browser
        self._lock = threading.Lock()

    # --- State ---

    def init(self) -> dict:
        return {"settings": asdict(self._settings), "home": str(Path.home()), "version": __version__, "mac": sys.platform == "darwin"}

    def poll(self, generation: int, rev: int) -> dict:
        """Everything that changed since the page last asked."""
        with self._lock:
            e, new = self._engine, generation != self._generation
            out = {"generation": self._generation, "loading": self._loading,
                   "error": self._error, "step": self._step, "update": self._update, "update_step": self._update_step,
                   "account": account.logged_in(), "login": self._login, "login_error": self._login_error,
                   "ask_login": self._ask is not None and not account.logged_in(),
                   "running": self._updating, "notice": self._report,
                   "playlists": [{"link": link, "name": p["name"], "cover": p.get("cover", "")} for link, p in self._playlists.items()]}
        if e:
            out |= {"running": self._updating or e.running, "notice": self._report or e.notice, "folder": str(e.folder),
                    "rev": e.rev, "changes": e.changes(-1 if new else rev)}
            if new:
                c = e.collection
                out["collection"] = {
                    "name": c.name, "kind": c.kind, "cover": c.cover, "skipped": c.skipped,
                    "skip": self._playlists.get(c.link, {}).get("skip", []),
                    "tracks": [{"id": t.id, "title": t.title, "artist": t.artist, "album": t.album,
                                "cover": t.cover, "duration": t.duration} for t in c.tracks],
                }
        return out

    def _check_for_update(self) -> str | None:
        found = updates.newer()
        if found is not None:
            self._update = found
        return found

    def get_update(self) -> None:
        with self._lock:
            if self._update_step:
                return
            self._update_step = f"Downloading version {self._update}…"
        threading.Thread(target=self._install, args=(self._update,), daemon=True).start()

    def _install(self, version: str) -> None:
        def progress(share: float) -> None:
            self._update_step = f"Downloading version {version}… {int(share * 10) * 10}%" if share < 1 else f"Checking version {version}…"

        try:
            with updates.prepared(version, progress) as new:
                while self._busy():
                    self._update_step = f"Version {version} is ready. The app will restart when it has finished."
                    time.sleep(0.5)
                old = updates.swap(new)
            updates.reopen(old)
        except Exception:
            log.exception("could not install the update")
            with self._lock:
                self._update_step = ""
                self._error = "The app couldn't update itself. You can download the new version from the page that just opened."
            webbrowser.open(updates.PAGE + version)
            return
        self._window.destroy()

    # --- Loading ---

    def _busy(self) -> bool:
        return self._loading or self._updating or bool(self._engine and self._engine.running)

    def open(self, text: str) -> None:
        with self._lock:
            if self._busy():
                return
            self._loading, self._error, self._report, self._step = True, "", "", ""
            self._ask, self._login_error = None, ""
            self._cancel_load = threading.Event()
        threading.Thread(target=self._load, args=(text, self._cancel_load), daemon=True).start()

    def _read(self, text: str, cancel: threading.Event, settings: Settings, name: str = "") -> tuple[Engine | None, Exception | None]:
        """The songs behind a link, or why they can't be had. `name` overrides the list's own."""
        try:
            found = load(text, settings.cookies, cancel.is_set)
            found.name = name or found.name
            return Engine(found, settings), None
        except (SourceError, spotify.SpotifyError) as e:
            return None, e
        except Exception as e:
            log.exception("could not load")
            return None, SourceError(f"Something went wrong: {e}"[:300])

    def _load(self, text: str, cancel: threading.Event) -> None:
        engine, error = self._read(text, cancel, self._settings)
        with self._lock:
            if cancel.is_set():  # the window has moved on
                return
            if engine:
                self._engine = engine
                self._generation += 1
                if all(s.status == "saved" for s in engine.states.values()):
                    self._remember([])
            self._loading = False
            self._error = str(error or "")
            if isinstance(error, spotify.NeedsLogin) or engine and engine.collection.notice:
                self._ask = text

    def cancel_open(self) -> None:
        with self._lock:
            self._cancel_load.set()
            self._loading = self._updating = False

    def clear(self) -> None:
        """Back to the start screen. Files and saved playlists stay."""
        with self._lock:
            if not self._busy():
                self._engine, self._ask = None, None
                self._error = self._report = self._login_error = ""
                self._generation += 1

    def paste(self) -> str:
        if sys.platform == "win32":
            return windows.paste(self._window)
        from AppKit import NSPasteboard, NSPasteboardTypeString
        return NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString) or ""

    # --- Saved playlists ---

    def _remember(self, ids: list[str]) -> None:
        """Save the open playlist for update_all. Call with the lock held."""
        e = self._engine
        left_out = [i for i, s in e.states.items() if s.status == "idle" and i not in ids]
        # Taking a few songs from a long playlist isn't asking for the rest of it.
        if e.collection.link and len(left_out) <= len(e.states) / 2:
            self._playlists[e.collection.link] = {"name": e.collection.name, "folder": e.settings.folder,
                                                  "format": e.settings.format, "skip": left_out, "seen": list(e.states),
                                                  "cover": e.collection.cover}
            self._save_playlists()

    def _save_playlists(self) -> None:
        try:
            save_playlists(self._playlists)
        except OSError:
            log.exception("could not save the playlists")

    def forget(self, link: str) -> None:
        with self._lock:
            self._playlists.pop(link, None)
            self._save_playlists()

    def _open_saved(self, link: str, p: dict, cancel: threading.Event) -> tuple[Engine | None, Exception | None, list[str]]:
        """A saved playlist, why it can't be read, and the songs still to get."""
        engine, error = self._read(link, cancel, replace(self._settings, folder=p["folder"], format=p["format"]), p["name"])
        if engine and engine.collection.cover:  # they change, and lists saved before 1.90 have none
            p["cover"] = engine.collection.cover
        return engine, error, [i for i, s in engine.states.items() if s.status != "saved" and i not in p["skip"]] if engine else []

    def _check_playlists(self) -> None:
        """At launch, say which saved playlists have new songs. Stops as soon as the user does something."""
        found = []
        for link, p in list(self._playlists.items()):
            if self._busy() or self._engine:
                return
            new = set(self._open_saved(link, p, threading.Event())[2]) - set(p["seen"])
            if new:
                found.append(f"{len(new)} in {p['name']}")
        with self._lock:
            if found and not (self._busy() or self._engine or self._error or self._report):
                self._report = f"New songs: {', '.join(found)}."

    def _unchecked(self, p: dict, engine: Engine | None, error: Exception | None) -> list[str]:
        """What to say if a playlist, or part of it, couldn't be read. Offers a login if that would help."""
        notice = engine.collection.notice if engine else ""  # new songs may be in the part that can't be read
        if notice or isinstance(error, spotify.NeedsLogin):
            self._ask = ""
        return [f"Couldn't check {p['name']}: {error}"] if error else [f"{p['name']}: {notice}"] if notice else []

    def refresh(self) -> None:
        """Look for new songs in the open and the saved playlists, and for a new version of the app. Downloads nothing."""
        with self._lock:
            if self._busy():
                return
            self._loading, self._error, self._report, self._step = True, "", "", "Checking for a new version of the app…"
            self._ask, self._login_error = None, ""
            self._cancel_load = threading.Event()
        threading.Thread(target=self._refresh, args=(self._cancel_load,), daemon=True).start()

    def _refresh(self, cancel: threading.Event) -> None:
        version = self._check_for_update()
        shown, changed, read, found, notes = self._engine, None, False, [], []
        playlists = dict(self._playlists)
        if shown and shown.collection.link:
            playlists.setdefault(shown.collection.link, {"name": shown.collection.name, "folder": shown.settings.folder,
                                                         "format": shown.settings.format, "skip": [], "seen": list(shown.states)})
        for n, (link, p) in enumerate(playlists.items(), 1):
            with self._lock:
                if cancel.is_set():
                    return
                self._step = f"Checking {p['name']} ({n} of {len(playlists)})…"
            engine, error, ids = self._open_saved(link, p, cancel)
            if cancel.is_set():
                return
            notes += self._unchecked(p, engine, error)
            read = read or bool(engine)
            if new := set(ids) - set(p["seen"]):
                found.append(f"{len(new)} in {p['name']}")
            if engine and shown and link == shown.collection.link and list(engine.states) != list(shown.states):
                changed = engine
                changed.collection.name = shown.collection.name  # keeps its folder
        with self._lock:
            if cancel.is_set():
                return
            self._loading = False
            if changed:
                self._engine = changed
                self._generation += 1
            if self._engine:
                self._engine.prepare(self._settings)  # files may have been deleted
            songs = f"New songs: {', '.join(found)}." if found else "No new songs." if read else ""
            app = "Couldn't check for a new version of the app." if version is None else "" if version else "The app is up to date."
            self._report = " ".join(filter(None, [songs, *notes, app]))

    def update_all(self) -> None:
        """Download what's new in every saved playlist, one playlist at a time."""
        with self._lock:
            if self._busy() or not self._playlists:
                return
            self._updating, self._error, self._report = True, "", ""
            self._ask, self._login_error = None, ""
            self._cancel_load = threading.Event()
        threading.Thread(target=self._update_all, args=(self._cancel_load, list(self._playlists.items())), daemon=True).start()

    @awake()  # between playlists too
    def _update_all(self, cancel: threading.Event, playlists: list[tuple[str, dict]]) -> None:
        new, notes = 0, []
        for n, (link, p) in enumerate(playlists, 1):
            with self._lock:
                if cancel.is_set():
                    return
                self._loading, self._step = True, f"Checking {p['name']} ({n} of {len(playlists)})…"
            engine, error, ids = self._open_saved(link, p, cancel)
            with self._lock:
                if cancel.is_set():
                    return
                self._loading = False
                if ids:
                    self._engine = engine
                    self._generation += 1
                    engine.start(ids)
            notes += self._unchecked(p, engine, error)
            if ids:
                engine.wait()
                done = [engine.states[i].status for i in ids]
                new += done.count("done")
                if check := done.count("review") + done.count("failed"):
                    notes.append(f"{check} to check in {p['name']}.")
                if engine.notice:
                    notes.append(f"{p['name']}: {engine.notice}")
                if engine.cancelled:  # blocked: the next playlist would be too
                    break
                with self._lock:
                    p["seen"] = list(engine.states)
                    self._save_playlists()
        with self._lock:
            if cancel.is_set():
                return
            self._updating = False
            e, s = self._engine, self._settings
            if e and (e.settings.folder, e.settings.format) != (s.folder, s.format):
                e.prepare(s)  # what's shown has to match the settings shown below it
            self._report = " ".join([f"{new} new song{'s' * (new != 1)} saved." if new else "No new songs.", *notes])
        bounce()

    # --- Spotify account ---

    def log_in(self) -> None:
        with self._lock:
            if self._login:
                return
            self._login, self._login_error = True, ""
            self._cancel_login = threading.Event()
        threading.Thread(target=self._log_in, args=(self._cancel_login,), daemon=True).start()

    def _log_in(self, cancel: threading.Event) -> None:
        error = ""
        with self._login_port:
            try:
                account.log_in(cancel.is_set)
            except spotify.SpotifyError as e:
                error = str(e)
            except Exception as e:
                log.exception("could not log in")
                error = f"Something went wrong: {e}"[:300]
        with self._lock:
            if cancel.is_set():
                return
            self._login, self._login_error = False, error
            link = self._ask
            if link is not None and not error:  # the message about logging in no longer applies
                self._ask, self._error, self._report = None, "", ""
        if link and not error:
            self.open(link)

    def cancel_log_in(self) -> None:
        with self._lock:
            self._cancel_login.set()
            self._login = False

    def log_out(self) -> None:
        account.log_out()

    # --- Downloading ---

    def download(self, ids: list[str]) -> None:
        with self._lock:
            if self._engine and not self._busy():  # a loading list would replace this one
                self._error = self._report = self._login_error = ""
                self._ask = None
                self._engine.prepare(self._settings)
                self._remember(ids)
                self._engine.start(ids)
                self._bounce_when_done()

    def _bounce_when_done(self) -> None:
        threading.Thread(target=lambda e: e.wait() and bounce(), args=(self._engine,), daemon=True).start()

    def stop(self) -> None:
        self.cancel_open()
        if self._engine:
            self._engine.cancel()

    def candidates(self, id: str) -> dict:
        try:
            return {"results": [asdict(c) for c in self._engine.candidates(id)]}
        except SourceError as e:
            return {"error": str(e)}

    def choose(self, id: str, index: int) -> None:
        with self._lock:
            if not self._busy():
                self._error = self._report = self._login_error = ""
                self._ask = None
                self._engine.choose(id, index)
                self._bounce_when_done()

    def listen(self, id: str, index: int) -> None:
        url = self._engine._found[id][index].url
        if url.startswith("https://"):
            webbrowser.open(url)

    # --- Settings and files ---

    def update(self, values: dict) -> dict:
        self._settings.update(values)
        self._settings.save()
        show_theme(self._settings.theme)
        if self._engine:
            self._engine.prepare(self._settings)
        return asdict(self._settings)

    def _dialog(self, kind, **options) -> str:
        chosen = self._window.create_file_dialog(kind, **options)
        return (chosen if isinstance(chosen, str) else chosen[0]) if chosen else ""

    def pick_folder(self) -> dict:
        start = self._settings.folder if os.path.isdir(self._settings.folder) else str(Path.home())
        folder = self._dialog(webview.FileDialog.FOLDER, directory=start)
        return self.update({"folder": folder} if folder else {})

    def pick_cookies(self) -> dict:
        path = self._dialog(webview.FileDialog.OPEN, file_types=("Cookies file (*.txt)",))
        return self.update({"cookies": path} if path else {})

    def pick_list(self) -> None:
        if path := self._dialog(webview.FileDialog.OPEN, file_types=("Song list (*.csv;*.txt)",)):
            self.open(path)

    def reveal(self, id: str = "") -> None:
        if not self._engine:
            return
        path = self._engine.states[id].path if id else ""
        folder = self._engine.folder
        shown = Path(path) if path and os.path.exists(path) else folder if folder.is_dir() else folder.parent
        if sys.platform == "win32":
            windows.reveal(shown)
        elif shown.is_file():
            subprocess.run(["open", "-R", str(shown)])
        else:
            subprocess.run(["open", str(shown)])

    def _closing(self) -> None:
        self.cancel_open()
        if self._engine:
            self._engine.cancel()
            self._engine.wait(5)  # let running jobs remove their temporary files


def show_theme(theme: str) -> None:
    """Make the title bar and the page light, dark, or ("auto") like the rest of the Mac."""
    if sys.platform == "win32":
        for window in webview.windows:
            windows.show_theme(window, theme)
        return
    from AppKit import NSAppearance, NSApplication
    from PyObjCTools import AppHelper
    name = {"light": "NSAppearanceNameAqua", "dark": "NSAppearanceNameDarkAqua"}.get(theme)
    AppHelper.callAfter(NSApplication.sharedApplication().setAppearance_, NSAppearance.appearanceNamed_(name) if name else None)


def bounce() -> None:
    """Bounce the Dock icon once. macOS only does it if another app is in front."""
    if sys.platform == "win32":
        for window in webview.windows:
            windows.flash(window)
        return
    from AppKit import NSApplication, NSInformationalRequest
    from PyObjCTools import AppHelper
    AppHelper.callAfter(NSApplication.sharedApplication().requestUserAttention_, NSInformationalRequest)


def _eject_installer() -> None:
    """After installing from the disk image, put the image away. On Windows, delete the installer of the last update."""
    if sys.platform == "win32":
        shutil.rmtree(DATA_DIR / "update", ignore_errors=True)
    if os.environ.get("RESOURCEPATH", "").startswith("/Applications/"):
        for volume in Path("/Volumes").glob("Media Downloader*"):
            subprocess.run(["hdiutil", "detach", str(volume)], capture_output=True, timeout=10)


def run() -> None:
    logging.basicConfig(level=logging.WARNING)
    if sys.platform == "win32" and not windows.ready():
        return
    threading.Thread(target=_eject_installer, daemon=True).start()
    api = Api()
    for job in (api._check_for_update, api._check_playlists, downloader.update):
        threading.Thread(target=job, daemon=True).start()
    html = (resources("spotify_downloader") / "ui" / "index.html").read_text("utf-8")
    api._window = webview.create_window("Media Downloader", html=html, js_api=api,
                                        width=980, height=760, min_size=(620, 440))
    api._window.events.closing += api._closing
    if sys.platform == "win32":  # the title bar has to be there first
        api._window.events.shown += lambda: show_theme(api._settings.theme)
        webview.start(icon=os.path.join(os.environ.get("RESOURCEPATH", ""), "icon.ico"))
    else:
        show_theme(api._settings.theme)
        webview.start()
    os._exit(0)  # a normal exit waits for searches and downloads that are still running
