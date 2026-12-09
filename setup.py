"""Builds the Mac app. Run ./build.sh rather than this file."""

import re
from pathlib import Path

from setuptools import setup

VERSION = re.search(r'__version__ = "(.+)"', Path("spotify_downloader/__init__.py").read_text())[1]

setup(
    name="Spotify Downloader",  # older versions look for this file name; build.sh sets the name people see
    app=["app.py"],
    packages=[],
    options={"py2app": {
        "iconfile": "icon.icns",
        # Packages with data files or binaries have to stay outside the zip.
        "packages": ["spotify_downloader", "yt_dlp", "yt_dlp_ejs", "ytmusicapi", "webview", "mutagen", "requests",
                     "certifi", "charset_normalizer", "urllib3", "idna", "imageio_ffmpeg", "websockets", "Cryptodome"],
        "excludes": ["tkinter", "pytest", "pip", "setuptools", "numpy", "PyInstaller"],
        "plist": {
            "CFBundleIdentifier": "com.azureinnovation.spotify-downloader",
            "CFBundleDevelopmentRegion": "en",
            "LSHasLocalizedDisplayName": True,
            "CFBundleVersion": VERSION,
            "CFBundleShortVersionString": VERSION,
            "NSHumanReadableCopyright": "© 2026 Azure Innovation by Benjamin Zheng",
            "NSAppleEventsUsageDescription": "Adds your finished songs to a playlist in Music.",
        },
    }},
)
