"""Updating yt-dlp between releases of the app. It runs downloaded code, so most of this is about refusing."""

import hashlib
import io
import os
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yt_dlp

from spotify_downloader import downloader, settings


def wheel(**files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "/", 1) + ".py", text)
        z.writestr("evil.py", "")
        z.writestr("yt_dlp/../../outside.py", "")
    return data.getvalue()


@pytest.fixture
def pypi(monkeypatch):
    """PyPI with a newer yt-dlp. Tests change what it says."""
    site = SimpleNamespace(version="2999.1.2", age=timedelta(days=3), yanked=False, host="https://files.pythonhosted.org/", asked=[],
                           files={"yt-dlp": wheel(yt_dlp__init="new"), "yt-dlp-ejs": wheel(yt_dlp_ejs__init="ejs")}, sha={})

    def get(url, **k):
        site.asked.append(url)
        if url.startswith(site.host):
            return SimpleNamespace(content=site.files[url.rsplit("/", 1)[1]], raise_for_status=lambda: None)
        name = url.split("/pypi/")[1].split("/")[0]
        when = (datetime.now(timezone.utc) - site.age).isoformat().replace("+00:00", "Z")
        sha = site.sha.get(name) or hashlib.sha256(site.files[name]).hexdigest()
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "info": {"version": site.version, "requires_dist": ['yt-dlp-ejs==0.9.9; extra == "default"']},
            "urls": [{"packagetype": "sdist", "url": "x"},
                     {"packagetype": "bdist_wheel", "url": site.host + name, "yanked": site.yanked, "size": 1000,
                      "upload_time_iso_8601": when, "digests": {"sha256": sha}}]})
    monkeypatch.setattr(downloader.requests, "get", get)
    monkeypatch.setenv("RESOURCEPATH", "/app")
    monkeypatch.setattr(downloader, "_works", lambda folder, version: True)
    monkeypatch.setattr(sys, "path", list(sys.path))
    return site


def installed():
    return sorted(p.name for p in (settings.DATA_DIR / "yt-dlp").glob("*-*"))


def test_newer_version_is_fetched_and_used_next_time(pypi):
    downloader.update()
    folder = settings.DATA_DIR / "yt-dlp" / f"{downloader.__version__}-2999.1.2"
    assert installed() == [folder.name]
    assert (folder / "yt_dlp" / "init.py").read_text() == "new" and (folder / "yt_dlp_ejs" / "init.py").exists()
    assert "https://pypi.org/pypi/yt-dlp-ejs/0.9.9/json" in pypi.asked  # the one yt-dlp asks for
    if sys.platform != "win32":
        assert folder.stat().st_mode & 0o077 == 0
    downloader.use_newest()
    assert sys.path[0] == str(folder)


def test_only_the_two_packages_are_unpacked(pypi):
    downloader.update()
    names = {p.name for p in settings.DATA_DIR.rglob("*.py")} | {p.name for p in settings.DATA_DIR.parent.glob("*.py")}
    assert names == {"init.py"}


@pytest.mark.parametrize("change", [
    {"version": yt_dlp.version.__version__}, {"version": "2020.1.1"}, {"version": "nonsense"}, {"age": timedelta(hours=3)},
    {"yanked": True}, {"sha": {"yt-dlp": "0" * 64}}, {"sha": {"yt-dlp-ejs": "0" * 64}}, {"host": "https://example.com/"},
    {"files": {"yt-dlp": b"not a zip", "yt-dlp-ejs": b""}}])
def test_refused(pypi, change):
    for name, value in change.items():
        setattr(pypi, name, value)
    downloader.update()
    assert installed() == []
    before = list(sys.path)
    downloader.use_newest()
    assert sys.path == before


def test_version_that_does_not_start_is_thrown_away(pypi, monkeypatch):
    monkeypatch.setattr(downloader, "_works", lambda folder, version: False)
    downloader.update()
    assert os.listdir(settings.DATA_DIR / "yt-dlp") == ["checked"]


def test_asks_once_a_day(pypi):
    pypi.version = "2020.1.1"
    downloader.update()
    downloader.update()
    assert len(pypi.asked) == 1
    old = time.time() - 90000
    os.utime(settings.DATA_DIR / "yt-dlp" / "checked", (old, old))
    downloader.update()
    assert len(pypi.asked) == 2


def test_can_be_turned_off(pypi):
    downloader.update()
    s = settings.Settings.load()
    s.update({"update_ytdlp": False})
    s.save()
    before = list(sys.path)
    downloader.use_newest()
    assert sys.path == before
    os.remove(settings.DATA_DIR / "yt-dlp" / "checked")
    pypi.asked.clear()
    downloader.update()
    assert pypi.asked == []


def test_copies_tested_with_another_version_of_the_app_are_not_used(pypi):
    other = settings.DATA_DIR / "yt-dlp" / "1.0-2999.9.9"
    other.mkdir(parents=True)
    before = list(sys.path)
    downloader.use_newest()
    assert sys.path == before
    downloader.update()
    assert not other.exists()


def test_the_copy_in_use_is_kept(pypi):
    """yt-dlp loads parts of itself as they are needed."""
    downloader.update()
    downloader.use_newest()
    os.remove(settings.DATA_DIR / "yt-dlp" / "checked")
    pypi.version = "2999.1.3"
    downloader.update()
    assert len(installed()) == 2


def test_no_connection_is_ignored(pypi, monkeypatch):
    def offline(*a, **k):
        raise downloader.requests.ConnectionError
    monkeypatch.setattr(downloader.requests, "get", offline)
    downloader.update()
    assert installed() == []


def test_trial_run(tmp_path):
    """The real check, in its own process."""
    import yt_dlp_ejs
    good, broken = tmp_path / "good", tmp_path / "broken"
    for folder in (good, broken):
        folder.mkdir()
        (folder / "yt_dlp_ejs").symlink_to(Path(yt_dlp_ejs.__file__).parent)
    (good / "yt_dlp").symlink_to(Path(yt_dlp.__file__).parent)
    (broken / "yt_dlp").mkdir()
    (broken / "yt_dlp" / "__init__.py").write_text("import a_module_that_is_not_in_the_app")
    assert downloader._works(good, yt_dlp.version.__version__)
    assert not downloader._works(good, "2999.1.2")
    assert not downloader._works(broken, "2999.1.2")
