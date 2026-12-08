"""Installing a new version with one click. Uses real disk images, signatures and app bundles."""

import plistlib
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from Cryptodome.Hash import SHA512
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa
from test_review import until

from spotify_downloader import gui, updates

KEY = ECC.generate(curve="Ed25519")


def bundle(folder, version, id="com.azureinnovation.spotify-downloader"):
    app = folder / "Spotify Downloader.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    (app / "Contents" / "Resources" / "version.txt").write_text(version)
    shutil.copy("/usr/bin/true", app / "Contents" / "MacOS" / "run")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleIdentifier": id, "CFBundleShortVersionString": version, "CFBundleExecutable": "run", "CFBundlePackageType": "APPL"}))
    subprocess.run(["codesign", "--force", "--sign", "-", app], check=True, capture_output=True)
    return app


@pytest.fixture(scope="module")
def image(tmp_path_factory):
    """A disk image with version 9.0 of the app."""
    def make(version="9.0", **kw):
        folder = tmp_path_factory.mktemp("new")
        bundle(folder, version, **kw)
        dmg = tmp_path_factory.mktemp("dmg") / "new.dmg"
        subprocess.run(["hdiutil", "create", "-quiet", "-srcfolder", folder, "-format", "UDZO", dmg], check=True)
        return dmg.read_bytes()
    make.good = make()
    return make


@pytest.fixture
def mac(tmp_path, monkeypatch, image):
    """An installed version 1.0, and GitHub offering 9.0."""
    folder = tmp_path / "Applications"
    folder.mkdir()
    app = bundle(folder, "1.0")
    site = SimpleNamespace(app=app, dmg=image.good, sig=None, key=KEY, tag="v9.0")

    def get(url, **k):
        if "/releases?" in url:
            names = ["Spotify.Downloader.dmg"] + ["Spotify.Downloader.dmg.sig"] * (site.sig != "missing")
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: [
                {"tag_name": "v9.5", "prerelease": False, "assets": [{"name": "Spotify.Downloader.Windows.exe"}]},
                {"tag_name": site.tag, "prerelease": False, "assets": [{"name": n, "browser_download_url": n, "size": len(site.dmg)} for n in names]}])
        if url.endswith(".sig"):
            return SimpleNamespace(raise_for_status=lambda: None, text=site.sig or eddsa.new(site.key, "rfc8032").sign(SHA512.new(site.dmg)).hex())
        return SimpleNamespace(raise_for_status=lambda: None, iter_content=lambda n: (site.dmg[i:i + n] for i in range(0, len(site.dmg), n)))
    monkeypatch.setattr(updates.requests, "get", get)
    monkeypatch.setattr(updates, "PUBLIC_KEY", KEY.public_key().export_key(format="raw").hex())
    monkeypatch.setenv("RESOURCEPATH", str(app / "Contents" / "Resources"))
    return site


def version(mac):
    return (mac.app / "Contents" / "Resources" / "version.txt").read_text()


def test_new_version_replaces_the_old_one(mac):
    seen = []
    with updates.prepared("9.0", seen.append) as new:
        assert version(mac) == "1.0"  # nothing changes until it's ready
        old = updates.swap(new)
    assert version(mac) == "9.0"
    assert seen == sorted(seen) and seen[-1] == 1
    subprocess.run(["codesign", "--verify", "--deep", "--strict", mac.app], check=True)
    assert (old / "Contents" / "Resources" / "version.txt").read_text() == "1.0"  # still running, so not deleted yet
    assert "quarantine" not in subprocess.run(["xattr", mac.app], capture_output=True, text=True).stdout


@pytest.mark.parametrize("change", ["changed file", "other key", "no signature", "nonsense", "older app", "other app", "other release"])
def test_refused(mac, image, change):
    good = eddsa.new(KEY, "rfc8032").sign(SHA512.new(mac.dmg)).hex()
    if change == "changed file":
        mac.dmg, mac.sig = mac.dmg + b"x", good
    elif change == "other key":
        mac.key = ECC.generate(curve="Ed25519")
    elif change == "no signature":
        mac.sig = "missing"
    elif change == "nonsense":
        mac.sig = "zz"
    elif change == "older app":  # properly signed, but an old release under a new number
        mac.dmg = image("1.2")
    elif change == "other app":
        mac.dmg = image("9.0", id="com.example.other")
    elif change == "other release":
        mac.tag = "v9.1"
    with pytest.raises(Exception):
        with updates.prepared("9.0", lambda share: None):
            pass
    assert version(mac) == "1.0"
    assert [p.name for p in mac.app.parent.iterdir()] == ["Spotify Downloader.app"]


def test_old_version_is_put_back_if_the_swap_fails(mac, tmp_path):
    with pytest.raises(OSError):
        updates.swap(mac.app.parent / "stage" / "missing.app")
    (mac.app.parent / "stage").mkdir()
    with pytest.raises(OSError):
        updates.swap(mac.app.parent / "stage" / "missing.app")
    assert version(mac) == "1.0"


@pytest.mark.parametrize("where, can", [("/Volumes/Spotify Downloader/A.app", False), ("/private/var/x/AppTranslocation/1/d/A.app", False), ("", False)])
def test_places_that_cannot_be_updated(monkeypatch, where, can):
    monkeypatch.setenv("RESOURCEPATH", where and where + "/Contents/Resources")
    assert bool(updates.installed()) is can


@pytest.fixture
def window(mac, monkeypatch):
    api = gui.Api()
    api._update = "9.0"
    api.did = []
    api._window = SimpleNamespace(destroy=lambda: api.did.append("quit"))
    monkeypatch.setattr(updates, "reopen", lambda old: api.did.append("reopen"))
    monkeypatch.setattr(gui.webbrowser, "open", api.did.append)
    return api


def test_one_click(mac, window):
    window.get_update()
    until(lambda: len(window.did) == 2, 60)
    assert window.did == ["reopen", "quit"] and version(mac) == "9.0"


def test_downloads_are_finished_first(mac, window, monkeypatch):
    busy = [True]
    monkeypatch.setattr(window, "_busy", lambda: busy[0])
    window.get_update()
    until(lambda: "restart" in window.poll(0, 0)["update_step"], 60)
    assert version(mac) == "1.0" and window.did == []
    busy[0] = False
    until(lambda: len(window.did) == 2, 60)
    assert version(mac) == "9.0"


def test_page_opens_if_the_app_cannot_update_itself(mac, window):
    mac.sig = "missing"
    window.get_update()
    until(lambda: window.did, 60)
    state = window.poll(0, 0)
    assert window.did == ["https://github.com/Benjamin-Zheng03/spotify-downloader/releases/tag/v9.0"] and state["update_step"] == ""
    assert "page" in state["error"] and version(mac) == "1.0"
