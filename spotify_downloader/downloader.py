"""Keeps yt-dlp, which does the downloading, up to date between releases of the app.

YouTube changes often, and only a new yt-dlp gets downloads going again. Newer ones
come from PyPI, like the one built into the app, and are kept in the user's data
folder. The built-in one is never changed, and is used whenever there's a doubt."""

import hashlib
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import __version__, settings

log = logging.getLogger(__name__)

CHECK = "--check-downloader"
PACKAGES = ("yt_dlp/", "yt_dlp_ejs/")
DAY = timedelta(days=1)


class Refused(Exception):
    pass


def _folder() -> Path:
    return settings.DATA_DIR / "yt-dlp"


def _numbers(version: str) -> list[int]:
    return [int(n) for n in version.split(".")]


def _enabled() -> bool:
    return bool(os.environ.get("RESOURCEPATH")) and settings.Settings.load().update_ytdlp  # only set inside the built app


def use_newest() -> None:
    """Use a newer yt-dlp if there is one. Call before anything imports yt_dlp."""
    if _enabled():
        # Each copy was only tried with one version of the app.
        tried = [p for p in _folder().glob(f"{__version__}-*") if re.fullmatch(r"[\d.]+", p.name.removeprefix(f"{__version__}-"))]
        if tried:
            sys.path.insert(0, str(max(tried, key=lambda p: _numbers(p.name.removeprefix(f"{__version__}-")))))


def _about(project: str, version: str = "") -> dict:
    r = requests.get("/".join(filter(None, ["https://pypi.org/pypi", project, version, "json"])), timeout=30)
    r.raise_for_status()
    return r.json()


def _unpack(about: dict, folder: Path) -> None:
    file = next(f for f in about["urls"] if f["packagetype"] == "bdist_wheel")
    age = datetime.now(timezone.utc) - datetime.fromisoformat(file["upload_time_iso_8601"])
    if file["yanked"] or age < DAY:  # bad releases are usually noticed and withdrawn quickly
        raise Refused("withdrawn or too new")
    if not file["url"].startswith("https://files.pythonhosted.org/") or file["size"] > 30_000_000:
        raise Refused("unexpected file")
    r = requests.get(file["url"], timeout=60)
    r.raise_for_status()
    if hashlib.sha256(r.content).hexdigest() != file["digests"]["sha256"]:
        raise Refused("damaged file")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        z.extractall(folder, [n for n in z.namelist() if n.startswith(PACKAGES) and ".." not in n])


def _works(folder: Path, version: str) -> bool:
    """Start this copy in a separate process, with the Python and libraries the app has."""
    resources = os.environ.get("RESOURCEPATH")
    app = [str(Path(resources).parent / "MacOS" / "Spotify Downloader")] if resources and sys.platform == "darwin" else [sys.executable, "-m", "spotify_downloader"]
    r = subprocess.run([*app, CHECK, str(folder)], capture_output=True, text=True, timeout=180)
    return r.returncode == 0 and re.fullmatch(r"[\d.]+", r.stdout.strip()) and _numbers(r.stdout.strip()) == _numbers(version)


def check(folder: str) -> None:
    """The other side of _works."""
    sys.path.insert(0, folder)
    import yt_dlp
    import yt_dlp_ejs
    from yt_dlp.extractor import youtube  # noqa: F401

    from . import sources  # noqa: F401
    if not all(m.__file__.startswith(folder + os.sep) for m in (yt_dlp, yt_dlp_ejs)):
        sys.exit(1)
    yt_dlp.YoutubeDL({"quiet": True}).close()
    print(yt_dlp.version.__version__)


def update() -> None:
    """Get a newer yt-dlp, at most once a day. It's used the next time the app opens."""
    stamp = _folder() / "checked"
    if not _enabled() or stamp.exists() and time.time() - stamp.stat().st_mtime < DAY.total_seconds():
        return
    from yt_dlp.version import __version__ as current
    tmp = None
    try:
        _folder().mkdir(parents=True, exist_ok=True)
        about = _about("yt-dlp")
        stamp.touch()
        for old in _folder().iterdir():
            if old.is_dir() and str(old) not in sys.path:
                shutil.rmtree(old, ignore_errors=True)
        version = about["info"]["version"]
        if _numbers(version) <= _numbers(current):
            return
        ejs = next(m[1] for d in about["info"]["requires_dist"] if (m := re.match(r"yt-dlp-ejs==([\d.]+)", d)))
        tmp = Path(tempfile.mkdtemp(dir=_folder()))
        _unpack(about, tmp)
        _unpack(_about("yt-dlp-ejs", ejs), tmp)
        if not _works(tmp, version):
            raise Refused("doesn't start")
        os.replace(tmp, _folder() / f"{__version__}-{version}")
    except Exception as e:  # the app works without it
        log.warning("yt-dlp was not updated: %r", e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
