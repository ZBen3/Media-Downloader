"""Finds newer versions of the app on GitHub, and installs them when the user says so.

macOS doesn't check updates an app fetches itself, so this does: only a disk image
signed with the author's key (see sign.py) is ever opened. On Windows it's a signed
installer, which replaces the app once it has closed."""

import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

import requests

from . import __version__, settings

REPO = "ZBen3/Media-Downloader"
PAGE = f"https://github.com/{REPO}/releases/tag/v"  # and the version
RELEASES = "https://api.github.com/repositories/1487954251/releases?per_page=100"  # its number, which stays the same if REPO is renamed
PUBLIC_KEY = "d8c0ce994700fc3cfa94d769b109f43281cc3f3daecc869ad2cdf982933864dc"
FILE = "Media.Downloader.Windows.exe" if sys.platform == "win32" else "Media.Downloader.dmg"
# The app is called Media Downloader now, but versions up to 1.81 only accept an update with these names.
NAME = "Spotify Downloader.app"
BUNDLE_ID = "com.azureinnovation.spotify-downloader"


class UpdateError(Exception):
    pass


def _numbers(version: str) -> list[int]:
    return [int(n) for n in version.removeprefix("v").split(".")]


def _newest() -> dict:
    """The newest release with a signed app for this system in it. Some may only be for the other one."""
    r = requests.get(RELEASES, timeout=30)
    r.raise_for_status()
    return max((x for x in r.json() if not x["prerelease"] and re.fullmatch(r"v?\d+(\.\d+)*", x["tag_name"])
                and {FILE, FILE + ".sig"} <= {a["name"] for a in x["assets"]}), key=lambda x: _numbers(x["tag_name"]))


def newer() -> str | None:
    """The newest version's number if it's higher than this one's, "" if it isn't, or None if GitHub can't say."""
    try:
        tag = _newest()["tag_name"]
        return tag.removeprefix("v") if _numbers(tag) > _numbers(__version__) else ""
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return None


def installed() -> Path | None:
    """This app, if it's somewhere it can be replaced."""
    resources = os.environ.get("RESOURCEPATH")  # only set inside the built app
    if sys.platform == "win32":
        return Path(resources) if resources and (Path(resources) / "unins000.exe").exists() else None
    app = Path(resources).parent.parent if resources else Path()
    # Opened from the disk image, or from a read-only copy macOS makes of apps that were never moved.
    fixed = str(app).startswith("/Volumes/") or "/AppTranslocation/" in str(app)
    return app if app.suffix == ".app" and not fixed and os.access(app.parent, os.W_OK) else None


def _download(version: str, target: Path, progress: Callable[[float], None]) -> None:
    from Cryptodome.Hash import SHA512
    from Cryptodome.PublicKey import ECC
    from Cryptodome.Signature import eddsa

    release = _newest()
    files = {a["name"]: a for a in release["assets"]}
    if release["tag_name"].removeprefix("v") != version:
        raise UpdateError("the release has changed")
    r = requests.get(files[FILE + ".sig"]["browser_download_url"], timeout=30)
    r.raise_for_status()
    signature = bytes.fromhex(r.text.strip())
    r = requests.get(files[FILE]["browser_download_url"], timeout=60, stream=True)
    r.raise_for_status()
    digest, size = SHA512.new(), 0
    with target.open("wb") as f:
        for part in r.iter_content(1 << 18):
            f.write(part)
            digest.update(part)
            size += len(part)
            if size > files[FILE]["size"]:
                raise UpdateError("the file is too big")
            progress(size / files[FILE]["size"])
    eddsa.new(eddsa.import_public_key(bytes.fromhex(PUBLIC_KEY)), "rfc8032").verify(digest, signature)


def _about(file: Path) -> tuple[str, str]:
    """The product and version a Windows program says it is."""
    import clr  # noqa: F401 (makes System available)
    from System.Diagnostics import FileVersionInfo
    info = FileVersionInfo.GetVersionInfo(str(file))
    return (info.ProductName or "").strip(), (info.ProductVersion or "").strip()


@contextmanager
def prepared(version: str, progress: Callable[[float], None]) -> Iterator[Path]:
    """The new version, checked and lying next to the installed one, ready for swap()."""
    app = installed()
    if not app:
        raise UpdateError("the app can't be replaced where it is")
    if sys.platform == "win32":
        new = settings.DATA_DIR / "update" / FILE  # not a temporary folder: it has to outlive the app
        new.parent.mkdir(parents=True, exist_ok=True)
        _download(version, new, progress)
        # An old release is signed too, so the number has to be right as well.
        if _about(new) not in (("Media Downloader", version), ("Spotify Downloader", version)):
            raise UpdateError("the file holds something else")
        yield new
        return
    with tempfile.TemporaryDirectory(prefix="spotify-downloader-update-") as tmp:
        dmg, disk = Path(tmp) / FILE, Path(tmp) / "disk"
        _download(version, dmg, progress)
        for left in app.parent.glob(".spotify-downloader-*"):  # from an update that was interrupted
            shutil.rmtree(left, ignore_errors=True)
        stage = Path(tempfile.mkdtemp(prefix=".spotify-downloader-", dir=app.parent))
        new = stage / NAME
        try:
            subprocess.run(["hdiutil", "attach", "-quiet", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", disk, dmg], check=True, timeout=120)
            try:
                subprocess.run(["ditto", disk / NAME, new], check=True, timeout=300)
            finally:
                subprocess.run(["hdiutil", "detach", "-quiet", "-force", disk], timeout=60)
            info = plistlib.loads((new / "Contents" / "Info.plist").read_bytes())
            # An old release is signed too, so the number has to be right as well.
            if (info["CFBundleIdentifier"], info["CFBundleShortVersionString"]) != (BUNDLE_ID, version):
                raise UpdateError("the file holds something else")
            subprocess.run(["codesign", "--verify", "--deep", "--strict", new], check=True, timeout=120, capture_output=True)
            yield new
        finally:
            if new.exists() or not any(stage.iterdir()):  # not swapped in
                shutil.rmtree(stage, ignore_errors=True)


def swap(new: Path) -> Path:
    """Put the new version in place of this one. Returns the old one, which is still running."""
    if sys.platform == "win32":  # files in use can't be replaced there, so the installer does it later
        return new
    app, old = installed(), new.parent / "old.app"
    os.rename(app, old)
    try:
        os.rename(new, app)
    except OSError:
        os.rename(old, app)
        raise
    return old


def reopen(old: Path) -> None:
    """Once this process has ended, delete the old version and open the new one."""
    if sys.platform == "win32":
        subprocess.Popen([old, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/WAITFOR={os.getpid()}"])
        return
    script = 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; rm -rf "$2"; open "$3"'
    app = Path(os.environ["RESOURCEPATH"]).parent.parent
    subprocess.Popen(["/bin/sh", "-c", script, "sh", str(os.getpid()), str(old.parent), str(app)], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
