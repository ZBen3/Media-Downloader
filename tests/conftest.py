import sys

import pytest

from spotify_downloader import settings

if sys.platform != "darwin":
    collect_ignore = ["test_install.py", "test_music.py"]  # disk images and the Music app


@pytest.fixture(autouse=True)
def no_real_settings(tmp_path_factory, monkeypatch):
    """Tests must never write to the user's own ~/.spotify_downloader."""
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path_factory.mktemp("data"))
