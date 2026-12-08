"""Ask GitHub whether there is a newer version. Nothing is installed automatically."""

import requests

from . import __version__

REPO = "Benjamin-Zheng03/spotify-downloader"
PAGE = f"https://github.com/{REPO}/releases/latest"


def _numbers(version: str) -> list[int]:
    return [int(n) for n in version.removeprefix("v").split(".")]


def newer() -> str:
    """The newest version's number if it's higher than this one's, otherwise nothing."""
    try:
        tag = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15).json()["tag_name"]
        return tag.removeprefix("v") if _numbers(tag) > _numbers(__version__) else ""
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return ""
