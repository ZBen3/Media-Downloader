"""What's different on Windows. The first tests run everywhere, the rest only there."""

import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from spotify_downloader import account, gui, library, sources, updates
from spotify_downloader.spotify import SpotifyError

windows = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


@pytest.fixture
def pretend(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


@pytest.mark.parametrize("name", ["aux", "CON", "nul.txt", "Com1", "LPT9", "con .x"])
def test_names_windows_keeps_for_itself(pretend, name):
    assert library.folder_name(name) == "_" + name


def test_ordinary_names_are_left_alone(pretend):
    assert [library.safe_name(n) for n in ("Auxiliary", "Con Calma - Daddy Yankee", "COM10")] == ["Auxiliary", "Con Calma - Daddy Yankee", "COM10"]


def test_paths_stay_under_the_260_characters_windows_allows(pretend):
    path = "C:\\Users\\Somebody\\Downloads\\" + library.folder_name("x" * 300) + "\\" + library.safe_name("y" * 300) + " (2).flac"
    assert len(path) < 260


def test_names_on_the_mac_have_not_changed(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert library.folder_name("aux") == "aux" and len(library.safe_name("x" * 300)) == 200


def test_page_is_told_which_system_it_is_on(monkeypatch):
    for platform, mac in (("win32", False), ("darwin", True)):
        monkeypatch.setattr(sys, "platform", platform)
        assert gui.Api().init()["mac"] is mac


@windows
def test_deno_is_found():
    assert sources.deno_path().lower().endswith("deno.exe")


@windows
def test_index_is_hidden(tmp_path):
    lib = library.Library(tmp_path)
    for _ in range(2):  # the second time it replaces a hidden file
        lib._save()
        assert os.stat(tmp_path / library.INDEX).st_file_attributes & 2


@windows
def test_login_does_not_share_its_port(monkeypatch):
    """On Windows, two programs can listen on one port, and the other one could get the login."""
    import socket
    monkeypatch.setattr(account.webbrowser, "open", lambda url: None)
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind(("127.0.0.1", account.PORT))
        other.listen()
        with pytest.raises(SpotifyError, match="Another program"):
            account.log_in(lambda: True)


@windows
def test_file_is_shown_in_its_folder(tmp_path, monkeypatch):
    from spotify_downloader import windows as system
    ran = []
    monkeypatch.setattr(system.subprocess, "run", ran.append)
    monkeypatch.setattr(system.os, "startfile", ran.append)
    song = tmp_path / "One, Two & 100% - Band.mp3"
    song.write_text("x")
    system.reveal(song)
    system.reveal(tmp_path)
    assert ran == [f'explorer /select,"{song}"', tmp_path]


@windows
def test_computer_stays_awake_only_while_asked():
    from spotify_downloader.engine import awake

    def held():
        return "python" in subprocess.run(["powercfg", "/requests"], capture_output=True, text=True, check=True).stdout.lower()
    assert not held()
    with awake():
        assert held()
    assert not held()


@windows
def test_only_an_installed_copy_updates_itself(tmp_path, monkeypatch):
    monkeypatch.delenv("RESOURCEPATH", raising=False)
    assert updates.installed() is None
    monkeypatch.setenv("RESOURCEPATH", str(tmp_path))
    assert updates.installed() is None
    (tmp_path / "unins000.exe").write_text("")
    assert updates.installed() == tmp_path


@windows
@pytest.mark.parametrize("product, number, good", [("Spotify Downloader", "9.0", True), ("Spotify Downloader", "1.2", False), ("Other", "9.0", False)])
def test_installer_has_to_be_the_right_one(tmp_path, monkeypatch, product, number, good):
    (tmp_path / "unins000.exe").write_text("")
    monkeypatch.setenv("RESOURCEPATH", str(tmp_path))
    monkeypatch.setattr(updates, "_download", lambda version, target, progress: target.write_text("signed"))
    monkeypatch.setattr(updates, "_about", lambda file: (product, number))
    if good:
        with updates.prepared("9.0", lambda share: None) as new:
            assert updates.swap(new) == new
        assert new.read_text() == "signed"  # still needed after the app has closed
    else:
        with pytest.raises(updates.UpdateError):
            with updates.prepared("9.0", lambda share: None):
                pass
