"""Adding to Music. Checked against the real app by hand; these guard what broke."""

import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_app import finish, make, offline, tone  # noqa: F401 (fixtures)

from spotify_downloader import apple_music

FILES = [Path("/x/a.mp3"), Path("/x/b.mp3")]


def answer(monkeypatch, out):
    monkeypatch.setattr(apple_music.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out, stderr=""))


def test_paths_become_files_before_music_sees_them():
    """Inside "tell Music", a path is looked up by Music, which isn't allowed to: every song failed."""
    for block in apple_music.SCRIPT.split('tell application "Music"')[1:]:
        assert "POSIX file" not in block.split("end tell")[0]


def test_variables_are_not_words_music_already_uses():
    """A variable called "song" means Music's own word "song" inside the tell block, not the file."""
    words = subprocess.run(["sdef", "/System/Applications/Music.app"], capture_output=True, text=True).stdout
    if not words:
        pytest.skip("needs Apple's command line tools")
    ours = set(re.findall(r"set (\w+) to|repeat with (\w+)|on error (\w+) number (\w+)", apple_music.SCRIPT))
    ours = {w for group in ours for w in group if w}
    assert "listName" in ours
    assert not {w for w in ours if f'name="{w}"' in words}


def test_a_stuck_music_app_is_explained(monkeypatch):
    answer(monkeypatch, "\nMusic got an error: AppleEvent timed out.\n")
    with pytest.raises(RuntimeError, match="open message"):
        apple_music.add("Mix", FILES)


def test_music_already_stuck_is_explained(monkeypatch):
    monkeypatch.setattr(apple_music.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=1, stdout="", stderr="Music got an error: AppleEvent timed out. (-1712)"))
    with pytest.raises(RuntimeError, match="open message"):
        apple_music.add("Mix", FILES)


def test_accepted_files_are_reported(monkeypatch):
    answer(monkeypatch, "3,\nNo permission.\n")
    assert apple_music.add("Mix", FILES) == {FILES[1]}


def test_reason_is_given_when_nothing_was_added(monkeypatch):
    answer(monkeypatch, "\nNo permission.\n")
    with pytest.raises(RuntimeError, match="No permission."):
        apple_music.add("Mix", FILES)


def test_failure_is_shown_and_can_be_retried(tmp_path, offline, monkeypatch):  # noqa: F811
    answer(monkeypatch, "\nNo permission.\n")
    e = make(tmp_path, "One", apple_music=True)
    finish(e)
    assert "No permission." in e.notice
    answer(monkeypatch, "2,\n\n")
    finish(e)
    assert e.notice == "Added 1 of 1 songs to Music."
