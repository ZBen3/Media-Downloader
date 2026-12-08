"""Telling the user about a newer version on GitHub."""

from types import SimpleNamespace

import pytest

from spotify_downloader import gui, updates


@pytest.mark.parametrize("tag, found", [("v1.10", "1.10"), ("2.0", "2.0"), ("v1.9", ""), ("v1.5", ""), ("nightly", "")])
def test_only_newer_versions_are_offered(monkeypatch, tag, found):
    monkeypatch.setattr(updates, "__version__", "1.9")
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: SimpleNamespace(json=lambda: {"tag_name": tag}))
    assert updates.newer() == found


@pytest.mark.parametrize("answer", [{"message": "Not Found"}, [], None])
def test_odd_answers_are_ignored(monkeypatch, answer):
    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: SimpleNamespace(json=lambda: answer))
    assert updates.newer() == ""


def test_no_connection_is_ignored(monkeypatch):
    def offline(*a, **k):
        raise updates.requests.ConnectionError
    monkeypatch.setattr(updates.requests, "get", offline)
    assert updates.newer() == ""


def test_window_is_told_and_opens_the_release_page(monkeypatch):
    opened = []
    monkeypatch.setattr(gui.updates, "newer", lambda: "9.0")
    monkeypatch.setattr(gui.webbrowser, "open", opened.append)
    api = gui.Api()
    assert api.poll(0, 0)["update"] == ""
    api._check_for_update()
    assert api.poll(0, 0)["update"] == "9.0"
    api.get_update()
    assert opened == [updates.PAGE]
