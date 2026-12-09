"""Telling the user about a newer version on GitHub."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from spotify_downloader import gui, updates


MAC, WINDOWS = [("Spotify.Downloader.dmg", "Spotify.Downloader.dmg.sig"), ("Spotify.Downloader.Windows.exe", "Spotify.Downloader.Windows.exe.sig")][::-1 if updates.FILE.endswith(".exe") else 1]  # on Windows it's the other way round


def release(tag, files=MAC, prerelease=False):
    return {"tag_name": tag, "prerelease": prerelease, "assets": [{"name": f} for f in files]}


def offered(monkeypatch, *releases):
    monkeypatch.setattr(updates, "__version__", "1.9")
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: SimpleNamespace(json=lambda: list(releases), raise_for_status=lambda: None))
    return updates.newer()


@pytest.mark.parametrize("tag, found", [("v1.10", "1.10"), ("2.0", "2.0"), ("v1.9", ""), ("v1.5", ""), ("nightly", None)])
def test_only_newer_versions_are_offered(monkeypatch, tag, found):
    assert offered(monkeypatch, release(tag)) == found


def test_releases_without_a_mac_app_are_skipped(monkeypatch):
    windows = release("v1.80", WINDOWS)
    assert offered(monkeypatch, windows, release("v1.9")) == ""
    assert offered(monkeypatch, windows, release("v1.70"), release("v1.9")) == "1.70"
    assert offered(monkeypatch, release("v1.81", WINDOWS + MAC), windows) == "1.81"


def test_the_highest_number_wins_whatever_the_order(monkeypatch):
    assert offered(monkeypatch, release("v1.10"), release("v1.70"), release("nightly"), release("v3.0", prerelease=True), release("v2.0", MAC[:1])) == "1.70"


@pytest.mark.parametrize("answer", [{"message": "Not Found"}, [], None, [None], [{}]])
def test_odd_answers_are_ignored(monkeypatch, answer):
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: SimpleNamespace(json=lambda: answer, raise_for_status=lambda: None))
    assert updates.newer() is None


def test_updates_survive_a_new_username():
    """After a rename, someone else can take the old name, and then GitHub stops forwarding it."""
    assert updates.RELEASES.startswith("https://api.github.com/repositories/1487954251/releases")


def test_no_connection_is_ignored(monkeypatch):
    def offline(*a, **k):
        raise updates.requests.ConnectionError
    monkeypatch.setattr(updates.requests, "get", offline)
    assert updates.newer() is None


def test_window_is_told(monkeypatch):
    monkeypatch.setattr(gui.updates, "newer", lambda: "9.0")
    api = gui.Api()
    assert api.poll(0, 0)["update"] == ""
    api._check_for_update()
    assert api.poll(0, 0)["update"] == "9.0"


def test_the_app_has_its_new_name_but_older_versions_can_still_update_to_it():
    root = Path(__file__).parent.parent
    setup, build, installer = [(root / f).read_text("utf-8") for f in ("setup.py", "build.sh", "installer.iss")]
    assert 'CFBundleDisplayName = "Media Downloader"' in build and "\nAppName=Media Downloader\n" in installer
    # Versions up to 1.80.1 refuse an update without these.
    assert 'name="Spotify Downloader"' in setup and '"com.azureinnovation.spotify-downloader"' in setup
    assert "\nVersionInfoProductName=Spotify Downloader\n" in installer and "\nOutputBaseFilename=Spotify.Downloader.Windows\n" in installer
